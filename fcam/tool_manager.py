"""Gerenciador de ferramentas da workbench Fcam.

Janela única no espírito das bibliotecas de ferramentas de CAM modernas:
categorias e busca à esquerda, lista no centro, propriedades por abas e
prévia da ferramenta/suporte à direita. A biblioteca padrão é somente
leitura; criar, editar, duplicar, excluir e importar grava sempre na
biblioteca do usuário.
"""

from __future__ import annotations

import copy
from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from . import models
from .icons import icon_path
from .library import LibraryError, ToolCatalog
from .preview import ToolPreview

QSS = """
QDialog { background-color: #162130; }
QWidget { color: #E7EEF7; font-size: 13px; }
QGroupBox {
    background-color: #111C2A; border: 1px solid #2E445E; border-radius: 7px;
    margin-top: 11px; padding: 12px 10px 8px 10px; font-weight: 600; color: #BFD2E7;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; color: #8FCBFF; }
QGroupBox QLabel { background-color: transparent; }
QCheckBox { color: #D7E4F3; background-color: transparent; }
QLabel#Title { font-size: 21px; font-weight: 700; color: #F4F8FD; }
QLabel#Subtitle { color: #8FA5C0; font-size: 12px; }
QLabel#Section { color: #8FA5C0; font-size: 11px; font-weight: 700; }
QLabel#ToolHeader { font-size: 16px; font-weight: 700; color: #F4F8FD; }
QLabel#ToolSubheader { color: #39C6FF; font-size: 12px; font-weight: 600; }
QLabel#Muted { color: #8FA5C0; font-size: 12px; }
QLabel#StatusInfo { color: #A9BDD5; font-size: 12px; }
QLabel#StatusWarn { color: #FFC145; font-size: 12px; }
QLabel#StatusError { color: #FF8A99; font-size: 12px; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit {
    background-color: #0E1825; border: 1px solid #334A65; border-radius: 6px;
    padding: 5px 7px; min-height: 20px; color: #E7EEF7;
    selection-background-color: #2F8CFF; selection-color: #FFFFFF;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {
    border: 1px solid #39C6FF;
}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled, QPlainTextEdit:disabled {
    color: #A4B7CD; background-color: #111C2A; border-color: #26384D;
}
QComboBox::drop-down { border: none; width: 22px; }
QComboBox::down-arrow { image: url(__CHEVRON__); width: 10px; height: 10px; }
QSpinBox, QDoubleSpinBox { padding-right: 20px; }
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-origin: border; subcontrol-position: top right; width: 18px;
    background-color: #1B2C40; border-left: 1px solid #334A65;
    border-top-right-radius: 5px; margin: 1px 1px 0 0;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: border; subcontrol-position: bottom right; width: 18px;
    background-color: #1B2C40; border-left: 1px solid #334A65;
    border-bottom-right-radius: 5px; margin: 0 1px 1px 0;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover { background-color: #28415C; }
QSpinBox::up-button:disabled, QDoubleSpinBox::up-button:disabled,
QSpinBox::down-button:disabled, QDoubleSpinBox::down-button:disabled { background-color: #162435; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url(__CHEVRON_UP__); width: 8px; height: 8px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url(__CHEVRON__); width: 8px; height: 8px; }
QComboBox QAbstractItemView {
    background-color: #122031; border: 1px solid #39536F; color: #E7EEF7;
    selection-background-color: #1F4F86; selection-color: #FFFFFF; outline: 0;
}
QComboBox QAbstractItemView:selected, QComboBox QAbstractItemView::item:selected {
    background-color: #1F4F86; color: #FFFFFF;
}
QComboBox QAbstractItemView:alternate, QComboBox QAbstractItemView::item,
QComboBox QAbstractItemView::item:alternate {
    background-color: #122031; color: #E7EEF7;
}
QPushButton {
    background-color: #24374E; border: 1px solid #3B5370; border-radius: 6px;
    padding: 6px 12px; min-height: 20px; color: #E7EEF7;
}
QPushButton:hover { background-color: #2C455F; border-color: #5A7EA5; }
QPushButton:pressed { background-color: #1C2C3F; }
QPushButton:disabled { color: #66788E; background-color: #1A2838; border-color: #26384C; }
QPushButton#Primary { background-color: #2178E0; border-color: #39A0FF; font-weight: 600; color: #FFFFFF; }
QPushButton#Primary:hover { background-color: #2F8CFF; }
QPushButton#Primary:disabled { background-color: #1B3553; border-color: #234568; color: #6F8DAD; }
QPushButton#Flat { background-color: transparent; border: none; color: #8FCBFF; padding: 4px 2px; text-align: left; }
QPushButton#Flat:hover { color: #C5E6FF; }
QTableWidget {
    background-color: #0E1825; alternate-background-color: #121E2D;
    border: 1px solid #2B4058; border-radius: 6px; gridline-color: transparent;
    selection-background-color: #1F4F86; selection-color: #FFFFFF; outline: 0;
}
QTableWidget::item { padding: 4px 6px; }
QTableWidget QComboBox { padding: 1px 3px; min-height: 18px; border-radius: 4px; font-size: 12px; }
QTableWidget QComboBox::drop-down { width: 16px; }
QTableWidget QComboBox::down-arrow { width: 9px; height: 9px; }
QHeaderView::section {
    background-color: #1A2A3D; color: #9FB5CD; border: none;
    border-bottom: 1px solid #2F465F; padding: 6px 8px; font-weight: 600; font-size: 11px;
}
QTableCornerButton::section { background-color: #1A2A3D; border: none; }
QListWidget {
    background-color: #0E1825; border: 1px solid #2B4058; border-radius: 8px;
    padding: 6px; outline: 0;
}
QListWidget::item { padding: 8px 10px; border-radius: 6px; color: #C7D5E6; margin: 1px 0; }
QListWidget::item:selected { background-color: #1E4B80; color: #FFFFFF; }
QListWidget::item:hover:!selected { background-color: #18283A; }
QTabWidget::pane {
    border: 1px solid #2B4058; border-radius: 6px; top: -1px; background-color: #101B29;
}
QTabBar::tab {
    background: transparent; color: #8FA5C0; padding: 8px 11px;
    border-bottom: 2px solid transparent; font-weight: 600;
}
QTabBar::tab:selected { color: #EAF3FF; border-bottom: 2px solid #39C6FF; }
QTabBar::tab:hover:!selected { color: #C7D5E6; }
QCheckBox { spacing: 7px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #334B66; border-radius: 4px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #334B66; border-radius: 4px; min-width: 24px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QToolTip { background-color: #FFFFFF; color: #1F2D3D; border: 1px solid #B8C6D6; padding: 4px; }
"""

TABLE_COLUMNS = ["Nº", "Ferramenta", "Tipo", "Ø (mm)", "Corte (mm)", "Origem"]
CUTTING_COLUMNS = ["Material", "RPM", "Avanço/dente", "Prof.", "Passo", "Refrigeração"]
CUTTING_NUMERIC_WIDTHS = {1: 50, 2: 100, 3: 52, 4: 52}

_CATEGORY_LABELS = {
    "all": "Todas",
    "favorites": "Favoritas",
}


def app_style() -> str:
    """Folha de estilo comum aos diálogos Fcam (tema escuro estilo Fusion)."""
    return (
        QSS.replace("__CHEVRON_UP__", icon_path("chevron_up").replace("\\", "/"))
        .replace("__CHEVRON__", icon_path("chevron_down").replace("\\", "/"))
    )


def apply_dark_palette(widget: QtWidgets.QWidget) -> None:
    """Ajusta a paleta do diálogo para o tema escuro não depender do tema do FreeCAD."""
    palette = widget.palette()
    colors = (
        (QtGui.QPalette.Window, "#162130"),
        (QtGui.QPalette.WindowText, "#E7EEF7"),
        (QtGui.QPalette.Base, "#0E1825"),
        (QtGui.QPalette.AlternateBase, "#121E2D"),
        (QtGui.QPalette.Text, "#E7EEF7"),
        (QtGui.QPalette.Button, "#24374E"),
        (QtGui.QPalette.ButtonText, "#E7EEF7"),
        (QtGui.QPalette.Highlight, "#1F4F86"),
        (QtGui.QPalette.HighlightedText, "#FFFFFF"),
        (QtGui.QPalette.ToolTipBase, "#0E1825"),
        (QtGui.QPalette.ToolTipText, "#E7EEF7"),
        (QtGui.QPalette.PlaceholderText, "#7F93AB"),
    )
    for role, color in colors:
        palette.setColor(role, QtGui.QColor(color))
    widget.setPalette(palette)


