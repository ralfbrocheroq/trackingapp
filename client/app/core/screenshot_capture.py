import io
import mss
from PIL import Image

MAX_WIDTH = 1920
JPEG_QUALITY = 65


def _to_image(raw) -> Image.Image:
    return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


def capture_screenshot_bytes():
    """Grabs the primary monitor. Returns (jpeg_bytes, PIL image)."""
    with mss.mss() as sct:
        img = _to_image(sct.grab(sct.monitors[1]))

    if img.width > MAX_WIDTH:
        ratio = MAX_WIDTH / img.width
        img = img.resize((MAX_WIDTH, int(img.height * ratio)), Image.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=JPEG_QUALITY, optimize=True)
    return buf.getvalue(), img


def capture_region(region_config: dict) -> Image.Image:
    """Grabs ONLY the admin-drawn region (much cheaper than a full-screen capture)."""
    with mss.mss() as sct:
        mon = sct.monitors[1]
        left = mon["left"] + int(mon["width"] * region_config["x_pct"] / 100)
        top = mon["top"] + int(mon["height"] * region_config["y_pct"] / 100)
        left = min(max(left, mon["left"]), mon["left"] + mon["width"] - 1)
        top = min(max(top, mon["top"]), mon["top"] + mon["height"] - 1)
        width = max(1, int(mon["width"] * region_config["w_pct"] / 100))
        height = max(1, int(mon["height"] * region_config["h_pct"] / 100))
        width = min(width, mon["left"] + mon["width"] - left)
        height = min(height, mon["top"] + mon["height"] - top)
        return _to_image(sct.grab({"left": left, "top": top, "width": width, "height": height}))


def _hex_to_rgb(hex_color: str):
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def _color_distance(c1, c2) -> float:
    return sum((a - b) ** 2 for a, b in zip(c1, c2)) ** 0.5


def region_status_from_crop(crop: Image.Image, region_config: dict) -> str:
    """Returns 'available', 'flagged', or 'other' for an already-cropped region image."""
    if not region_config or region_config.get("mode") != "color":
        return "other"  # text mode isn't implemented yet

    avg_rgb = crop.resize((1, 1)).getpixel((0, 0))

    if region_config.get("expected_color_hex"):
        distance = _color_distance(avg_rgb, _hex_to_rgb(region_config["expected_color_hex"]))
        if distance <= region_config.get("color_tolerance", 40):
            return "available"

    if region_config.get("flagged_color_hex"):
        distance = _color_distance(avg_rgb, _hex_to_rgb(region_config["flagged_color_hex"]))
        if distance <= region_config.get("flagged_color_tolerance", 40):
            return "flagged"

    return "other"


def check_region_status(full_image: Image.Image, region_config: dict) -> str:
    """Crops the region out of a full screenshot, then classifies it."""
    if not region_config:
        return "other"
    w, h = full_image.size
    x0 = int(w * region_config["x_pct"] / 100)
    y0 = int(h * region_config["y_pct"] / 100)
    x1 = int(x0 + w * region_config["w_pct"] / 100)
    y1 = int(y0 + h * region_config["h_pct"] / 100)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(w, x1), min(h, y1)
    if x1 <= x0 or y1 <= y0:
        return "other"
    return region_status_from_crop(full_image.crop((x0, y0, x1, y1)), region_config)