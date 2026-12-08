"""▲/▼ step arrows of the number fields (remarks 155, 156): the export page and Settings use the same steps."""

from __future__ import annotations

from typing import Callable

from core import export as ex
from ui.widgets.controls import Spin


def margin_spin(app, ok: Callable[[float], bool]) -> Spin:
    """Remark 155: «Поле рамки» — step 0,1 mm; ``ok`` = the value the field accepts (0…20, fits the size)."""
    return Spin(ex.MARGIN_STEP_MM, ok, ex.parse_number, lambda v: ex.format_plain_number(v, app.i18n.lang), digits=1)


def line_spin(app) -> Spin:
    """Remark 156: «Толщина DXF» / «Толщина SVG» — step 0,01 mm within 0,01…5 mm (as the fields accept)."""
    lo, hi = ex.DXF_LINE_RANGE
    return Spin(ex.LINE_STEP_MM, lambda v: lo <= v <= hi, ex.parse_number,
                lambda v: ex.format_plain_number(v, app.i18n.lang), digits=2)


def size_spin(app, ok: Callable[[float], bool], apply: bool = True) -> Spin:
    """Remarks 157 / 158: a width / height in mm — step 1 mm; ``ok`` = the field's own validation.
    In the size dialog (``apply`` = False) the arrows only change the field; «Сохранить» applies."""
    return Spin(ex.SIZE_STEP_MM, ok, ex.parse_number, lambda v: ex.format_plain_number(v, app.i18n.lang),
                digits=1, apply=apply, start=None if apply else 0.0)


def rgb_spin() -> Spin:
    """Remark 159: R / G / B of the custom colour dialog — step 1 within 0…255; the dialog follows live."""
    return Spin(1, lambda v: 0 <= v <= 255, _int_or_none, lambda v: str(int(v)), digits=0, apply=False, start=0.0)


def _int_or_none(text: str):
    t = (text or "").strip()
    return float(int(t)) if t.isdigit() else None
