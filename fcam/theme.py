"""Tema claro dos diálogos Fcam, inspirado na interface clara do Fusion.

O tema é aplicado por folha de estilo e paleta próprias de cada diálogo,
para não depender do tema global do FreeCAD. O popup dos combos usa um
delegado próprio que garante contraste também quando o FreeCAD está no
tema claro (regras globais de QComboBox::item não vazam para os nossos).
"""

from __future__ import annotations

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from .icons import icon_path

LIGHT_QSS = """
QDialog { background-color: #F3F5F8; }
QWidget { color: #1F2D3D; font-size: 13px; }
QLabel#Title { font-size: 21px; font-weight: 700; color: #14212F; }
QLabel#Subtitle { color: #62748A; font-size: 12px; }
QLabel#Section { color: #5E7187; font-size: 11px; font-weight: 700; }
QLabel#ToolHeader { font-size: 16px; font-weight: 700; color: #14212F; }
QLabel#ToolSubheader { color: #0B6FD6; font-size: 12px; font-weight: 600; }
QLabel#Muted { color: #62748A; font-size: 12px; }
QLabel#StatusInfo { color: #55677C; font-size: 12px; }
QLabel#StatusWarn { color: #A15C00; font-size: 12px; }
QLabel#StatusError { color: #C0273A; font-size: 12px; }
QGroupBox {
    background-color: #FFFFFF; border: 1px solid #D3DCE6; border-radius: 7px;
    margin-top: 11px; padding: 12px 10px 8px 10px; font-weight: 600; color: #3A4E64;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; color: #0B6FD6; }
QGroupBox QLabel { background-color: transparent; }
QCheckBox { color: #26384B; background-color: transparent; spacing: 7px; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit {
    background-color: #FFFFFF; border: 1px solid #C5D0DD; border-radius: 6px;
    padding: 5px 7px; min-height: 20px; color: #1F2D3D;
    selection-background-color: #0B84FF; selection-color: #FFFFFF;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {
    border: 1px solid #0B84FF;
}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled, QPlainTextEdit:disabled {
    color: #8796A8; background-color: #EEF2F6; border-color: #D9E1EA;
}
QComboBox::drop-down { border: none; width: 22px; }
QComboBox::down-arrow { image: url(__CHEVRON__); width: 10px; height: 10px; }
QComboBox QAbstractItemView {
    background-color: #FFFFFF; border: 1px solid #B8C6D6; color: #1F2D3D;
    selection-background-color: #D6EAFE; selection-color: #0D3057; outline: 0;
}
QComboBox QAbstractItemView:selected, QComboBox QAbstractItemView::item:selected {
    background-color: #D6EAFE; color: #0D3057;
}
QComboBox QAbstractItemView:alternate, QComboBox QAbstractItemView::item,
QComboBox QAbstractItemView::item:alternate {
    background-color: #FFFFFF; color: #1F2D3D;
}
QSpinBox, QDoubleSpinBox { padding-right: 20px; }
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-origin: border; subcontrol-position: top right; width: 18px;
    background-color: #EDF2F7; border-left: 1px solid #C5D0DD;
    border-top-right-radius: 5px; margin: 1px 1px 0 0;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: border; subcontrol-position: bottom right; width: 18px;
    background-color: #EDF2F7; border-left: 1px solid #C5D0DD;
    border-bottom-right-radius: 5px; margin: 0 1px 1px 0;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover { background-color: #DCEBFA; }
QSpinBox::up-button:disabled, QDoubleSpinBox::up-button:disabled,
QSpinBox::down-button:disabled, QDoubleSpinBox::down-button:disabled { background-color: #F1F4F8; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url(__CHEVRON_UP__); width: 8px; height: 8px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url(__CHEVRON__); width: 8px; height: 8px; }
QPushButton {
    background-color: #FFFFFF; border: 1px solid #C3CFDC; border-radius: 6px;
    padding: 6px 12px; min-height: 20px; color: #223447;
}
QPushButton:hover { background-color: #F2F7FD; border-color: #8FB3DA; }
QPushButton:pressed { background-color: #E3EEF9; }
QPushButton:disabled { color: #9AA8B8; background-color: #F2F5F8; border-color: #DCE3EB; }
QPushButton#Primary { background-color: #0B84FF; border-color: #0B84FF; font-weight: 600; color: #FFFFFF; }
QPushButton#Primary:hover { background-color: #2393FF; border-color: #2393FF; }
QPushButton#Primary:pressed { background-color: #0A72DE; }
QPushButton#Primary:disabled { background-color: #B9D9FB; border-color: #B9D9FB; color: #F7FBFF; }
QPushButton#Flat { background-color: transparent; border: none; color: #0B6FD6; padding: 4px 2px; text-align: left; }
QPushButton#Flat:hover { color: #095BB0; }
QTableWidget {
    background-color: #FFFFFF; alternate-background-color: #F7F9FC;
    border: 1px solid #D3DCE6; border-radius: 6px; gridline-color: transparent;
    selection-background-color: #D3E8FD; selection-color: #102A44; outline: 0;
}
QTableWidget::item { padding: 4px 6px; }
QTableWidget QComboBox { padding: 1px 3px; min-height: 18px; border-radius: 4px; font-size: 12px; }
QTableWidget QComboBox::drop-down { width: 16px; }
QTableWidget QComboBox::down-arrow { width: 9px; height: 9px; }
QHeaderView::section {
    background-color: #EEF2F7; color: #4E6177; border: none;
    border-bottom: 1px solid #D3DCE6; padding: 6px 8px; font-weight: 600; font-size: 11px;
}
QTableCornerButton::section { background-color: #EEF2F7; border: none; }
QListWidget {
    background-color: #FFFFFF; border: 1px solid #D3DCE6; border-radius: 8px;
    padding: 6px; outline: 0;
}
QListWidget::item { padding: 8px 10px; border-radius: 6px; color: #2B3E52; margin: 1px 0; }
QListWidget#FcamContoursList::item { padding: 0px 2px; }
QListWidget::item:selected { background-color: #D8EAFD; color: #0C3A66; }
QListWidget::item:hover:!selected { background-color: #EEF5FC; }
QTabWidget::pane {
    border: 1px solid #D3DCE6; border-radius: 6px; top: -1px; background-color: #FFFFFF;
}
QTabBar::tab {
    background: transparent; color: #5F7288; padding: 8px 11px;
    border-bottom: 2px solid transparent; font-weight: 600;
}
QTabBar::tab:selected { color: #0B5FB8; border-bottom: 2px solid #0B84FF; }
QTabBar::tab:hover:!selected { color: #22384F; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #B6C3D2; border-radius: 4px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #B6C3D2; border-radius: 4px; min-width: 24px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QToolTip { background-color: #FFFFFF; color: #1F2D3D; border: 1px solid #B8C6D6; padding: 4px; }
QToolButton#FcamUserDefaultButton { border: none; color: #62748A; font-size: 15px; font-weight: 700; padding: 0px; background: transparent; }
QToolButton#FcamUserDefaultButton:hover { color: #0B6FD6; background: #E7F1FC; border-radius: 3px; }
QToolButton#FcamUserDefaultButton[hasDefault="true"] { color: #0B6FD6; }
"""

