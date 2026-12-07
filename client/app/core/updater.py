"""
Auto-updater for the Watchtower desktop client.

Flow: check manifest -> compare versions -> download installer -> verify
SHA-256 and Ed25519 signature -> (wait until the employee is not clocked in)
-> run the installer silently -> quit the app.

Design rules:
  * Fail closed: no public key, bad hash or bad signature means no install.
  * Never interrupt a clocked-in employee.
  * Never crash the app; every failure is logged and retried later.
"""

import base64
import hashlib
import json
import logging
import os
import subprocess
import threading
from logging.handlers import RotatingFileHandler
from urllib.parse import quote

import requests
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from app.core.config import load_config
from app.version import __version__

try:
    from app.update_key import PUBLIC_KEY_B64
except Exception:  # pragma: no cover
    PUBLIC_KEY_B64 = ""

FIRST_CHECK_DELAY_MS = 10_000          # about 10 s after launch
CHECK_INTERVAL_MS = 30 * 60 * 1000     # every 30 minutes
DEFER_RETRY_MS = 60 * 1000             # while an employee is working
MAX_INSTALL_ATTEMPTS = 2               # per version, then give up on it
MAX_INSTALLER_BYTES = 500 * 1024 * 1024
REQUIRED_KEYS = ("version", "file", "sha256", "signature")

_BASE_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Watchtower"
)
UPDATES_DIR = os.path.join(_BASE_DIR, "updates")
LOG_PATH = os.path.join(_BASE_DIR, "updater.log")
ATTEMPTS_PATH = os.path.join(UPDATES_DIR, "attempts.json")


def _get_logger() -> logging.Logger:
    logger = logging.getLogger("watchtower.updater")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    try:
        os.makedirs(_BASE_DIR, exist_ok=True)
        handler = RotatingFileHandler(LOG_PATH, maxBytes=256 * 1024, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    except Exception:
        logger.addHandler(logging.NullHandler())
    return logger


log = _get_logger()


def parse_version(text) -> tuple:
    """'1.2.3' -> (1, 2, 3). Raises ValueError on anything malformed."""
    parts = str(text).strip().split(".")
    if not parts or len(parts) > 4:
        raise ValueError(f"bad version: {text!r}")
    return tuple(int(p) for p in parts)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _verify_signature(version: str, sha256_hex: str, signature_b64: str) -> bool:
    if not PUBLIC_KEY_B64:
        log.error("No public key embedded in this build; refusing to install updates.")
        return False
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except Exception as e:
        log.error("cryptography library not available: %s", e)
        return False
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY_B64))
        message = f"{version}:{sha256_hex}".encode("utf-8")
        key.verify(base64.b64decode(signature_b64), message)
        return True
    except InvalidSignature:
        log.error("Signature verification FAILED for version %s", version)
        return False
    except Exception as e:
        log.error("Signature check error: %s", e)
        return False


