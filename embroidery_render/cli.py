"""Command line for the embroidery-on-fabric preview."""

from __future__ import annotations

import argparse
import os
import sys

from embroidery_render.pattern import DesignError
from embroidery_render.render import render_file


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="embroidery_render",
        description="把 DST 或 DSB 绣花花样渲染成缝在面料上的 PNG 效果图。",
    )
    parser.add_argument("design", help="绣花文件路径，支持 .dst 与 .dsb")
    parser.add_argument("fabric", help="面料描述，例如：米白色棉斜纹，细腻")
    parser.add_argument("-o", "--output", help="输出 PNG。默认和花样放在一起，文件名加 -on-fabric")
    parser.add_argument("--threads", help="绣线颜色，按缝制顺序，逗号分隔。例如 #2F6B45,#A82434,#C6A15A")
    parser.add_argument("--size", type=int, default=1400, help="图片长边像素，默认 1400，范围 128–2048")
    parser.add_argument("--seed", type=int, default=1, help="面料纹理的随机种子，同一数字得到同一张布")
    parser.add_argument("--finish", choices=("satin", "matte"), default="satin", help="线的光泽：satin 缎光，matte 哑光")
    parser.add_argument("--ground", help="面料底色，覆盖描述里的颜色。例如 #EEE9D6")
    if argv is not None and len(argv) == 0:
        parser.print_help()
        return 0
    args = parser.parse_args(argv)
    output = args.output or _default_output(args.design)
    try:
        info = render_file(
            args.design,
            args.fabric,
            output,
            threads=args.threads,
            size=args.size,
            seed=args.seed,
            ground=_parse_ground(args.ground),
            finish=args.finish,
        )
    except DesignError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"面料：{info.fabric_text}")
    print(info.thread_text)
    print(f"针迹：{info.stitches} 段")
    for warning in info.warnings:
        print(f"注意：{warning}")
    print(f"已写入 {info.output}（{info.width}×{info.height}）")
    return 0


def _parse_ground(text: str | None) -> tuple[int, int, int] | None:
    if not text:
        return None
    raw = text.strip()
    if raw.startswith("#"):
        raw = raw[1:]
    if len(raw) != 6:
        raise DesignError("底色请写成 #RRGGBB。")
    try:
        value = int(raw, 16)
    except ValueError as exc:
        raise DesignError("底色请写成 #RRGGBB。") from exc
    return (value >> 16) & 255, (value >> 8) & 255, value & 255


def _default_output(design: str) -> str:
    directory, filename = os.path.split(design)
    stem = os.path.splitext(filename)[0] or "preview"
    return os.path.join(directory or ".", f"{stem}-on-fabric.png")
