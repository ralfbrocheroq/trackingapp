"""
Builds installer/watchtower.ico from the same drawing the app uses (client/app/resources/icon.py).
Run it from the client folder with its venv active:

    python ..\\tools\\make_icon.py
"""

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # no window is needed to draw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "client"))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QGuiApplication

from app.resources.icon import SIZES, render_image

OUT = ROOT / "installer" / "watchtower.ico"


def png_bytes(size: int) -> bytes:
    image = render_image(size)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data)


def main():
    app = QGuiApplication([])   # keeps Qt happy while drawing

    images = [(size, png_bytes(size)) for size in SIZES]

    header = struct.pack("<HHH", 0, 1, len(images))     # reserved, type = icon, number of images
    offset = 6 + 16 * len(images)
    directory = b""
    for size, data in images:
        dim = 0 if size >= 256 else size                # 0 means 256 in the ICO format
        directory += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "wb") as f:
        f.write(header + directory)
        for _, data in images:
            f.write(data)

    print(f"Wrote {OUT}  ({OUT.stat().st_size // 1024} KB, sizes: {', '.join(str(s) for s in SIZES)})")
    del app


if __name__ == "__main__":
    main()