# Seletores com a mesma especificidade dos usados pelo tema do FreeCAD
# (QComboBox QAbstractItemView:selected etc.) para vencer o tema claro.
_COMBO_VIEW_QSS = """
QComboBox QAbstractItemView {
    background-color: #122031; color: #E7EEF7; border: 1px solid #39536F;
    selection-background-color: #1F4F86; selection-color: #FFFFFF;
    outline: 0; padding: 4px; alternate-background-color: #122031;
}
QComboBox QAbstractItemView:selected, QComboBox QAbstractItemView::item:selected {
    background-color: #1F4F86; color: #FFFFFF;
}
QComboBox QAbstractItemView:alternate, QComboBox QAbstractItemView::item,
QComboBox QAbstractItemView::item:alternate {
    background-color: #122031; color: #E7EEF7;
}
QComboBox QAbstractItemView::item {
    padding: 5px 6px; min-height: 20px; background-color: #122031; color: #E7EEF7;
}
QComboBox::item { background-color: #122031; color: #E7EEF7; padding: 5px 6px; }
QComboBox::item:selected { background-color: #1F4F86; color: #FFFFFF; }
QComboBox::item:alternate { background-color: #122031; }
QComboBox::item:checked { background-color: #122031; }
"""


class FcamComboDelegate(QtWidgets.QStyledItemDelegate):
    """Delegado próprio do popup: pinta fundo e texto sem depender do tema do FreeCAD.

    O tema claro do FreeCAD tem regras globais para QComboBox::item e
    QComboBox QAbstractItemView que deixavam o popup branco com texto claro.
    Pintar diretamente no delegado garante contraste em qualquer tema.
    """

    def __init__(self, combo: QtWidgets.QComboBox):
        super().__init__(combo)
        self._combo = combo

    def paint(self, painter: QtGui.QPainter, option: QtWidgets.QStyleOptionViewItem,
              index: QtCore.QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        rect = option.rect
        hovered = bool(option.state & QtWidgets.QStyle.State_MouseOver)
        selected = bool(option.state & QtWidgets.QStyle.State_Selected)
        enabled = bool(option.state & QtWidgets.QStyle.State_Enabled)
        current = index.row() == self._combo.currentIndex()
        background = QtGui.QColor("#1F4F86") if (hovered or selected) else QtGui.QColor("#122031")
        painter.fillRect(rect, background)
        if hovered or selected:
            painter.setPen(QtGui.QPen(QtGui.QColor("#39A0FF"), 1.0))
            painter.drawLine(rect.topLeft(), rect.topRight())
            painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        text_color = "#FFFFFF" if (hovered or selected) else ("#E7EEF7" if enabled else "#7F93AB")
        painter.setPen(QtGui.QColor(text_color))
        font = QtGui.QFont(option.font)
        font.setPointSizeF(max(8.0, option.font.pointSizeF()))
        painter.setFont(font)
        left = rect.left() + 26
        if current:
            # pequeno "check" azul no item atual
            painter.setPen(QtGui.QPen(QtGui.QColor("#39C6FF"), 2.2))
            y = rect.center().y()
            x = rect.left() + 9
            painter.drawLine(QtCore.QPointF(x, y), QtCore.QPointF(x + 4, y + 4.5))
            painter.drawLine(QtCore.QPointF(x + 4, y + 4.5), QtCore.QPointF(x + 11, y - 4.5))
            painter.setPen(QtGui.QColor(text_color))
        text = str(index.data(QtCore.Qt.DisplayRole) if index.data(QtCore.Qt.DisplayRole) is not None else "")
        text_rect = QtCore.QRect(left, rect.top(), max(10, rect.right() - left - 8), rect.height())
        elided = painter.fontMetrics().elidedText(text, QtCore.Qt.ElideRight, text_rect.width())
        painter.drawText(text_rect, QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, elided)
        painter.restore()

    def sizeHint(self, option: QtWidgets.QStyleOptionViewItem, index: QtCore.QModelIndex) -> QtCore.QSize:
        size = super().sizeHint(option, index)
        size.setHeight(max(28, size.height()))
        return size


def style_combo(combo: QtWidgets.QComboBox) -> None:
    """Garante popup escuro em qualquer tema do FreeCAD (inclusive fora do diálogo)."""
    try:
        # O tema claro do FreeCAD define QComboBox::item / QAbstractItemView:selected
        # no stylesheet da aplicação; regras locais no próprio combo e na view
        # recuperam o popup escuro, e o delegado próprio garante o contraste.
        combo.setStyleSheet(_COMBO_VIEW_QSS)
        view = combo.view()
        view.setStyleSheet(_COMBO_VIEW_QSS)
        if not isinstance(view.itemDelegate(), FcamComboDelegate):
            delegate = FcamComboDelegate(combo)
            view.setItemDelegate(delegate)
            combo._fcam_delegate = delegate
        palette = view.palette()
        palette.setColor(QtGui.QPalette.Base, QtGui.QColor("#122031"))
        palette.setColor(QtGui.QPalette.Text, QtGui.QColor("#E7EEF7"))
        palette.setColor(QtGui.QPalette.Window, QtGui.QColor("#122031"))
        palette.setColor(QtGui.QPalette.WindowText, QtGui.QColor("#E7EEF7"))
        palette.setColor(QtGui.QPalette.Highlight, QtGui.QColor("#1F4F86"))
        palette.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor("#FFFFFF"))
        view.setPalette(palette)
        view.viewport().setAutoFillBackground(True)
        container = combo.view().window()
        if container is not None and container is not view:
            container.setStyleSheet(_COMBO_VIEW_QSS + "\nQFrame { background-color: #122031; border: 1px solid #39536F; }")
    except Exception:
        pass


def style_all_combos(widget: QtWidgets.QWidget) -> None:
    for combo in widget.findChildren(QtWidgets.QComboBox):
        style_combo(combo)


