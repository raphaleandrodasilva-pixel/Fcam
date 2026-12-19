"""Catálogo de perfis de máquina/pós-processador do Fcam.

Cada perfil declara o motor de emissão (Fanuc nativo do Fcam ou script de
pós-processamento do FreeCAD CAM), as famílias de usinagem e unidades que
suporta e capacidades adicionais. Recursos não suportados são bloqueados antes
de emitir G-code.
"""

from __future__ import annotations

from typing import Any

DEFAULT_PROFILE = "fanuc"

# Tipos de máquina (agrupamento do gerenciador) -> rótulo.
MACHINE_TYPES = {
    "milling": "Centro de usinagem / fresadora",
    "turning": "Torno",
    "wire": "Eletroerosão a fio",
}

_ISO_MILL = {
    "engine": "native",
    "script": "",
    "families": ("milling",),
    "units": ("mm", "in"),
    "tilt": False,
    "wcs_rotation": True,
    "arcs": ("G17", "G18", "G19"),
    "cycles": True,
}

# id -> especificação imutável (use dict(...) ao consumir/alterar).
#   dialect:  variação de sintaxe aplicada pelo pós nativo (fanuc, mitsubishi,
#             mazak, siemens_iso, okuma, heidenhain).
#   verified: True = conferido contra o manual oficial do comando;
#             False = rascunho (conferir no simulador/em vazio antes de usinar).
PROFILES: dict[str, dict[str, Any]] = {
    "fanuc": {
        "id": "fanuc",
        "label": "Fanuc / Fcam nativo (fresa, torno e fio)",
        "manufacturer": "Fanuc",
        "controller": "Série 0i / 30i / 31i (ISO)",
        "dialect": "fanuc",
        "verified": True,
        "source": "Padrão ISO Fanuc; M29+G84 conforme manuais Fanuc/Siemens ISO.",
        "engine": "native",
        "script": "",
        "families": ("milling", "turning", "wire"),
        "units": ("mm", "in"),
        "tilt": False,          # G68.2/rotativos não são inventados sem perfil dedicado
        "wcs_rotation": True,   # rotação de WCS compensada em coordenadas (sem arcos)
        "arcs": ("G17", "G18", "G19"),
        "cycles": True,
        "description": (
            "Pós nativo Fcam com validação de emissão, WCS por Setup, ciclos de furação, "
            "arcos por plano e unidades mm/polegada."
        ),
    },
    "mitsubishi": dict(_ISO_MILL, **{
        "id": "mitsubishi",
        "label": "Mitsubishi M800/M80 (fresamento)",
        "manufacturer": "Mitsubishi",
        "controller": "M800 / M80 — formato M2 (ISO)",
        "dialect": "mitsubishi",
        "verified": True,
        "source": "Mitsubishi IB-1501480 (Programming Manual M800/M80), 13.1.4 G84.",
        "description": (
            "ISO compatível com Fanuc. Roscamento síncrono: G84 … F=passo ,R1 "
            "(sem M29)."
        ),
    }),
    "mazak_eia": dict(_ISO_MILL, **{
        "id": "mazak_eia",
        "label": "Mazak Mazatrol Matrix — EIA/ISO (fresamento)",
        "manufacturer": "Mazak",
        "controller": "Mazatrol Matrix (Integrex IV) — programa EIA/ISO",
        "dialect": "mazak",
        "verified": True,
        "source": "Mazak H740PB0030E (EIA/ISO), 14-5-21 Synchronous tapping.",
        "description": (
            "EIA/ISO no padrão Fanuc. Troca T01 T00 M06; roscamento síncrono "
            "G84 … F=passo H100. O modo conversacional Mazatrol não é gerado."
        ),
    }),
    "siemens_iso": dict(_ISO_MILL, **{
        "id": "siemens_iso",
        "label": "Siemens Sinumerik 840D sl / 828D — modo ISO",
        "manufacturer": "Siemens",
        "controller": "Sinumerik 840D sl / 828D — dialeto ISO (G291)",
        "dialect": "siemens_iso",
        "verified": True,
        "source": "Siemens 6FC5398-7BP40-3BA0 (ISO Milling 02/2012): G291, M29.",
        "description": (
            "Programa ISO Fanuc executado no Sinumerik com G291 no início e G290 no "
            "fim. Exige a opção de dialeto ISO ativa na máquina."
        ),
    }),
    "okuma": dict(_ISO_MILL, **{
        "id": "okuma",
        "label": "Okuma OSP (fresamento) — RASCUNHO",
        "manufacturer": "Okuma",
        "controller": "OSP-P300/P500 — G-code",
        "dialect": "okuma",
        "verified": False,
        "wcs_rotation": True,
        "source": "Resumo genérico (sem manual oficial de programação OSP).",
        "description": (
            "Zero-peça G15 Hn, comprimento G56 Hn. Sem roscamento rígido nem retorno G28. "
            "Não verificado: confira no simulador da máquina antes de usar."
        ),
    }),
    "fagor_8065": dict(_ISO_MILL, **{
        "id": "fagor_8065",
        "label": "Fagor 8060 / 8065 (fresamento) — RASCUNHO",
        "manufacturer": "Fagor",
        "controller": "CNC 8060 / 8065",
        "dialect": "fagor",
        "verified": False,
        "source": ("Fagor CNC 8060/8065 Programming Manual (ref. 1402): G70/G71, %NOME, T M06 com D, "
                   "G04 K, G81 Z I. Parâmetros dos demais ciclos estão no manual de ciclos (não lido)."),
        "description": (
            "G71/G70, cabeçalho %NOME, comprimento pela troca (sem G43/G49), sem G28. Furação G81 (Z = plano R, "
            "I = fundo); pica-pau, quebra-cavaco, alargar, mandrilar e espera expandidos em G00/G01. "
            "Sem roscamento com macho. Confira no simulador antes de usinar."
        ),
    }),
    "siemens_iso_lathe": dict(_ISO_MILL, **{
        "id": "siemens_iso_lathe",
        "label": "Siemens Sinumerik 840D sl / 828D — torno ISO",
        "manufacturer": "Siemens",
        "controller": "Sinumerik 840D sl / 828D — ISO Turning (G291), sistema de códigos G A",
        "dialect": "siemens_iso",
        "families": ("turning",),
        "arcs": ("G18",),
        "verified": True,
        "source": "Siemens 6FC5398-5BP40-3BA0 (ISO Turning 02/2012): G291, G76 P(m r a) Q R, G04 X.",
        "description": (
            "Torno ISO no padrão Fanuc (sistema A: G50 S, G99) com G291 no início. "
            "Rosca G76 em duas linhas; espera G04 X em segundos."
        ),
    }),
    "mazak_eia_lathe": dict(_ISO_MILL, **{
        "id": "mazak_eia_lathe",
        "label": "Mazak Mazatrol — EIA/ISO (torno) — RASCUNHO",
        "manufacturer": "Mazak",
        "controller": "Mazatrol Matrix / SmoothT — programa EIA/ISO",
        "dialect": "mazak",
        "families": ("turning",),
        "arcs": ("G18",),
        "verified": False,
        "source": "Manual EIA da Mazak lido é de fresamento; torno assumido no padrão Fanuc.",
        "description": "EIA/ISO Fanuc (G50 S, G96/G97, G99, rosca G76). Confira no simulador antes de usinar.",
    }),
    "okuma_lathe": dict(_ISO_MILL, **{
        "id": "okuma_lathe",
        "label": "Okuma OSP (torno) — RASCUNHO",
        "manufacturer": "Okuma",
        "controller": "OSP-U100L / P300L — G-code",
        "dialect": "okuma",
        "families": ("turning",),
        "arcs": ("G18",),
        "verified": False,
        "source": "Manuais OSP-U100L/OSP7000L escaneados (sem texto); convenções gerais do OSP.",
        "description": (
            "Ferramenta T + corretor + nº + raio de ponta (T010101), G95 por rotação, sem G28 nem G54 "
            "(ponto de troca e zero-peça ficam no comando). Rosca G76 bloqueada. Confira antes de usinar."
        ),
    }),
    "fagor_8065_lathe": dict(_ISO_MILL, **{
        "id": "fagor_8065_lathe",
        "label": "Fagor 8060 / 8065 (torno) — RASCUNHO",
        "manufacturer": "Fagor",
        "controller": "CNC 8060 / 8065 T",
        "dialect": "fagor",
        "families": ("turning",),
        "arcs": ("G18",),
        "verified": False,
        "source": "Fagor 8060/8065 Programming Manual (G70/G71, %NOME, T D, G04 K, G95, G192).",
        "description": (
            "%NOME, G71/G70, T n D n, G95 por rotação, limite de rotação G192 S, sem G28. "
            "Rosca G76 bloqueada (o Fagor usa ciclo próprio). Confira no simulador antes de usinar."
        ),
    }),
    "agiecharmilles_cut": dict(_ISO_MILL, **{
        "id": "agiecharmilles_cut",
        "label": "GF AgieCharmilles CUT (fio, ISO) — RASCUNHO",
        "manufacturer": "AgieCharmilles",
        "controller": "CUT 20P/30P, CUT 200/300/400 — importação ISO",
        "dialect": "fanuc",
        "families": ("wire",),
        "arcs": ("G17",),
        "max_taper": 30.0,
        "verified": False,
        "source": "Catálogos GF CUT 20P/30P e CUT 200/300/400: ISO importado, cônico máx. ±30° (±45° opcional).",
        "description": (
            "ISO de fio (G92, G41/G42 D, G51/G52 A) com bloqueio acima de 30° de conicidade. "
            "Códigos de enfiar/cortar fio (M60/M50) e condições precisam do manual de programação."
        ),
    }),
    "heidenhain_klartext": dict(_ISO_MILL, **{
        "id": "heidenhain_klartext",
        "label": "Heidenhain TNC 640 — Klartext (nativo)",
        "manufacturer": "Heidenhain",
        "controller": "TNC 640 / TNC 620 — Klartext",
        "dialect": "heidenhain",
        "engine": "heidenhain",
        "arcs": ("G17",),
        "verified": True,
        "source": ("Heidenhain 892903 (TNC 640 Klartext 01/2021). Parâmetros Q dos ciclos "
                   "201/202/203/207 conforme o manual de ciclos (conferir na máquina)."),
        "description": (
            "Klartext com BLK FORM, TOOL CALL, L/CC/C, RL/RR e ciclos CYCL DEF 200-207 "
            "chamados com M99. Hélices em CP IPA/IZ; arcos fora do plano XY viram segmentos."
        ),
    }),
    "grbl": dict(_ISO_MILL, **{
        "id": "grbl",
        "label": "GRBL 1.1 (router / hobby)",
        "manufacturer": "GRBL (hobby)",
        "controller": "GRBL 1.1",
        "dialect": "grbl",
        "verified": True,
        "source": "Adaptado do grbl_post do FreeCAD + wiki GRBL 1.1 (G-codes suportados).",
        "wcs_rotation": True,
        "description": (
            "Sem % / O, sem G43 e sem troca automática (pausa M00 com aviso). Sem ciclos fixos: "
            "furação expandida em G00/G01 (pica-pau e quebra-cavaco inclusos). Sem G41/G42 nem roscamento."
        ),
    }),
    "linuxcnc": dict(_ISO_MILL, **{
        "id": "linuxcnc",
        "label": "LinuxCNC",
        "manufacturer": "LinuxCNC",
        "controller": "LinuxCNC 2.8+",
        "dialect": "linuxcnc",
        "verified": True,
        "source": "Adaptado do linuxcnc_post do FreeCAD + manual G-code do LinuxCNC.",
        "description": (
            "Sem número O (no LinuxCNC O é sub-rotina). Ciclos G73/G81-G89; macho com G33.1 "
            "(rígido, K = passo). Mandrilamento fino G76 não existe (no LinuxCNC é rosca de torno)."
        ),
    }),
    "mach3_mach4": dict(_ISO_MILL, **{
        "id": "mach3_mach4",
        "label": "Mach3 / Mach4",
        "manufacturer": "Mach3/Mach4",
        "controller": "Mach3 / Mach4",
        "dialect": "mach",
        "verified": True,
        "source": "Adaptado do mach3_mach4_post do FreeCAD + manuais Mach3/Mach4 Mill.",
        "description": (
            "Sem número O. Ciclos G73/G81-G89; macho G84/G74 flutuante (F = rotação × passo). "
            "Sem G76 de mandrilamento."
        ),
    }),
}

