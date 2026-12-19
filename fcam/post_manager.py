"""Gerenciador de pós-processadores: por tipo de máquina e fabricante.

Mostra os perfis embutidos (somente leitura) e os perfis do usuário, que são
cópias de um perfil base com nome da máquina, fabricante e opções próprias
(linhas extras de cabeçalho/rodapé, retorno G28, código de fim, numeração de
blocos e modo de roscamento). Os perfis do usuário ficam em
``<dados do usuário>/Fcam/post_profiles.json`` e aparecem na escolha de
pós-processador do Setup.
"""

from __future__ import annotations

import os
import time
from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from . import post_profiles as pp
from .icons import icon_path
from . import ui_messages as _uimsg  # noqa: E402

_FAMILY_ORDER = ("milling", "turning", "wire")
_SHORT_TYPES = {"milling": "Centro de usinagem", "turning": "Torno", "wire": "Fio (eletroerosão)"}
_MACHINE_ICON = {"milling": "machine_mill", "turning": "machine_lathe", "wire": "machine_wire"}
_TAP_MODES = {"rigid": "Rígido / síncrono (padrão do comando)",
              "floating": "Flutuante (G84 com F = rpm × passo)"}


def profile_tree() -> dict[str, dict[str, list[dict[str, Any]]]]:
    """{tipo de máquina: {fabricante: [perfis]}} (sem GUI, testável)."""
    tree: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for prof in pp.all_profiles().values():
        for fam in prof.get("families") or ():
            maker = str(prof.get("manufacturer") or "Outros")
            tree.setdefault(fam, {}).setdefault(maker, []).append(prof)
    return tree


def new_user_profile(base_id: str, *, label: str = "", machine: str = "") -> dict[str, Any]:
    base = pp.get_profile(base_id)
    root = str(base.get("base") or base["id"]) if base.get("user") else base["id"]
    item = {
        "id": f"user_{int(time.time() * 1000)}",
        "base": root,
        "label": label or f"{base['label']} (cópia)",
        "manufacturer": base.get("manufacturer", ""),
        "controller": base.get("controller", ""),
        "machine": machine,
        "notes": "",
        "options": dict(pp.profile_options(base)),
    }
    items = pp.load_user_profiles()
    items.append(item)
    pp.save_user_profiles(items)
    return item


def update_user_profile(item: dict[str, Any]) -> None:
    items = pp.load_user_profiles()
    for i, cur in enumerate(items):
        if cur.get("id") == item.get("id"):
            items[i] = item
            break
    else:
        items.append(item)
    pp.save_user_profiles(items)


def delete_user_profile(profile_id: str) -> None:
    pp.save_user_profiles([i for i in pp.load_user_profiles() if i.get("id") != profile_id])


_SAMPLE_ISO = [
    "%", "O1234 (EXEMPLO)", "(Contorno 2D - FCam)", "G21 G17 G40 G49 G80 G90 G94",
    "(FRESA 10 D10 mm)", "G00 Z50", "T01 M06", "G43 H01", "S3000 M03", "M08", "G54",
    "G00 X-10 Y-10 Z50", "G00 Z5", "G01 X-10 Y-10 Z-2 F300", "G41 D01",
    "G01 X0 Y0 Z-2 F800", "G01 X40 Y0 Z-2 F800", "G03 X50 Y10 Z-2 I0 J10 F800",
    "G01 X50 Y30 Z-2 F800", "G40", "G00 Z50",
]
_SAMPLE_HOLES = {"cycle": "peck", "hole_list": [
    {"x": 10.0, "y": 10.0, "top_z": 0.0, "bottom_z": -20.0, "r_z": 3.0},
    {"x": 30.0, "y": 10.0, "top_z": 0.0, "bottom_z": -20.0, "r_z": 3.0},
]}


_SAMPLE_LATHE = [
    "%", "O1001 (EXEMPLO TORNO)", "G21 G18 G40 G80 G99", "G28 U0 W0",
    "(1. Perfil externo - Torneamento)", "T0101", "G54", "G50 S3000", "G96 S200 M03", "M08",
    "G00 X42 Z2", "G01 X20 Z0 F0.15", "G01 X24 Z-2 F0.15", "G01 X24 Z-20 F0.2",
    "G02 X32 Z-24 I4 K0 F0.15", "G01 X40 Z-24 F0.2", "G01 X40 Z-45 F0.2", "G00 X42 Z2",
    "G04 P500", "M09", "M05", "G28 U0 W0",
]
_SAMPLE_THREAD = [
    "(2. Rosca M24x1.5 - Rosca)", "T0303", "G54", "G50 S3000", "G97 S800 M03", "M08",
    "G00 X26 Z5", "G76 P010060 Q100 R0.05", "G76 X22.16 Z-18.0 P920 Q300 F1.5",
    "M09", "M05", "G28 U0 W0",
]
_SAMPLE_WIRE = [
    "%", "O0001 (EXEMPLO FIO)", "(Contorno - FCam FIO)", "G21 G17 G49 G80 G90 G94",
    "(1. Matriz - Contorno)", "(FIO D0.25 GAP 0.02 ESP 30 GUIAS Z35/Z-5)", "G92 X0 Y0", "M60 (ENFIAR FIO)",
    "G51 A1.5",
    "(PASSADA ROUGH OFF 0.165 D01 COND C1 DIR CCW)", "G41 D01", "G01 X5 Y0 F6",
    "G01 X25 Y0 F6", "G03 X30 Y5 I0 J5 F6", "G01 X30 Y25 F6", "G01 X5 Y25 F6", "G01 X5 Y0 F6", "G40",
    "M00 (PARADA PROGRAMADA - PONTE)",
    "(PASSADA FINISH OFF 0.135 D02 COND C2 DIR CW)", "G42 D02", "G01 X5 Y25 F12", "G01 X30 Y25 F12",
    "G01 X30 Y5 F12", "G02 X25 Y0 I-5 J0 F12", "G01 X5 Y0 F12", "G40",
    "G50", "M50 (CORTAR FIO)", "G00 X0 Y0", "M30", "%",
]