class ToolManagerDialog(QtWidgets.QDialog):
    """Janela do gerenciador de ferramentas."""

    def __init__(self, catalog: ToolCatalog, parent: QtWidgets.QWidget | None = None,
                 freecad_gui: Any | None = None):
        super().__init__(parent)
        self._catalog = catalog
        self._gui = freecad_gui
        self._current_id: str | None = None
        self._is_new = False
        self._dirty = False
        self._editable = False
        self._loading = False
        self._building_table = False
        self._draft: dict[str, Any] = models.empty_tool()
        self._visible_ids: list[str] = []
        self._checked_ids: set[str] = set()
        self._toggling_checks = False
        self._label_color = {"ok": "#39C6FF", "warn": "#FFC145", "error": "#FF8A99"}
        self._editable_widgets: list[QtWidgets.QWidget] = []
        self._geo_widgets: dict[str, QtWidgets.QWidget] = {}
        self._geo_rows: dict[str, tuple[QtWidgets.QLabel, QtWidgets.QWidget]] = {}
        self._category_keys: list[str] = []

        self.setObjectName("ToolManager")
        self.setWindowTitle("FCam — Gerenciador de ferramentas")
        self.setWindowIcon(QtGui.QIcon(icon_path("fcam_tool_manager")))
        self.resize(1340, 820)
        self.setMinimumSize(1280, 720)
        self.setStyleSheet(app_style())
        apply_dark_palette(self)

        self._build_ui()
        self._populate_categories()
        self._refresh_table(select_first=True)
        style_all_combos(self)

    # ================================================================== UI
    def _icon(self, name: str) -> QtGui.QIcon:
        return QtGui.QIcon(icon_path(name))

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        # ---------------------------------------------------------- cabeçalho
        header = QtWidgets.QHBoxLayout()
        header.setSpacing(10)
        titles = QtWidgets.QVBoxLayout()
        titles.setSpacing(1)
        title = QtWidgets.QLabel("Gerenciador de ferramentas")
        title.setObjectName("Title")
        subtitle = QtWidgets.QLabel(
            "Clique em uma ferramenta para editar. Alterações em ferramentas padrão são guardadas em Minha biblioteca."
        )
        subtitle.setObjectName("Subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)

        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setPlaceholderText("Buscar por nome, número, tipo, código…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(260)
        self.search_edit.setMaximumWidth(320)
        self.search_edit.setToolTip("A busca ignora acentos e procura em nome, número, tipo, fornecedor, código e materiais.")
        self.search_edit.textChanged.connect(self._on_filter_changed)
        header.addWidget(self.search_edit)

        self.import_btn = QtWidgets.QPushButton("Importar")
        self.import_btn.setIcon(self._icon("tools_import"))
        self.import_btn.setToolTip("Importar ferramentas de um arquivo .fctools/.json para a minha biblioteca")
        self.import_btn.clicked.connect(self._on_import)
        header.addWidget(self.import_btn)

        self.export_btn = QtWidgets.QPushButton("Exportar")
        self.export_btn.setIcon(self._icon("tools_export"))
        self.export_btn.setToolTip("Exportar as ferramentas visíveis na lista")
        self.export_btn.clicked.connect(self._on_export)
        header.addWidget(self.export_btn)
        root.addLayout(header)

        # ------------------------------------------------------------- corpo
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(12)
        root.addLayout(body, 1)

        # -------- coluna esquerda: categorias
        left = QtWidgets.QWidget()
        left.setFixedWidth(170)
        left_layout = QtWidgets.QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)
        section = QtWidgets.QLabel("CATEGORIAS")
        section.setObjectName("Section")
        left_layout.addWidget(section)
        self.category_list = QtWidgets.QListWidget()
        self.category_list.setSpacing(1)
        self.category_list.setToolTip("Filtre por família de ferramentas")
        left_layout.addWidget(self.category_list, 1)
        self.library_info = QtWidgets.QLabel()
        self.library_info.setObjectName("Muted")
        self.library_info.setWordWrap(True)
        left_layout.addWidget(self.library_info)
        open_folder_btn = QtWidgets.QPushButton("Abrir pasta da biblioteca")
        open_folder_btn.setObjectName("Flat")
        open_folder_btn.setToolTip(str(self._catalog.user_path.parent))
        open_folder_btn.clicked.connect(self._on_open_library_folder)
        left_layout.addWidget(open_folder_btn)
        body.addWidget(left)

        # -------- coluna central: ações + tabela
        center = QtWidgets.QVBoxLayout()
        center.setSpacing(8)
        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(6)
        self.new_btn = QtWidgets.QPushButton("Novo")
        self.new_btn.setIcon(self._icon("tools_new"))
        self.new_btn.setToolTip("Criar uma ferramenta nova na minha biblioteca")
        self.new_btn.clicked.connect(self._on_new)
        actions.addWidget(self.new_btn)
        self.duplicate_btn = QtWidgets.QPushButton("Duplicar")
        self.duplicate_btn.setIcon(self._icon("tools_duplicate"))
        self.duplicate_btn.setToolTip("Criar uma cópia editável na minha biblioteca")
        self.duplicate_btn.clicked.connect(self._on_duplicate)
        actions.addWidget(self.duplicate_btn)
        self.delete_btn = QtWidgets.QPushButton("Excluir")
        self.delete_btn.setIcon(self._icon("tools_delete"))
        self.delete_btn.setToolTip("Excluir da minha biblioteca")
        self.delete_btn.clicked.connect(self._on_delete)
        actions.addWidget(self.delete_btn)
        actions.addStretch(1)
        center.addLayout(actions)

        self.table = QtWidgets.QTableWidget(0, len(TABLE_COLUMNS))
        self.table.setHorizontalHeaderLabels(TABLE_COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(QtCore.Qt.StrongFocus)
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        header_view.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        header_view.setSectionResizeMode(2, QtWidgets.QHeaderView.Interactive)
        self.table.setColumnWidth(2, 142)
        for col in (3, 4, 5):
            header_view.setSectionResizeMode(col, QtWidgets.QHeaderView.ResizeToContents)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.itemChanged.connect(self._on_item_changed)
        center.addWidget(self.table, 1)

        table_footer = QtWidgets.QHBoxLayout()
        table_footer.setSpacing(8)
        self.select_all_check = QtWidgets.QCheckBox("Selecionar todas as visíveis")
        self.select_all_check.setToolTip("Marque/desmarque todas as ferramentas da lista atual (para inserir, duplicar ou excluir em lote)")
        self.select_all_check.toggled.connect(self._on_toggle_all_visible)
        table_footer.addWidget(self.select_all_check)
        self.clear_checks_btn = QtWidgets.QPushButton("Limpar seleção")
        self.clear_checks_btn.setObjectName("Flat")
        self.clear_checks_btn.setToolTip("Desmarcar todas as ferramentas")
        self.clear_checks_btn.clicked.connect(self._clear_checks)
        table_footer.addWidget(self.clear_checks_btn)
        table_footer.addStretch(1)
        self.count_label = QtWidgets.QLabel()
        self.count_label.setObjectName("Muted")
        table_footer.addWidget(self.count_label)
        center.addLayout(table_footer)
        body.addLayout(center, 1)

        # -------- coluna direita: propriedades + prévia
        right = QtWidgets.QWidget()
        right.setFixedWidth(520)
        right_layout = QtWidgets.QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)
        self.name_header = QtWidgets.QLabel("—")
        self.name_header.setObjectName("ToolHeader")
        self.name_header.setWordWrap(True)
        right_layout.addWidget(self.name_header)
        self.type_header = QtWidgets.QLabel("")
        self.type_header.setObjectName("ToolSubheader")
        right_layout.addWidget(self.type_header)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        right_layout.addWidget(self.tabs, 1)
        self._build_general_tab()
        self._build_geometry_tab()
        self._build_holder_tab()
        self._build_cutting_tab()

        self.preview = ToolPreview()
        right_layout.addWidget(self.preview)
        self.warning_label = QtWidgets.QLabel("")
        self.warning_label.setObjectName("StatusWarn")
        self.warning_label.setWordWrap(True)
        self.warning_label.setVisible(False)
        right_layout.addWidget(self.warning_label)
        body.addWidget(right)

        # ---------------------------------------------------------- rodapé
        footer = QtWidgets.QHBoxLayout()
        footer.setSpacing(8)
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("StatusInfo")
        self.status_label.setWordWrap(True)
        footer.addWidget(self.status_label, 1)
        # Inserir no documento fica no rodapé, ao lado de Salvar/Fechar:
        # é a ação de concluir a seleção, então o mouse vai naturalmente para baixo.
        self.insert_btn = QtWidgets.QPushButton("Inserir no documento")
        self.insert_btn.setObjectName("Primary")
        self.insert_btn.setIcon(self._icon("fcam_tool"))
        self.insert_btn.setToolTip("Copiar a ferramenta selecionada para o trabalho CAM do documento aberto")
        self.insert_btn.clicked.connect(self._on_insert_into_document)
        footer.addWidget(self.insert_btn)
        self.save_btn = QtWidgets.QPushButton("Salvar alterações")
        self.save_btn.setObjectName("Primary")
        self.save_btn.setIcon(self._icon("status_ok"))
        self.save_btn.clicked.connect(self._save)
        footer.addWidget(self.save_btn)
        self.close_btn = QtWidgets.QPushButton("Fechar")
        self.close_btn.clicked.connect(self.reject)
        footer.addWidget(self.close_btn)
        root.addLayout(footer)

    # ---------------------------------------------------------------- abas
    def _register_editable(self, widget: QtWidgets.QWidget) -> QtWidgets.QWidget:
        self._editable_widgets.append(widget)
        return widget

    def _new_form(self) -> QtWidgets.QFormLayout:
        form = QtWidgets.QFormLayout()
        form.setContentsMargins(10, 10, 10, 10)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(7)
        form.setLabelAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        return form

    def _line_edit(self, placeholder: str = "") -> QtWidgets.QLineEdit:
        edit = QtWidgets.QLineEdit()
        edit.setPlaceholderText(placeholder)
        return self._register_editable(edit)  # type: ignore[return-value]

    def _plain_edit(self, placeholder: str = "", height: int = 52) -> QtWidgets.QPlainTextEdit:
        edit = QtWidgets.QPlainTextEdit()
        edit.setPlaceholderText(placeholder)
        edit.setFixedHeight(height)
        edit.setTabChangesFocus(True)
        return self._register_editable(edit)  # type: ignore[return-value]

    def _spin(self, minimum: float, maximum: float, decimals: int = 2,
              step: float = 0.1, suffix: str = "") -> QtWidgets.QDoubleSpinBox:
        spin = QtWidgets.QDoubleSpinBox()
        spin.setRange(float(minimum), float(maximum))
        spin.setDecimals(decimals)
        spin.setSingleStep(float(step))
        spin.setKeyboardTracking(False)
        if suffix:
            spin.setSuffix(suffix)
        return self._register_editable(spin)  # type: ignore[return-value]

    def _int_spin(self, minimum: int, maximum: int, step: int = 1) -> QtWidgets.QSpinBox:
        spin = QtWidgets.QSpinBox()
        spin.setRange(int(minimum), int(maximum))
        spin.setSingleStep(int(step))
        spin.setKeyboardTracking(False)
        return self._register_editable(spin)  # type: ignore[return-value]

    def _combo(self, items: list[tuple[str, str]]) -> QtWidgets.QComboBox:
        combo = QtWidgets.QComboBox()
        for value, label in items:
            combo.addItem(label, value)
        return self._register_editable(combo)  # type: ignore[return-value]

    def _build_general_tab(self) -> None:
        page = QtWidgets.QWidget()
        form = self._new_form()
        self.name_edit = self._line_edit("Ex.: Fresa topo Ø10 4 canais")
        self.name_edit.textEdited.connect(self._on_text_edited)
        form.addRow("Nome", self.name_edit)

        self.number_spin = self._int_spin(1, models.MAX_TOOL_NUMBER)
        self.number_spin.valueChanged.connect(self._on_any_changed)
        form.addRow("Número (T)", self.number_spin)

        self.type_combo = self._combo([(key, spec["label"]) for key, spec in models.TOOL_TYPES.items()])
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        form.addRow("Tipo", self.type_combo)

        self.vendor_edit = self._line_edit("Fabricante")
        self.vendor_edit.textEdited.connect(self._on_text_edited)
        form.addRow("Fornecedor", self.vendor_edit)
        self.code_edit = self._line_edit("Código do produto")
        self.code_edit.textEdited.connect(self._on_text_edited)
        form.addRow("Código", self.code_edit)
        self.description_edit = self._plain_edit("Descrição curta da ferramenta", 46)
        self.description_edit.textChanged.connect(self._on_plain_changed)
        form.addRow("Descrição", self.description_edit)
        self.favorite_check = QtWidgets.QCheckBox("Mostrar em Favoritas")
        self.favorite_check.toggled.connect(self._on_any_changed)
        self._register_editable(self.favorite_check)
        form.addRow("", self.favorite_check)
        self.notes_edit = self._plain_edit("Observações de uso, afiação, fornecedor…", 46)
        self.notes_edit.textChanged.connect(self._on_plain_changed)
        form.addRow("Notas", self.notes_edit)
        page.setLayout(form)
        self.tabs.addTab(page, "Geral")

    def _build_geometry_tab(self) -> None:
        page = QtWidgets.QWidget()
        form = self._new_form()
        self._geo_form = form

        def add_geo(key: str, label: str, widget: QtWidgets.QWidget) -> None:
            lbl = QtWidgets.QLabel(label)
            form.addRow(lbl, widget)
            self._geo_widgets[key] = widget
            self._geo_rows[key] = (lbl, widget)

        add_geo("diameter", "Diâmetro (mm)", self._spin(0.01, 500.0, 2, 0.5))
        self._geo_widgets["diameter"].valueChanged.connect(self._on_diameter_changed)  # type: ignore[attr-defined]

        add_geo("corner_radius", "Raio de canto (mm)", self._spin(0.0, 250.0, 2, 0.25))
        self._geo_widgets["corner_radius"].valueChanged.connect(self._on_any_changed)  # type: ignore[attr-defined]

        add_geo("flute_length", "Comprimento de corte (mm)", self._spin(0.0, 1500.0, 2, 1.0))
        self._geo_widgets["flute_length"].valueChanged.connect(self._on_any_changed)  # type: ignore[attr-defined]

        add_geo("overall_length", "Comprimento total (mm)", self._spin(0.01, 1500.0, 2, 1.0))
        self._geo_widgets["overall_length"].valueChanged.connect(self._on_any_changed)  # type: ignore[attr-defined]

        add_geo("shank_diameter", "Diâmetro da haste (mm)", self._spin(0.01, 500.0, 2, 0.5))
        self._geo_widgets["shank_diameter"].valueChanged.connect(self._on_any_changed)  # type: ignore[attr-defined]

        self.flutes_widget = self._int_spin(1, 12)
        self.flutes_widget.valueChanged.connect(self._on_any_changed)
        add_geo("flutes", "Número de canais", self.flutes_widget)

        add_geo("tip_angle", "Ângulo da ponta (°)", self._spin(10.0, 180.0, 1, 1.0))
        self._geo_widgets["tip_angle"].valueChanged.connect(self._on_any_changed)  # type: ignore[attr-defined]

        add_geo("neck_diameter", "Diâmetro do pescoço (mm)", self._spin(0.0, 250.0, 2, 0.25))
        self._geo_widgets["neck_diameter"].valueChanged.connect(self._on_any_changed)  # type: ignore[attr-defined]

        add_geo("neck_length", "Comprimento do pescoço (mm)", self._spin(0.0, 1000.0, 2, 0.5))
        self._geo_widgets["neck_length"].valueChanged.connect(self._on_any_changed)  # type: ignore[attr-defined]

        add_geo("pitch", "Passo da rosca (mm)", self._spin(0.01, 20.0, 3, 0.05))
        self._geo_widgets["pitch"].valueChanged.connect(self._on_any_changed)  # type: ignore[attr-defined]

        self.geometry_hint = QtWidgets.QLabel("")
        self.geometry_hint.setObjectName("Muted")
        self.geometry_hint.setWordWrap(True)
        form.addRow(self.geometry_hint)
        page.setLayout(form)
        self.tabs.addTab(page, "Geometria")

    def _build_holder_tab(self) -> None:
        page = QtWidgets.QWidget()
        form = self._new_form()
        self.holder_name_edit = self._line_edit("Ex.: BT30 ER32")
        self.holder_name_edit.textEdited.connect(self._on_text_edited)
        form.addRow("Suporte", self.holder_name_edit)
        self.holder_diameter_spin = self._spin(0.0, 2000.0, 2, 1.0)
        self.holder_diameter_spin.valueChanged.connect(self._on_any_changed)
        form.addRow("Diâmetro (mm)", self.holder_diameter_spin)
        self.holder_length_spin = self._spin(0.0, 2000.0, 2, 1.0)
        self.holder_length_spin.valueChanged.connect(self._on_any_changed)
        form.addRow("Comprimento (mm)", self.holder_length_spin)
        self.gauge_length_spin = self._spin(0.0, 2000.0, 2, 1.0)
        self.gauge_length_spin.valueChanged.connect(self._on_any_changed)
        form.addRow("Projeção da ferramenta (mm)", self.gauge_length_spin)
        hint = QtWidgets.QLabel(
            "A projeção é a distância da face do suporte até a ponta da ferramenta. "
            "Ela é usada na prévia e, nas próximas fases, na verificação de colisão."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        form.addRow(hint)
        page.setLayout(form)
        self.tabs.addTab(page, "Suporte")

    def _build_cutting_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(7)
        self.cutting_table = QtWidgets.QTableWidget(0, len(CUTTING_COLUMNS))
        self.cutting_table.setHorizontalHeaderLabels(CUTTING_COLUMNS)
        self.cutting_table.verticalHeader().setVisible(False)
        self.cutting_table.verticalHeader().setDefaultSectionSize(30)
        self.cutting_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.cutting_table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.cutting_table.setAlternatingRowColors(True)
        self.cutting_table.setShowGrid(False)
        self.cutting_table.setMinimumHeight(150)
        self.cutting_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        header_view = self.cutting_table.horizontalHeader()
        header_view.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for col, width in CUTTING_NUMERIC_WIDTHS.items():
            header_view.setSectionResizeMode(col, QtWidgets.QHeaderView.Interactive)
            self.cutting_table.setColumnWidth(col, width)
        header_view.setSectionResizeMode(len(CUTTING_COLUMNS) - 1, QtWidgets.QHeaderView.Stretch)
        self.cutting_table.itemChanged.connect(self._on_cutting_item_changed)
        layout.addWidget(self.cutting_table, 1)

        row_buttons = QtWidgets.QHBoxLayout()
        row_buttons.setSpacing(6)
        self.add_material_btn = QtWidgets.QPushButton("+ Material")
        self.add_material_btn.setIcon(self._icon("tools_new"))
        self.add_material_btn.setToolTip("Adicionar uma linha de dados de corte")
        self.add_material_btn.clicked.connect(self._on_add_cutting_row)
        row_buttons.addWidget(self.add_material_btn)
        self.remove_material_btn = QtWidgets.QPushButton("Remover")
        self.remove_material_btn.setToolTip("Remover a linha selecionada")
        self.remove_material_btn.clicked.connect(self._on_remove_cutting_row)
        row_buttons.addWidget(self.remove_material_btn)
        row_buttons.addStretch(1)
        layout.addLayout(row_buttons)
        hint = QtWidgets.QLabel(
            "Rotação, avanço por dente, profundidade e passo lateral sugeridos para cada material. "
            "Avanço por rotação = RPM × canais × avanço por dente."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.tabs.addTab(page, "Dados de corte")

    # ============================================================ categorias
    def _populate_categories(self) -> None:
        self._category_keys = ["all", "favorites"] + [c["key"] for c in models.CATEGORIES]
        self.category_list.blockSignals(True)
        self.category_list.clear()
        for key in self._category_keys:
            item = QtWidgets.QListWidgetItem()
            item.setData(QtCore.Qt.UserRole, key)
            self.category_list.addItem(item)
        self.category_list.setCurrentRow(0)
        self.category_list.blockSignals(False)
        self._refresh_categories()
        self.category_list.currentRowChanged.connect(self._on_filter_changed)

    def _refresh_categories(self) -> None:
        counts = self._catalog.category_counts()
        key_to_row = {k: i for i, k in enumerate(self._category_keys)}
        for key, row in key_to_row.items():
            item = self.category_list.item(row)
            if key == "all":
                label = "Todas"
            elif key == "favorites":
                label = "Favoritas"
            else:
                label = models.CATEGORY_BY_KEY.get(key, {}).get("label", key)
            item.setText(f"{label}   {counts.get(key, 0)}")
            item.setToolTip(f"{counts.get(key, 0)} ferramenta(s)")
        all_tools = self._catalog.all_tools()
        builtin_count = sum(1 for t in all_tools if self._catalog.is_builtin(t["id"]))
        self.library_info.setText(
            f"{builtin_count} padrão · {len(all_tools) - builtin_count} minhas"
        )

    def _active_category(self) -> str:
        item = self.category_list.currentItem()
        return str(item.data(QtCore.Qt.UserRole)) if item is not None else "all"

    def _on_filter_changed(self, *_args: Any) -> None:
        self._refresh_table()

    # ================================================================= tabela
    def _refresh_table(self, select_id: str | None = None, select_first: bool = False) -> None:
        category = self._active_category()
        search = self.search_edit.text() if hasattr(self, "search_edit") else ""
        tools = self._catalog.filter(category, search)
        self._visible_ids = [t["id"] for t in tools]
        valid_ids = {t["id"] for t in self._catalog.all_tools()}
        self._checked_ids &= valid_ids

        self._building_table = True
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for row, tool in enumerate(tools):
            self.table.insertRow(row)
            id_item = QtWidgets.QTableWidgetItem(f"T{int(tool['number']):02d}")
            id_item.setData(QtCore.Qt.UserRole, tool["id"])
            id_item.setTextAlignment(QtCore.Qt.AlignCenter)
            id_item.setFlags(id_item.flags() | QtCore.Qt.ItemIsUserCheckable)
            id_item.setCheckState(QtCore.Qt.Checked if tool["id"] in self._checked_ids else QtCore.Qt.Unchecked)
            self.table.setItem(row, 0, id_item)

            name_item = QtWidgets.QTableWidgetItem(tool["name"])
            name_item.setIcon(self._icon(models.tool_icon_name(tool)))
            name_item.setToolTip(tool.get("description") or tool["name"])
            self.table.setItem(row, 1, name_item)

            type_item = QtWidgets.QTableWidgetItem(models.tool_type_label(tool))
            type_item.setForeground(QtGui.QBrush(QtGui.QColor("#4E6177")))
            self.table.setItem(row, 2, type_item)

            dia_item = QtWidgets.QTableWidgetItem(f"{float(tool['diameter']):.2f}")
            dia_item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            self.table.setItem(row, 3, dia_item)

            flute_item = QtWidgets.QTableWidgetItem(f"{float(tool['flute_length']):.1f}")
            flute_item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            self.table.setItem(row, 4, flute_item)

            source_item = QtWidgets.QTableWidgetItem(self._catalog.source_label(tool["id"]))
            source_item.setTextAlignment(QtCore.Qt.AlignCenter)
            if not self._catalog.is_builtin(tool["id"]):
                source_item.setForeground(QtGui.QBrush(QtGui.QColor("#0B6FD6")))
            self.table.setItem(row, 5, source_item)
        self.table.blockSignals(False)
        self._building_table = False

        total = len(self._catalog.all_tools())
        self.count_label.setText(
            (f"{len(tools)} de {total} ferramentas" if len(tools) != total else f"{total} ferramentas")
            + (f"  ·  {len(self._checked_ids)} marcada(s)" if self._checked_ids else "")
        )

        target: str | None = None
        if select_id and select_id in self._visible_ids:
            target = select_id
        elif not select_first and self._current_id and self._current_id in self._visible_ids:
            target = self._current_id
        elif select_first and self._visible_ids and not self._dirty and not self._is_new:
            target = self._visible_ids[0]
        elif (self._current_id is None and not self._is_new and self._visible_ids):
            target = self._visible_ids[0]

        if target is not None:
            self._select_row_silently(target)
        else:
            self._clear_selection_silently()

        # Se o alvo é diferente do que está carregado, carrega agora.
        if target is not None and target != self._current_id:
            self._load_state(self._catalog.get(target), editable=True, is_new=False)
        elif target == self._current_id:
            pass
        elif not self._visible_ids and self._current_id is None and not self._is_new:
            self._show_empty()
        self._refresh_check_widgets()
        self._update_buttons()

    def _row_for_id(self, tool_id: str | None) -> int:
        if not tool_id:
            return -1
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.data(QtCore.Qt.UserRole) == tool_id:
                return row
        return -1

    def _select_row_silently(self, tool_id: str) -> None:
        row = self._row_for_id(tool_id)
        if row < 0:
            return
        self.table.blockSignals(True)
        self.table.selectRow(row)
        self.table.scrollToItem(self.table.item(row, 1))
        self.table.blockSignals(False)

    def _clear_selection_silently(self) -> None:
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.setCurrentItem(None)
        self.table.blockSignals(False)

    def _selected_id(self) -> str | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        item = self.table.item(rows[0].row(), 0)
        return item.data(QtCore.Qt.UserRole) if item is not None else None

    def _on_selection_changed(self) -> None:
        if self._building_table:
            return
        new_id = self._selected_id()
        if new_id is None:
            return
        if new_id == self._current_id and not self._is_new:
            return
        if not self._confirm_leave():
            self._restore_selection_to_current()
            return
        tool = self._catalog.get(new_id)
        if tool is None:
            return
        self._load_state(tool, editable=True, is_new=False)

    def _restore_selection_to_current(self) -> None:
        if self._current_id and self._current_id in self._visible_ids:
            self._select_row_silently(self._current_id)
        else:
            self._clear_selection_silently()

    # ============================================================ estado/form
    def _show_empty(self) -> None:
        self._current_id = None
        self._is_new = False
        self._dirty = False
        self._draft = models.empty_tool()
        self._loading = True
        self._reset_form_fields(models.empty_tool())
        self._loading = False
        self._set_editable(False)
        self.name_header.setText("Nenhuma ferramenta")
        self.type_header.setText("Ajuste a busca ou escolha outra categoria")
        self.preview.set_tool(None)
        self.warning_label.setVisible(False)
        self._set_status("Nenhuma ferramenta encontrada com esse filtro.", "info")
        self._update_buttons()

    def _reset_form_fields(self, tool: dict[str, Any]) -> None:
        self.name_edit.setText(tool.get("name", ""))
        self.number_spin.setValue(max(1, min(models.MAX_TOOL_NUMBER, int(tool.get("number", 1)))))
        self._set_combo(self.type_combo, tool.get("type", "flat_end_mill"))
        self.vendor_edit.setText(tool.get("vendor", ""))
        self.code_edit.setText(tool.get("product_code", ""))
        self.description_edit.setPlainText(tool.get("description", ""))
        self.notes_edit.setPlainText(tool.get("notes", ""))
        self.favorite_check.setChecked(bool(tool.get("favorite", False)))
        self._set_geometry_values(tool)
        holder = tool.get("holder") or {}
        self.holder_name_edit.setText(holder.get("name", ""))
        self.holder_diameter_spin.setValue(float(holder.get("diameter", 0.0)))
        self.holder_length_spin.setValue(float(holder.get("length", 0.0)))
        self.gauge_length_spin.setValue(float(holder.get("gauge_length", 0.0)))
        self._populate_cutting_table(tool.get("cutting_data", []))
        self._update_geometry_visibility()
        self.preview.set_tool(tool)

    def _set_geometry_values(self, tool: dict[str, Any]) -> None:
        mapping = {
            "diameter": float(tool.get("diameter", 0.0)),
            "corner_radius": float(tool.get("corner_radius", 0.0)),
            "flute_length": float(tool.get("flute_length", 0.0)),
            "overall_length": float(tool.get("overall_length", 0.0)),
            "shank_diameter": float(tool.get("shank_diameter", 0.0)),
            "tip_angle": float(tool.get("tip_angle", 90.0)),
            "neck_diameter": float(tool.get("neck_diameter", 0.0)),
            "neck_length": float(tool.get("neck_length", 0.0)),
            "pitch": float(tool.get("pitch", 1.0)),
        }
        for key, value in mapping.items():
            widget = self._geo_widgets.get(key)
            if widget is not None:
                widget.setValue(value)  # type: ignore[attr-defined]
        self.flutes_widget.setValue(max(1, min(12, int(tool.get("flutes", 1)))))

    def _set_combo(self, combo: QtWidgets.QComboBox, value: Any) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _load_state(self, tool: dict[str, Any] | None, *, editable: bool, is_new: bool) -> None:
        if tool is None:
            self._show_empty()
            return
        self._loading = True
        self._draft = copy.deepcopy(models.normalize_tool(tool))
        self._current_id = None if is_new else self._draft.get("id", "")
        self._is_new = is_new
        self._dirty = is_new
        self._reset_form_fields(self._draft)
        self._loading = False
        # Toda ferramenta aberta no gerenciador é editável; a padrão ganha uma
        # versão do usuário ao salvar (sem precisar duplicar antes).
        self._set_editable(True)
        self._update_header()
        self._update_warnings()
        if is_new:
            self._set_status("Nova ferramenta: preencha os campos e clique em Salvar alterações.", "info")
            self.name_edit.setFocus()
            self.name_edit.selectAll()
        elif self._catalog.is_builtin(str(self._current_id or "")):
            self._set_status("Ferramenta da biblioteca padrão. Edite à vontade; ao salvar, sua versão vai para Minha biblioteca.", "info")
        else:
            self._set_status("Ferramenta da minha biblioteca. Edite e clique em Salvar alterações.", "info")
        self._update_buttons()

    def _update_header(self) -> None:
        if self._is_new:
            name = self.name_edit.text().strip() or "(sem nome)"
            self.name_header.setText(f"{name}  •  nova")
            self.type_header.setText(models.TOOL_TYPES.get(self.type_combo.currentData(), {}).get("label", ""))
            return
        if not self._current_id:
            self.name_header.setText("—")
            self.type_header.setText("")
            return
        tool = self._collect_form()
        name = tool.get("name", "").strip() or "(sem nome)"
        star = "  ★" if tool.get("favorite") else ""
        mark = "  *" if self._dirty else ""
        self.name_header.setText(f"{name}{star}{mark}")
        self.type_header.setText(
            f"{models.tool_type_label(tool)}  ·  T{int(tool.get('number', 1)):02d}"
        )

    def _update_warnings(self) -> None:
        if self._is_new or not self._current_id:
            self.warning_label.setVisible(False)
            return
        tool = self._collect_form()
        warnings = models.tool_warnings(tool)
        if self._dirty:
            # Enquanto edita, só mostra avisos depois de salvar; validação aparece no salvar.
            self.warning_label.setVisible(False)
            return
        if warnings:
            self.warning_label.setText("Aviso: " + " ".join(warnings))
            self.warning_label.setVisible(True)
        else:
            self.warning_label.setVisible(False)

    def _set_status(self, text: str, kind: str = "info") -> None:
        object_name = {"info": "StatusInfo", "warn": "StatusWarn", "error": "StatusError"}.get(kind, "StatusInfo")
        self.status_label.setObjectName(object_name)
        self.status_label.setText(text)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def _set_editable(self, editable: bool) -> None:
        self._editable = editable
        for widget in self._editable_widgets:
            widget.setEnabled(editable)
        self._set_cutting_table_editable(editable)
        self.add_material_btn.setEnabled(editable)
        self.remove_material_btn.setEnabled(editable)
        self._update_geometry_visibility()
        self._update_buttons()

    def _set_cutting_table_editable(self, editable: bool) -> None:
        self.cutting_table.setEditTriggers(
            QtWidgets.QAbstractItemView.DoubleClicked
            | QtWidgets.QAbstractItemView.EditKeyPressed
            | QtWidgets.QAbstractItemView.AnyKeyPressed
            if editable
            else QtWidgets.QAbstractItemView.NoEditTriggers
        )
        for row in range(self.cutting_table.rowCount()):
            for col in (0, 5):
                widget = self.cutting_table.cellWidget(row, col)
                if widget is not None:
                    widget.setEnabled(editable)

    def _update_geometry_visibility(self) -> None:
        tool_type = self.type_combo.currentData() if hasattr(self, "type_combo") else "flat_end_mill"
        spec = models.TOOL_TYPES.get(str(tool_type), models.TOOL_TYPES["flat_end_mill"])
        fields = set(spec.get("fields", []))
        for key, (label, widget) in self._geo_rows.items():
            visible = key in fields
            label.setVisible(visible)
            widget.setVisible(visible)
        # Esférica: raio de canto travado em D/2; os demais seguem o estado editável.
        radius_widget = self._geo_widgets.get("corner_radius")
        if radius_widget is not None:
            radius_widget.setEnabled(self._editable and not spec.get("ball"))
        hints = {
            "flat_end_mill": "Fresa cilíndrica com fundo plano. O pescoço é opcional; deixe o diâmetro em 0 se não houver.",
            "ball_end_mill": "Fresa esférica: o raio de canto é sempre metade do diâmetro.",
            "bull_nose_end_mill": "Fresa de canto arredondado: o raio deve ser maior que zero e no máximo metade do diâmetro.",
            "chamfer_mill": "Fresa de chanfro: o ângulo é o ângulo incluído da ponta (ex.: 90°).",
            "drill": "Broca: o ângulo da ponta padrão é 118°. O comprimento de corte não pode passar do total.",
            "tap": "Macho: informe o passo da rosca; o avanço é calculado por rotação.",
            "thread_mill": "Fresa para rosca: informe o passo da rosca e o diâmetro da fresa.",
        }
        self.geometry_hint.setText(hints.get(str(tool_type), ""))
        if spec.get("ball"):
            diameter = self._geo_widgets["diameter"].value()  # type: ignore[attr-defined]
            self._set_spin_value(self._geo_widgets["corner_radius"], diameter / 2.0)

    @staticmethod
    def _set_spin_value(widget: QtWidgets.QWidget, value: float) -> None:
        widget.blockSignals(True)
        widget.setValue(value)  # type: ignore[attr-defined]
        widget.blockSignals(False)


    # ============================================================ seleção múltipla
    def _checked_existing_ids(self) -> list[str]:
        """Ids marcados que ainda existem, na ordem do catálogo."""
        return [t["id"] for t in self._catalog.all_tools() if t["id"] in self._checked_ids]

    def _set_checked_ids(self, ids: Any) -> None:
        valid = {t["id"] for t in self._catalog.all_tools()}
        self._checked_ids = {str(i) for i in ids if str(i) in valid}
        self._building_table = True
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is None:
                continue
            item.setCheckState(QtCore.Qt.Checked if item.data(QtCore.Qt.UserRole) in self._checked_ids else QtCore.Qt.Unchecked)
        self.table.blockSignals(False)
        self._building_table = False
        self._refresh_check_widgets()
        self._update_buttons()
        self._update_count_label()

    def _update_count_label(self) -> None:
        try:
            total = len(self._catalog.all_tools())
            shown = len(self._visible_ids)
            self.count_label.setText(
                (f"{shown} de {total} ferramentas" if shown != total else f"{total} ferramentas")
                + (f"  ·  {len(self._checked_ids)} marcada(s)" if self._checked_ids else "")
            )
        except Exception:
            pass

    def _refresh_check_widgets(self) -> None:
        if not hasattr(self, "select_all_check"):
            return
        visible_checked = [i for i in self._visible_ids if i in self._checked_ids]
        all_checked = bool(self._visible_ids) and len(visible_checked) == len(self._visible_ids)
        self._toggling_checks = True
        self.select_all_check.blockSignals(True)
        self.select_all_check.setChecked(all_checked)
        self.select_all_check.setEnabled(bool(self._visible_ids))
        self.select_all_check.blockSignals(False)
        self._toggling_checks = False
        self.clear_checks_btn.setEnabled(bool(self._checked_ids))

    def _on_item_changed(self, item: Any) -> None:
        if self._building_table or item is None or item.column() != 0:
            return
        tool_id = item.data(QtCore.Qt.UserRole)
        if not tool_id:
            return
        if item.checkState() == QtCore.Qt.Checked:
            self._checked_ids.add(str(tool_id))
        else:
            self._checked_ids.discard(str(tool_id))
        self._refresh_check_widgets()
        self._update_buttons()
        self._update_count_label()

    def _on_toggle_all_visible(self, checked: bool) -> None:
        if self._toggling_checks:
            return
        self._building_table = True
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is None:
                continue
            tool_id = str(item.data(QtCore.Qt.UserRole))
            item.setCheckState(QtCore.Qt.Checked if checked else QtCore.Qt.Unchecked)
            if checked:
                self._checked_ids.add(tool_id)
            else:
                self._checked_ids.discard(tool_id)
        self.table.blockSignals(False)
        self._building_table = False
        self._refresh_check_widgets()
        self._update_buttons()
        self._update_count_label()

    def _clear_checks(self) -> None:
        self._set_checked_ids([])

    def _update_buttons(self) -> None:
        has_selection = bool(self._current_id) and not self._is_new
        checked = self._checked_existing_ids()
        checked_deletable = [i for i in checked if not self._catalog.is_builtin(i)]
        is_builtin = has_selection and self._catalog.is_builtin(str(self._current_id or ""))
        self.duplicate_btn.setEnabled(bool(checked) or has_selection or self._is_new)
        self.duplicate_btn.setToolTip(
            f"Duplicar as {len(checked)} ferramentas marcadas" if checked else "Criar uma cópia editável na minha biblioteca"
        )
        if checked:
            self.delete_btn.setEnabled(bool(checked_deletable))
            self.delete_btn.setToolTip(
                f"Excluir {len(checked_deletable)} ferramenta(s) marcada(s) da minha biblioteca" if checked_deletable
                else "As ferramentas marcadas são padrão e não podem ser excluídas; edite ou duplique."
            )
        else:
            self.delete_btn.setEnabled(has_selection and self._editable and not is_builtin)
            self.delete_btn.setToolTip(
                "Ferramentas padrão não podem ser excluídas; edite ou duplique." if is_builtin
                else "Excluir da minha biblioteca (se for uma versão de uma ferramenta padrão, restaura a padrão)"
            )
        self.save_btn.setEnabled(self._editable and (self._dirty or self._is_new))
        doc_ok = self._document_available()
        self.insert_btn.setEnabled(bool(checked) and doc_ok)
        self.insert_btn.setText(f"Inserir no documento ({len(checked)})" if checked else "Inserir no documento")
        if not doc_ok:
            self.insert_btn.setToolTip("Abra um documento no FreeCAD e marque as ferramentas para inserir")
        elif not checked:
            self.insert_btn.setToolTip("Marque as ferramentas na primeira coluna (Nº) para inserir no documento")
        else:
            self.insert_btn.setToolTip("Inserir as ferramentas marcadas no trabalho CAM do documento aberto")
        if hasattr(self, "clear_checks_btn"):
            self.clear_checks_btn.setEnabled(bool(self._checked_ids))

    def _document_available(self) -> bool:
        if self._gui is None:
            return False
        try:
            import FreeCAD as App  # type: ignore

            return App.ActiveDocument is not None
        except Exception:
            return False

    # ============================================================ edição
    def _on_text_edited(self, *_args: Any) -> None:
        self._mark_dirty()

    def _on_plain_changed(self) -> None:
        self._mark_dirty()

    def _on_any_changed(self, *_args: Any) -> None:
        self._mark_dirty()

    def _on_diameter_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        tool_type = self.type_combo.currentData()
        spec = models.TOOL_TYPES.get(str(tool_type), {})
        if spec.get("ball"):
            diameter = self._geo_widgets["diameter"].value()  # type: ignore[attr-defined]
            self._set_spin_value(self._geo_widgets["corner_radius"], diameter / 2.0)
        self._mark_dirty()

    def _on_type_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        spec = models.TOOL_TYPES.get(str(self.type_combo.currentData()), {})
        if spec.get("ball"):
            diameter = self._geo_widgets["diameter"].value()  # type: ignore[attr-defined]
            self._set_spin_value(self._geo_widgets["corner_radius"], diameter / 2.0)
        self._update_geometry_visibility()
        self._mark_dirty()

    def _on_cutting_item_changed(self, *_args: Any) -> None:
        self._mark_dirty()

    def _mark_dirty(self) -> None:
        if self._loading or not self._editable:
            return
        if self._is_new:
            self._dirty = True
        else:
            self._dirty = True
        self._update_header()
        self.warning_label.setVisible(False)
        self.preview.set_tool(self._collect_form())
        self.save_btn.setEnabled(True)
        self.insert_btn.setEnabled(False)

    # ============================================================ dados de corte
    def _populate_cutting_table(self, rows: list[dict[str, Any]]) -> None:
        self.cutting_table.blockSignals(True)
        self.cutting_table.setRowCount(0)
        for row_data in rows or []:
            self._append_cutting_row(row_data)
        self.cutting_table.blockSignals(False)
        self._set_cutting_table_editable(self._editable)

    def _append_cutting_row(self, row_data: dict[str, Any] | None = None) -> None:
        row = self.cutting_table.rowCount()
        self.cutting_table.insertRow(row)
        data = row_data or copy.deepcopy(models.DEFAULT_CUTTING_ROW)

        material_combo = QtWidgets.QComboBox()
        for key, label in models.MATERIALS.items():
            material_combo.addItem(label, key)
        index = material_combo.findData(data.get("material", "aluminium_6061"))
        material_combo.setCurrentIndex(max(0, index))
        material_combo.currentIndexChanged.connect(self._on_any_changed)
        style_combo(material_combo)
        self.cutting_table.setCellWidget(row, 0, material_combo)

        rpm = QtWidgets.QTableWidgetItem(str(int(data.get("rpm", 0))))
        rpm.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.cutting_table.setItem(row, 1, rpm)

        for col, key, decimals in ((2, "feed_per_tooth", 3), (3, "stepdown", 2), (4, "stepover", 2)):
            item = QtWidgets.QTableWidgetItem(f"{float(data.get(key, 0.0)):.{decimals}f}")
            item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            self.cutting_table.setItem(row, col, item)

        coolant_combo = QtWidgets.QComboBox()
        for key, label in models.COOLANTS.items():
            coolant_combo.addItem(label, key)
        index = coolant_combo.findData(data.get("coolant", "flood"))
        coolant_combo.setCurrentIndex(max(0, index))
        coolant_combo.currentIndexChanged.connect(self._on_any_changed)
        style_combo(coolant_combo)
        self.cutting_table.setCellWidget(row, 5, coolant_combo)

    def _on_add_cutting_row(self) -> None:
        if not self._editable:
            return
        self.cutting_table.blockSignals(True)
        self._append_cutting_row(None)
        row = self.cutting_table.rowCount() - 1
        self.cutting_table.blockSignals(False)
        self._set_cutting_table_editable(True)
        self.cutting_table.selectRow(row)
        self._mark_dirty()

    def _on_remove_cutting_row(self) -> None:
        if not self._editable:
            return
        row = self.cutting_table.currentRow()
        if row < 0:
            row = self.cutting_table.rowCount() - 1
        if row < 0:
            return
        self.cutting_table.blockSignals(True)
        self.cutting_table.removeRow(row)
        self.cutting_table.blockSignals(False)
        self._mark_dirty()

    # ============================================================ coleta
    def _collect_form(self) -> dict[str, Any]:
        """Monta o dicionário da ferramenta a partir do formulário."""
        base = copy.deepcopy(self._draft) if self._draft else models.empty_tool()
        tool_type = str(self.type_combo.currentData() or "flat_end_mill")
        spec = models.TOOL_TYPES.get(tool_type, {})

        def geo(key: str, default: float) -> float:
            widget = self._geo_widgets.get(key)
            try:
                return float(widget.value())  # type: ignore[attr-defined]
            except Exception:
                return default

        data: dict[str, Any] = {
            "id": base.get("id", ""),
            "name": self.name_edit.text().strip(),
            "number": int(self.number_spin.value()),
            "type": tool_type,
            "vendor": self.vendor_edit.text().strip(),
            "product_code": self.code_edit.text().strip(),
            "description": self.description_edit.toPlainText().strip(),
            "notes": self.notes_edit.toPlainText().strip(),
            "favorite": bool(self.favorite_check.isChecked()),
            "diameter": geo("diameter", 0.0),
            "corner_radius": geo("corner_radius", 0.0),
            "flute_length": geo("flute_length", 0.0),
            "overall_length": geo("overall_length", 0.0),
            "shank_diameter": geo("shank_diameter", 0.0),
            "flutes": int(self.flutes_widget.value()),
            "tip_angle": geo("tip_angle", 90.0),
            "neck_diameter": geo("neck_diameter", 0.0),
            "neck_length": geo("neck_length", 0.0),
            "pitch": geo("pitch", 1.0),
            "holder": {
                "name": self.holder_name_edit.text().strip(),
                "diameter": float(self.holder_diameter_spin.value()),
                "length": float(self.holder_length_spin.value()),
                "gauge_length": float(self.gauge_length_spin.value()),
            },
            "cutting_data": self._collect_cutting_rows(),
        }
        if spec.get("ball"):
            data["corner_radius"] = data["diameter"] / 2.0
        if "corner_radius" not in spec.get("fields", []):
            data["corner_radius"] = 0.0
        try:
            return models.normalize_tool(data)
        except models.ToolValidationError:
            return data

    def _collect_cutting_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for row in range(self.cutting_table.rowCount()):
            material_combo = self.cutting_table.cellWidget(row, 0)
            coolant_combo = self.cutting_table.cellWidget(row, 5)
            if material_combo is None:
                continue
            material = str(material_combo.currentData())

            def number(col: int, default: float = 0.0) -> float:
                item = self.cutting_table.item(row, col)
                if item is None:
                    return default
                text = item.text().strip().replace(",", ".")
                try:
                    return float(text)
                except ValueError:
                    return default

            rows.append(
                {
                    "material": material,
                    "rpm": int(round(number(1))),
                    "feed_per_tooth": number(2),
                    "stepdown": number(3),
                    "stepover": number(4),
                    "coolant": str(coolant_combo.currentData()) if coolant_combo is not None else "off",
                }
            )
        return rows

    # ============================================================ salvar
    def _confirm_leave(self) -> bool:
        if not self._dirty or not self._editable:
            return True
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("Alterações não salvas")
        box.setIcon(QtWidgets.QMessageBox.Question)
        box.setText("Salvar as alterações desta ferramenta antes de continuar?")
        save_btn = box.addButton("Salvar", QtWidgets.QMessageBox.AcceptRole)
        discard_btn = box.addButton("Descartar", QtWidgets.QMessageBox.DestructiveRole)
        cancel_btn = box.addButton("Cancelar", QtWidgets.QMessageBox.RejectRole)
        box.setDefaultButton(save_btn)
        box.exec_()
        clicked = box.clickedButton()
        if clicked is save_btn:
            return self._save()
        if clicked is discard_btn:
            self._dirty = False
            return True
        _ = cancel_btn
        return False

    def _save(self) -> bool:
        if not self._editable:
            return False
        tool = self._collect_form()
        try:
            if self._is_new:
                saved = self._catalog.add(tool)
            else:
                saved = self._catalog.update(self._current_id or "", tool)
        except models.ToolValidationError as exc:
            QtWidgets.QMessageBox.warning(
                self, "Não foi possível salvar",
                "Corrija os pontos abaixo:\n\n" + "\n".join(f"• {msg}" for msg in exc.errors),
            )
            return False
        except (LibraryError, PermissionError, OSError) as exc:
            QtWidgets.QMessageBox.warning(self, "Não foi possível salvar", str(exc))
            return False

        self._loading = True
        self._current_id = saved["id"]
        self._is_new = False
        self._dirty = False
        self._draft = copy.deepcopy(saved)
        self._reset_form_fields(saved)
        self._loading = False
        self._set_editable(True)
        self._refresh_categories()
        self._refresh_table(select_id=saved["id"])
        self._update_header()
        self._update_warnings()
        self._set_status(f'Ferramenta "{saved["name"]}" salva na minha biblioteca.', "info")
        self._update_buttons()
        return True

    def _on_new(self) -> None:
        if not self._confirm_leave():
            return
        tool = self._catalog.blank_tool("flat_end_mill")
        self._clear_selection_silently()
        self._draft = copy.deepcopy(tool)
        self._current_id = None
        self._load_state(tool, editable=True, is_new=True)

    def _on_duplicate(self) -> None:
        checked = self._checked_existing_ids()
        if checked:
            if not self._confirm_leave():
                return
            created = []
            try:
                for tool_id in checked:
                    created.append(self._catalog.duplicate(tool_id))
            except Exception as exc:
                QtWidgets.QMessageBox.warning(self, "Não foi possível duplicar", str(exc))
                return
            self._refresh_categories()
            self._set_checked_ids([])
            self._refresh_table(select_id=created[-1]["id"] if created else None)
            self._set_status(f"{len(created)} cópia(s) criada(s) na minha biblioteca a partir das ferramentas marcadas.", "info")
            return
        if not self._current_id or self._is_new:
            return
        if not self._confirm_leave():
            return
        try:
            copy_tool = self._catalog.duplicate(self._current_id)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Não foi possível duplicar", str(exc))
            return
        self._dirty = False
        self._refresh_categories()
        self._load_state(copy_tool, editable=True, is_new=False)
        if self._active_category() != "all" and not self._tool_matches_filter(copy_tool):
            self.category_list.blockSignals(True)
            self.category_list.setCurrentRow(0)
            self.category_list.blockSignals(False)
        self._refresh_table(select_id=copy_tool["id"])
        self._set_status(f'Cópia "{copy_tool["name"]}" criada na minha biblioteca. Edite e salve.', "info")

    def _tool_matches_filter(self, tool: dict[str, Any]) -> bool:
        return tool["id"] in [t["id"] for t in self._catalog.filter(self._active_category(), self.search_edit.text())]

    def _on_delete(self) -> None:
        checked = self._checked_existing_ids()
        if checked:
            if not self._confirm_leave():
                return
            deletable = [i for i in checked if not self._catalog.is_builtin(i)]
            skipped = [i for i in checked if self._catalog.is_builtin(i)]
            if not deletable:
                self._set_status("As ferramentas marcadas são da biblioteca padrão e não podem ser excluídas.", "warn")
                return
            names = [str((self._catalog.get(i) or {}).get("name", i)) for i in deletable]
            text = f"Excluir {len(deletable)} ferramenta(s) da minha biblioteca?\n\n" + "\n".join(f"• {n}" for n in names)
            if skipped:
                text += f"\n\n{len(skipped)} ferramenta(s) padrão marcada(s) serão mantidas."
            answer = QtWidgets.QMessageBox.question(
                self, "Excluir ferramentas", text,
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No,
            )
            if answer != QtWidgets.QMessageBox.Yes:
                return
            errors = []
            for tool_id in deletable:
                try:
                    self._catalog.delete(tool_id)
                    self._checked_ids.discard(tool_id)
                except Exception as exc:
                    errors.append(str(exc))
            self._dirty = False
            if self._current_id in deletable:
                self._current_id = None
                self._is_new = False
            self._refresh_categories()
            self._refresh_table(select_first=self._current_id is None)
            if errors:
                QtWidgets.QMessageBox.warning(self, "Algumas ferramentas não foram excluídas", "\n".join(errors))
            msg = f"{len(deletable) - len(errors)} ferramenta(s) excluída(s) da minha biblioteca."
            if skipped:
                msg += f" {len(skipped)} padrão(ões) mantida(s)."
            self._set_status(msg, "info" if not errors else "warn")
            return
        if not self._current_id or not self._editable or self._is_new:
            return
        tool = self._collect_form()
        text = f'Excluir "{tool.get("name", "")}" da minha biblioteca?'
        if self._dirty:
            text += "\n\nAs alterações não salvas desta ferramenta também serão descartadas."
        answer = QtWidgets.QMessageBox.question(
            self, "Excluir ferramenta", text,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if answer != QtWidgets.QMessageBox.Yes:
            return
        tool_id = self._current_id
        row = self._row_for_id(tool_id)
        try:
            self._catalog.delete(tool_id)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Não foi possível excluir", str(exc))
            return
        self._dirty = False
        self._current_id = None
        self._is_new = False
        self._refresh_categories()
        self._refresh_table(select_first=True)
        if self.table.rowCount() == 0:
            self._show_empty()
        self._set_status("Ferramenta excluída da minha biblioteca.", "info")
        _ = row

    # ============================================================ importar/exportar
    def _on_import(self) -> None:
        if not self._confirm_leave():
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Importar ferramentas", str(self._catalog.user_path.parent),
            "Ferramentas Fcam (*.fctools *.json);;Todos os arquivos (*)",
        )
        if not path:
            return
        try:
            imported = self._catalog.import_tools(path)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Não foi possível importar", str(exc))
            return
        self._dirty = False
        self._refresh_categories()
        self.category_list.blockSignals(True)
        self.category_list.setCurrentRow(0)
        self.category_list.blockSignals(False)
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        self._refresh_table(select_id=imported[0]["id"] if imported else None, select_first=not imported)
        QtWidgets.QMessageBox.information(
            self, "Importação concluída",
            f"{len(imported)} ferramenta(s) importada(s) para a minha biblioteca."
            + ("\nNomes e números em conflito foram ajustados." if imported else ""),
        )

    def _on_export(self) -> None:
        tools = [self._catalog.get(tool_id) for tool_id in self._visible_ids]
        tools = [t for t in tools if t is not None]
        if not tools:
            QtWidgets.QMessageBox.information(self, "Exportar", "Não há ferramentas visíveis para exportar.")
            return
        default_name = str(self._catalog.user_path.parent / "fcam_ferramentas.fctools")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Exportar ferramentas visíveis", default_name,
            "Ferramentas Fcam (*.fctools);;JSON (*.json)",
        )
        if not path:
            return
        try:
            count = self._catalog.export_tools(path, tools)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Não foi possível exportar", str(exc))
            return
        self._set_status(f"{count} ferramenta(s) exportada(s) para {path}.", "info")

    # ============================================================ documento
    def _on_insert_into_document(self) -> None:
        if not self._document_available():
            return
        checked = self._checked_existing_ids()
        if not checked:
            self._set_status("Marque as ferramentas na primeira coluna (Nº) para inserir no documento.", "warn")
            return
        if self._dirty or self._is_new:
            if not self._confirm_leave():
                return
        tools = [t for t in (self._catalog.get(i) for i in checked) if t is not None]
        if not tools:
            return
        inserted = []
        try:
            import FreeCAD as App  # type: ignore

            from . import document as camdoc

            doc = App.ActiveDocument
            job = camdoc.ensure_job(doc)
            for tool in tools:
                obj = camdoc.add_tool(doc, tool, job, source="Biblioteca")
                obj.Label = camdoc._unique_plain_label(doc, tool["name"])
                inserted.append(obj)
            doc.recompute()
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Não foi possível inserir", str(exc))
            return
        # Desmarca as ferramentas após inserir: evita inserir as mesmas de novo
        # no setup com um segundo clique e deixa o botão apagado/desabilitado.
        self._clear_checks()
        self._refresh_table()
        self._update_header()
        labels = ", ".join(o.Label for o in inserted)
        self._set_status(f"{len(inserted)} ferramenta(s) inserida(s) no documento: {labels}.", "info")
        self._update_buttons()

    def _on_open_library_folder(self) -> None:
        folder = self._catalog.user_path.parent
        try:
            folder.mkdir(parents=True, exist_ok=True)
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(folder)))
        except Exception:
            pass

    # ============================================================ fechar
    def reject(self) -> None:
        if self._confirm_leave():
            super().reject()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        if self._confirm_leave():
            event.accept()
        else:
            event.ignore()


def show_tool_manager(catalog: ToolCatalog | None = None, parent: Any | None = None) -> int:
    """Abre o gerenciador (usado pelos comandos da workbench)."""
    import FreeCADGui as Gui  # type: ignore

    if catalog is None:
        from .paths import user_library_path

        catalog = ToolCatalog(user_path=user_library_path())
    main_window = getattr(Gui, "getMainWindow", lambda: None)()
    dialog = ToolManagerDialog(catalog, parent=None, freecad_gui=Gui)
    return dialog.exec()


# Tema claro (fcam/theme.py) substitui as definições escuras acima em tempo de
# execução; os nomes são mantidos para os demais módulos e testes.
from .theme import (  # noqa: E402,F811
    FcamComboDelegate,
    app_style,
    apply_app_palette,
    apply_app_palette as apply_dark_palette,
    style_all_combos,
    style_combo,
)