_POPUP_QSS = """
QComboBox QAbstractItemView {
    background-color: #FFFFFF; color: #1F2D3D; border: 1px solid #B8C6D6;
    selection-background-color: #D6EAFE; selection-color: #0D3057;
    outline: 0; padding: 4px; alternate-background-color: #FFFFFF;
}
QComboBox QAbstractItemView:selected, QComboBox QAbstractItemView::item:selected {
    background-color: #D6EAFE; color: #0D3057;
}
QComboBox QAbstractItemView:alternate, QComboBox QAbstractItemView::item,
QComboBox QAbstractItemView::item:alternate {
    background-color: #FFFFFF; color: #1F2D3D;
}
QComboBox QAbstractItemView::item {
    padding: 5px 6px; min-height: 20px; background-color: #FFFFFF; color: #1F2D3D;
}
QComboBox::item { background-color: #FFFFFF; color: #1F2D3D; padding: 5px 6px; }
QComboBox::item:selected { background-color: #D6EAFE; color: #0D3057; }
QComboBox::item:alternate { background-color: #FFFFFF; }
QComboBox::item:checked { background-color: #FFFFFF; }
"""


def app_style() -> str:
    """Folha de estilo clara comum aos diálogos Fcam."""
    return (
        LIGHT_QSS.replace("__CHEVRON_UP__", icon_path("chevron_up").replace("\\", "/"))
        .replace("__CHEVRON__", icon_path("chevron_down").replace("\\", "/"))
    )


