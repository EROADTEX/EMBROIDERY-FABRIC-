"""In-memory embroidery pattern.

Coordinates are Tajima units: 1 unit = 0.1 mm, +X to the right, +Y up.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Kind(Enum):
    STITCH = "stitch"
    JUMP = "jump"
    COLOR = "color"
    STOP = "stop"
    TRIM = "trim"
    SEQUIN = "sequin"
    NEEDLE = "needle"
    END = "end"


@dataclass
class Command:
    kind: Kind
    dx: int = 0
    dy: int = 0
    needle: int | None = None


@dataclass
class Pattern:
    name: str = "DESIGN"
    commands: list[Command] = field(default_factory=list)
    # RGB triplets from an extended DST ``TC:`` header, when the file has them.
    threads: list[tuple[int, int, int]] | None = None
    warnings: list[str] = field(default_factory=list)

    def stitch_bounds(self) -> tuple[int, int, int, int] | None:
        """Bounding box of needle-down endpoints, or None if nothing is sewn."""
        x = y = 0
        found = False
        minx = miny = maxx = maxy = 0
        for command in self.commands:
            x += command.dx
            y += command.dy
            if command.kind is not Kind.STITCH:
                continue
            if not found:
                minx = maxx = x
                miny = maxy = y
                found = True
            else:
                minx = min(minx, x)
                maxx = max(maxx, x)
                miny = min(miny, y)
                maxy = max(maxy, y)
        if not found:
            return None
        return minx, miny, maxx, maxy


class DesignError(Exception):
    """A design file or request the renderer cannot accept."""


def split_delta(kind: Kind, dx: int, dy: int, limit: int = 121) -> list[Command]:
    """Break a move into records whose components fit in ``limit`` units."""
    dx = int(dx)
    dy = int(dy)
    if dx == 0 and dy == 0:
        if kind in (Kind.JUMP, Kind.STITCH, Kind.TRIM, Kind.SEQUIN):
            return []
        return [Command(kind, 0, 0)]
    steps = max(1, _steps(dx, limit), _steps(dy, limit))
    pieces: list[Command] = []
    sx = sy = 0
    for index in range(steps):
        tx = int(round(dx * (index + 1) / steps))
        ty = int(round(dy * (index + 1) / steps))
        pieces.append(Command(kind, tx - sx, ty - sy))
        sx, sy = tx, ty
    return pieces


def _steps(delta: int, limit: int) -> int:
    magnitude = abs(int(delta))
    return max(1, (magnitude + limit - 1) // limit)
