"""Remark 196: «Показать журнал» / "Show log" is the last link of «О программе», under «Лицензии сторонних
компонентов», styled like the other links; it opens Explorer with this window's log (App.show_log_file).
The footer and the width stay; the processing-error window keeps its «Показать журнал» button (remark 151)."""
import pytest

from tests.ui_helpers import current_dialog, fresh_app, pump
from ui.dialogs.about import LINK_STEP, AboutDialog
from ui.widgets.controls import Button, Link


@pytest.fixture(scope="module", params=["ru", "en"])
def app(request, tmp_path_factory):
    with fresh_app(tmp_path_factory.mktemp("r196"), lang=request.param) as a:
        yield a


def test_r196_show_log_is_the_last_link_like_the_others(app, monkeypatch):
    calls = []
    monkeypatch.setattr(app, "show_log_file", lambda: calls.append(1) or True)
    dlg = AboutDialog(app)
    pump(app, 20)
    links = [w for w in dlg.widgets if isinstance(w, Link)]
    labels = [lk.label for lk in links]
    expect = "Показать журнал" if app.i18n.lang == "ru" else "Show log"
    assert labels[-1] == expect and labels[-2] == app.t("about.third_party")
    last, prev = links[-1], links[-2]
    assert abs((last.ly - prev.ly) - LINK_STEP) < 0.01 and last.lx == prev.lx           # next row, same column
    assert (last.px, last.color, last.weight) == (prev.px, prev.color, prev.weight)        # same link style
    assert dlg.width == 380
    assert [b.label for b in dlg.widgets if isinstance(b, Button)] == [app.t("settings.report_issue"), app.t("common.ok")]
    footer_top = dlg.py + 1 + dlg._body_h()
    assert last.ly + 18.2 + 16 <= footer_top                   # room under the last link, above the footer line
    last.command()
    assert calls == [1] and not dlg.closed                     # like the other links: the dialog stays
    dlg.close()
    while current_dialog() is not None:
        current_dialog().close()


def test_r196_error_window_keeps_its_show_log_button(app):
    app.show_error_dialog("Не удалось обработать фото", "Причина", show_log=True)
    pump(app, 20)
    dlg = current_dialog()
    assert [b.label for b in dlg.widgets if isinstance(b, Button)][0] == app.t("common.show_log")
    dlg.close()
