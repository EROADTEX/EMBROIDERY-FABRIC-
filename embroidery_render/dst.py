"""Tajima DST reader and writer.

Each stitch is a 3-byte ternary record. Displacements are sums of
±1, ±3, ±9, ±27 and ±81 in units of 0.1 mm. The 512-byte header is the
ASCII ``LA:`` / ``ST:`` block ended by 0x1A. Y in this module is up,
which is the machine axis (readers that use screen coordinates negate it).
"""

from __future__ import annotations

from embroidery_render.pattern import Command, DesignError, Kind, Pattern

HEADER_SIZE = 512
MAX_DELTA = 121


def read_dst(path: str) -> Pattern:
    data = _read_bytes(path)
    header, body = _split_header(data)
    pattern = _pattern_from_header(header)
    pattern.commands = _decode_body(body, pattern)
    return pattern


def write_dst(pattern: Pattern, path: str) -> None:
    payload = bytearray(build_header(pattern))
    for command in pattern.commands:
        for piece in _fit(command):
            payload += encode_record(piece.dx, piece.dy, piece.kind)
    with open(path, "wb") as handle:
        handle.write(payload)


def encode_record(dx: int, dy: int, kind: Kind) -> bytes:
    if kind is Kind.END:
        return bytes((0, 0, 0xF3))
    if abs(dx) > MAX_DELTA or abs(dy) > MAX_DELTA:
        raise DesignError("单段针迹超过 DST 的 12.1 mm 上限。")
    b0, b1, b2 = _pack_delta(dx, dy)
    if kind in (Kind.JUMP, Kind.TRIM):
        b2 |= 0x80
    elif kind in (Kind.COLOR, Kind.STOP, Kind.NEEDLE):
        b2 |= 0xC0
    elif kind is Kind.SEQUIN:
        b2 |= 0x40
    return bytes((b0 & 0xFF, b1 & 0xFF, b2 & 0xFF))


def decode_record(record: bytes) -> Command | None:
    """Return the command, or None for an end record."""
    b0, b1, b2 = record
    if b2 & 0xF3 == 0xF3:
        return None
    dx = _dx(b0, b1, b2)
    dy = _dy(b0, b1, b2)
    if b2 & 0xC3 == 0xC3:
        return Command(Kind.COLOR, dx, dy)
    if b2 & 0x43 == 0x43:
        return Command(Kind.SEQUIN, dx, dy)
    if b2 & 0x83 == 0x83:
        return Command(Kind.JUMP, dx, dy)
    return Command(Kind.STITCH, dx, dy)


def build_header(pattern: Pattern) -> bytes:
    stitches = sum(1 for command in pattern.commands if command.kind is not Kind.END)
    colors = sum(1 for command in pattern.commands if command.kind in (Kind.COLOR, Kind.STOP, Kind.NEEDLE))
    minx, miny, maxx, maxy, endx, endy = _travel(pattern)
    lines = [
        f"LA:{_label(pattern.name):<16}\r",
        f"ST:{_fit_num(stitches, 7)}\r",
        f"CO:{_fit_num(colors, 3)}\r",
        f"+X:{_fit_num(max(0, maxx), 5)}\r",
        f"-X:{_fit_num(max(0, -minx), 5)}\r",
        f"+Y:{_fit_num(max(0, maxy), 5)}\r",
        f"-Y:{_fit_num(max(0, -miny), 5)}\r",
        _signed("AX", endx),
        _signed("AY", endy),
        _signed("MX", 0),
        _signed("MY", 0),
        "PD:******\r",
    ]
    for red, green, blue in pattern.threads or []:
        lines.append(f"TC:{red:02X}{green:02X}{blue:02X},Thread,\r")
    raw = bytearray("".join(lines).encode("ascii"))
    raw.append(0x1A)
    if len(raw) > HEADER_SIZE:
        raw = raw[: HEADER_SIZE - 1]
        raw.append(0x1A)
    raw.extend(b" " * (HEADER_SIZE - len(raw)))
    return bytes(raw)


def _decode_body(body: bytes, pattern: Pattern) -> list[Command]:
    commands: list[Command] = []
    usable = len(body) - (len(body) % 3)
    for offset in range(0, usable, 3):
        chunk = body[offset : offset + 3]
        if chunk[0] == 0x1A and chunk[1] == 0x00 and chunk[2] == 0x00:
            break
        command = decode_record(chunk)
        if command is None:
            commands.append(Command(Kind.END, 0, 0))
            break
        commands.append(command)
    else:
        commands.append(Command(Kind.END, 0, 0))
    if not any(command.kind is Kind.STITCH for command in commands):
        pattern.warnings.append("花样里没有缝线针迹。")
    return commands


def _pattern_from_header(header: bytes) -> Pattern:
    pattern = Pattern()
    for key, value in _header_fields(header):
        if key == "LA":
            pattern.name = value or pattern.name
        elif key == "TC":
            thread = _parse_tc(value)
            if thread is not None:
                pattern.threads = (pattern.threads or []) + [thread]
    return pattern