PROFILE_ORDER = ("fanuc", "mitsubishi", "mazak_eia", "siemens_iso", "okuma", "fagor_8065",
                 "heidenhain_klartext", "grbl", "linuxcnc", "mach3_mach4",
                 "siemens_iso_lathe", "mazak_eia_lathe", "okuma_lathe", "fagor_8065_lathe",
                 "agiecharmilles_cut")

# Ids antigos (perfis via script do FreeCAD) -> perfil nativo equivalente.
PROFILE_ALIASES = {"heidenhain": "heidenhain_klartext"}

# ------------------------------------------------------------ perfis do usuário
# Opções que o usuário pode personalizar num perfil derivado (valores padrão).
OPTION_DEFAULTS: dict[str, Any] = {
    "header_lines": [],      # linhas extras logo após o cabeçalho
    "footer_lines": [],      # linhas extras antes do fim do programa
    "home_return": True,     # G91 G28 Z0 no fim (ISO)
    "end_code": "M30",       # fim de programa
    "line_numbers": False,   # numerar blocos N..
    "line_step": 10,
    "tap_mode": "rigid",     # rigid (síncrono do dialeto) | floating (G84 F=rpm×passo)
    # Cabeçalho informativo (post_header): lista de ferramentas e tempos.
    "header_tools": True,
    "header_tool_fields": ["number", "diameter", "corner_radius", "type", "name"],
    "header_times": True,
    "header_time_mode": "per_operation",   # total | per_operation
    "header_comment_style": "paren",       # paren | semicolon
    "header_uppercase": False,
    "header_comment_max": 0,
}


