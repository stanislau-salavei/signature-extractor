"""Remarks 166–167: the focus ring is never cut (cards draw it inside their bounds, any other ring is
pulled into the visible area of its parents); every expandable Settings card header is a Tab stop."""
import pytest
from PIL import Image, ImageDraw

from ui import focus as FM
from ui.widgets.base import FocusRingHook
from tests.ui_helpers import fresh_app, pump



PAPER, BLUE = (236, 232, 222), (30, 50, 150)


def _sheet(path):
    im = Image.new("RGB", (1200, 800), PAPER)
    ImageDraw.Draw(im).line([(200 + 60 * k, 380 + (60 if k % 2 else -60)) for k in range(12)], fill=BLUE, width=9)
    im.save(path, dpi=(300, 300))
    return path


@pytest.fixture(params=["1280x768", "1024x768"])
def app(tmp_path, request):
    with fresh_app(tmp_path, size=request.param) as a:
        a.photo = _sheet(tmp_path / "sheet.png")
        yield a


def _all_stops(app, limit=80):
    """Tab once round the screen; (stop, ring rect) of each stop that shows a ring."""
    km = app.kbd_focus
    km.reset()
    out, first = [], None
    for _ in range(limit):
        st = km.move(1)
        pump(app, 10)
        if st is None:
            break
        key = (id(st[0]), st[1])
        if first is None:
            first = key
        elif key == first:
            break
        if st[0].focus_ring:
            out.append((st, FM.ring_rect(*st) + (len(km._strips), FM.visible_area(st[0]))))
    return out


def _assert_rings_visible(app):
    stops = _all_stops(app)
    assert stops
    for (w, part), (x, y, fw, fh, _r, strips, (ax0, ay0, ax1, ay1)) in stops:
        e = FM.EXTENT
        assert x - e >= ax0 - 0.01 and y - e >= ay0 - 0.01, (type(w).__name__, part)
        assert x + fw + e <= ax1 + 0.01 and y + fh + e <= ay1 + 0.01, (type(w).__name__, part)
        if getattr(w, "focus_inside", False):          # a card: inside its own bounds, nothing outside
            assert x - e >= -0.01 and y - e >= -0.01 and x + fw + e <= w.lw + 0.01
            assert strips == 0
    return stops


def _open_cards(app):
    km = app.kbd_focus
    for (w, part), _ in _all_stops(app):
        if "Card" in type(w).__name__:
            opened = getattr(w, "is_open", getattr(w, "open", None))
            if opened is None:
                opened = bool(getattr(w, "body_h", 0))
            if not opened:
                km.focus((w, part))
                km.activate()
                pump(app, 20)


def _process(app):
    app.open_paths([app.photo])
    assert pump(app, until=lambda: app.page == "process" and app.job is not None and app.job.result is not None,
                timeout=20)
    pump(app, 200)


def test_r166_export_card_rings_are_inside_the_cards(app):
    _process(app)
    app.go_export()
    pump(app, 300)
    km = app.kbd_focus
    card = app.export_page.c_color
    km.focus((card, None))
    pump(app, 20)
    x, y, fw, fh, r = FM.ring_rect(card, None)
    assert (x - FM.EXTENT, y - FM.EXTENT, fw + 2 * FM.EXTENT) == (0, 0, card.lw) and r == 4.0
    assert FocusRingHook.widget is card and card.find_withtag(FM.RING_TAG) and not km._strips
    _assert_rings_visible(app)
    _open_cards(app)
    _assert_rings_visible(app)


def test_r166_screen2_and_import_rings_fully_visible(app):
    _assert_rings_visible(app)
    _process(app)
    _assert_rings_visible(app)
    _open_cards(app)
    _assert_rings_visible(app)


def test_r167_settings_every_expandable_card_is_a_stop_enter_toggles(app):
    app.open_settings()
    pump(app, 200)
    page = app.settings_page
    expandable = [c for _, cards in page.groups for c in cards if c.expandable]
    assert len(expandable) >= 5
    stops = [st[0] for st, _ in _all_stops(app)]
    for c in expandable:
        assert c in stops, c.title_fn()
    ys = [FM.layout_pos(c)[1] for c in stops if c in expandable]
    assert ys == sorted(ys)                                    # visual order
    km = app.kbd_focus
    for c in expandable:
        was = c.is_open
        km.focus((c, None))
        pump(app, 10)
        km.activate()
        pump(app, 20)
        assert c.is_open is (not was)
        assert FocusRingHook.widget is c and c.find_withtag(FM.RING_TAG) and not km._strips
        km.activate()
        pump(app, 20)
        assert c.is_open is was
    _assert_rings_visible(app)
    _open_cards(app)
    _assert_rings_visible(app)


def test_r166_help_rings_fully_visible(app):
    app.open_help()
    pump(app, 200)
    _assert_rings_visible(app)


def test_r166_ring_is_pulled_in_at_the_window_edge(app):
    """A control flush with the window edge: the ring moves in on that side only."""
    from ui.widgets.controls import Button
    b = Button(app.root, "OK", bg="bg")
    b.geom(0, 100, 80, 32)
    b.focusable = True
    pump(app, 10)
    x, y, fw, fh, _r = FM.ring_rect(b, None)
    assert x - FM.EXTENT == 0 and y == 0 and fh == 32 and x + fw == 80
    b.destroy()
