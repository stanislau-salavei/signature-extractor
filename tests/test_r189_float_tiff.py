"""Remark 189: a float TIFF with values 0…1 loads with its real tones (it loaded near-black).  Synthetic only."""
from __future__ import annotations

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from core import image_io as IO  # noqa: E402


def _float_tiff(tmp_path, arr, name="f.tif"):
    p = tmp_path / name
    assert cv2.imwrite(str(p), arr)
    return p


def test_r189_float_0_1_tiff_scaled_by_255(tmp_path):
    a = np.ones((60, 90, 3), np.float32)               # white paper …
    a[25:35, 10:80] = (0.1, 0.2, 0.5)                 # … with a dark blue (BGR) stroke
    img, _ = IO.load_image(_float_tiff(tmp_path, a))
    px = np.asarray(img)
    assert tuple(px[5, 5]) == (255, 255, 255)
    assert tuple(px[30, 40]) == (128, 51, 26)          # RGB of BGR (0.1, 0.2, 0.5) × 255, rounded


def test_r189_gray_float_and_out_of_range_values(tmp_path):
    g = np.full((40, 40), 0.5, np.float32)
    g[0, 0] = np.nan
    img, _ = IO.load_image(_float_tiff(tmp_path, g, "g.tif"))
    px = np.asarray(img)
    assert tuple(px[10, 10]) == (128, 128, 128) and tuple(px[0, 0]) == (0, 0, 0)
    # floats already on the 0…255 scale are clipped as before
    assert IO.to_uint8(np.array([[-3.0, 17.4, 300.0]], np.float32)).tolist() == [[3, 17, 255]]
    assert IO.to_uint8(np.array([[0, 65535]], np.uint16)).tolist() == [[0, 255]]