def _user_file():
    from .paths import user_data_dir
    return user_data_dir() / "post_profiles.json"


def load_user_profiles() -> list[dict[str, Any]]:
    import json
    try:
        data = json.loads(_user_file().read_text(encoding="utf-8"))
    except Exception:
        return []
    out = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        iid = str(item.get("id", ""))
        if (iid.startswith("user_") and str(item.get("base", "")) in PROFILES) or (
                item.get("override") and iid in PROFILES):
            out.append(item)
    return out


def save_user_profiles(items: list[dict[str, Any]]) -> None:
    import json
    path = _user_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def _resolve_user(item: dict[str, Any]) -> dict[str, Any]:
    override = bool(item.get("override"))
    base_id = str(item["id"] if override else item["base"])
    base = dict(PROFILES[PROFILE_ALIASES.get(base_id, base_id)])
    opts = dict(OPTION_DEFAULTS)
    opts.update({k: v for k, v in dict(item.get("options") or {}).items() if k in OPTION_DEFAULTS})
    base.update({
        "id": str(item["id"]),
        "label": str(item.get("label") or item["id"]),
        "manufacturer": str(item.get("manufacturer") or base.get("manufacturer", "")),
        "controller": str(item.get("controller") or base.get("controller", "")),
        "machine": str(item.get("machine") or ""),
        "notes": str(item.get("notes") or ""),
        "base": "" if override else str(item["base"]),
        "user": not override,
        "overridden": override,   # embutido editado direto (original guardado no código/zip)
        "image": str(item.get("image") or ""),
        "options": opts,
    })
    return base


