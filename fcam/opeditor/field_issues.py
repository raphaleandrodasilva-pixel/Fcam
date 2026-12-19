"""Destaque do campo apontado por erros/avisos de validação no editor de operação."""

from __future__ import annotations

from typing import Any

from .field_map import FIELD_WIDGETS

_STYLE = {
    "error": "border: 2px solid #D92D20; border-radius: 4px;",
    "warn": "border: 2px solid #F79009; border-radius: 4px;",
}
_SIGNALS = ("valueChanged", "currentIndexChanged", "toggled", "textChanged")


class FieldIssuesMixin:
    """Marca widgets (borda vermelha/âmbar + tooltip) a partir de IssueList.fields."""

    def _issue_widget(self, field: str) -> Any:
        field = str(field or "")
        if field.startswith("heights."):
            widgets = getattr(self, "_height_widgets", {}) or {}
            entry = widgets.get(field.split(".", 1)[1])
            return entry.get("offset") if isinstance(entry, dict) else None
        name = FIELD_WIDGETS.get(field)
        return getattr(self, name, None) if name else None

    def _clear_field_issues(self) -> None:
        for w, (style, tip) in list(getattr(self, "_field_issue_state", {}).items()):
            try:
                w.setStyleSheet(style)
                w.setToolTip(tip)
            except Exception:
                pass
        self._field_issue_state = {}

    def _clear_one_issue(self, widget: Any) -> None:
        state = getattr(self, "_field_issue_state", {})
        if widget in state:
            style, tip = state.pop(widget)
            try:
                widget.setStyleSheet(style)
                widget.setToolTip(tip)
            except Exception:
                pass

    def _mark_field(self, widget: Any, message: str, severity: str) -> None:
        state = self.__dict__.setdefault("_field_issue_state", {})
        if widget not in state:
            state[widget] = (widget.styleSheet(), widget.toolTip())
            connected = self.__dict__.setdefault("_field_issue_connected", set())
            if id(widget) not in connected:
                for sig in _SIGNALS:
                    signal = getattr(widget, sig, None)
                    if signal is not None:
                        try:
                            signal.connect(lambda *_a, _w=widget: self._clear_one_issue(_w))
                            break
                        except Exception:
                            continue
                connected.add(id(widget))
        base_tip = state[widget][1]
        prefix = "Erro" if severity == "error" else "Aviso"
        widget.setStyleSheet(_STYLE[severity])
        widget.setToolTip(f"{prefix}: {message}" + (f"\n\n{base_tip}" if base_tip else ""))

    def _show_field_issues(self, errors: Any = None, warnings: Any = None) -> Any:
        """Destaca os campos; abre a aba do primeiro problema. Devolve o primeiro widget marcado."""
        self._clear_field_issues()
        first = None
        for issues, severity in ((errors, "error"), (warnings, "warn")):
            if not issues:
                continue
            fields = list(getattr(issues, "fields", []) or [])
            for field, msg in zip(fields, list(issues)):
                widget = self._issue_widget(field)
                if widget is None:
                    continue
                self._mark_field(widget, str(msg), severity)
                if first is None:
                    first = widget
        tabs = getattr(self, "tabs", None)
        if first is not None and tabs is not None:
            for i in range(tabs.count()):
                page = tabs.widget(i)
                if page is not None and (page is first or page.isAncestorOf(first)):
                    tabs.setCurrentIndex(i)
                    break
            try:
                first.setFocus()
            except Exception:
                pass
        return first
