"""Photoreal product-photo render of stitches on a described fabric.

Lighting is a soft overhead key from the upper left plus a cool fill.
Thread is shaded as a flattened, twisted cylinder. Output is PNG.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np
from PIL import Image

from embroidery_render.fabric import Fabric, parse_color_list, parse_fabric
from embroidery_render.load import load_design
from embroidery_render.pattern import DesignError, Kind, Pattern

# 40wt rayon sits about 0.4 mm across once it is laid into the cloth.
THREAD_RADIUS_MM = 0.20
DEFAULT_THREADS: tuple[tuple[int, int, int], ...] = (
    (28, 28, 30),
    (168, 36, 44),
    (196, 158, 78),
    (36, 96, 62),
    (24, 52, 102),
    (236, 232, 226),
    (40, 92, 168),
    (186, 92, 122),
)
_MATERIAL = {
    "cotton": "棉",
    "silk": "真丝",
    "viscose_linen": "黏胶亚麻",
    "linen": "亚麻",
    "wool": "羊毛",
    "polyester": "涤纶",
    "denim": "牛仔",
    "leather": "皮革",
}
_WEAVE = {
    "plain": "平纹",
    "twill": "斜纹",
    "satin": "缎纹",
    "denim": "牛仔斜纹",
    "knit": "针织",
    "basket": "帆布组织",
    "smooth": "光面",
}


@dataclass
class RenderInfo:
    width: int
    height: int
    stitches: int
    output: str
    fabric_text: str
    thread_text: str
    warnings: list[str]


def render_file(
    design_path: str,
    fabric_text: str,
    output_path: str,
    threads: str | list[tuple[int, int, int]] | None = None,
    size: int = 1400,
    seed: int = 1,
    ground: tuple[int, int, int] | None = None,
    finish: str = "satin",
) -> RenderInfo:
    pattern = load_design(design_path)
    return render_pattern(
        pattern,
        fabric_text,
        output_path,
        threads=threads,
        size=size,
        seed=seed,
        ground=ground,
        finish=finish,
    )


def render_pattern(
    pattern: Pattern,
    fabric_text: str,
    output_path: str,
    threads: str | list[tuple[int, int, int]] | None = None,
    size: int = 1400,
    seed: int = 1,
    ground: tuple[int, int, int] | None = None,
    finish: str = "satin",
) -> RenderInfo:
    if size < 128 or size > 2048:
        raise DesignError("输出图片长边请在 128 到 2048 像素之间。")
    if finish not in ("satin", "matte"):
        raise DesignError("线的光泽只能是 satin 或 matte。")
    fabric, described = parse_fabric(fabric_text)
    if ground is not None:
        fabric.color = tuple(int(channel) for channel in ground)
        fabric.color_name = "指定色"
        fabric.notes = [note for note in fabric.notes if "米白" not in note]
    override = _coerce_threads(threads)
    palette, thread_text = _palette(pattern, override, described)
    if finish == "matte":
        thread_text = "哑光线。" + thread_text
    image, stitch_count = _render(pattern, fabric, palette, size, seed, finish)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    _save_png(image, output_path)
    return RenderInfo(
        width=image.shape[1],
        height=image.shape[0],
        stitches=stitch_count,
        output=output_path,
        fabric_text=_describe_fabric(fabric),
        thread_text=thread_text,
        warnings=list(pattern.warnings) + list(fabric.notes),
    )


def _render(
    pattern: Pattern,
    fabric: Fabric,
    palette: list[np.ndarray],
    size: int,
    seed: int,
    finish: str = "satin",
) -> tuple[np.ndarray, int]:
    segments = _segments(pattern)
    origin_x, origin_y, px_per_mm, width, height = _frame(pattern, size)
    rng = np.random.default_rng(seed)
    cloth = _fabric_image(fabric, width, height, px_per_mm, origin_x, origin_y, rng)
    if not segments:
        return _finish(cloth, rng), 0
    _paint_threads(cloth, segments, palette, px_per_mm, origin_x, origin_y, finish)
    return _finish(cloth, rng), len(segments)


def _frame(pattern: Pattern, size: int) -> tuple[float, float, float, int, int]:
    bounds = pattern.stitch_bounds()
    if bounds is None:
        minx, miny, maxx, maxy = 0, 0, 800, 800
    else:
        minx, miny, maxx, maxy = bounds
    width_mm = max((maxx - minx) / 10.0, 12.0)
    height_mm = max((maxy - miny) / 10.0, 12.0)
    pad_x = max(width_mm * 0.2, 8.0)
    pad_y = max(height_mm * 0.2, 8.0)
    cloth_w = width_mm + pad_x * 2
    cloth_h = height_mm + pad_y * 2
    px_per_mm = size / max(cloth_w, cloth_h)
    width = max(32, int(round(cloth_w * px_per_mm)))
    height = max(32, int(round(cloth_h * px_per_mm)))
    origin_x = minx / 10.0 - pad_x
    origin_y = maxy / 10.0 + pad_y
    return origin_x, origin_y, px_per_mm, width, height


def _segments(pattern: Pattern) -> list[tuple[float, float, float, float, int]]:
    x = y = 0.0
    color = 0
    sewn: list[tuple[float, float, float, float, int]] = []
    for command in pattern.commands:
        nx = x + command.dx
        ny = y + command.dy
        if (command.kind is Kind.STITCH or command.sew) and (command.dx or command.dy):
            sewn.append((x, y, nx, ny, color))
        if command.kind in (Kind.COLOR, Kind.STOP):
            color += 1
        elif command.kind is Kind.NEEDLE and command.needle:
            color = max(0, int(command.needle) - 1)
        x, y = nx, ny
        if command.kind is Kind.END:
            break
    return sewn


def _fabric_image(fabric, width, height, px_per_mm, origin_x, origin_y, rng) -> np.ndarray:
    xs = origin_x + (np.arange(width, dtype=np.float32) + 0.5) / px_per_mm
    ys = origin_y - (np.arange(height, dtype=np.float32) + 0.5) / px_per_mm
    x_mm, y_mm = np.meshgrid(xs, ys)
    height_mm, albedo = _weave(x_mm, y_mm, fabric, px_per_mm, rng)
    blur = int(round(fabric.fuzz * 0.3 * px_per_mm))
    if blur > 0:
        height_mm = _box_blur(height_mm, min(blur, 8))
        if blur > 1:
            albedo = np.stack([_box_blur(albedo[:, :, channel], min(blur // 2, 4)) for channel in range(3)], axis=2)
    normal = _normals(height_mm, px_per_mm)
    return _light_cloth(albedo, normal, fabric, height, width)


def _weave(x_mm, y_mm, fabric: Fabric, px_per_mm: float, rng):
    """Round yarns. The top yarn covers the center of each float; the other shows in the crack."""
    grid_h, grid_w = x_mm.shape
    yarn = max(0.07, float(fabric.yarn_mm))
    irregular = float(fabric.irregularity)
    if irregular > 0.02:
        wobble_a = _value_noise(grid_h, grid_w, max(4.0, px_per_mm * 1.4), rng)
        wobble_b = _value_noise(grid_h, grid_w, max(4.0, px_per_mm * 1.1), rng)
        u = x_mm / yarn + irregular * 1.7 * (wobble_a - 0.5)
        v = y_mm / yarn + irregular * 1.7 * (wobble_b - 0.5)
    else:
        u = x_mm / yarn
        v = y_mm / yarn
    base = _srgb_to_linear(fabric.color)
    tone = 0.94 + 0.08 * _value_noise(grid_h, grid_w, 6.0, rng)
    fiber = 0.98 + 0.02 * _value_noise(grid_h, grid_w, 2.0, rng)
    if fabric.weave == "smooth":
        grain = _value_noise(grid_h, grid_w, max(3.0, px_per_mm * 0.35), rng)
        albedo = base * tone[:, :, None] * fiber[:, :, None]
        return (grain - 0.5) * 0.025, albedo
    if fabric.weave == "knit":
        row = np.floor(v)
        shifted = u + np.where(np.mod(row, 2) == 1, 0.5, 0.0)
        across = np.mod(shifted, 1.0) - 0.5
        along = np.mod(v, 1.0) - 0.5
        loops = np.sqrt(np.maximum(0.0, 0.2 - (across * across + (along * 0.8) ** 2)))
        albedo = base * (0.9 + 0.18 * loops)[:, :, None] * tone[:, :, None]
        return loops * yarn * 0.85, albedo

    warp = _yarn_profile(u)
    weft = _yarn_profile(v)
    iu = np.floor(u)
    iv = np.floor(v)
    if fabric.weave == "twill":
        warp_over = np.mod(iu - iv, 3) != 0
    elif fabric.weave == "denim":
        warp_over = np.mod(iu - iv, 4) != 0
    elif fabric.weave == "satin":
        warp_over = np.mod(iu + 2 * iv, 5) != 0
    elif fabric.weave == "basket":
        warp_over = np.mod(np.floor(u / 2) + np.floor(v / 2), 2) == 0
    else:
        warp_over = np.mod(iu + iv, 2) == 0
    top = np.where(warp_over, warp, weft)
    under = np.where(warp_over, weft, warp)
    if fabric.weave == "denim":
        warp_color = base
        weft_color = base * 0.35 + np.array([0.62, 0.64, 0.68], dtype=np.float32) * 0.65
        contrast = 0.7
    else:
        warp_color = base
        weft_color = base * np.array([1.03, 1.01, 0.98], dtype=np.float32)
        contrast = 0.34 if fabric.weave == "satin" else (0.82 if fabric.weave == "twill" else 0.58)
        if fabric.weave == "twill":
            weft_color = weft_color * 0.9
    top_color = np.where(warp_over[:, :, None], warp_color, weft_color)
    under_color = np.where(warp_over[:, :, None], weft_color, warp_color)
    # Coverage is the round top yarn, so the under color is only a crack, not a tile.
    cover = np.clip(top * 1.35, 0.0, 1.0)[:, :, None]
    albedo = (top_color * cover + under_color * (1.0 - cover)) * tone[:, :, None] * fiber[:, :, None]
    return (contrast * top + 0.16 * under) * yarn * 0.5, albedo


def _yarn_profile(t: np.ndarray) -> np.ndarray:
    frac = np.mod(t, 1.0) - 0.5
    return np.sqrt(np.maximum(0.25 - frac * frac, 0.0)) * 2.0


def _normals(height_mm: np.ndarray, px_per_mm: float) -> np.ndarray:
    grad_x = np.zeros_like(height_mm)
    grad_y = np.zeros_like(height_mm)
    grad_x[:, 1:-1] = (height_mm[:, 2:] - height_mm[:, :-2]) * (0.5 * px_per_mm)
    grad_y[1:-1, :] = (height_mm[2:, :] - height_mm[:-2, :]) * (0.5 * px_per_mm)
    nx = -grad_x * 0.7
    ny = -grad_y * 0.7
    nz = np.ones_like(height_mm)
    scale = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz)
    return np.stack((nx * scale, ny * scale, nz * scale), axis=2)


def _light_cloth(albedo, normal, fabric: Fabric, height: int, width: int) -> np.ndarray:
    key = _unit(-0.32, -0.36, 0.88)
    fill = _unit(0.5, 0.15, 0.7)
    view = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    half = _unit(*(key + view))
    ndotl = normal[:, :, 0] * key[0] + normal[:, :, 1] * key[1] + normal[:, :, 2] * key[2]
    ndotf = normal[:, :, 0] * fill[0] + normal[:, :, 1] * fill[1] + normal[:, :, 2] * fill[2]
    ndoth = normal[:, :, 0] * half[0] + normal[:, :, 1] * half[1] + normal[:, :, 2] * half[2]
    wrap = np.clip((ndotl + 0.58) / 1.58, 0.0, 1.0)
    sx = (np.linspace(0.0, 1.0, width, dtype=np.float32) - 0.32)[None, :]
    sy = (np.linspace(0.0, 1.0, height, dtype=np.float32) - 0.22)[:, None]
    softbox = np.exp(-(sx * sx / 0.15 + sy * sy / 0.085))
    power = 8.0 + (1.0 - float(fabric.roughness)) * 52.0
    specular = np.power(np.clip(ndoth, 0.0, 1.0), power) * float(fabric.sheen)
    specular += softbox * float(fabric.sheen) * np.power(np.clip(normal[:, :, 2], 0.0, 1.0), 5.0) * 0.65
    key_color = np.array([1.0, 0.985, 0.95], dtype=np.float32)
    fill_color = np.array([0.92, 0.95, 1.0], dtype=np.float32)
    diffuse = key_color * (0.22 + 0.76 * wrap)[:, :, None] + fill_color * (0.14 * np.clip(ndotf, 0.0, 1.0))[:, :, None]
    return albedo * diffuse + specular[:, :, None] * np.array([1.0, 0.985, 0.94], dtype=np.float32)


def _paint_threads(cloth, segments, palette, px_per_mm, origin_x, origin_y, finish: str = "satin") -> None:
    height, width, _ = cloth.shape
    thread_rgb = np.zeros_like(cloth)
    thread_a = np.zeros((height, width), dtype=np.float32)
    shadow = np.zeros((height, width), dtype=np.float32)
    radius = float(np.clip(THREAD_RADIUS_MM * px_per_mm, 1.15, 9.0))
    # Shadow falls down-right: the key light is up-left in image space.
    offset = radius * 0.72
    for x0, y0, x1, y1, color_index in segments:
        ax, ay = _to_px(x0, y0, origin_x, origin_y, px_per_mm)
        bx, by = _to_px(x1, y1, origin_x, origin_y, px_per_mm)
        _stamp(
            thread_rgb,
            thread_a,
            shadow,
            ax,
            ay,
            bx,
            by,
            radius,
            offset,
            palette[color_index % len(palette)],
            px_per_mm,
            finish,
        )
    # Matte cotton sits in the cloth. Satin thread throws a harder shadow.
    shadow_strength = 0.30 if finish == "matte" else 0.48
    cloth *= (1.0 - np.clip(shadow, 0.0, 1.0) * shadow_strength)[:, :, None]
    alpha = np.clip(thread_a, 0.0, 1.0)[:, :, None]
    cloth *= 1.0 - alpha
    cloth += thread_rgb * alpha


def _stamp(thread_rgb, thread_a, shadow, ax, ay, bx, by, radius, offset, color, px_per_mm, finish: str = "satin") -> None:
    height, width, _ = thread_rgb.shape
    pad = radius * 2.4 + 2.0
    min_x = int(np.floor(min(ax, bx) - pad))
    max_x = int(np.ceil(max(ax, bx) + pad))
    min_y = int(np.floor(min(ay, by) - pad))
    max_y = int(np.ceil(max(ay, by) + pad))
    min_x = max(0, min_x)
    min_y = max(0, min_y)
    max_x = min(width, max_x)
    max_y = min(height, max_y)
    if min_x >= max_x or min_y >= max_y:
        return
    xs = np.arange(min_x, max_x, dtype=np.float32)
    ys = np.arange(min_y, max_y, dtype=np.float32)
    dx = bx - ax
    dy = by - ay
    length = float(np.hypot(dx, dy))
    if length < 0.4:
        return
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    rel_x = xs[None, :] - ax
    rel_y = ys[:, None] - ay
    along = rel_x * ux + rel_y * uy
    clamped = np.clip(along, 0.0, length)
    off_x = rel_x - clamped * ux
    off_y = rel_y - clamped * uy
    dist = np.sqrt(off_x * off_x + off_y * off_y)
    signed = off_x * px + off_y * py
    edge = np.clip((radius + 0.45 - dist) / 1.25, 0.0, 1.0)
    alpha = edge * edge * (3.0 - 2.0 * edge)
    if float(alpha.max()) < 0.004:
        _stamp_shadow(shadow, ax, ay, ux, uy, length, offset, radius, min_x, max_x, min_y, max_y)
        return
    across = np.clip(dist / radius, 0.0, 1.0)
    inv = 1.0 / np.maximum(dist, 1e-4)
    horiz = np.minimum(across, 1.0)
    nx = off_x * inv * horiz
    ny = off_y * inv * horiz
    nz = np.sqrt(np.maximum(0.0, 1.0 - horiz * horiz)) * 0.78
    norm = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz)
    nx *= norm
    ny *= norm
    nz *= norm
    light = _unit(-0.34, -0.4, 0.85)
    view = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    half = _unit(*(light + view))
    ndotl = np.clip(nx * light[0] + ny * light[1] + nz * light[2], 0.0, 1.0)
    ndoth = np.clip(nx * half[0] + ny * half[1] + nz * half[2], 0.0, 1.0)
    along_mm = along / px_per_mm
    ply = np.sin(along_mm * 7.5)
    if finish == "matte":
        # Cotton matte thread: fibrous, flat, no satin streak.
        fiber = 0.90 + 0.10 * (0.5 + 0.5 * np.sin(along_mm * 17.0 + signed * 0.8))
        diffuse = (0.64 + 0.36 * ndotl)[:, :, None] * color * fiber[:, :, None]
        broad = np.exp(-(signed * signed) / (2.0 * (radius * 0.62) ** 2))
        specular = broad * ndotl * 0.03
    else:
        # Body stays a straight cylinder. The twist is only a narrow highlight.
        fiber = 0.97 + 0.03 * (0.5 + 0.5 * np.sin(along_mm * 22.0))
        diffuse = (0.2 + 0.84 * ndotl)[:, :, None] * color * fiber[:, :, None]
        drift = ply * radius * 0.1
        streak = np.exp(-((signed - drift) ** 2) / (2.0 * (radius * 0.15) ** 2))
        specular = streak * ndotl * 0.38 + np.power(ndoth, 36.0) * ndotl * 0.12
    lit = diffuse * np.array([1.0, 0.99, 0.96], dtype=np.float32) + specular[:, :, None] * np.array(
        [1.0, 0.985, 0.94], dtype=np.float32
    )
    region_a = thread_a[min_y:max_y, min_x:max_x]
    region_c = thread_rgb[min_y:max_y, min_x:max_x]
    out_a = region_a + alpha * (1.0 - region_a)
    safe = np.maximum(out_a, 1e-4)
    mixed = lit * alpha[:, :, None] + region_c * region_a[:, :, None] * (1.0 - alpha[:, :, None])
    thread_a[min_y:max_y, min_x:max_x] = out_a
    thread_rgb[min_y:max_y, min_x:max_x] = mixed / safe[:, :, None]
    _stamp_shadow(shadow, ax, ay, ux, uy, length, offset, radius, min_x, max_x, min_y, max_y)


def _stamp_shadow(shadow, ax, ay, ux, uy, length, offset, radius, min_x, max_x, min_y, max_y) -> None:
    xs = np.arange(min_x, max_x, dtype=np.float32)
    ys = np.arange(min_y, max_y, dtype=np.float32)
    rel_x = xs[None, :] - (ax + offset)
    rel_y = ys[:, None] - (ay + offset * 1.15)
    along = rel_x * ux + rel_y * uy
    clamped = np.clip(along, 0.0, length)
    off_x = rel_x - clamped * ux
    off_y = rel_y - clamped * uy
    dist = np.sqrt(off_x * off_x + off_y * off_y)
    soft = np.clip((radius * 1.35 + 0.8 - dist) / (radius * 0.95 + 1.4), 0.0, 1.0)
    soft = soft * soft * (3.0 - 2.0 * soft)
    region = shadow[min_y:max_y, min_x:max_x]
    np.maximum(region, soft * 0.9, out=region)


def _finish(image: np.ndarray, rng) -> np.ndarray:
    height, width, _ = image.shape
    yy = np.linspace(-1.0, 1.0, height, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :]
    image = image * (1.0 - 0.07 * (xx * xx + yy * yy))[:, :, None]
    image = image + rng.normal(0.0, 0.007, image.shape).astype(np.float32)
    return np.clip(image, 0.0, 1.0)


def _save_png(image: np.ndarray, path: str) -> None:
    srgb = np.power(np.clip(image, 0.0, 1.0), 1.0 / 2.2)
    raw = np.clip(srgb * 255.0 + 0.5, 0, 255).astype(np.uint8)
    Image.fromarray(raw, "RGB").save(path, format="PNG", optimize=True)


def _to_px(x_unit, y_unit, origin_x, origin_y, px_per_mm) -> tuple[float, float]:
    return ((x_unit / 10.0) - origin_x) * px_per_mm, (origin_y - (y_unit / 10.0)) * px_per_mm


def _value_noise(height: int, width: int, cell: float, rng) -> np.ndarray:
    cell = max(2.0, float(cell))
    grid_h = max(2, int(height / cell))
    grid_w = max(2, int(width / cell))
    grid = rng.random((grid_h + 1, grid_w + 1), dtype=np.float32)
    y = np.linspace(0.0, grid_h - 1, height, dtype=np.float32)
    x = np.linspace(0.0, grid_w - 1, width, dtype=np.float32)
    y0 = np.floor(y).astype(np.int32)
    x0 = np.floor(x).astype(np.int32)
    fy = (y - y0)[:, None]
    fx = (x - x0)[None, :]
    g00 = grid[y0[:, None], x0[None, :]]
    g10 = grid[y0[:, None] + 1, x0[None, :]]
    g01 = grid[y0[:, None], x0[None, :] + 1]
    g11 = grid[y0[:, None] + 1, x0[None, :] + 1]
    return g00 * (1 - fy) * (1 - fx) + g10 * fy * (1 - fx) + g01 * (1 - fy) * fx + g11 * fy * fx


def _box_blur(image: np.ndarray, radius: int) -> np.ndarray:
    if radius <= 0:
        return image
    padded = np.pad(image, ((radius, radius), (radius, radius)), mode="edge")
    integral = np.pad(np.cumsum(np.cumsum(padded, axis=0), axis=1), ((1, 0), (1, 0)))
    span = radius * 2 + 1
    total = integral[span:, span:] - integral[:-span, span:] - integral[span:, :-span] + integral[:-span, :-span]
    return (total / (span * span)).astype(np.float32)


def _srgb_to_linear(rgb: tuple[int, int, int]) -> np.ndarray:
    return np.power(np.array(rgb, dtype=np.float32) / 255.0, 2.2)


def _unit(x: float, y: float, z: float) -> np.ndarray:
    vector = np.array([x, y, z], dtype=np.float32)
    return vector / np.linalg.norm(vector)


def _coerce_threads(threads) -> list[tuple[int, int, int]] | None:
    if threads is None or threads == "":
        return None
    if isinstance(threads, str):
        parsed = parse_color_list(threads.replace("，", ","))
        if not parsed:
            raise DesignError("没有认出 --threads 里的颜色，例如 #A82434,#C6A15A 或 大红,金色。")
        return parsed
    return [tuple(color) for color in threads]


def _palette(pattern: Pattern, override, described) -> tuple[list[np.ndarray], str]:
    if override:
        chosen = override
        note = "绣线使用命令行指定的颜色，按缝制顺序循环。"
    elif described:
        chosen = described
        note = "绣线按描述里的顺序循环。"
    elif pattern.threads:
        chosen = pattern.threads
        note = "绣线使用花样文件头里的线色。"
    else:
        chosen = list(DEFAULT_THREADS)
        note = "花样没有线色，按默认色序循环：黑、红、金、绿、藏青、白。"
    return [_srgb_to_linear(color) for color in chosen], note


def _describe_fabric(fabric: Fabric) -> str:
    material = _MATERIAL.get(fabric.material, fabric.material)
    weave = _WEAVE.get(fabric.weave, fabric.weave)
    return f"{fabric.color_name}{material}，{weave}"
