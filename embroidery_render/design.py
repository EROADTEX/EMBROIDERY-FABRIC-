"""A small original camellia used as the sample design."""

from __future__ import annotations

import math
import os

from embroidery_render.dsb import write_dsb
from embroidery_render.dst import write_dst
from embroidery_render.pattern import Command, Kind, Pattern, split_delta

# Satin spacing in 0.1 mm. About 0.25 mm is a normal machine satin density.
_SATIN = 2.5


def camellia_pattern() -> Pattern:
    blocks = [
        [_stem(), _leaf(-40, -145, 170, 60, math.radians(248)), _leaf(52, -160, 158, 54, math.radians(292))],
        _petals(0, 36, count=8, length=220, width=108, ring=28, phase=math.pi / 2),
        _petals(0, 36, count=6, length=146, width=68, ring=8, phase=math.pi / 2 + 0.28),
        [_center(0, 36)],
    ]
    # The center is its own color. Merge the two petal layers into one color.
    petals = blocks[1] + blocks[2]
    pattern = Pattern(name="CAMELLIA", commands=_commands([blocks[0], petals, blocks[3]]))
    return pattern


def write_samples(directory: str) -> tuple[str, str]:
    os.makedirs(directory, exist_ok=True)
    pattern = camellia_pattern()
    dst_path = os.path.join(directory, "flower.dst")
    dsb_path = os.path.join(directory, "flower.dsb")
    write_dst(pattern, dst_path)
    write_dsb(pattern, dsb_path)
    return dst_path, dsb_path


def _petals(cx: float, cy: float, count: int, length: float, width: float, ring: float, phase: float) -> list[list[tuple[float, float]]]:
    polylines = []
    for index in range(count):
        angle = phase + index * (2 * math.pi / count)
        ox = cx + math.cos(angle) * ring
        oy = cy + math.sin(angle) * ring
        polylines.append(_satin_ellipse(ox, oy, length, width, angle, _SATIN))
    return polylines


def _leaf(cx: float, cy: float, length: float, width: float, angle: float) -> list[tuple[float, float]]:
    return _satin_ellipse(cx, cy, length, width, angle, _SATIN)


def _stem() -> list[tuple[float, float]]:
    center = []
    for index in range(10):
        t = index / 9
        center.append((18 * math.sin(t * math.pi), -24 - t * 300))
    return _satin_column(center, width=28, spacing=2.6)


def _center(cx: float, cy: float) -> list[tuple[float, float]]:
    raw = []
    steps = 70
    turns = 5.2
    for index in range(steps):
        t = index / (steps - 1)
        angle = t * turns * 2 * math.pi
        radius = 6 + t * 58
        raw.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return _resample(raw, 4.2)


def _satin_ellipse(cx: float, cy: float, length: float, width: float, angle: float, spacing: float) -> list[tuple[float, float]]:
    count = max(2, int(round(length / spacing)))
    cosine, sine = math.cos(angle), math.sin(angle)
    px, py = -sine, cosine
    points = []
    for index in range(count + 1):
        t = 0.045 + 0.91 * (index / count)
        along = (t - 0.5) * length
        span = (t - 0.5) * 2
        half = (width / 2) * math.sqrt(max(0.0, 1 - span * span))
        side = 1.0 if index % 2 == 0 else -1.0
        across = side * half
        points.append((cx + along * cosine + across * px, cy + along * sine + across * py))
    return points


def _satin_column(centerline: list[tuple[float, float]], width: float, spacing: float) -> list[tuple[float, float]]:
    points = _resample(centerline, spacing)
    if len(points) < 2:
        return points
    sewn = []
    for index, (x, y) in enumerate(points):
        if index == 0:
            dx = points[1][0] - x
            dy = points[1][1] - y
        else:
            dx = x - points[index - 1][0]
            dy = y - points[index - 1][1]
        length = math.hypot(dx, dy) or 1.0
        px, py = -dy / length, dx / length
        side = 1.0 if index % 2 == 0 else -1.0
        sewn.append((x + side * width / 2 * px, y + side * width / 2 * py))
    return sewn


def _resample(points: list[tuple[float, float]], spacing: float) -> list[tuple[float, float]]:
    if len(points) < 2:
        return list(points)
    output = [points[0]]
    cursor = points[0]
    filled = 0.0
    for target in points[1:]:
        while True:
            dx = target[0] - cursor[0]
            dy = target[1] - cursor[1]
            dist = math.hypot(dx, dy)
            if dist < 1e-6:
                break
            if filled + dist < spacing:
                filled += dist
                cursor = target
                break
            need = spacing - filled
            step = need / dist
            cursor = (cursor[0] + dx * step, cursor[1] + dy * step)
            output.append(cursor)
            filled = 0.0
            if math.hypot(target[0] - cursor[0], target[1] - cursor[1]) < 1e-6:
                break
    end = points[-1]
    if math.hypot(output[-1][0] - end[0], output[-1][1] - end[1]) > spacing * 0.35:
        output.append(end)
    return output


def _commands(blocks: list[list[list[tuple[float, float]]]]) -> list[Command]:
    commands: list[Command] = []
    x = y = 0
    for block_index, polylines in enumerate(blocks):
        if block_index:
            commands.append(Command(Kind.COLOR, 0, 0))
        for polyline in polylines:
            if len(polyline) < 2:
                continue
            absolute = [(int(round(px)), int(round(py))) for px, py in polyline]
            x, y = _emit(commands, Kind.JUMP, absolute[0][0] - x, absolute[0][1] - y, x, y)
            for px, py in absolute[1:]:
                x, y = _emit(commands, Kind.STITCH, px - x, py - y, x, y)
    commands.append(Command(Kind.END, 0, 0))
    return commands


def _emit(commands: list[Command], kind: Kind, dx: int, dy: int, x: int, y: int) -> tuple[int, int]:
    for piece in split_delta(kind, dx, dy):
        commands.append(piece)
        x += piece.dx
        y += piece.dy
    return x, y
