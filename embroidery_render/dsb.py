"""Barudan / binary DSB reader and writer.

A DSB file keeps the 512-byte Tajima header, then 3-byte records stored as
control, Y, X. Bit 0x40 negates Y and bit 0x20 negates X. The low five bits
distinguish a stitch (0) from a jump (1). Needle changes use 0xE8–0xF7 and
the end record is 0xF8, matching the Barudan stream read by pyembroidery.

Some Chinese "binary Tajima" files set extra flag bits on that same layout:
bit 3 marks a color change and bit 1 marks a trim. Those are accepted too.
Other DSB dialects are not.
"""

from __future__ import annotations

from embroidery_render.dst import build_header, _pattern_from_header, _read_bytes, _split_header
from embroidery_render.pattern import Command, DesignError, Kind, Pattern

MAX_DELTA = 255


def read_dsb(path: str) -> Pattern:
    data = _read_bytes(path)
    header, body = _split_header(data)
    pattern = _pattern_from_header(header)
    pattern.commands = _decode_body(body, pattern)
    return pattern


def write_dsb(pattern: Pattern, path: str) -> None:
    payload = bytearray(build_header(pattern))
    for command in pattern.commands:
        # Color, needle and end opcodes reuse the sign bits, so a move has to
        # be a separate jump. Real files do the same.
        if command.kind in (Kind.COLOR, Kind.STOP, Kind.NEEDLE, Kind.END) and (command.dx or command.dy):
            payload += encode_record(Command(Kind.JUMP, command.dx, command.dy))
            command = Command(command.kind, 0, 0, needle=command.needle)
        payload += encode_record(command)
    with open(path, "wb") as handle:
        handle.write(payload)


def encode_record(command: Command) -> bytes:
    if command.kind is Kind.END:
        return bytes((0xF8, 0, 0))
    dx, dy = int(command.dx), int(command.dy)
    if abs(dx) > MAX_DELTA or abs(dy) > MAX_DELTA:
        raise DesignError("单段针迹超过 DSB 的 25.5 mm 上限。")
    control = 0
    y_mag = dy
    x_mag = dx
    if y_mag < 0:
        control |= 0x40
        y_mag = -y_mag
    if x_mag < 0:
        control |= 0x20
        x_mag = -x_mag
    if command.kind is Kind.STITCH:
        control |= 0x80
    elif command.kind in (Kind.JUMP, Kind.TRIM, Kind.SEQUIN):
        control |= 0x81
    elif command.kind is Kind.NEEDLE and command.needle:
        needle = min(15, max(1, int(command.needle)))
        return bytes((0xE8 + needle, y_mag & 0xFF, x_mag & 0xFF))
    elif command.kind in (Kind.COLOR, Kind.STOP, Kind.NEEDLE):
        return bytes((0xE8, y_mag & 0xFF, x_mag & 0xFF))
    return bytes((control & 0xFF, y_mag & 0xFF, x_mag & 0xFF))


def _decode_body(body: bytes, pattern: Pattern) -> list[Command]:
    commands: list[Command] = []
    usable = len(body) - (len(body) % 3)
    unknown = 0
    for offset in range(0, usable, 3):
        control, y_byte, x_byte = body[offset : offset + 3]
        if control == 0x1A and y_byte == 0 and x_byte == 0:
            break
        dx = -x_byte if control & 0x20 else x_byte
        dy = -y_byte if control & 0x40 else y_byte
        command = _classify(control, dx, dy)
        if command is None:
            unknown += 1
            if dx or dy:
                commands.append(Command(Kind.JUMP, dx, dy))
            continue
        commands.append(command)
        if command.kind is Kind.END:
            break
    else:
        if not commands or commands[-1].kind is not Kind.END:
            commands.append(Command(Kind.END, 0, 0))
    if unknown:
        pattern.warnings.append(f"跳过了 {unknown} 条无法识别的 DSB 控制码。")
    if not any(command.kind is Kind.STITCH or command.sew for command in commands):
        pattern.warnings.append("花样里没有缝线针迹。")
    return commands


def _classify(control: int, dx: int, dy: int) -> Command | None:
    low = control & 0x1F
    if low == 0:
        return Command(Kind.STITCH, dx, dy)
    if low == 1:
        return Command(Kind.JUMP, dx, dy)
    # Needles 8–15 are 0xF0–0xF7, and those bytes also have bit 0x10 set.
    # That bit means end-of-file only after the needle range is ruled out.
    # 0xF8 is the end record.
    # Both sign bits are also part of 0xE8–0xF7. A Chinese color-change stitch
    # whose X and Y are both negative is those same bytes, so a nonzero move
    # is sewn before the color or needle change. A zero move stays a plain
    # Barudan color or needle record.
    sewn = bool(dx or dy)
    if 0xE9 <= control < 0xF8:
        return Command(Kind.NEEDLE, dx, dy, needle=control - 0xE8, sew=sewn)
    if control == 0xF8 or control & 0x10:
        return Command(Kind.END, dx, dy)
    if control == 0xE7:
        return Command(Kind.TRIM, dx, dy)
    if control == 0xE8:
        return Command(Kind.COLOR, dx, dy, sew=sewn)
    # Chinese binary variant: bit 3 is a color change, bit 1 is a trim.
    # A non-zero move on those records is sewn, then the flag applies.
    if control & 0x08:
        needle = control & 0x07
        kind = Kind.NEEDLE if needle else Kind.COLOR
        return Command(kind, dx, dy, needle=needle or None, sew=bool(dx or dy))
    if control & 0x02:
        return Command(Kind.STITCH, dx, dy) if (dx or dy) else Command(Kind.TRIM, dx, dy)
    return None
