import time
import datetime
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QMessageBox, QFrame,
    QApplication,
)
from PySide6.QtCore import QTimer, Signal

from app.core.config import load_config
from app.core.api_client import ApiClient, ApiError
from app.core.click_counter import ClickCounter
from app.core.screenshot_capture import (
    capture_screenshot_bytes, capture_region, region_status_from_crop, check_region_status
)
from app.resources.theme import repolish

FULL_SCREENSHOT_INTERVAL_MS = 7000
FAST_REGION_CHECK_MS = 1500
REGION_CONFIG_REFRESH_MS = 60000
TICK_MS = 1000
TODAY_REFRESH_MS = 30000


def fmt_hms(seconds) -> str:
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    mins, secs = divmod(rest, 60)
    return f"{hours}:{mins:02d}:{secs:02d}"


def local_utc_offset_minutes() -> int:
    return int(datetime.datetime.now().astimezone().utcoffset().total_seconds() // 60)


class EmployeeWindow(QMainWindow):
    hidden_to_tray = Signal()   # emitted when closing the window sends the app to the tray

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Watchtower")
        self.setFixedSize(380, 430)

        config = load_config()
        self.client = ApiClient(config["server_url"], token=config["agent_token"])
        self.employee_name = config.get("employee_name") or "Employee"

        self.tray_available = False   # set by main.py when a system tray exists
        self._quitting = False

        self.click_counter = ClickCounter()
        self.region_config = None
        self.last_region_status = None
        self.working = False
        self.active_break_type = None
        self.break_started_at = None
        self.pending_clicks = 0       # clicks counted but not yet uploaded

        self.today = {}               # last numbers from the server
        self.today_fetched = time.monotonic()

        self._build_ui()

        self.full_shot_timer = QTimer(self)
        self.full_shot_timer.timeout.connect(self._take_full_screenshot)

        self.fast_check_timer = QTimer(self)
        self.fast_check_timer.timeout.connect(self._fast_region_check)

        self.config_timer = QTimer(self)
        self.config_timer.timeout.connect(self._refresh_region_config)
        self.config_timer.start(REGION_CONFIG_REFRESH_MS)

        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self._tick)
        self.tick_timer.start(TICK_MS)

        self.today_timer = QTimer(self)
        self.today_timer.timeout.connect(self._refresh_today)
        self.today_timer.start(TODAY_REFRESH_MS)

        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._shutdown_cleanup)

        QTimer.singleShot(300, self._startup_sync)

    # -- UI ------------------------------------------------------------------

    def _build_ui(self):
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        header = QHBoxLayout()
        title = QLabel(self.employee_name)
        title.setObjectName("PageTitle")
        header.addWidget(title)
        header.addStretch()
        self.status_pill = QLabel("Not clocked in")
        self.status_pill.setObjectName("StatusPill")
        self.status_pill.setProperty("state", "idle")
        header.addWidget(self.status_pill)
        root.addLayout(header)

        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(2)

        self.total_label = QLabel("0:00:00")
        self.total_label.setObjectName("BigNumber")
        card_layout.addWidget(self.total_label)

        caption = QLabel("Time worked today")
        caption.setObjectName("HelpText")
        card_layout.addWidget(caption)

        self.sub_label = QLabel("Bathroom 0:00:00   ·   Break 0:00:00")
        self.sub_label.setObjectName("HelpText")
        card_layout.addWidget(self.sub_label)

        self.break_clock_label = QLabel("")
        self.break_clock_label.setObjectName("Heading")
        card_layout.addWidget(self.break_clock_label)
        root.addWidget(card)

        self.start_btn = QPushButton("Start work")
        self.start_btn.setObjectName("PrimaryButton")
        self.start_btn.setMinimumHeight(40)
        self.start_btn.clicked.connect(self._toggle_start)
        root.addWidget(self.start_btn)

        break_row = QHBoxLayout()
        self.bathroom_btn = QPushButton("Bathroom")
        self.bathroom_btn.clicked.connect(lambda: self._toggle_break("bathroom"))
        self.break_btn = QPushButton("Break")
        self.break_btn.clicked.connect(lambda: self._toggle_break("break"))
        break_row.addWidget(self.bathroom_btn)
        break_row.addWidget(self.break_btn)
        root.addLayout(break_row)

        self.sync_label = QLabel("")
        self.sync_label.setObjectName("HelpText")
        root.addWidget(self.sync_label)

        root.addStretch()
        self.setCentralWidget(central)
        self._update_break_buttons_enabled()

    def _set_status(self, text: str, state: str):
        self.status_pill.setText(text)
        self.status_pill.setProperty("state", state)
        repolish(self.status_pill)

    def _update_break_buttons_enabled(self):
        self.bathroom_btn.setEnabled(self.working and self.active_break_type in (None, "bathroom"))
        self.break_btn.setEnabled(self.working and self.active_break_type in (None, "break"))
        self.bathroom_btn.setText("End bathroom" if self.active_break_type == "bathroom" else "Bathroom")
        self.break_btn.setText("End break" if self.active_break_type == "break" else "Break")

    # -- Counters --------------------------------------------------------------

    def _refresh_today(self) -> bool:
        """Pulls today's numbers from the server. Returns False if it couldn't."""
        try:
            data = self.client.get("/sessions/today", {"tz_offset": local_utc_offset_minutes()})
        except Exception:
            return False
        if not isinstance(data, dict):
            return False
        self.today = data
        self.today_fetched = time.monotonic()
        return True

    def _tick(self):
        """Redraws the counters every second between server refreshes."""
        d = self.today
        elapsed = 0.0
        if self.working and d.get("clocked_in"):
            elapsed = time.monotonic() - self.today_fetched

        total = d.get("total_seconds", 0) + elapsed
        bathroom = d.get("bathroom_seconds", 0)
        break_time = d.get("break_seconds", 0)
        if d.get("break_type") == "bathroom":
            bathroom += elapsed
        elif d.get("break_type") == "break":
            break_time += elapsed

        self.total_label.setText(fmt_hms(total))
        self.sub_label.setText(f"Bathroom {fmt_hms(bathroom)}   ·   Break {fmt_hms(break_time)}")

        if self.active_break_type and self.break_started_at is not None:
            this_break = int(time.time() - self.break_started_at)
            mins, secs = divmod(max(0, this_break), 60)
            self.break_clock_label.setText(f"{self.active_break_type.title()} time  {mins:02d}:{secs:02d}")
        else:
            self.break_clock_label.setText("")

    def _startup_sync(self):
        """On launch: load the numbers, and pick up a session that is still running on the server."""
        self._refresh_region_config()
        if not self._refresh_today():
            self.sync_label.setText("Can't reach the server. Counters will update when it's back.")
            return
        if self.today.get("clocked_in") and not self.working:
            self._resume(self.today)

    def _resume(self, data: dict):
        """The app was closed or restarted while a session was open: carry on where it left off."""
        self.working = True
        self.pending_clicks = 0
        self.click_counter.start()
        self.full_shot_timer.start(FULL_SCREENSHOT_INTERVAL_MS)
        self.fast_check_timer.start(FAST_REGION_CHECK_MS)
        self.start_btn.setText("Stop work")

        break_type = data.get("break_type")
        if break_type:
            self.active_break_type = break_type
            elapsed = 0.0
            try:
                server_now = datetime.datetime.fromisoformat(data["server_time"])
                started = datetime.datetime.fromisoformat(data["break_started_at"])
                elapsed = max(0.0, (server_now - started).total_seconds())
            except (KeyError, ValueError, TypeError):
                pass
            self.break_started_at = time.time() - elapsed
            self._set_status(f"On {break_type}", "break")
        else:
            self._set_status("Working", "working")
        self._update_break_buttons_enabled()

    # -- Server config -------------------------------------------------------

    def _refresh_region_config(self):
        try:
            self.region_config = self.client.get("/region-config/agent")
        except Exception:
            pass  # keep the last known config if the server is briefly unreachable

    # -- Work session ----------------------------------------------------------

    def is_working(self) -> bool:
        return self.working

    def _toggle_start(self):
        if not self.working:
            self._start_work()
        else:
            self._stop_work()

    def _start_work(self):
        try:
            self.client.post("/sessions/start")
        except ApiError as e:
            QMessageBox.warning(self, "Couldn't start work", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Couldn't start work", "Could not reach the server.")
            return

        self._refresh_region_config()
        self.working = True
        self.pending_clicks = 0
        if not self._refresh_today():
            self.today = dict(self.today, clocked_in=True, break_type=None)
            self.today_fetched = time.monotonic()
        self.click_counter.start()
        self.full_shot_timer.start(FULL_SCREENSHOT_INTERVAL_MS)
        self.fast_check_timer.start(FAST_REGION_CHECK_MS)
        self.start_btn.setText("Stop work")
        self._set_status("Working", "working")
        self._update_break_buttons_enabled()
        self._take_full_screenshot()

    def _stop_work(self) -> bool:
        """Returns True if the session was stopped."""
        if self.active_break_type:
            QMessageBox.warning(self, "End your break first", "End your current break before you stop work.")
            return False
        self._take_full_screenshot()  # flush the last few clicks
        try:
            self.client.post("/sessions/end")
        except Exception:
            pass

        self.working = False
        self.click_counter.stop()
        self.full_shot_timer.stop()
        self.fast_check_timer.stop()
        self.start_btn.setText("Start work")
        self._set_status("Not clocked in", "idle")
        self.sync_label.setText("")
        self._update_break_buttons_enabled()
        if not self._refresh_today():
            self.today = dict(self.today, clocked_in=False, break_type=None)
        return True

    # -- Breaks ----------------------------------------------------------------

    def _toggle_break(self, break_type: str):
        if self.active_break_type == break_type:
            self._end_break()
        elif self.active_break_type is None:
            self._start_break(break_type)

    def _start_break(self, break_type: str):
        try:
            self.client.post("/sessions/breaks/start", {"break_type": break_type})
        except ApiError as e:
            QMessageBox.warning(self, "Couldn't start break", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Couldn't start break", "Could not reach the server.")
            return

        self.active_break_type = break_type
        self.break_started_at = time.time()
        self._set_status(f"On {break_type}", "break")
        self._update_break_buttons_enabled()
        self._refresh_today()
        self._tick()

    def _end_break(self):
        try:
            result = self.client.post("/sessions/breaks/end")
        except ApiError as e:
            QMessageBox.warning(self, "Couldn't end break", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Couldn't end break", "Could not reach the server.")
            return

        self.active_break_type = None
        self.break_started_at = None
        self._set_status("Working", "working")
        self._update_break_buttons_enabled()
        self._refresh_today()
        self._tick()

        if result and result.get("flagged"):
            QMessageBox.information(
                self, "Break flagged",
                result.get("flag_reason") or "This break exceeded the allowed time.",
            )

    # -- Capture ---------------------------------------------------------------

    def _fast_region_check(self):
        """Cheap check: grabs only the availability region and uploads a full shot when it changes."""
        if not self.region_config:
            return
        try:
            crop = capture_region(self.region_config)
        except Exception:
            return
        status = region_status_from_crop(crop, self.region_config)
        if status != self.last_region_status:
            self._take_full_screenshot()

    def _take_full_screenshot(self):
        try:
            img_bytes, full_img = capture_screenshot_bytes()
        except Exception:
            return

        status = check_region_status(full_img, self.region_config) if self.region_config else "other"
        self.last_region_status = status
        self.pending_clicks += self.click_counter.pop_count()

        try:
            self.client.post_multipart(
                "/screenshots",
                data={"clicks_last_minute": str(self.pending_clicks), "region_status": status},
                files={"image": ("screenshot.jpg", img_bytes, "image/jpeg")},
            )
        except Exception:
            self.sync_label.setText("Can't reach the server. Will keep retrying.")
            return  # clicks stay in pending_clicks and go out with the next upload

        self.pending_clicks = 0
        self.sync_label.setText(f"Last upload {time.strftime('%H:%M:%S')}")

    # -- Closing and quitting ----------------------------------------------------

    def request_quit(self) -> bool:
        """Called by the tray's Quit. Returns True if the app may exit."""
        parent = self if self.isVisible() else None
        if self.working:
            if self.active_break_type:
                QMessageBox.warning(parent, "End your break first", "End your current break before you quit.")
                return False
            reply = QMessageBox.question(
                parent, "Still working",
                "You're still clocked in. Stop work and quit?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if reply != QMessageBox.Yes or not self._stop_work():
                return False
        self._quitting = True
        return True

    def _shutdown_cleanup(self):
        """Best effort when Windows shuts down or the app exits while still clocked in."""
        if self.working:
            try:
                self.client.post("/sessions/end")
            except Exception:
                pass
            self.working = False
            self.click_counter.stop()

    def closeEvent(self, event):
        if self._quitting:
            event.accept()
            return

        if self.tray_available:
            event.ignore()
            self.hide()                 # keeps running in the tray
            self.hidden_to_tray.emit()
            return

        # No system tray on this PC: behave like a normal window.
        if not self.working:
            event.accept()
            return
        reply = QMessageBox.question(
            self, "Still working",
            "You're still clocked in. Stop work and close?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes and self._stop_work():
            event.accept()
        else:
            event.ignore()