def is_overridden(profile_id: str) -> bool:
    return any(i.get("override") and i.get("id") == profile_id for i in load_user_profiles())


def restore_builtin(profile_id: str) -> bool:
    """Descarta a edição de um perfil embutido (volta ao original de fábrica)."""
    items = load_user_profiles()
    keep = [i for i in items if not (i.get("override") and i.get("id") == profile_id)]
    if len(keep) == len(items):
        return False
    save_user_profiles(keep)
    return True


def restore_all_builtins() -> int:
    """Volta todos os perfis embutidos ao original de fábrica; mantém os perfis criados pelo usuário."""
    items = load_user_profiles()
    keep = [i for i in items if not i.get("override")]
    removed = len(items) - len(keep)
    if removed:
        save_user_profiles(keep)
    return removed


def all_profiles() -> dict[str, dict[str, Any]]:
    out = {pid: dict(PROFILES[pid], options=dict(OPTION_DEFAULTS)) for pid in PROFILE_ORDER}
    for item in load_user_profiles():
        try:
            out[str(item["id"])] = _resolve_user(item)
        except Exception:
            continue
    return out


def file_extension(profile: dict[str, Any] | None) -> str:
    dialect = str((profile or {}).get("dialect") or "")
    return {"heidenhain": ".h", "siemens_iso": ".mpf", "grbl": ".gcode",
            "linuxcnc": ".ngc", "mach": ".tap"}.get(dialect, ".nc")


