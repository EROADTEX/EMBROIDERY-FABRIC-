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
    # True when this command's move is sewn and a color or needle change follows it.
    sew: bool = False


@dataclass
class Pattern:
    name: str = "DESIGN"
    commands: list[Command] = field(default_factory=list)
    # RGB triplets from an extended DST ``TC:`` header, when the file has them.
    threads: list[tuple[int, int, int]] | None = None
    warnings: list[str] = field(default_factory=list)

    def stitch_bounds(self) -> tuple[int, int, int, int] | None:
        """Bounding box of every sewn segment, including the start after a jump."""
        x = y = 0
        found = False
        minx = miny = maxx = maxy = 0
        for command in self.commands:
            start_x, start_y = x, y
            x += command.dx
            y += command.dy
            if not _is_sewn(command):
                continue
            for px, py in ((start_x, start_y), (x, y)):
                if not found:
                    minx = maxx = px
                    miny = maxy = py
                    found = True
                else:
                    minx = min(minx, px)
                    maxx = max(maxx, px)
                    miny = min(miny, py)
                    maxy = max(maxy, py)
        if not found:
            return None
        return minx, miny, maxx, maxy


def _is_sewn(command: Command) -> bool:
    if not (command.dx or command.dy):
        return False
    return command.kind is Kind.STITCH or command.sew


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
