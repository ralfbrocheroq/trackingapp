import os
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader

from app.utils.images import SHOTS_DIR

PER_PAGE = 8            # 2 columns x 4 rows
SHOTS_PER_PDF = 600     # keeps each PDF (and memory use) small; larger ranges become several PDFs

PAGE_W, PAGE_H = A4
MARGIN = 36
HEADER_H = 30
GAP = 12
COLS, ROWS = 2, 4
CAPTION_H = 14
CELL_W = (PAGE_W - 2 * MARGIN - GAP * (COLS - 1)) / COLS
ROW_H = (PAGE_H - 2 * MARGIN - HEADER_H - GAP * (ROWS - 1)) / ROWS
IMG_MAX_H = ROW_H - CAPTION_H


def screenshot_path(filepath: str) -> str:
    """Turns a stored relative path ('3/2026....jpg') into a full path on disk."""
    return os.path.join(SHOTS_DIR, *filepath.replace("\\", "/").split("/"))


def file_size(filepath: str) -> int:
    try:
        return os.path.getsize(screenshot_path(filepath))
    except OSError:
        return 0


def _draw_page(c, items, title, page_no, total_pages):
    c.setFont("Helvetica-Bold", 11)
    c.drawString(MARGIN, PAGE_H - MARGIN, title)
    c.setFont("Helvetica", 8)
    c.drawRightString(PAGE_W - MARGIN, PAGE_H - MARGIN, f"Page {page_no} of {total_pages}")

    top = PAGE_H - MARGIN - HEADER_H
    for i, (ts_str, clicks, region, filepath) in enumerate(items):
        row, col = divmod(i, COLS)
        x = MARGIN + col * (CELL_W + GAP)
        y_top = top - row * (ROW_H + GAP)

        c.setFont("Helvetica", 7.5)
        c.drawString(x, y_top - 9, f"{ts_str}    clicks: {clicks}    region: {region}")

        try:
            img = ImageReader(screenshot_path(filepath))
            iw, ih = img.getSize()
            scale = min(CELL_W / iw, IMG_MAX_H / ih)
            w, h = iw * scale, ih * scale
            y = y_top - CAPTION_H - h
            c.drawImage(img, x, y, w, h)
            c.setStrokeColorRGB(0.85, 0.85, 0.88)
            c.rect(x, y, w, h, stroke=1, fill=0)
        except Exception:
            c.setFont("Helvetica-Oblique", 8)
            c.drawString(x, y_top - CAPTION_H - 12, "(image file missing)")


def build_pdfs(shots, employee_name: str, range_label: str, out_dir: str):
    """
    shots: list of (time_text, clicks, region_status, relative_filepath), oldest first.
    Writes one or more PDFs into out_dir and returns their paths.
    """
    os.makedirs(out_dir, exist_ok=True)
    chunks = [shots[i:i + SHOTS_PER_PDF] for i in range(0, len(shots), SHOTS_PER_PDF)]
    paths = []

    for n, chunk in enumerate(chunks, start=1):
        multi = len(chunks) > 1
        filename = f"screenshots_part{n:02d}.pdf" if multi else "screenshots.pdf"
        path = os.path.join(out_dir, filename)
        title = f"{employee_name} - {range_label}"
        if multi:
            title += f" (part {n} of {len(chunks)})"

        c = canvas.Canvas(path, pagesize=A4)
        c.setTitle(title)

        pages = [chunk[i:i + PER_PAGE] for i in range(0, len(chunk), PER_PAGE)]
        for page_no, items in enumerate(pages, start=1):
            _draw_page(c, items, title, page_no, len(pages))
            c.showPage()
        c.save()
        paths.append(path)

    return paths