def _header_fields(header: bytes):
    text = header.split(b"\x1a", 1)[0]
    for raw in text.replace(b"\n", b"\r").split(b"\r"):
        line = raw.decode("latin1", errors="ignore").strip("\x00 ")
        if len(line) >= 4 and line[2] == ":":
            yield line[:2], line[3:].strip()


def _parse_tc(value: str) -> tuple[int, int, int] | None:
    token = value.split(",", 1)[0].strip().lstrip("#")
    if len(token) != 6:
        return None
    try:
        return tuple(int(token[index : index + 2], 16) for index in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return None


def _pack_delta(dx: int, dy: int) -> tuple[int, int, int]:
    b0 = b1 = b2 = 0
    x = int(dx)
    y = int(dy)
    if x > 40:
        b2 |= 1 << 2
        x -= 81
    elif x < -40:
        b2 |= 1 << 3
        x += 81
    if x > 13:
        b1 |= 1 << 2
        x -= 27
    elif x < -13:
        b1 |= 1 << 3
        x += 27
    if x > 4:
        b0 |= 1 << 2
        x -= 9
    elif x < -4:
        b0 |= 1 << 3
        x += 9
    if x > 1:
        b1 |= 1 << 0
        x -= 3
    elif x < -1:
        b1 |= 1 << 1
        x += 3
    if x > 0:
        b0 |= 1 << 0
        x -= 1
    elif x < 0:
        b0 |= 1 << 1
        x += 1
    if y > 40:
        b2 |= 1 << 5
        y -= 81
    elif y < -40:
        b2 |= 1 << 4
        y += 81
    if y > 13:
        b1 |= 1 << 5
        y -= 27
    elif y < -13:
        b1 |= 1 << 4
        y += 27
    if y > 4:
        b0 |= 1 << 5
        y -= 9
    elif y < -4:
        b0 |= 1 << 4
        y += 9
    if y > 1:
        b1 |= 1 << 7
        y -= 3
    elif y < -1:
        b1 |= 1 << 6
        y += 3
    if y > 0:
        b0 |= 1 << 7
        y -= 1
    elif y < 0:
        b0 |= 1 << 6
        y += 1
    if x != 0 or y != 0:
        raise DesignError("针迹位移无法写入 DST。")
    b2 |= 0x03
    return b0, b1, b2


def _dx(b0: int, b1: int, b2: int) -> int:
    return (
        _bit(b2, 2) * 81
        + _bit(b2, 3) * -81
        + _bit(b1, 2) * 27
        + _bit(b1, 3) * -27
        + _bit(b0, 2) * 9
        + _bit(b0, 3) * -9
        + _bit(b1, 0) * 3
        + _bit(b1, 1) * -3
        + _bit(b0, 0) * 1
        + _bit(b0, 1) * -1
    )


def _dy(b0: int, b1: int, b2: int) -> int:
    return (
        _bit(b2, 5) * 81
        + _bit(b2, 4) * -81
        + _bit(b1, 5) * 27
        + _bit(b1, 4) * -27
        + _bit(b0, 5) * 9
        + _bit(b0, 4) * -9
        + _bit(b1, 7) * 3
        + _bit(b1, 6) * -3
        + _bit(b0, 7) * 1
        + _bit(b0, 6) * -1
    )


def _bit(value: int, position: int) -> int:
    return (value >> position) & 1


def _fit(command: Command) -> list[Command]:
    if command.kind in (Kind.STITCH, Kind.JUMP, Kind.TRIM) and (
        abs(command.dx) > MAX_DELTA or abs(command.dy) > MAX_DELTA
    ):
        from embroidery_render.pattern import split_delta

        return split_delta(command.kind, command.dx, command.dy, MAX_DELTA)
    return [command]


def _travel(pattern: Pattern) -> tuple[int, int, int, int, int, int]:
    x = y = 0
    minx = miny = maxx = maxy = 0
    for command in pattern.commands:
        x += command.dx
        y += command.dy
        minx = min(minx, x)
        maxx = max(maxx, x)
        miny = min(miny, y)
        maxy = max(maxy, y)
    return minx, miny, maxx, maxy, x, y


def _label(name: str) -> str:
    cleaned = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in name).strip()
    return (cleaned or "DESIGN")[:16]


def _fit_num(value: int, width: int) -> str:
    text = str(int(value))
    if len(text) > width:
        text = text[-width:]
    return text.rjust(width)


def _signed(key: str, value: int) -> str:
    sign = "+" if value >= 0 else "-"
    return f"{key}:{sign}{abs(int(value)):5d}\r"


def _read_bytes(path: str) -> bytes:
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except FileNotFoundError as exc:
        raise DesignError(f"找不到文件：{path}") from exc
    except OSError as exc:
        raise DesignError(f"无法读取文件：{path}") from exc


def _split_header(data: bytes) -> tuple[bytes, bytes]:
    if len(data) < HEADER_SIZE:
        raise DesignError("文件太短，不像有效的绣花花样。")
    return data[:HEADER_SIZE], data[HEADER_SIZE:]
