"""Remark 143: huge photos — the size is read from the header first, more than 500 megapixels is refused
(nothing decoded), and any format bigger than the working size is reduced right after decoding."""
from __future__ import annotations

import struct
import zlib

import numpy as np
import pytest
from PIL import Image

from core import image_io as IO
from core import processing as P


def _png_header_only(path, w, h):
    """A PNG that only claims its size: IHDR + a tiny IDAT + IEND (Pillow reads the size, nothing else)."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(b"\0" * 16)) + chunk(b"IEND", b""))
    return path


@pytest.mark.parametrize("w, h, mp", [(25000, 21000, 525), (40000, 30000, 1200)])   # 2nd: Pillow's own guard
def test_too_many_pixels_refused_from_the_header(tmp_path, w, h, mp):
    p = _png_header_only(tmp_path / "huge.png", w, h)
    with pytest.raises(P.ImageTooLargeError) as e:
        P.load_image(p, P.WORK_MAX_SIDE)
    assert e.value.args == ("huge.png", mp) and e.value.megapixels == mp
    assert isinstance(e.value, P.ImageLoadError)         # the batch drops it like a damaged file


def test_limit_and_pillow_guard():
    assert P.MAX_PIXELS == 500_000_000 and Image.MAX_IMAGE_PIXELS == P.MAX_PIXELS
    IO.check_pixels("ok.png", 25000, 20000)              # exactly 500 MP is allowed
    with pytest.raises(P.ImageTooLargeError):
        IO.check_pixels("big.png", 25000, 20001)


def _page(w, h, mode="RGB"):
    a = np.full((h, w, 3), 236, np.uint8)
    a[h // 3:h // 3 + max(4, h // 40), w // 5:4 * w // 5] = (30, 50, 150)       # one long stroke
    img = Image.fromarray(a, "RGB")
    return img.convert(mode) if mode != "RGB" else img


@pytest.mark.parametrize("ext, mode", [("png", "RGB"), ("tif", "RGB"), ("bmp", "RGB"), ("webp", "RGB"),
                                       ("png", "L"), ("png", "P"), ("tif", "CMYK")])
def test_every_format_comes_back_at_the_working_size(tmp_path, ext, mode):
    p = tmp_path / f"big.{ext}"
    _page(7000, 2100, mode).save(p, **({"lossless": True} if ext == "webp" else {}))
    img, _ = P.load_image(p, P.WORK_MAX_SIDE)
    assert img.size == (3200, 960) and P.source_size(img) == (7000, 2100) and img.mode in ("RGB", "RGBA")
    full, _ = P.load_image(p)
    assert full.size == (7000, 2100)
    a, b = P.prepare_photo(full, 300, p.name), P.prepare_photo(img, 300, p.name)
    assert (a.size, a.scale, a.work_dpi) == (b.size, b.scale, b.work_dpi)
    # a palette picture is dithered: the reduction averages the dots a little differently
    assert np.abs(a.rgb.astype(np.int16) - b.rgb.astype(np.int16)).mean() < (3.0 if mode == "P" else 1.0)


def test_sixteen_bit_png(tmp_path):
    a = np.full((2000, 6600, 3), 60000, np.uint16)
    a[900:960, 1000:5000] = (8000, 12000, 40000)
    p = tmp_path / "deep.png"
    import cv2
    cv2.imwrite(str(p), a)
    img, _ = P.load_image(p, P.WORK_MAX_SIDE)
    assert img.size == (3200, 970) and P.source_size(img) == (6600, 2000)
    assert abs(int(np.asarray(img)[10, 10, 0]) - 60000 // 257) <= 1


def test_transparent_png_has_no_dark_fringe(tmp_path):
    """Hidden pixels of a transparent PNG are often black: reducing must not mix them into the paper."""
    rgba = np.zeros((2100, 7000, 4), np.uint8)               # transparent black everywhere …
    rgba[:, ::2, :] = (250, 250, 250, 255)                   # … every other column white paper
    p = tmp_path / "cut.png"
    Image.fromarray(rgba, "RGBA").save(p)
    work = P.prepare_photo(P.load_image(p, P.WORK_MAX_SIDE)[0], 300, p.name)
    full = P.prepare_photo(P.load_image(p)[0], 300, p.name)
    assert work.rgb.min() > 240 and full.rgb.min() > 240


@pytest.mark.parametrize("orientation", [1, 6, 8])
def test_exif_turn_of_a_reduced_png(tmp_path, orientation):
    p = tmp_path / "turned.png"
    exif = Image.Exif()
    exif[0x0112] = orientation
    _page(7000, 2100).save(p, exif=exif)
    img, _ = P.load_image(p, P.WORK_MAX_SIDE)
    full, _ = P.load_image(p)
    assert P.source_size(img) == full.size
    assert img.size == ((960, 3200) if orientation in (6, 8) else (3200, 960))
    a, b = P.prepare_photo(full, 300, "t.png"), P.prepare_photo(img, 300, "t.png")
    assert a.size == b.size and np.abs(a.rgb.astype(np.int16) - b.rgb.astype(np.int16)).mean() < 1.0


# ------------------------------------------------------------------ remark 153: not enough memory
def test_r153_memory_error_of_opencv_is_too_large_not_damaged(tmp_path, monkeypatch):
    import cv2
    a = np.full((300, 400, 3), 50000, np.uint16)                # 16-bit: goes through OpenCV
    p = tmp_path / "deep.png"
    cv2.imwrite(str(p), a)

    def no_memory(*args, **kw):
        raise MemoryError()
    monkeypatch.setattr(IO.cv2, "imdecode", no_memory)
    with pytest.raises(P.ImageTooLargeError) as e:
        P.load_image(p, P.WORK_MAX_SIDE)
    assert e.value.args == ("deep.png", 1)                      # 0.12 MP is shown as 1 MP, never 0


def test_r153_memory_error_of_pillow_is_not_retried_with_opencv(tmp_path, monkeypatch):
    p = tmp_path / "big.png"
    _page(7000, 2100).save(p)                                   # RGB: reduced by Pillow
    calls = []

    def no_memory(self, *args, **kw):
        raise MemoryError()
    monkeypatch.setattr(Image.Image, "resize", no_memory)
    monkeypatch.setattr(IO.cv2, "imdecode", lambda *a, **k: calls.append(1))
    with pytest.raises(P.ImageTooLargeError) as e:
        P.load_image(p, P.WORK_MAX_SIDE)
    assert e.value.megapixels == 15 and calls == []              # 7000 × 2100 = 14.7 MP


def test_r153_ui_shows_the_too_large_text(tmp_path, monkeypatch):
    from tests.ui_helpers import current_dialog, fresh_app, pump
    import cv2
    p = tmp_path / "deep.png"
    cv2.imwrite(str(p), np.full((300, 400, 3), 50000, np.uint16))
    with fresh_app(tmp_path) as app:
        def no_memory(*args, **kw):
            raise MemoryError()
        monkeypatch.setattr(IO.cv2, "imdecode", no_memory)
        app.open_paths([p])
        assert pump(app, until=lambda: current_dialog() is not None, timeout=20)
        dlg = current_dialog()
        body = "".join(t for line in dlg.lines for t, _ in line)
        assert dlg.title == "Не удалось открыть файл"
        assert body == "Фото слишком большое (1 Мп). Уменьшите его или отсканируйте с меньшим разрешением."
        dlg.close()