def _sample_family(profile: dict[str, Any]) -> str:
    fams = tuple(profile.get("families") or ("milling",))
    return "milling" if "milling" in fams else fams[0]


def sample_program(profile: dict[str, Any], family: str | None = None) -> str:
    """Programa de exemplo no formato do perfil (fresa, torno ou fio)."""
    from . import post as _post
    family = family or _sample_family(profile)
    engine = str(profile.get("engine") or "native")
    if family == "turning" and engine == "native":
        try:
            lines = list(_SAMPLE_LATHE)
            if str(profile.get("dialect") or "") in ("okuma", "fagor"):
                lines += ["(ROSCA G76 NAO DISPONIVEL NESTE COMANDO)"]
            else:
                lines += _SAMPLE_THREAD
            return _post._finish_lathe("\n".join(lines + ["M30", "%"]) + "\n", profile)
        except Exception as exc:
            return f"Prévia indisponível: {exc}"
    if family == "wire" and engine == "native":
        try:
            return _post._finish_wire("\n".join(_SAMPLE_WIRE) + "\n", profile)
        except Exception as exc:
            return f"Prévia indisponível: {exc}"
    if engine == "freecad":
        return (f"Gerado pelo script \"{profile.get('script')}\" do FreeCAD CAM.\n"
                "Prévia indisponível: o script só roda com uma operação real.")
    n = lambda v, d=3: _post._num(float(v), d)  # noqa: E731
    try:
        drill = _post._drill_cycle_lines(dict(_SAMPLE_HOLES), {"passes": {"peck_depth": 5.0}}, {},
                                         rpm=1800, feed_rate=150, plunge_feed=150, clearance=50.0,
                                         retract=3.0, heights={}, n=n, profile=profile)
        base_iso = _SAMPLE_ISO
        if str(profile.get("dialect") or "") == "grbl":   # sem G41/G42: raio compensado no CAM
            base_iso = [l for l in _SAMPLE_ISO if l not in ("G41 D01", "G40")]
        section = base_iso[2:] + ["M09", "M05", "(BROCA 8 D8 mm)", "T02 M06", "G43 H02",
                                     "S1800 M03", "M08", "G54"] + drill + ["M09", "M05"]
        if engine == "heidenhain":
            from . import post_heidenhain as ph
            pf = {"unit": "mm", "factor": 1.0, "comment": "EXEMPLO"}
            return ph._assemble([], name="EXEMPLO", setup0=None, pf=pf,
                                sections=[[l for l in section if not l.startswith("G21 ")]],
                                profile=profile)
        lines = base_iso[:2] + section + ["G91 G28 Z0", "G90", "M30", "%"]
        return "\n".join(_post._finish_iso(lines, profile)) + "\n"
    except Exception as exc:  # recurso não suportado pelo perfil etc.
        return f"Prévia indisponível: {exc}"


def export_user_profiles(path: str, ids: list[str] | None = None) -> int:
    import json
    items = [i for i in pp.load_user_profiles() if ids is None or i.get("id") in ids]
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(items, fh, ensure_ascii=False, indent=2)
    return len(items)


def import_user_profiles(path: str) -> int:
    import json
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    current = pp.load_user_profiles()
    taken = {str(i.get("id")) for i in current}
    added = 0
    for k, item in enumerate(data if isinstance(data, list) else []):
        if not isinstance(item, dict) or pp.PROFILE_ALIASES.get(str(item.get("base", "")), str(item.get("base", ""))) not in pp.PROFILES:
            continue
        item = dict(item)
        if item.pop("override", False):
            item["base"] = str(item.get("id", ""))
        if not str(item.get("id", "")).startswith("user_") or item["id"] in taken:
            item["id"] = f"user_{int(time.time() * 1000)}_{k}"
        taken.add(item["id"])
        current.append(item)
        added += 1
    pp.save_user_profiles(current)
    return added


