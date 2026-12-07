import os
import time
import threading
import datetime

from app.database import SessionLocal
from app.models.models import Screenshot
from app.utils.images import SHOTS_DIR

RETENTION_DAYS = int(os.environ.get("WATCHTOWER_RETENTION_DAYS", "30"))  # 0 = keep forever
CHECK_EVERY_SECONDS = 6 * 3600


def purge_old_screenshots(days: int = RETENTION_DAYS) -> int:
    """Deletes screenshot files and rows older than `days`. Returns how many were removed."""
    if days <= 0:
        return 0
    cutoff = datetime.datetime.utcnow() - datetime.timedelta(days=days)
    db = SessionLocal()
    removed = 0
    try:
        for shot in db.query(Screenshot).filter(Screenshot.ts < cutoff).all():
            path = os.path.join(SHOTS_DIR, *shot.filepath.replace("\\", "/").split("/"))
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            except OSError:
                continue  # file is locked or unreadable; try again next cycle
            db.delete(shot)
            removed += 1
        db.commit()
    finally:
        db.close()
    return removed


def start_retention_worker():
    """Runs the cleanup in a background thread for as long as the server is up."""

    def loop():
        while True:
            try:
                n = purge_old_screenshots()
                if n:
                    print(f"[retention] removed {n} screenshots older than {RETENTION_DAYS} days")
            except Exception as e:
                print(f"[retention] error: {e}")
            time.sleep(CHECK_EVERY_SECONDS)

    threading.Thread(target=loop, daemon=True).start()