def _load_attempts() -> dict:
    try:
        with open(ATTEMPTS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_attempts(data: dict) -> None:
    try:
        os.makedirs(UPDATES_DIR, exist_ok=True)
        with open(ATTEMPTS_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass


def _base_url() -> str:
    url = (load_config().get("server_url") or "").strip().rstrip("/")
    if url and "://" not in url:
        url = "http://" + url
    return url


class Updater(QObject):
    # path, version -- emitted from the worker thread, handled on the UI thread
    _ready = Signal(str, str)

    def __init__(self, window=None, quit_callback=None, parent=None):
        super().__init__(parent)
        self.window = window
        self.quit_callback = quit_callback or QApplication.quit
        self._busy = False
        self._pending = None  # (path, version) of a verified installer waiting to run
        self._installing = False

        self._ready.connect(self._on_ready)

        self._check_timer = QTimer(self)
        self._check_timer.timeout.connect(self.check_now)

        self._defer_timer = QTimer(self)
        self._defer_timer.timeout.connect(self._try_install)

    # -- public ------------------------------------------------------------

    def start(self):
        QTimer.singleShot(FIRST_CHECK_DELAY_MS, self.check_now)
        self._check_timer.start(CHECK_INTERVAL_MS)

    def check_now(self):
        try:
            if self._installing or self._busy:
                return
            if self._pending:
                self._try_install()
                return
            self._busy = True
            threading.Thread(target=self._worker, daemon=True).start()
        except Exception:
            self._busy = False
            log.exception("check_now failed")

    # -- background thread -----------------------------------------------------

    def _worker(self):
        try:
            result = self._check_and_download()
            if result:
                self._ready.emit(result[0], result[1])
        except Exception:
            log.exception("Update check failed")
        finally:
            self._busy = False

    def _check_and_download(self):
        base = _base_url()
        if not base:
            return None

        resp = requests.get(f"{base}/updates/latest", timeout=15)
        if resp.status_code == 404:
            return None  # nothing published yet
        resp.raise_for_status()
        manifest = resp.json()

        if not isinstance(manifest, dict) or any(not manifest.get(k) for k in REQUIRED_KEYS):
            log.warning("Manifest is missing required keys; ignoring.")
            return None

        version = str(manifest["version"]).strip()
        filename = str(manifest["file"])
        sha256_hex = str(manifest["sha256"]).strip().lower()
        signature = str(manifest["signature"]).strip()

        try:
            if parse_version(version) <= parse_version(__version__):
                return None  # up to date (also blocks downgrades)
        except ValueError:
            log.warning("Unparseable version in manifest: %r", version)
            return None

        # The file name must be a plain .exe name, never a path.
        if (os.path.basename(filename) != filename or "/" in filename
                or "\\" in filename or not filename.lower().endswith(".exe")):
            log.error("Refusing suspicious installer file name: %r", filename)
            return None

        if _load_attempts().get(version, 0) >= MAX_INSTALL_ATTEMPTS:
            log.warning("Version %s already failed %d times; skipping it.", version, MAX_INSTALL_ATTEMPTS)
            return None

        # Verify the signature BEFORE spending bandwidth on the download.
        if not _verify_signature(version, sha256_hex, signature):
            return None

        os.makedirs(UPDATES_DIR, exist_ok=True)
        final_path = os.path.join(UPDATES_DIR, filename)

        if os.path.exists(final_path) and _sha256_file(final_path) == sha256_hex:
            log.info("Installer for %s already downloaded and verified.", version)
            return final_path, version

        part_path = final_path + ".part"
        url = f"{base}/updates/download/{quote(filename)}"
        log.info("Downloading %s", url)
        total = 0
        with requests.get(url, stream=True, timeout=30) as r:
            r.raise_for_status()
            with open(part_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=1024 * 256):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_INSTALLER_BYTES:
                        raise RuntimeError("Installer download exceeds size limit")
                    f.write(chunk)

        if _sha256_file(part_path) != sha256_hex:
            log.error("SHA-256 mismatch for %s; discarding download.", filename)
            try:
                os.remove(part_path)
            except OSError:
                pass
            return None

        os.replace(part_path, final_path)
        self._cleanup_old(keep=final_path)
        log.info("Update %s downloaded and verified.", version)
        return final_path, version

    @staticmethod
    def _cleanup_old(keep: str):
        try:
            for name in os.listdir(UPDATES_DIR):
                full = os.path.join(UPDATES_DIR, name)
                if full != keep and name.lower().endswith((".exe", ".part")):
                    try:
                        os.remove(full)
                    except OSError:
                        pass
        except Exception:
            pass

    # -- UI thread ---------------------------------------------------------------

    def _on_ready(self, path: str, version: str):
        self._pending = (path, version)
        self._try_install()

    def _is_working(self) -> bool:
        checker = getattr(self.window, "is_working", None)
        if not callable(checker):
            return False
        try:
            return bool(checker())
        except Exception:
            return True  # when unsure, don't interrupt

    def _try_install(self):
        try:
            if not self._pending or self._installing:
                return
            if self._is_working():
                if not self._defer_timer.isActive():
                    log.info("Update ready but employee is clocked in; waiting.")
                    self._defer_timer.start(DEFER_RETRY_MS)
                return
            self._defer_timer.stop()
            self._run_installer()
        except Exception:
            log.exception("_try_install failed")

    def _run_installer(self):
        path, version = self._pending
        self._installing = True

        attempts = _load_attempts()
        attempts[version] = attempts.get(version, 0) + 1
        _save_attempts(attempts)

        try:
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen(
                [path, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                creationflags=flags,
                close_fds=True,
            )
        except Exception:
            log.exception("Could not launch installer for %s", version)
            self._installing = False
            self._pending = None  # re-download and re-verify on the next check
            return

        log.info("Installer for %s launched; quitting app.", version)
        try:
            self.quit_callback()
        except Exception:
            log.exception("quit callback failed")
            self._installing = False