"""Load a DST or DSB design from a path."""

from __future__ import annotations

import os

from embroidery_render.dsb import read_dsb
from embroidery_render.dst import read_dst
from embroidery_render.pattern import DesignError, Pattern


def load_design(path: str) -> Pattern:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".dst":
        return read_dst(path)
    if ext == ".dsb":
        return read_dsb(path)
    raise DesignError("目前只支持 DST 和 DSB 绣花文件。")