def profile_options(profile: dict[str, Any]) -> dict[str, Any]:
    opts = dict(OPTION_DEFAULTS)
    opts.update(dict(profile.get("options") or {}))
    return opts


def normalize_profile(value: Any, default: str = DEFAULT_PROFILE) -> str:
    text = str(value or "").strip()
    if not text:
        text = default
    if not text.startswith("user_"):
        text = text.lower()
        text = PROFILE_ALIASES.get(text, text)
    profiles = all_profiles()
    if text not in profiles:
        raise ValueError(
            f"Pós-processador desconhecido: {value!r}. Disponíveis: {', '.join(profiles)}."
        )
    return text


def get_profile(profile_id: Any) -> dict[str, Any]:
    try:
        pid = normalize_profile(profile_id)
    except ValueError as exc:
        raise KeyError(str(exc)) from exc
    return dict(all_profiles()[pid])


def profile_for_setup(setup: Any) -> dict[str, Any]:
    raw = getattr(setup, "PostProcessor", DEFAULT_PROFILE) if setup is not None else DEFAULT_PROFILE
    return get_profile(raw)


def profile_supports_setup(profile: dict[str, Any], operation_type: Any) -> bool:
    op_type = str(operation_type or "Milling")
    families = tuple(profile.get("families") or ())
    if op_type == "Milling":
        return "milling" in families
    if op_type == "Turning":
        return "turning" in families
    if op_type == "Wire":
        return "wire" in families
    if op_type == "MillTurn":
        return "milling" in families and "turning" in families
    return False


def profile_supports_family(profile: dict[str, Any], family: Any) -> bool:
    return str(family or "milling") in tuple(profile.get("families") or ())


def choices_for_operation_type(operation_type: Any) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for pid, prof in all_profiles().items():
        if profile_supports_setup(prof, operation_type):
            out.append((pid, str(prof["label"])))
    if not out:
        out.append((DEFAULT_PROFILE, str(PROFILES[DEFAULT_PROFILE]["label"])))
    return out


def validate_profile_for_setup(profile_id: Any, operation_type: Any, unit: Any = None) -> dict[str, Any]:
    try:
        profile = get_profile(profile_id)
    except KeyError as exc:
        raise ValueError(str(exc)) from exc
    if not profile_supports_setup(profile, operation_type):
        raise ValueError(
            f"O pós-processador '{profile['label']}' não suporta o Setup {operation_type!r}. "
            f"Famílias suportadas: {', '.join(profile.get('families') or ())}."
        )
    if unit is not None:
        unit_s = str(unit or "mm").strip().lower()
        if unit_s not in tuple(profile.get("units") or ()):
            raise ValueError(
                f"O pós-processador '{profile['label']}' não suporta a unidade {unit_s!r}. "
                f"Unidades suportadas: {', '.join(profile.get('units') or ())}."
            )
    return profile


def profile_label(profile_id: Any) -> str:
    try:
        return str(get_profile(profile_id).get("label") or profile_id)
    except KeyError:
        return str(profile_id or DEFAULT_PROFILE)


def list_profiles() -> list[dict[str, Any]]:
    return [dict(p) for p in all_profiles().values()]