def apply_app_palette(widget: QtWidgets.QWidget) -> None:
    """Paleta clara do diálogo, independente do tema global do FreeCAD."""
    palette = widget.palette()
    colors = (
        (QtGui.QPalette.Window, "#F3F5F8"),
        (QtGui.QPalette.WindowText, "#1F2D3D"),
        (QtGui.QPalette.Base, "#FFFFFF"),
        (QtGui.QPalette.AlternateBase, "#F7F9FC"),
        (QtGui.QPalette.Text, "#1F2D3D"),
        (QtGui.QPalette.Button, "#FFFFFF"),
        (QtGui.QPalette.ButtonText, "#223447"),
        (QtGui.QPalette.Highlight, "#CFE6FF"),
        (QtGui.QPalette.HighlightedText, "#102A44"),
        (QtGui.QPalette.ToolTipBase, "#FFFFFF"),
        (QtGui.QPalette.ToolTipText, "#1F2D3D"),
        (QtGui.QPalette.PlaceholderText, "#8A9AAE"),
    )
    for role, color in colors:
        palette.setColor(role, QtGui.QColor(color))
    widget.setPalette(palette)
    _busy_until_loaded()
    try:
        install_readable_tooltips()
    except Exception:
        pass
    try:
        _schedule_double_click_select(widget)
    except Exception:
        pass


# Nome antigo mantido para não quebrar importações existentes.
apply_dark_palette = apply_app_palette


class FcamComboDelegate(QtWidgets.QStyledItemDelegate):
    """Delegado próprio do popup: pinta fundo e texto no tema claro do Fcam."""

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
        active = hovered or selected or current
        painter.fillRect(rect, QtGui.QColor("#D6EAFE") if active else QtGui.QColor("#FFFFFF"))
        if hovered or selected:
            painter.setPen(QtGui.QPen(QtGui.QColor("#8FC2F5"), 1.0))
            painter.drawLine(rect.topLeft(), rect.topRight())
            painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        text_color = "#0D3057" if active else ("#1F2D3D" if enabled else "#9AA8B8")
        painter.setPen(QtGui.QColor(text_color))
        font = QtGui.QFont(option.font)
        font.setPointSizeF(max(8.0, option.font.pointSizeF()))
        painter.setFont(font)
        left = rect.left() + 26
        if current:
            painter.setPen(QtGui.QPen(QtGui.QColor("#0B84FF"), 2.2))
            y = rect.center().y()
            x = rect.left() + 9
            painter.drawLine(QtCore.QPointF(x, y), QtCore.QPointF(x + 4, y + 4.5))
            painter.drawLine(QtCore.QPointF(x + 4, y + 4.5), QtCore.QPointF(x + 11, y - 4.5))
            painter.setPen(QtGui.QColor(text_color))
        raw = index.data(QtCore.Qt.DisplayRole)
        text = str(raw if raw is not None else "")
        text_rect = QtCore.QRect(left, rect.top(), max(10, rect.right() - left - 8), rect.height())
        elided = painter.fontMetrics().elidedText(text, QtCore.Qt.ElideRight, text_rect.width())
        painter.drawText(text_rect, QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, elided)
        painter.restore()

    def sizeHint(self, option: QtWidgets.QStyleOptionViewItem, index: QtCore.QModelIndex) -> QtCore.QSize:
        size = super().sizeHint(option, index)
        size.setHeight(max(28, size.height()))
        return size


def style_combo(combo: QtWidgets.QComboBox) -> None:
    """Garante popup claro e legível em qualquer tema do FreeCAD."""
    try:
        combo.setStyleSheet(_POPUP_QSS)
        view = combo.view()
        view.setStyleSheet(_POPUP_QSS)
        if not isinstance(view.itemDelegate(), FcamComboDelegate):
            delegate = FcamComboDelegate(combo)
            view.setItemDelegate(delegate)
            combo._fcam_delegate = delegate
        palette = view.palette()
        palette.setColor(QtGui.QPalette.Base, QtGui.QColor("#FFFFFF"))
        palette.setColor(QtGui.QPalette.Text, QtGui.QColor("#1F2D3D"))
        palette.setColor(QtGui.QPalette.Window, QtGui.QColor("#FFFFFF"))
        palette.setColor(QtGui.QPalette.WindowText, QtGui.QColor("#1F2D3D"))
        palette.setColor(QtGui.QPalette.Highlight, QtGui.QColor("#D6EAFE"))
        palette.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor("#0D3057"))
        view.setPalette(palette)
        view.viewport().setAutoFillBackground(True)
        container = combo.view().window()
        if container is not None and container is not view:
            container.setStyleSheet(_POPUP_QSS + "\nQFrame { background-color: #FFFFFF; border: 1px solid #B8C6D6; }")
            container_palette = container.palette()
            container_palette.setColor(QtGui.QPalette.Window, QtGui.QColor("#FFFFFF"))
            container_palette.setColor(QtGui.QPalette.Base, QtGui.QColor("#FFFFFF"))
            container.setPalette(container_palette)
    except Exception:
        pass


