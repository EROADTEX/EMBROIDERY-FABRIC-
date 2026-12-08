"""Turn a natural-language fabric description into render parameters.

The description can be Chinese or English. Recognized words cover color,
material, weave and hand-feel. Anything missing falls back to a warm
cotton plain weave, and the fallback is reported on ``Fabric.notes``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Fabric:
    color: tuple[int, int, int] = (243, 230, 208)
    color_name: str = "米白"
    material: str = "cotton"
    weave: str = "plain"
    yarn_mm: float = 0.22
    irregularity: float = 0.08
    fuzz: float = 0.05
    sheen: float = 0.06
    roughness: float = 0.72
    notes: list[str] = field(default_factory=list)


# Longer names must be tried first so 米白 wins over 白, 藏青 over 青.
_COLORS: list[tuple[str, tuple[int, int, int]]] = [
    ("tcx 12-0304", (238, 233, 214)),
    ("12-0304", (238, 233, 214)),
    ("象牙白", (246, 240, 228)),
    ("米白", (243, 230, 208)),
    ("米杏", (236, 214, 186)),
    ("杏色", (230, 200, 168)),
    ("卡其", (194, 178, 128)),
    ("咖啡", (74, 52, 40)),
    ("酒红", (114, 36, 48)),
    ("大红", (176, 32, 40)),
    ("正红", (184, 36, 42)),
    ("深红", (126, 30, 36)),
    ("墨绿", (24, 64, 46)),
    ("深绿", (30, 90, 52)),
    ("藏青", (22, 36, 64)),
    ("宝蓝", (31, 78, 154)),
    ("牛仔蓝", (42, 74, 122)),
    ("靛蓝", (30, 52, 102)),
    ("浅蓝", (168, 196, 216)),
    ("深蓝", (22, 48, 92)),
    ("浅灰", (206, 204, 198)),
    ("花灰", (154, 152, 148)),
    ("浅粉", (236, 196, 206)),
    ("粉色", (214, 150, 168)),
    ("金色", (198, 161, 90)),
    ("银色", (196, 198, 202)),
    ("ivory", (246, 240, 228)),
    ("off-white", (243, 230, 208)),
    ("offwhite", (243, 230, 208)),
    ("beige", (230, 214, 188)),
    ("khaki", (194, 178, 128)),
    ("burgundy", (114, 36, 48)),
    ("navy", (22, 36, 64)),
    ("indigo", (30, 52, 102)),
    ("denim blue", (42, 74, 122)),
    ("brown", (107, 74, 50)),
    ("white", (244, 242, 236)),
    ("black", (22, 22, 24)),
    ("red", (176, 36, 44)),
    ("gold", (198, 161, 90)),
    ("green", (46, 110, 68)),
    ("blue", (42, 86, 150)),
    ("grey", (142, 142, 142)),
    ("gray", (142, 142, 142)),
    ("pink", (214, 150, 168)),
    ("yellow", (214, 176, 64)),
    ("purple", (106, 76, 130)),
    ("orange", (196, 104, 42)),
    ("白", (244, 242, 236)),
    ("黑", (22, 22, 24)),
    ("红", (176, 36, 44)),
    ("蓝", (42, 86, 150)),
    ("绿", (46, 110, 68)),
    ("黄", (214, 176, 64)),
    ("金", (198, 161, 90)),
    ("银", (196, 198, 202)),
    ("灰", (142, 142, 142)),
    ("棕", (107, 74, 50)),
    ("驼", (176, 140, 96)),
    ("紫", (106, 76, 130)),
    ("橙", (196, 104, 42)),
    ("粉", (214, 150, 168)),
    ("青", (36, 110, 120)),
]

_PRESETS: dict[str, dict[str, float | str]] = {
    "cotton": {"yarn_mm": 0.16, "irregularity": 0.08, "fuzz": 0.05, "sheen": 0.07, "roughness": 0.72, "weave": "plain"},
    "silk": {"yarn_mm": 0.08, "irregularity": 0.03, "fuzz": 0.0, "sheen": 0.46, "roughness": 0.22, "weave": "satin"},
    # Viscose softens linen: less slub than pure flax, still a plain cloth.
    "viscose_linen": {
        "yarn_mm": 0.4,
        "irregularity": 0.24,
        "fuzz": 0.04,
        "sheen": 0.05,
        "roughness": 0.78,
        "weave": "plain",
    },
    "linen": {"yarn_mm": 0.28, "irregularity": 0.48, "fuzz": 0.06, "sheen": 0.05, "roughness": 0.8, "weave": "plain"},
    "wool": {"yarn_mm": 0.42, "irregularity": 0.22, "fuzz": 0.62, "sheen": 0.04, "roughness": 0.86, "weave": "knit"},
    "polyester": {"yarn_mm": 0.12, "irregularity": 0.04, "fuzz": 0.0, "sheen": 0.24, "roughness": 0.4, "weave": "plain"},
    "denim": {"yarn_mm": 0.14, "irregularity": 0.1, "fuzz": 0.04, "sheen": 0.08, "roughness": 0.68, "weave": "denim"},
    "leather": {"yarn_mm": 0.4, "irregularity": 0.18, "fuzz": 0.0, "sheen": 0.28, "roughness": 0.55, "weave": "smooth"},
}


def parse_fabric(text: str) -> tuple[Fabric, list[tuple[int, int, int]] | None]:
    """Return the fabric and any thread colors mentioned in the same sentence."""
    raw = (text or "").strip()
    if not raw:
        fabric = Fabric()
        fabric.notes.append("没有面料描述，按米白色棉平纹处理。")
        return fabric, None

    thread_text, fabric_text = _split_thread_clause(raw)
    threads = _thread_colors(raw, thread_text)
    fabric = _fabric_from_text(_strip_thread_words(fabric_text))
    return fabric, threads


def parse_color_list(text: str) -> list[tuple[int, int, int]]:
    colors = []
    for _prefix, rgb, _label in _iter_colors(text):
        colors.append(rgb)
    return colors


def _split_thread_clause(text: str) -> tuple[str, str]:
    match = re.search(r"(绣线|线色|用线|thread colours?|thread colors?|threads?)", text, flags=re.IGNORECASE)
    if not match:
        return "", text
    return text[match.end() :], text[: match.start()]


def _thread_colors(full: str, clause: str) -> list[tuple[int, int, int]] | None:
    found: list[tuple[int, int, int]] = []
    # 「红线」「金线」anywhere in the sentence names a thread, not the cloth.
    for match in re.finditer(r"(深|浅|亮|暗)?\s*([^\s，,、]{0,6})线", full):
        prefix = match.group(1) or ""
        word = match.group(2)
        if word in {"绣", "用", "色", "丝", "棉", "毛", "缝"} or not word:
            continue
        hit = _iter_colors(prefix + word)
        if hit:
            found.append(hit[-1][1])
    for _prefix, rgb, _label in _iter_colors(clause):
        if rgb not in found:
            found.append(rgb)
    return found or None


def _fabric_from_text(text: str) -> Fabric:
    lowered = text.lower()
    fabric = Fabric()
    recognized = False

    material = _match_material(lowered, text)
    if material:
        recognized = True
        _apply_preset(fabric, material)
    elif any(word in text for word in ("帆布", "牛津")) or "canvas" in lowered or "oxford" in lowered:
        recognized = True
        _apply_preset(fabric, "cotton")
        fabric.weave = "basket"
        fabric.yarn_mm = 0.46

    weave = _match_weave(lowered, text, fabric.material)
    if weave:
        recognized = True
        fabric.weave = weave

    amount = 1.0
    if "略" in text or "slightly" in lowered:
        amount = 0.5
    elif any(word in text for word in ("很", "非常")) or "very" in lowered:
        amount = 1.15

    if any(word in text for word in ("细腻", "光滑", "精细")) or any(word in lowered for word in ("fine", "smooth")):
        recognized = True
        fabric.yarn_mm *= 1 - 0.28 * amount
        fabric.irregularity *= 1 - 0.45 * amount
        fabric.sheen = min(0.8, fabric.sheen + 0.05 * amount)
    if any(word in text for word in ("粗糙", "粗纺")) or "rough" in lowered:
        recognized = True
        fabric.yarn_mm *= 1 + 0.28 * amount
        fabric.irregularity = min(1.0, fabric.irregularity + 0.32 * amount)
        fabric.sheen *= 1 - 0.4 * amount
    if any(word in text for word in ("磨毛", "起绒")) or "brushed" in lowered:
        recognized = True
        fabric.fuzz = min(1.0, fabric.fuzz + 0.45 * amount)
    if "厚" in text or "heavy" in lowered:
        recognized = True
        fabric.yarn_mm *= 1 + 0.35 * amount
    if any(word in text for word in ("薄", "雪纺")) or "sheer" in lowered or "chiffon" in lowered:
        recognized = True
        fabric.yarn_mm *= 1 - 0.35 * amount
        fabric.sheen = min(0.8, fabric.sheen + 0.08)
    if any(word in text for word in ("做旧", "水洗")) or "worn" in lowered:
        recognized = True
        fabric.irregularity = min(1.0, fabric.irregularity + 0.25 * amount)

    if _apply_density(fabric, text):
        recognized = True
    if _apply_yarn_counts(fabric, text):
        recognized = True

    colors = _iter_colors(text)
    if colors:
        recognized = True
        _prefix, rgb, label = colors[0]
        fabric.color = rgb
        fabric.color_name = label
    elif fabric.material == "denim":
        fabric.color = (32, 58, 108)
        fabric.color_name = "靛蓝"
    elif fabric.material == "leather":
        fabric.color = (92, 62, 46)
        fabric.color_name = "棕"

    if not recognized:
        fabric.notes.append("没有认出明确的颜色或材质，按米白色棉平纹处理。")
    elif not colors and fabric.material == "leather":
        fabric.notes.append("没有写颜色，按棕色皮革处理。")
    elif not colors and fabric.material != "denim":
        fabric.notes.append("没有写颜色，按米白处理。")
    return fabric


def _match_material(lowered: str, text: str) -> str | None:
    checks = (
        ("denim", ("牛仔",), ("denim",)),
        ("leather", ("皮革", "真皮", "皮面"), ("leather",)),
        ("silk", ("真丝", "丝绸", "桑蚕丝"), ("silk",)),
        (
            "viscose_linen",
            ("黏胶亚麻", "粘胶亚麻", "黏胶麻", "粘胶麻"),
            ("viscose linen", "viscose-linen", "rayon linen", "rayon-linen"),
        ),
        ("linen", ("亚麻", "苎麻"), ("linen", "flax")),
        ("wool", ("羊毛", "毛呢", "羊绒"), ("wool", "cashmere")),
        ("polyester", ("涤纶", "聚酯"), ("polyester",)),
        ("cotton", ("纯棉", "全棉", "棉"), ("cotton",)),
    )
    # 「麻」alone is linen, but it also appears inside 亚麻 which is already matched.
    for name, zh, en in checks:
        if any(word in text for word in zh) or any(word in lowered for word in en):
            return name
    if "麻" in text:
        return "linen"
    return None


def _apply_density(fabric: Fabric, text: str) -> bool:
    """Warp×weft ends per inch, for example 68*56 or 68×56."""
    match = re.search(r"(\d{2,3})\s*[xX×\*]\s*(\d{2,3})\s*(?:/?|\s|$)", text)
    if not match:
        return False
    warp = int(match.group(1))
    weft = int(match.group(2))
    if warp < 20 or weft < 20 or warp > 200 or weft > 200:
        return False
    # Cell size is the mean yarn pitch in millimetres.
    fabric.yarn_mm = 0.5 * (25.4 / warp + 25.4 / weft)
    return True


def _apply_yarn_counts(fabric: Fabric, text: str) -> bool:
    """English cotton counts, for example 21s*12S. Coarser weft adds slub."""
    match = re.search(r"(\d{1,3})\s*[sS]\s*[xX×\*]\s*(\d{1,3})\s*[sS]", text)
    if not match:
        return False
    warp = max(1, int(match.group(1)))
    weft = max(1, int(match.group(2)))
    # Unequal ends make the cloth look more linen-like.
    ratio = max(warp, weft) / min(warp, weft)
    fabric.irregularity = min(1.0, max(fabric.irregularity, 0.12 + 0.08 * (ratio - 1.0)))
    # Finer average count slightly tightens the yarn body inside the pitch.
    mean = 0.5 * (warp + weft)
    fabric.yarn_mm = max(0.12, fabric.yarn_mm * (18.0 / mean) ** 0.25)
    return True


def _match_weave(lowered: str, text: str, material: str) -> str | None:
    weave = None
    if any(word in text for word in ("斜纹",)) or "twill" in lowered:
        weave = "twill"
    if material == "denim" or "牛仔" in text or "denim" in lowered:
        weave = "denim"
    if any(word in text for word in ("缎",)) or "satin" in lowered:
        weave = "satin"
    if any(word in text for word in ("针织", "罗纹")) or any(word in lowered for word in ("knit", "jersey", "rib")):
        weave = "knit"
    if any(word in text for word in ("平纹", "平布", "府绸")) or any(word in lowered for word in ("plain", "poplin")):
        weave = "plain"
    if any(word in text for word in ("帆布", "牛津")) or any(word in lowered for word in ("canvas", "oxford")):
        weave = "basket"
    if material == "leather" and weave is None:
        return "smooth"
    return weave


def _apply_preset(fabric: Fabric, material: str) -> None:
    preset = _PRESETS[material]
    fabric.material = material
    fabric.yarn_mm = float(preset["yarn_mm"])
    fabric.irregularity = float(preset["irregularity"])
    fabric.fuzz = float(preset["fuzz"])
    fabric.sheen = float(preset["sheen"])
    fabric.roughness = float(preset["roughness"])
    fabric.weave = str(preset["weave"])


def _strip_thread_words(text: str) -> str:
    return re.sub(r"(深|浅|亮|暗)?[^\s，,、。；;]{0,6}线", " ", text)


def _iter_colors(text: str) -> list[tuple[str, tuple[int, int, int], str]]:
    """Longest color name wins, so 米白 is not read as 白 and 深蓝 stays one color."""
    if not text:
        return []
    names = sorted(_COLORS, key=lambda item: len(item[0]), reverse=True)
    lowered = text.lower()
    found = []
    index = 0
    while index < len(text):
        if text[index] == "#" and index + 7 <= len(text) and re.fullmatch(r"[0-9a-fA-F]{6}", text[index + 1 : index + 7]):
            token = text[index : index + 7]
            rgb = tuple(int(token[pos : pos + 2], 16) for pos in (1, 3, 5))
            found.append(("", rgb, token))
            index += 7
            continue
        matched = None
        for name, rgb in names:
            end = index + len(name)
            if lowered[index:end] == name.lower():
                matched = (name, rgb, end)
                break
        if matched is None:
            index += 1
            continue
        name, rgb, end = matched
        prefix = text[index - 1] if index > 0 and text[index - 1] in "深浅亮暗" and not name.startswith(text[index - 1]) else ""
        found.append((prefix, _shade(rgb, prefix), prefix + name))
        index = end
    return found


def _shade(rgb: tuple[int, int, int], prefix: str) -> tuple[int, int, int]:
    red, green, blue = rgb
    if prefix in {"深", "暗"}:
        return _clamp(red * 0.68, green * 0.68, blue * 0.68)
    if prefix == "浅":
        return _clamp(red + (255 - red) * 0.42, green + (255 - green) * 0.42, blue + (255 - blue) * 0.42)
    if prefix == "亮":
        return _clamp(red + (255 - red) * 0.22, green + (255 - green) * 0.22, blue + (255 - blue) * 0.22)
    return rgb


def _clamp(red: float, green: float, blue: float) -> tuple[int, int, int]:
    return (
        max(0, min(255, int(round(red)))),
        max(0, min(255, int(round(green)))),
        max(0, min(255, int(round(blue)))),
    )
