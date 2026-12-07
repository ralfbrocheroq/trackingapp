import os
import io
import datetime
from PIL import Image

from app.database import DATA_DIR

SHOTS_DIR = os.path.join(DATA_DIR, "screenshots")
os.makedirs(SHOTS_DIR, exist_ok=True)

MAX_WIDTH = 1920      # high-res enough to read text on screen
JPEG_QUALITY = 65      # keeps files small (typically 80-250KB) without looking blocky


def save_screenshot(employee_id: int, raw_bytes: bytes) -> str:
    """Compresses and writes a screenshot to disk. Returns the relative filepath (forward slashes)."""
    img = Image.open(io.BytesIO(raw_bytes))
    if img.mode != "RGB":
        img = img.convert("RGB")

    if img.width > MAX_WIDTH:
        ratio = MAX_WIDTH / img.width
        img = img.resize((MAX_WIDTH, int(img.height * ratio)), Image.LANCZOS)

    employee_dir = os.path.join(SHOTS_DIR, str(employee_id))
    os.makedirs(employee_dir, exist_ok=True)

    ts = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S_%f")
    filename = f"{ts}.jpg"
    full_path = os.path.join(employee_dir, filename)
    img.save(full_path, "JPEG", quality=JPEG_QUALITY, optimize=True)

    return f"{employee_id}/{filename}"