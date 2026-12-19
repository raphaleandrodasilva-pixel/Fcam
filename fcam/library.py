"""Biblioteca de ferramentas: padrão (somente leitura) + biblioteca do usuário.

O catálogo é a fonte para o gerenciador de ferramentas. A biblioteca padrão
vem no pacote; tudo que o usuário cria, edita ou importa vai para um arquivo
JSON versionado em UserAppData. Operações no documento recebem uma cópia da
definição, então o .FCStd continua íntegro mesmo se a biblioteca mudar.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Iterable

from . import models
from .paths import STARTER_LIBRARY, user_library_path


class LibraryError(RuntimeError):
    """Falha ao ler ou gravar uma biblioteca."""


class ToolCatalog:
    """Catálogo combinado: biblioteca padrão + biblioteca do usuário."""

    def __init__(self, user_path: str | os.PathLike[str] | None = None,
                 builtin_path: str | os.PathLike[str] | None = None):
        self.builtin_path = Path(builtin_path) if builtin_path else STARTER_LIBRARY
        self.user_path = Path(user_path) if user_path else user_library_path()
        self.load_error: str | None = None
        self._builtin: list[dict[str, Any]] = []
        self._user: list[dict[str, Any]] = []
        self._user_meta: dict[str, Any] = {"name": "Minha biblioteca", "description": ""}
        self.reload()

    # ------------------------------------------------------------------ carga
    def reload(self) -> None:
        if self.builtin_path == STARTER_LIBRARY:
            try:
                from .factory import ensure_starter_library
                ensure_starter_library()
            except Exception:
                pass
        self._builtin = self._load_file(self.builtin_path, required=True)["tools"]
        self._builtin_ids = {t["id"] for t in self._builtin}
        self.load_error = None
        self._user_meta = {"name": "Minha biblioteca", "description": ""}
        self._user = []
        if self.user_path.exists():
            try:
                payload = self._load_file(self.user_path, required=True)
                self._user = payload["tools"]
                self._user_meta["name"] = str(payload.get("name") or self._user_meta["name"])
                self._user_meta["description"] = str(payload.get("description") or "")
            except Exception as exc:  # arquivo corrompido não pode derrubar a workbench
                self.load_error = f"Não foi possível ler {self.user_path.name}: {exc}"
                self._quarantine_user_file()
                self._user = []
        # Garante que as duas listas sejam internamente consistentes.
        self._user = [models.normalize_tool(t) for t in self._user if isinstance(t, dict)]

    def _load_file(self, path: Path, *, required: bool) -> dict[str, Any]:
        if not path.exists():
            if required:
                raise LibraryError(f"Arquivo de biblioteca não encontrado: {path}")
            return {"format": models.LIBRARY_FORMAT, "version": models.LIBRARY_VERSION, "tools": []}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise LibraryError(f"JSON inválido em {path.name}: {exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("tools"), list):
            raise LibraryError(f"Formato de biblioteca inválido em {path.name}.")
        if payload.get("format") != models.LIBRARY_FORMAT:
            raise LibraryError(f"Formato desconhecido em {path.name}: {payload.get('format')!r}.")
        version = payload.get("version")
        if not isinstance(version, int) or version > models.LIBRARY_VERSION:
            raise LibraryError(
                f"Versão de biblioteca não suportada em {path.name}: {version!r}."
            )
        tools = []
        seen_ids: set[str] = set()
        for raw in payload["tools"]:
            if not isinstance(raw, dict):
                raise LibraryError(f"Ferramenta inválida em {path.name}.")
            tool = models.normalize_tool(raw)
            if not tool["id"]:
                tool["id"] = models.new_tool_id()
            if tool["id"] in seen_ids:
                tool["id"] = models.new_tool_id()
            seen_ids.add(tool["id"])
            tools.append(tool)
        payload["tools"] = tools
        return payload

    def _quarantine_user_file(self) -> None:
        if not self.user_path.exists():
            return
        backup = self.user_path.with_name(
            self.user_path.name + time.strftime(".corrompido-%Y%m%d-%H%M%S.bak")
        )
        try:
            shutil.copy2(self.user_path, backup)
        except OSError:
            pass

    # ---------------------------------------------------------------- consulta
    def _overridden_ids(self) -> set[str]:
        return {str(t.get("id")) for t in self._user}

    def _effective_tools(self) -> list[dict[str, Any]]:
        """Biblioteca padrão sem as versões sobrescritas + biblioteca do usuário."""
        overridden = self._overridden_ids()
        return [t for t in self._builtin if t.get("id") not in overridden] + list(self._user)

    def is_builtin(self, tool_id: str) -> bool:
        return tool_id in self._builtin_ids and tool_id not in self._overridden_ids()

    def source_label(self, tool_id: str) -> str:
        return "Padrão" if self.is_builtin(tool_id) else "Minha"

    def all_tools(self) -> list[dict[str, Any]]:
        tools = self._effective_tools()
        tools.sort(key=lambda t: (int(t.get("number", 0)), str(t.get("name", "")).casefold()))
        return [copy.deepcopy(t) for t in tools]

    def user_tools(self) -> list[dict[str, Any]]:
        return [copy.deepcopy(t) for t in self._user]

    def get(self, tool_id: str) -> dict[str, Any] | None:
        # A versão do usuário (inclusive uma sobreposição de ferramenta padrão) tem prioridade.
        for tool in self._user + self._builtin:
            if tool["id"] == tool_id:
                return copy.deepcopy(tool)
        return None

    def _find(self, tool_id: str) -> tuple[list[dict[str, Any]], int] | None:
        for collection in (self._user, self._builtin):
            for index, tool in enumerate(collection):
                if tool["id"] == tool_id:
                    return collection, index
        return None

    def next_tool_number(self) -> int:
        used = {int(t.get("number", 0)) for t in self._effective_tools()}
        for number in range(1, models.MAX_TOOL_NUMBER + 1):
            if number not in used:
                return number
        raise LibraryError("Não há número de ferramenta livre.")

    def unique_name(self, base: str, *, ignore_id: str | None = None) -> str:
        base = (base or "Ferramenta").strip() or "Ferramenta"
        names = {
            str(t.get("name", "")).casefold()
            for t in self._effective_tools()
            if t.get("id") != ignore_id
        }
        if base.casefold() not in names:
            return base
        index = 2
        while f"{base} {index}".casefold() in names:
            index += 1
        return f"{base} {index}"

    @staticmethod
    def _unique_name_against(base: str, existing: Iterable[dict[str, Any]]) -> str:
        base = (base or "Ferramenta").strip() or "Ferramenta"
        names = {str(t.get("name", "")).casefold() for t in existing}
        if base.casefold() not in names:
            return base
        index = 2
        while f"{base} {index}".casefold() in names:
            index += 1
        return f"{base} {index}"

    def filter(self, category: str = "all", search: str = "") -> list[dict[str, Any]]:
        terms = [part for part in str(search).strip().casefold().split() if part]
        result = []
        for tool in self.all_tools():
            if category == "favorites":
                if not tool.get("favorite"):
                    continue
            elif category not in (None, "", "all"):
                if models.tool_category(tool) != category:
                    continue
            if terms:
                diameter = float(tool.get("diameter", 0.0))
                haystack_parts = [
                    str(tool.get("name", "")),
                    f"t{int(tool.get('number', 0)):02d}",
                    str(tool.get("number", "")),
                    models.tool_type_label(tool),
                    f"{diameter:.2f}",
                    f"{diameter:g}",
                    f"{int(tool.get('flutes', 0))} canais",
                    str(tool.get("vendor", "")),
                    str(tool.get("product_code", "")),
                    str(tool.get("description", "")),
                ]
                haystack = " \n".join(haystack_parts).casefold()
                if not all(term in haystack for term in terms):
                    continue
            result.append(tool)
        return result

    def category_counts(self) -> dict[str, int]:
        counts = {"all": len(self._effective_tools()), "favorites": 0}
        for category in models.CATEGORIES:
            counts[category["key"]] = 0
        for tool in self._effective_tools():
            if tool.get("favorite"):
                counts["favorites"] += 1
            key = models.tool_category(tool)
            counts[key] = counts.get(key, 0) + 1
        return counts

    # ---------------------------------------------------------------- mutação
    def _validate_for_save(self, tool: dict[str, Any], *, ignore_id: str | None = None) -> dict[str, Any]:
        normalized = models.normalize_tool(tool)
        errors = models.validate_tool(normalized)
        errors.extend(models.check_unique(normalized, self._effective_tools(), ignore_id=ignore_id))
        if errors:
            raise models.ToolValidationError(errors)
        return normalized

    def add(self, data: dict[str, Any], *, tool_id: str | None = None) -> dict[str, Any]:
        tool = copy.deepcopy(data)
        tool["id"] = tool_id or models.new_tool_id()
        if tool["id"] in self._builtin_ids or any(t["id"] == tool["id"] for t in self._user):
            tool["id"] = models.new_tool_id()
        tool = self._validate_for_save(tool)
        self._user.append(tool)
        try:
            self._save_user()
        except Exception:
            self._user.pop()
            raise
        return copy.deepcopy(tool)

    def update(self, tool_id: str, data: dict[str, Any]) -> dict[str, Any]:
        found = self._find(tool_id)
        if found is None:
            raise LibraryError("Ferramenta não encontrada.")
        collection, index = found
        tool = copy.deepcopy(data)
        tool["id"] = tool_id
        tool = self._validate_for_save(tool, ignore_id=tool_id)
        if collection is self._builtin:
            # Editar uma ferramenta padrão cria uma versão do usuário com o mesmo id,
            # que passa a substituir a padrão no catálogo; o arquivo padrão não muda.
            self._user.append(tool)
            try:
                self._save_user()
            except Exception:
                self._user.pop()
                raise
            return copy.deepcopy(tool)
        previous = collection[index]
        collection[index] = tool
        try:
            self._save_user()
        except Exception:
            collection[index] = previous
            raise
        return copy.deepcopy(tool)

    def delete(self, tool_id: str) -> None:
        found = self._find(tool_id)
        if found is None:
            raise LibraryError("Ferramenta não encontrada.")
        collection, index = found
        if collection is self._builtin:
            raise PermissionError("Ferramentas da biblioteca padrão não podem ser excluídas.")
        # Se for uma versão do usuário de uma ferramenta padrão, excluí-la restaura a padrão.
        previous = collection[index]
        del collection[index]
        try:
            self._save_user()
        except Exception:
            collection.insert(index, previous)
            raise

    def duplicate(self, tool_id: str) -> dict[str, Any]:
        source = self.get(tool_id)
        if source is None:
            raise LibraryError("Ferramenta não encontrada.")
        copy_tool = copy.deepcopy(source)
        copy_tool["id"] = models.new_tool_id()
        copy_tool["name"] = self.unique_name(f'{source.get("name", "Ferramenta")} (cópia)')
        copy_tool["number"] = self.next_tool_number()
        copy_tool["favorite"] = False
        return self.add(copy_tool)

    def blank_tool(self, tool_type: str = "flat_end_mill") -> dict[str, Any]:
        tool = models.empty_tool(tool_type)
        tool["name"] = self.unique_name("Nova ferramenta")
        tool["number"] = self.next_tool_number()
        tool["id"] = ""
        return tool

    def _save_user(self) -> None:
        payload = {
            "format": models.LIBRARY_FORMAT,
            "version": models.LIBRARY_VERSION,
            "name": self._user_meta.get("name", "Minha biblioteca"),
            "description": self._user_meta.get("description", ""),
            "tools": self._user,
        }
        save_library_file(self.user_path, payload)

    # ------------------------------------------------------- fábrica/restaurar
    def is_overridden(self, tool_id: str) -> bool:
        """Ferramenta de fábrica editada pelo usuário (original guardado)."""
        return tool_id in self._builtin_ids and tool_id in self._overridden_ids()

    def restore_builtin(self, tool_id: str) -> bool:
        if not self.is_overridden(tool_id):
            return False
        previous = list(self._user)
        self._user = [t for t in self._user if t.get("id") != tool_id]
        try:
            self._save_user()
        except Exception:
            self._user = previous
            raise
        return True

    def restore_all_builtins(self) -> int:
        """Descarta as edições das ferramentas de fábrica; mantém as criadas pelo usuário."""
        previous = list(self._user)
        self._user = [t for t in self._user if t.get("id") not in self._builtin_ids]
        removed = len(previous) - len(self._user)
        if removed:
            try:
                self._save_user()
            except Exception:
                self._user = previous
                raise
        return removed

    # ----------------------------------------------------------- import/export
    def export_tools(self, path: str | os.PathLike[str], tools: Iterable[dict[str, Any]] | None = None) -> int:
        selected = [copy.deepcopy(t) for t in tools] if tools is not None else self.all_tools()
        payload = {
            "format": models.LIBRARY_FORMAT,
            "version": models.LIBRARY_VERSION,
            "name": "Exportação Fcam",
            "description": "Ferramentas exportadas do gerenciador Fcam.",
            "tools": selected,
        }
        save_library_file(Path(path), payload)
        return len(selected)

    def import_tools(self, path: str | os.PathLike[str]) -> list[dict[str, Any]]:
        payload = self._load_file(Path(path), required=True)
        imported: list[dict[str, Any]] = []
        # Valida cada ferramenta antes de alterar qualquer coisa.
        working_existing = list(self._builtin) + list(self._user)
        staged: list[dict[str, Any]] = []
        for raw in payload["tools"]:
            tool = models.normalize_tool(raw)
            tool["id"] = models.new_tool_id()
            tool["name"] = self._unique_name_against(
                tool.get("name", "Ferramenta"), working_existing + staged
            )
            used_numbers = {int(t.get("number", 0)) for t in working_existing + staged}
            if int(tool.get("number", 0)) in used_numbers or not (
                1 <= int(tool.get("number", 0)) <= models.MAX_TOOL_NUMBER
            ):
                free = next(
                    (n for n in range(1, models.MAX_TOOL_NUMBER + 1) if n not in used_numbers),
                    None,
                )
                if free is None:
                    raise LibraryError("Não há número de ferramenta livre para a importação.")
                tool["number"] = free
            errors = models.validate_tool(tool)
            if errors:
                raise models.ToolValidationError(
                    [f'{tool.get("name", "?")}: {msg}' for msg in errors]
                )
            check = models.check_unique(tool, working_existing + staged, ignore_id=None)
            # Nome e número já foram resolvidos; qualquer colisão restante é real.
            if check:
                raise models.ToolValidationError(
                    [f'{tool.get("name", "?")}: {msg}' for msg in check]
                )
            staged.append(tool)

        previous = list(self._user)
        self._user.extend(staged)
        try:
            self._save_user()
        except Exception:
            self._user = previous
            raise
        imported = [copy.deepcopy(t) for t in staged]
        return imported


def save_library_file(path: Path, payload: dict[str, Any]) -> None:
    """Grava JSON de forma atômica (temporário + replace)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, path)
    except Exception as exc:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        if isinstance(exc, LibraryError):
            raise
        raise LibraryError(f"Não foi possível gravar {path}: {exc}") from exc


_SHARED_CATALOG: ToolCatalog | None = None


def shared_catalog() -> ToolCatalog:
    """Catálogo único da sessão (usado pelos comandos e pelos editores)."""
    global _SHARED_CATALOG
    if _SHARED_CATALOG is None:
        _SHARED_CATALOG = ToolCatalog(user_path=user_library_path())
    return _SHARED_CATALOG


def reset_shared_catalog() -> None:
    global _SHARED_CATALOG
    _SHARED_CATALOG = None


def load_starter_library() -> dict[str, Any]:
    try:
        return json.loads(STARTER_LIBRARY.read_text(encoding="utf-8"))
    except Exception as exc:
        raise LibraryError(f"Não foi possível ler a biblioteca padrão: {exc}") from exc