def style_all_combos(widget: QtWidgets.QWidget) -> None:
    for combo in widget.findChildren(QtWidgets.QComboBox):
        style_combo(combo)


_TOOLTIP_FILTER = None

_DBLCLICK_FILTER_NAME = "fcamDoubleClickSelect"


class _FcamDoubleClickSelectFilter(QtCore.QObject):
    """Duplo clique numa caixa de valor seleciona o número inteiro.

    O comportamento padrão do Qt seleciona só a "palavra" sob o cursor, então em
    "100,0 mm" o duplo clique pegava apenas o "0" depois da vírgula. O filtro é
    instalado só nos campos de valor dos diálogos Fcam (um filtro no aplicativo
    inteiro faria todo evento do FreeCAD passar por Python).
    """

    def eventFilter(self, obj, event):
        try:
            if event.type() != QtCore.QEvent.MouseButtonDblClick:
                return False
            parent = obj.parentWidget()
            target = parent if isinstance(parent, QtWidgets.QAbstractSpinBox) else obj
            if not obj.isEnabled() or obj.isReadOnly():
                return False
            obj.setFocus(QtCore.Qt.MouseFocusReason)
            # QAbstractSpinBox.selectAll() ignora prefixo/sufixo (" mm", "°").
            target.selectAll()
            return True
        except Exception:
            return False


_DBLCLICK_FILTER = None


def _remove_old_app_filter() -> None:
    # Versão anterior instalava o filtro no QApplication; remove após reload.
    app = QtWidgets.QApplication.instance()
    if app is None:
        return
    try:
        old = app.findChild(QtCore.QObject, _DBLCLICK_FILTER_NAME)
        if old is not None:
            app.removeEventFilter(old)
            old.setObjectName("")
            old.deleteLater()
    except Exception:
        pass


def install_double_click_select(root: QtWidgets.QWidget | None = None) -> None:
    """Instala o filtro de duplo clique nos campos de valor de ``root``."""
    global _DBLCLICK_FILTER
    _remove_old_app_filter()
    if root is None:
        return
    if _DBLCLICK_FILTER is None:
        _DBLCLICK_FILTER = _FcamDoubleClickSelectFilter()
    try:
        edits = [sb.lineEdit() for sb in root.findChildren(QtWidgets.QAbstractSpinBox)]
        edits += [le for le in root.findChildren(QtWidgets.QLineEdit) if le.validator() is not None]
    except Exception:
        return
    for le in edits:
        if le is None or le.property("fcamDblClick"):
            continue
        le.installEventFilter(_DBLCLICK_FILTER)
        le.setProperty("fcamDblClick", True)


def _busy_until_loaded() -> None:
    """Cursor de espera enquanto a janela Fcam é montada.

    Chamado no início da construção de toda janela Fcam (ao aplicar o tema);
    volta ao cursor normal quando o event loop retoma, isto é, quando a janela
    terminou de montar e vai aparecer.
    """
    app = QtWidgets.QApplication.instance()
    if app is None:
        return
    try:
        QtWidgets.QApplication.setOverrideCursor(QtGui.QCursor(QtCore.Qt.WaitCursor))
    except Exception:
        return
    try:
        if str(app.platformName()).lower() not in ("offscreen", "minimal"):
            # Deixa o sistema desenhar o cursor antes do trabalho pesado,
            # sem processar cliques/teclas do usuário no meio da montagem.
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(40, loop.quit)
            loop.exec(QtCore.QEventLoop.ExcludeUserInputEvents)
    except Exception:
        pass

    def restore() -> None:
        try:
            QtWidgets.QApplication.restoreOverrideCursor()
        except Exception:
            pass
    QtCore.QTimer.singleShot(0, restore)


def _schedule_double_click_select(root: QtWidgets.QWidget) -> None:
    # Roda depois que o diálogo terminou de montar os campos.
    def run() -> None:
        try:
            install_double_click_select(root)
        except Exception:
            pass
        try:
            install_tooltip_filter(root)
        except Exception:
            pass
    QtCore.QTimer.singleShot(0, run)