class PostManagerDialog(QtWidgets.QDialog):
    """Mesmo layout do Gerenciador de ferramentas: filtros | tabela | detalhes + prévia."""

    COLUMNS = ["Perfil", "Fabricante", "Comando", "Situação"]

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._current: dict[str, Any] | None = None
        self._loading = False
        self._dirty = False
        self._pending_image: str | None = None
        self.setObjectName("ToolManager")
        self.setWindowTitle("FCam — Pós-processadores")
        self.setWindowIcon(QtGui.QIcon(icon_path("machine_mill")))
        self.resize(1340, 820)
        self.setMinimumSize(1180, 680)
        try:
            from .tool_manager import app_style, apply_dark_palette
            self.setStyleSheet(app_style())
            apply_dark_palette(self)
        except Exception:
            pass
        self._build_ui()
        try:
            from .tool_manager import style_all_combos
            style_all_combos(self)
        except Exception:
            pass
        self._populate_filters()
        self._refresh_table()

    # ================================================================== UI
    def _icon(self, name: str) -> Any:
        return QtGui.QIcon(icon_path(name))

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        header = QtWidgets.QHBoxLayout()
        titles = QtWidgets.QVBoxLayout()
        titles.setSpacing(1)
        title = QtWidgets.QLabel("Pós-processadores")
        title.setObjectName("Title")
        subtitle = QtWidgets.QLabel(
            "Perfis por tipo de máquina e fabricante. Edite direto; o original de fábrica fica guardado e pode ser restaurado."
        )
        subtitle.setObjectName("Subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setPlaceholderText("Buscar por nome, fabricante, comando…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(260)
        self.search_edit.setMaximumWidth(320)
        self.search_edit.textChanged.connect(lambda _t: self._refresh_table())
        header.addWidget(self.search_edit)
        self.import_btn = QtWidgets.QPushButton("Importar")
        self.import_btn.setIcon(self._icon("tools_import"))
        self.import_btn.setToolTip("Importar perfis seus de um arquivo .json (ex.: trazido de outro computador)")
        self.import_btn.clicked.connect(self._on_import)
        header.addWidget(self.import_btn)
        self.export_btn = QtWidgets.QPushButton("Exportar")
        self.export_btn.setIcon(self._icon("tools_export"))
        self.export_btn.setToolTip("Exportar os seus perfis para um arquivo .json")
        self.export_btn.clicked.connect(self._on_export)
        header.addWidget(self.export_btn)
        root.addLayout(header)

        body = QtWidgets.QHBoxLayout()
        body.setSpacing(12)
        root.addLayout(body, 1)

        # -------- esquerda: filtros
        left = QtWidgets.QWidget()
        left.setFixedWidth(240)
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(8)
        sec1 = QtWidgets.QLabel("TIPO DE MÁQUINA")
        sec1.setObjectName("Section")
        ll.addWidget(sec1)
        self.type_list = QtWidgets.QListWidget()
        self.type_list.setSpacing(1)
        self.type_list.setFixedHeight(214)
        self.type_list.setIconSize(QtCore.QSize(30, 25))
        self.type_list.currentRowChanged.connect(lambda _r: self._on_type_changed())
        ll.addWidget(self.type_list)
        sec2 = QtWidgets.QLabel("FABRICANTE")
        sec2.setObjectName("Section")
        ll.addWidget(sec2)
        self.maker_list = QtWidgets.QListWidget()
        self.maker_list.setSpacing(1)
        self.maker_list.currentRowChanged.connect(lambda _r: self._refresh_table())
        ll.addWidget(self.maker_list, 1)
        self.info_label = QtWidgets.QLabel()
        self.info_label.setObjectName("Muted")
        self.info_label.setWordWrap(True)
        ll.addWidget(self.info_label)
        folder_btn = QtWidgets.QPushButton("Abrir pasta dos perfis")
        folder_btn.setObjectName("Flat")
        folder_btn.setToolTip(str(pp._user_file()))
        folder_btn.clicked.connect(self._on_open_folder)
        ll.addWidget(folder_btn)
        body.addWidget(left)

        # -------- centro: ações + tabela
        center = QtWidgets.QVBoxLayout()
        center.setSpacing(8)
        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(6)
        self.dup_btn = QtWidgets.QPushButton("Duplicar")
        self.dup_btn.setIcon(self._icon("tools_duplicate"))
        self.dup_btn.setToolTip("Criar um perfil seu a partir do selecionado (ex.: o nome da sua máquina)")
        self.dup_btn.clicked.connect(self._on_duplicate)
        actions.addWidget(self.dup_btn)
        self.del_btn = QtWidgets.QPushButton("Excluir")
        self.del_btn.setIcon(self._icon("tools_delete"))
        self.del_btn.setToolTip("Excluir um perfil seu (os embutidos não podem ser excluídos)")
        self.del_btn.clicked.connect(self._on_delete)
        actions.addWidget(self.del_btn)
        actions.addStretch(1)
        center.addLayout(actions)
        self.table = QtWidgets.QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        hv = self.table.horizontalHeader()
        hv.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for col in (1, 3):
            hv.setSectionResizeMode(col, QtWidgets.QHeaderView.ResizeToContents)
        hv.setSectionResizeMode(2, QtWidgets.QHeaderView.Interactive)
        self.table.setColumnWidth(2, 150)
        self.table.setIconSize(QtCore.QSize(24, 20))
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.itemSelectionChanged.connect(self._on_select)
        center.addWidget(self.table, 1)
        self.count_label = QtWidgets.QLabel()
        self.count_label.setObjectName("Muted")
        self.count_label.setAlignment(QtCore.Qt.AlignRight)
        center.addWidget(self.count_label)
        body.addLayout(center, 1)

        # -------- direita: detalhes + prévia
        right = QtWidgets.QWidget()
        right.setFixedWidth(520)
        rl = QtWidgets.QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        self.name_header = QtWidgets.QLabel("—")
        self.name_header.setObjectName("ToolHeader")
        self.name_header.setWordWrap(True)
        rl.addWidget(self.name_header)
        self.sub_header = QtWidgets.QLabel("")
        self.sub_header.setObjectName("ToolSubheader")
        rl.addWidget(self.sub_header)
        # Perfis embutidos são só leitura: faixa com atalho para criar a cópia editável.
        self.readonly_bar = QtWidgets.QFrame()
        self.readonly_bar.setStyleSheet(
            "QFrame { background:#EAF3FD; border:1px solid #B9D6F5; border-radius:8px; }"
            "QLabel { color:#1F2D3D; background:transparent; border:none; }")
        rb = QtWidgets.QHBoxLayout(self.readonly_bar)
        rb.setContentsMargins(10, 6, 6, 6)
        rb_text = QtWidgets.QLabel("✎ Perfil de fábrica editado por você. O original continua guardado.")
        rb_text.setWordWrap(True)
        rb.addWidget(rb_text, 1)
        self.restore_btn = QtWidgets.QPushButton("Restaurar original")
        self.restore_btn.setStyleSheet(
            "QPushButton { background:#FFFFFF; color:#0B6FD6; border:1px solid #0B6FD6; border-radius:6px;"
            " padding:6px 12px; } QPushButton:hover { background:#DCEBFB; }")
        self.restore_btn.clicked.connect(self._on_restore_original)
        rb.addWidget(self.restore_btn)
        rl.addWidget(self.readonly_bar)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        rl.addWidget(self.tabs, 1)
        self._build_general_tab()
        self._build_program_tab()
        self._build_info_tab()
        card = QtWidgets.QFrame()
        card.setObjectName("Card")
        card.setStyleSheet("#Card { background: palette(base); border: 1px solid palette(mid); border-radius: 8px; }")
        cl = QtWidgets.QHBoxLayout(card)
        cl.setContentsMargins(10, 8, 10, 8)
        self.machine_pic = QtWidgets.QLabel()
        self.machine_pic.setFixedSize(132, 110)
        self.machine_pic.setAlignment(QtCore.Qt.AlignCenter)
        cl.addWidget(self.machine_pic)
        self.machine_caption = QtWidgets.QLabel()
        self.machine_caption.setWordWrap(True)
        self.machine_caption.setTextFormat(QtCore.Qt.RichText)
        self.machine_caption.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        cl.addWidget(self.machine_caption, 1)
        photo_col = QtWidgets.QVBoxLayout()
        photo_col.addStretch(1)
        self.photo_btn = QtWidgets.QPushButton("Trocar foto…")
        self.photo_btn.setToolTip("Usar uma foto da sua máquina no lugar do desenho (salve para gravar).")
        self.photo_btn.clicked.connect(self._on_pick_photo)
        photo_col.addWidget(self.photo_btn)
        self.photo_clear_btn = QtWidgets.QPushButton("Usar desenho")
        self.photo_clear_btn.clicked.connect(self._on_clear_photo)
        photo_col.addWidget(self.photo_clear_btn)
        cl.addLayout(photo_col)
        rl.addWidget(card)
        prev_title = QtWidgets.QLabel("PRÉVIA DO PROGRAMA")
        prev_title.setObjectName("Section")
        rl.addWidget(prev_title)
        self.preview = QtWidgets.QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        mono = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        mono.setPointSize(max(8, mono.pointSize() - 1))
        self.preview.setFont(mono)
        self.preview.setMinimumHeight(190)
        self.preview.setToolTip("Exemplo: contorno com compensação e furação pica-pau, no formato deste perfil.")
        rl.addWidget(self.preview, 1)
        self.warn_label = QtWidgets.QLabel("")
        self.warn_label.setObjectName("StatusWarn")
        self.warn_label.setWordWrap(True)
        self.warn_label.setVisible(False)
        rl.addWidget(self.warn_label)
        body.addWidget(right)

        footer = QtWidgets.QHBoxLayout()
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("StatusInfo")
        self.status_label.setWordWrap(True)
        footer.addWidget(self.status_label, 1)
        self.save_btn = QtWidgets.QPushButton("Salvar alterações")
        self.save_btn.setObjectName("Primary")
        self.save_btn.setIcon(self._icon("status_ok"))
        self.save_btn.clicked.connect(self._on_save)
        footer.addWidget(self.save_btn)
        close_btn = QtWidgets.QPushButton("Fechar")
        close_btn.clicked.connect(self.reject)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def _form_tab(self, title: str) -> QtWidgets.QFormLayout:
        page = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(page)
        form.setContentsMargins(10, 12, 10, 10)
        form.setVerticalSpacing(8)
        self.tabs.addTab(page, title)
        return form

    def _watch(self, widget: Any) -> Any:
        for sig in ("textChanged", "toggled", "valueChanged", "currentIndexChanged"):
            if hasattr(widget, sig):
                getattr(widget, sig).connect(self._on_edited)
                break
        return widget

    def _build_general_tab(self) -> None:
        form = self._form_tab("Geral")
        self.label_edit = self._watch(QtWidgets.QLineEdit())
        self.maker_edit = self._watch(QtWidgets.QLineEdit())
        self.machine_edit = self._watch(QtWidgets.QLineEdit())
        self.machine_edit.setPlaceholderText("ex.: Centro Romi D800 — célula 2")
        self.controller_edit = self._watch(QtWidgets.QLineEdit())
        self.notes_edit = self._watch(QtWidgets.QPlainTextEdit())
        self.notes_edit.setPlaceholderText("Observações: opcionais da máquina, quem conferiu, data…")
        self.notes_edit.setMaximumHeight(60)
        form.addRow("Nome", self.label_edit)
        form.addRow("Fabricante", self.maker_edit)
        form.addRow("Máquina", self.machine_edit)
        form.addRow("Comando", self.controller_edit)
        form.addRow("Notas", self.notes_edit)

    def _build_program_tab(self) -> None:
        form = self._form_tab("Programa")
        self.header_edit = self._watch(QtWidgets.QPlainTextEdit())
        self.header_edit.setPlaceholderText("Uma linha por bloco, ex.: G05.1 Q1")
        self.header_edit.setMaximumHeight(70)
        self.footer_edit = self._watch(QtWidgets.QPlainTextEdit())
        self.footer_edit.setPlaceholderText("Uma linha por bloco, ex.: M01")
        self.footer_edit.setMaximumHeight(70)
        self.home_check = self._watch(QtWidgets.QCheckBox("Retornar Z à referência no fim (G91 G28 Z0)"))
        self.end_edit = self._watch(QtWidgets.QLineEdit())
        self.numbers_check = self._watch(QtWidgets.QCheckBox("Numerar blocos (N..)"))
        self.step_spin = self._watch(QtWidgets.QSpinBox())
        self.step_spin.setRange(1, 100)
        self.tap_combo = QtWidgets.QComboBox()
        for key, text in _TAP_MODES.items():
            self.tap_combo.addItem(text, key)
        self._watch(self.tap_combo)
        form.addRow("Linhas no cabeçalho", self.header_edit)
        form.addRow("Linhas antes do fim", self.footer_edit)
        form.addRow("", self.home_check)
        form.addRow("Código de fim", self.end_edit)
        form.addRow("", self.numbers_check)
        form.addRow("Incremento N", self.step_spin)
        form.addRow("Roscamento", self.tap_combo)
        self._build_header_tab()

    def _build_header_tab(self) -> None:
        """Cabeçalho informativo: lista de ferramentas e tempos (post_header)."""
        from . import post_header as ph
        form = self._form_tab("Cabeçalho")
        self.hdr_tools_check = self._watch(QtWidgets.QCheckBox("Listar as ferramentas do programa"))
        self.hdr_fields_list = QtWidgets.QListWidget()
        self.hdr_fields_list.setMaximumHeight(150)
        self.hdr_fields_list.setDragDropMode(QtWidgets.QAbstractItemView.InternalMove)
        self.hdr_fields_list.setToolTip("Marque os campos e arraste para mudar a ordem.")
        for key, text in ph.TOOL_FIELDS.items():
            it = QtWidgets.QListWidgetItem(text)
            it.setData(QtCore.Qt.UserRole, key)
            it.setFlags(it.flags() | QtCore.Qt.ItemIsUserCheckable | QtCore.Qt.ItemIsDragEnabled)
            it.setCheckState(QtCore.Qt.Unchecked)
            self.hdr_fields_list.addItem(it)
        self.hdr_fields_list.itemChanged.connect(self._on_edited)
        self.hdr_fields_list.model().rowsMoved.connect(self._on_edited)
        self.hdr_times_check = self._watch(QtWidgets.QCheckBox("Informar tempos estimados de usinagem"))
        self.hdr_time_combo = QtWidgets.QComboBox()
        for key, text in ph.TIME_MODES.items():
            self.hdr_time_combo.addItem(text, key)
        self._watch(self.hdr_time_combo)
        self.hdr_style_combo = QtWidgets.QComboBox()
        for key, text in ph.COMMENT_STYLES.items():
            self.hdr_style_combo.addItem(text, key)
        self._watch(self.hdr_style_combo)
        self.hdr_upper_check = self._watch(QtWidgets.QCheckBox("Comentários em MAIÚSCULAS"))
        self.hdr_max_spin = self._watch(QtWidgets.QSpinBox())
        self.hdr_max_spin.setRange(0, 200)
        self.hdr_max_spin.setSpecialValueText("sem limite")
        self.hdr_max_spin.setSuffix(" caracteres")
        form.addRow("", self.hdr_tools_check)
        form.addRow("Campos da ferramenta", self.hdr_fields_list)
        form.addRow("", self.hdr_times_check)
        form.addRow("Tempos", self.hdr_time_combo)
        form.addRow("Formato do comentário", self.hdr_style_combo)
        form.addRow("", self.hdr_upper_check)
        form.addRow("Limite por comentário", self.hdr_max_spin)

    def _header_fields(self) -> list[str]:
        out = []
        for i in range(self.hdr_fields_list.count()):
            it = self.hdr_fields_list.item(i)
            if it.checkState() == QtCore.Qt.Checked:
                out.append(str(it.data(QtCore.Qt.UserRole)))
        return out

    def _set_header_fields(self, fields: list[str]) -> None:
        lw = self.hdr_fields_list
        items = [lw.takeItem(0) for _ in range(lw.count())]
        by_key = {str(it.data(QtCore.Qt.UserRole)): it for it in items}
        order = [k for k in fields if k in by_key] + [k for k in by_key if k not in fields]
        for k in order:
            it = by_key[k]
            it.setCheckState(QtCore.Qt.Checked if k in fields else QtCore.Qt.Unchecked)
            lw.addItem(it)

    def _build_info_tab(self) -> None:
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(10, 12, 10, 10)
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        self.info.setTextFormat(QtCore.Qt.RichText)
        self.info.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        lay.addWidget(self.info)
        lay.addStretch(1)
        self.tabs.addTab(page, "Recursos")

    # ============================================================ dados
    def _populate_filters(self) -> None:
        profiles = list(pp.all_profiles().values())
        self.type_list.blockSignals(True)
        self.type_list.clear()
        entries = [("all", "Todos", len(profiles)),
                   ("user", "Meus perfis", sum(1 for p in profiles if p.get("user")))]
        for fam in _FAMILY_ORDER:
            entries.append((fam, _SHORT_TYPES.get(fam, fam),
                            sum(1 for p in profiles if fam in (p.get("families") or ()))))
        for key, text, count in entries:
            it = QtWidgets.QListWidgetItem(f"{text}   {count}")
            it.setData(QtCore.Qt.UserRole, key)
            if key in _MACHINE_ICON:
                it.setIcon(self._icon(_MACHINE_ICON[key]))
            self.type_list.addItem(it)
        self.type_list.setCurrentRow(0)
        self.type_list.blockSignals(False)
        n_user = sum(1 for p in profiles if p.get("user"))
        self.info_label.setText(f"{len(profiles) - n_user} embutidos · {n_user} seus")
        self._populate_makers()

    def _type_key(self) -> str:
        it = self.type_list.currentItem()
        return str(it.data(QtCore.Qt.UserRole)) if it is not None else "all"

    def _filtered_by_type(self) -> list[dict[str, Any]]:
        key = self._type_key()
        out = []
        for p in pp.all_profiles().values():
            if key == "user" and not p.get("user"):
                continue
            if key in _FAMILY_ORDER and key not in (p.get("families") or ()):
                continue
            out.append(p)
        return out

    def _populate_makers(self) -> None:
        current = self.maker_list.currentItem()
        cur_key = str(current.data(QtCore.Qt.UserRole)) if current is not None else ""
        profs = self._filtered_by_type()
        counts: dict[str, int] = {}
        for p in profs:
            m = str(p.get("manufacturer") or "Outros")
            counts[m] = counts.get(m, 0) + 1
        self.maker_list.blockSignals(True)
        self.maker_list.clear()
        all_it = QtWidgets.QListWidgetItem(f"Todos   {len(profs)}")
        all_it.setData(QtCore.Qt.UserRole, "")
        self.maker_list.addItem(all_it)
        row = 0
        for i, m in enumerate(sorted(counts, key=str.lower), start=1):
            it = QtWidgets.QListWidgetItem(f"{m}   {counts[m]}")
            it.setData(QtCore.Qt.UserRole, m)
            self.maker_list.addItem(it)
            if m == cur_key:
                row = i
        self.maker_list.setCurrentRow(row)
        self.maker_list.blockSignals(False)

    def _family_for(self, prof: dict[str, Any]) -> str:
        fams = tuple(prof.get("families") or ("milling",))
        key = self._type_key()
        return key if key in fams else fams[0]

    def _on_type_changed(self) -> None:
        self._populate_makers()
        self._refresh_table()

    def _refresh_table(self, select_id: str | None = None) -> None:
        if select_id is None and self._current is not None:
            select_id = str(self._current.get("id"))
        mk_item = self.maker_list.currentItem()
        maker = str(mk_item.data(QtCore.Qt.UserRole)) if mk_item is not None else ""
        query = self.search_edit.text().strip().lower()
        rows = []
        for p in self._filtered_by_type():
            if maker and str(p.get("manufacturer") or "Outros") != maker:
                continue
            hay = " ".join(str(p.get(k, "")) for k in ("label", "manufacturer", "controller", "machine", "notes")).lower()
            if query and query not in hay:
                continue
            rows.append(p)
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        target = 0 if rows else -1
        for r, p in enumerate(rows):
            status = ("Seu" if p.get("user") else "Editado" if p.get("overridden")
                      else ("Conferido" if p.get("verified") else "Rascunho"))
            values = [p.get("label", ""), p.get("manufacturer", ""), p.get("controller", ""), status]
            for c, v in enumerate(values):
                item = QtWidgets.QTableWidgetItem(str(v))
                item.setData(QtCore.Qt.UserRole, str(p["id"]))
                if c == 0:
                    item.setIcon(self._icon(_MACHINE_ICON.get(self._family_for(p), "machine_mill")))
                if c == 3 and status == "Rascunho":
                    item.setForeground(QtGui.QColor("#D08000"))
                self.table.setItem(r, c, item)
            if select_id and p["id"] == select_id:
                target = r
        self.table.blockSignals(False)
        self.count_label.setText(f"{len(rows)} de {len(pp.all_profiles())} perfis")
        if target >= 0:
            self.table.selectRow(target)
            self._on_select()
        else:
            self._show(None)

    def _on_select(self) -> None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return
        pid = self.table.item(rows[0].row(), 0).data(QtCore.Qt.UserRole)
        try:
            self._show(pp.get_profile(pid))
        except KeyError:
            self._show(None)

    def _show(self, prof: dict[str, Any] | None) -> None:
        self._current = prof
        is_user = bool(prof and prof.get("user"))
        self._pending_image = None
        self.dup_btn.setEnabled(prof is not None)
        self.del_btn.setEnabled(is_user)
        for tab in range(2):
            self.tabs.widget(tab).setEnabled(prof is not None)
        self.photo_btn.setEnabled(prof is not None)
        self.photo_clear_btn.setEnabled(bool(prof and prof.get("image")))
        self.save_btn.setEnabled(False)
        self.readonly_bar.setVisible(bool(prof and prof.get("overridden")))
        if prof is None:
            self.machine_pic.clear()
            self.machine_caption.setText("")
            self.name_header.setText("—")
            self.sub_header.setText("")
            self.preview.setPlainText("")
            self.info.setText("")
            self.warn_label.setVisible(False)
            return
        self.name_header.setText(str(prof.get("label")))
        fam = self._family_for(prof)
        self._set_machine_pic(prof.get("image"), fam)
        self.machine_caption.setText(
            f"<b style='color:#0B6FD6'>{pp.MACHINE_TYPES.get(fam, fam).upper()}</b><br>"
            f"<b>{prof.get('manufacturer', '')}</b><br>{prof.get('controller', '')}"
            + (f"<br><i>{prof.get('machine')}</i>" if prof.get("machine") else "")
            + ("<br><span style='color:#D08000'>Rascunho</span>" if not prof.get("verified", True) else "")
        )
        sub = " · ".join(x for x in (str(prof.get("manufacturer", "")), str(prof.get("controller", "")),
                                     str(prof.get("machine", ""))) if x)
        self.sub_header.setText(sub)
        fams = ", ".join(pp.MACHINE_TYPES.get(f, f) for f in prof.get("families") or ())
        base = f"<br><b>Baseado em:</b> {pp.profile_label(prof['base'])}" if prof.get("base") else ""
        self.info.setText(
            f"<b>Tipo de máquina:</b> {fams}<br>"
            f"<b>Unidades:</b> {', '.join(prof.get('units') or ())}<br>"
            f"<b>Ciclos de furação:</b> {'sim' if prof.get('cycles') else 'não'}<br>"
            f"<b>WCS rotacionado:</b> {'sim' if prof.get('wcs_rotation') else 'não'}<br>"
            f"<b>Arquivo:</b> {pp.file_extension(prof)}<br>"
            f"<b>Fonte:</b> {prof.get('source', '')}{base}"
            f"<p>{prof.get('description', '')}</p>"
        )
        warn = ""
        if not prof.get("verified", True):
            warn = ("Rascunho: não conferido contra manual oficial. Teste no simulador da máquina "
                    "ou em vazio antes de usinar.")
        elif not is_user:
            warn = ""
        self.warn_label.setText(warn)
        self.warn_label.setVisible(bool(warn))
        self.status_label.setText(
            "" if is_user else
            "Perfil de fábrica editado por você (Restaurar original desfaz)." if prof.get("overridden") else
            "Perfil de fábrica: edite à vontade; ao salvar, o original fica guardado para restaurar.")
        self._loading = True
        opts = pp.profile_options(prof)
        self.label_edit.setText(str(prof.get("label", "")))
        self.maker_edit.setText(str(prof.get("manufacturer", "")))
        self.machine_edit.setText(str(prof.get("machine", "")))
        self.controller_edit.setText(str(prof.get("controller", "")))
        self.notes_edit.setPlainText(str(prof.get("notes", "")))
        self.header_edit.setPlainText("\n".join(opts.get("header_lines") or []))
        self.footer_edit.setPlainText("\n".join(opts.get("footer_lines") or []))
        self.home_check.setChecked(bool(opts.get("home_return", True)))
        self.end_edit.setText(str(opts.get("end_code") or "M30"))
        self.numbers_check.setChecked(bool(opts.get("line_numbers")))
        self.step_spin.setValue(int(opts.get("line_step", 10) or 10))
        self.tap_combo.setCurrentIndex(max(0, self.tap_combo.findData(str(opts.get("tap_mode", "rigid")))))
        self.hdr_tools_check.setChecked(bool(opts.get("header_tools", True)))
        self._set_header_fields(list(opts.get("header_tool_fields") or []))
        self.hdr_times_check.setChecked(bool(opts.get("header_times", True)))
        self.hdr_time_combo.setCurrentIndex(max(0, self.hdr_time_combo.findData(
            str(opts.get("header_time_mode", "per_operation")))))
        self.hdr_style_combo.setCurrentIndex(max(0, self.hdr_style_combo.findData(
            str(opts.get("header_comment_style", "paren")))))
        self.hdr_upper_check.setChecked(bool(opts.get("header_uppercase", False)))
        self.hdr_max_spin.setValue(int(opts.get("header_comment_max", 0) or 0))
        self._loading = False
        self._dirty = False
        self.preview.setPlainText(sample_program(prof, fam))

    # ============================================================ edição
    def _form_item(self) -> dict[str, Any] | None:
        prof = self._current
        if not prof:
            return None
        lines = lambda w: [ln.strip() for ln in w.toPlainText().splitlines() if ln.strip()]  # noqa: E731
        image = self._pending_image if self._pending_image is not None else str(prof.get("image") or "")
        builtin = not prof.get("user")
        return {
            "id": prof["id"], "base": prof["id"] if builtin else prof["base"],
            **({"override": True} if builtin else {}),
            "image": image,
            "label": self.label_edit.text().strip() or prof["label"],
            "manufacturer": self.maker_edit.text().strip(),
            "machine": self.machine_edit.text().strip(),
            "controller": self.controller_edit.text().strip(),
            "notes": self.notes_edit.toPlainText().strip(),
            "options": {
                "header_lines": lines(self.header_edit),
                "footer_lines": lines(self.footer_edit),
                "home_return": bool(self.home_check.isChecked()),
                "end_code": self.end_edit.text().strip() or "M30",
                "line_numbers": bool(self.numbers_check.isChecked()),
                "line_step": int(self.step_spin.value()),
                "tap_mode": str(self.tap_combo.currentData() or "rigid"),
                "header_tools": bool(self.hdr_tools_check.isChecked()),
                "header_tool_fields": self._header_fields(),
                "header_times": bool(self.hdr_times_check.isChecked()),
                "header_time_mode": str(self.hdr_time_combo.currentData() or "per_operation"),
                "header_comment_style": str(self.hdr_style_combo.currentData() or "paren"),
                "header_uppercase": bool(self.hdr_upper_check.isChecked()),
                "header_comment_max": int(self.hdr_max_spin.value()),
            },
        }

    def _on_edited(self, *_a: Any) -> None:
        if self._loading:
            return
        item = self._form_item()
        if item is None:
            return
        self._dirty = True
        self.save_btn.setEnabled(True)
        self.status_label.setText("Alterações não salvas.")
        try:
            self.preview.setPlainText(sample_program(pp._resolve_user(item), self._family_for(self._current)))
        except Exception:
            pass

    def _on_save(self) -> None:
        item = self._form_item()
        if item is None:
            return
        update_user_profile(item)
        self._dirty = False
        self._populate_filters()
        self._refresh_table(item["id"])
        self.status_label.setText(
            "Perfil de fábrica salvo com suas alterações (o original continua guardado)."
            if item.get("override") else "Perfil salvo. Ele aparece na escolha de pós-processador do Setup.")

    # ------------------------------------------------------------ restaurar / foto
    def _on_restore_original(self) -> None:
        prof = self._current
        if not prof or not prof.get("overridden"):
            return
        ans = _uimsg.question(self, "Restaurar original",
                              f"Descartar suas alterações em \"{prof.get('label')}\" e voltar ao original de fábrica?")
        if ans != QtWidgets.QMessageBox.Yes:
            return
        pp.restore_builtin(str(prof["id"]))
        self._dirty = False
        self._populate_filters()
        self._refresh_table(str(prof["id"]))
        self.status_label.setText("Perfil restaurado ao original de fábrica.")

    def _set_machine_pic(self, image: Any, fam: str) -> None:
        pix = QtGui.QPixmap(str(image)) if image and os.path.exists(str(image)) else QtGui.QPixmap()
        if pix.isNull():
            pix = self._icon(_MACHINE_ICON.get(fam, "machine_mill")).pixmap(132, 110)
        else:
            pix = pix.scaled(132, 110, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
        self.machine_pic.setPixmap(pix)

    def _on_pick_photo(self) -> None:
        if not self._current:
            return
        path, _f = QtWidgets.QFileDialog.getOpenFileName(
            self, "Foto da máquina", "", "Imagens (*.png *.jpg *.jpeg *.bmp *.webp)")
        if not path:
            return
        try:
            import shutil
            folder = pp._user_file().parent / "machine_images"
            folder.mkdir(parents=True, exist_ok=True)
            dest = folder / f"{self._current['id']}_{int(time.time())}{os.path.splitext(path)[1].lower()}"
            shutil.copy2(path, dest)
        except Exception as exc:
            _uimsg.warning(self, "Foto da máquina", f"Não foi possível copiar a imagem: {exc}")
            return
        self._pending_image = str(dest)
        self._set_machine_pic(self._pending_image, self._family_for(self._current))
        self.photo_clear_btn.setEnabled(True)
        self._on_edited()

    def _on_clear_photo(self) -> None:
        if not self._current:
            return
        self._pending_image = ""
        self._set_machine_pic("", self._family_for(self._current))
        self.photo_clear_btn.setEnabled(False)
        self._on_edited()

    def _confirm_discard(self) -> bool:
        if not self._dirty:
            return True
        ans = _uimsg.question(
            self, "Alterações não salvas", "Descartar as alterações do perfil atual?")
        return ans == QtWidgets.QMessageBox.Yes

    def _on_duplicate(self) -> None:
        if not self._current or not self._confirm_discard():
            return
        name, ok = _uimsg.get_text(
            self, "Novo perfil", "Nome do perfil (ex.: o nome da sua máquina):",
            text=f"{self._current.get('label')} (cópia)")
        if not ok or not str(name).strip():
            return
        item = new_user_profile(str(self._current["id"]), label=str(name).strip())
        self._populate_filters()
        self._refresh_table(item["id"])
        self.tabs.setCurrentIndex(0)
        self.status_label.setText("Perfil criado. Ajuste os campos e clique em Salvar alterações.")

    def _on_delete(self) -> None:
        if not self._current or not self._current.get("user"):
            return
        ans = _uimsg.question(
            self, "Excluir perfil",
            f"Excluir o perfil \"{self._current.get('label')}\"?\n"
            "Setups que o usam passarão a pedir um pós-processador válido.")
        if ans != QtWidgets.QMessageBox.Yes:
            return
        delete_user_profile(str(self._current["id"]))
        self._current = None
        self._dirty = False
        self._populate_filters()
        self._refresh_table()

    def _on_export(self) -> None:
        path, _f = QtWidgets.QFileDialog.getSaveFileName(
            self, "Exportar perfis", "pos_processadores_fcam.json", "JSON (*.json)")
        if not path:
            return
        n = export_user_profiles(path)
        self.status_label.setText(f"{n} perfil(is) exportado(s) para {path}.")

    def _on_import(self) -> None:
        path, _f = QtWidgets.QFileDialog.getOpenFileName(self, "Importar perfis", "", "JSON (*.json)")
        if not path:
            return
        try:
            n = import_user_profiles(path)
        except Exception as exc:
            _uimsg.warning(self, "Importar perfis", str(exc))
            return
        self._populate_filters()
        self._refresh_table()
        self.status_label.setText(f"{n} perfil(is) importado(s).")

    def _on_open_folder(self) -> None:
        folder = pp._user_file().parent
        try:
            folder.mkdir(parents=True, exist_ok=True)
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(folder)))
        except Exception:
            pass

    def reject(self) -> None:
        if not self._confirm_discard():
            return
        super().reject()


def open_post_manager(parent: Any = None) -> None:
    dlg = PostManagerDialog(parent)
    dlg.exec_() if hasattr(dlg, "exec_") else dlg.exec()