class _FcamTooltipFilter(QtCore.QObject):
    """Mostra tooltips próprios com contraste garantido (independem do tema do FreeCAD)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._label = None

    def _hide(self):
        if self._label is not None:
            try:
                self._label.hide()
                self._label.deleteLater()
            except Exception:
                pass
            self._label = None

    def _show(self, text, pos):
        self._hide()
        lbl = QtWidgets.QLabel()
        lbl.setWindowFlags(QtCore.Qt.ToolTip | QtCore.Qt.FramelessWindowHint)
        lbl.setAttribute(QtCore.Qt.WA_ShowWithoutActivating, True)
        lbl.setWordWrap(True)
        lbl.setMaximumWidth(420)
        lbl.setText(str(text))
        lbl.setStyleSheet(
            "QLabel { background-color:#FFFFFF; color:#1F2D3D; border:1px solid #B8C6D6;"
            " border-radius:4px; padding:6px 8px; font-size:12px; }"
        )
        lbl.adjustSize()
        try:
            lbl.move(int(pos.x()) + 12, int(pos.y()) + 16)
        except Exception:
            pass
        lbl.show()
        self._label = lbl

    def eventFilter(self, obj, event):
        try:
            et = event.type()
            if et == QtCore.QEvent.ToolTip:
                # QHelpEvent não traz o texto: ele vem do próprio widget (ou de um pai).
                text = ""
                w = obj
                for _ in range(3):
                    if w is None:
                        break
                    text = str(w.toolTip() or "") if hasattr(w, "toolTip") else ""
                    if text:
                        break
                    w = w.parentWidget() if hasattr(w, "parentWidget") else None
                if text:
                    try:
                        QtWidgets.QToolTip.hideText()
                    except Exception:
                        pass
                    self._show(text, event.globalPos())
                    return True
            elif et in (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.Wheel,
                        QtCore.QEvent.KeyPress, QtCore.QEvent.Leave, QtCore.QEvent.Hide):
                self._hide()
        except Exception:
            pass
        return False


_TOOLTIP_MARKER = "/* FCam readable tooltip */"
_TOOLTIP_QSS = (
    "\n" + _TOOLTIP_MARKER + "\n"
    "QToolTip { background-color: #FFFFFF; color: #1F2D3D; border: 1px solid #B8C6D6;"
    " padding: 5px 7px; opacity: 1; }\n"
)


def install_readable_tooltips() -> None:
    """Garante tooltips claros em toda a aplicação, mesmo com o tema escuro do FreeCAD."""
    global _TOOLTIP_FILTER
    app = QtWidgets.QApplication.instance()
    if app is None:
        return
    # O QToolTip nativo é uma janela top-level própria: a paleta/folha de estilo
    # do diálogo não chega nele. Aplicamos no QApplication (inclusive reaplicando
    # se o FreeCAD trocar o estilo global depois).
    try:
        pal = app.palette()
        pal.setColor(QtGui.QPalette.ToolTipBase, QtGui.QColor("#FFFFFF"))
        pal.setColor(QtGui.QPalette.ToolTipText, QtGui.QColor("#1F2D3D"))
        app.setPalette(pal)
    except Exception:
        pass
    try:
        sheet = str(app.styleSheet() or "")
        if _TOOLTIP_MARKER not in sheet:
            app.setStyleSheet(sheet + _TOOLTIP_QSS)
    except Exception:
        pass
    # Versões anteriores instalavam o filtro no QApplication: todo evento do
    # FreeCAD (inclusive do 3D) passava por Python. Agora ele vai só nos
    # widgets com tooltip dos diálogos Fcam (ver install_tooltip_filter).
    try:
        for obj in app.findChildren(QtCore.QObject):
            if type(obj).__name__ == "_FcamTooltipFilter":
                app.removeEventFilter(obj)
                obj.setParent(None)
    except Exception:
        pass
    if _TOOLTIP_FILTER is None:
        _TOOLTIP_FILTER = _FcamTooltipFilter()


def install_tooltip_filter(root: QtWidgets.QWidget | None) -> None:
    """Instala o tooltip legível nos widgets de ``root`` que têm tooltip."""
    if root is None:
        return
    install_readable_tooltips()
    flt = _TOOLTIP_FILTER
    if flt is None:
        return
    try:
        widgets = [root] + root.findChildren(QtWidgets.QWidget)
    except Exception:
        return
    for w in widgets:
        try:
            # Todos os widgets: tooltips definidos depois da montagem também ficam claros.
            if not w.property("fcamTooltip"):
                w.installEventFilter(flt)
                w.setProperty("fcamTooltip", True)
        except Exception:
            pass
