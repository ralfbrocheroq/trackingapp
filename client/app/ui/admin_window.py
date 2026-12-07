import os
import html
import datetime
from PySide6.QtWidgets import (
    QDialog, QMainWindow, QWidget, QTabWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QLineEdit, QPushButton, QComboBox, QTableWidget, QTableWidgetItem,
    QListWidget, QListWidgetItem, QMessageBox, QDateEdit, QStackedWidget, QTextEdit,
    QColorDialog, QHeaderView, QAbstractItemView, QSpinBox, QScrollArea, QApplication,
    QFrame, QFileDialog, QProgressDialog
)
from PySide6.QtCore import Qt, QTimer, QDate, QRect, QSize, QThread, Signal
from PySide6.QtGui import QPixmap, QPainter, QPen, QColor, QIcon

from app.core.api_client import ApiClient, ApiError, setup_status, admin_setup, admin_login
from app.resources import theme

EMPLOYEE_REFRESH_MS = 15000
ARCHIVE_SHOTS_PER_PDF = 600   # must match SHOTS_PER_PDF on the server (more than this becomes a ZIP of PDFs)
REPORT_MAX_DAYS = 62          # must match MAX_DAYS in the server's eod.py

STATUS_TEXT = {"working": "Working", "bathroom": "On bathroom", "break": "On break", "offline": "Offline"}
STATUS_COLOR = {
    "working": theme.SUCCESS,
    "bathroom": theme.WARNING,
    "break": theme.WARNING,
    "offline": theme.TEXT_MUTED,
}
REGION_TEXT = {"available": "Available", "flagged": "Flagged", "other": "Other"}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def make_label(text, name=None, wrap=False):
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


def make_button(text, kind=None):
    btn = QPushButton(text)
    if kind == "primary":
        btn.setObjectName("PrimaryButton")
    elif kind == "danger":
        btn.setObjectName("DangerButton")
    return btn


def page_layout(page: QWidget, spacing=10) -> QVBoxLayout:
    layout = QVBoxLayout(page)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(spacing)
    return layout


def local_dt(iso):
    """The server stores naive UTC; show times in this computer's local time."""
    if not iso:
        return None
    dt = datetime.datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone()


def fmt_dt(iso):
    dt = local_dt(iso)
    return dt.strftime("%b %d, %H:%M:%S") if dt else "—"


def local_utc_offset_minutes() -> int:
    return int(datetime.datetime.now().astimezone().utcoffset().total_seconds() // 60)


def fmt_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    size = float(n)
    for unit in ("KB", "MB", "GB"):
        size /= 1024
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}"
    return f"{size:.1f} GB"


def fmt_dur(seconds) -> str:
    """7h 32m for long spans, 4m 12s for short ones, 9s for tiny ones."""
    seconds = max(0, int(seconds or 0))
    hours, rest = divmod(seconds, 3600)
    mins, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {mins:02d}m"
    if mins:
        return f"{mins}m {secs:02d}s"
    return f"{secs}s"


def plural(n: int, singular: str, plural_form: str = None) -> str:
    return f"{n} {singular if n == 1 else (plural_form or singular + 's')}"


def text_color_for(hex_value: str) -> str:
    c = QColor(hex_value)
    luminance = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return "#000000" if luminance > 150 else "#FFFFFF"


# ---------------------------------------------------------------------------
# Background download (keeps the window responsive while the server builds a PDF)
# ---------------------------------------------------------------------------

class DownloadWorker(QThread):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, client: ApiClient, path: str, params: dict, dest_path: str):
        super().__init__()
        self.client = client
        self.path = path
        self.params = params
        self.dest_path = dest_path

    def run(self):
        try:
            headers = self.client.download(self.path, self.params, self.dest_path)
            self.done.emit(headers)
        except ApiError as e:
            self.failed.emit(e.detail if isinstance(e.detail, str) else str(e.detail))
        except Exception as e:
            self.failed.emit(str(e) or "Could not reach the server.")


# ---------------------------------------------------------------------------
# Login / first-time setup
# ---------------------------------------------------------------------------

class AdminLoginDialog(QDialog):
    """
    Shown every launch in Admin mode (JWTs are short-lived, so we don't persist them).
    Handles both the one-time 'create the first owner account' flow and normal login.
    On success: self.client / self.admin_name / self.role.
    """

    def __init__(self, server_url: str):
        super().__init__()
        self.server_url = server_url
        self.client = None
        self.admin_name = None
        self.role = None

        self.setWindowTitle("Watchtower: sign in")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack)

        self.stack.addWidget(self._build_login_page())
        self.stack.addWidget(self._build_setup_page())
        self._route_initial_page()

    def _route_initial_page(self):
        try:
            status = setup_status(self.server_url)
        except ApiError as e:
            QMessageBox.warning(self, "Can't reach server", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Can't reach server", f"Could not connect to {self.server_url}.")
            return
        self.stack.setCurrentIndex(1 if status.get("needs_setup") else 0)

    def _form_page(self, title, subtitle):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(make_label(title, "PageTitle"))
        layout.addWidget(make_label(subtitle, "HelpText", wrap=True))
        return page, layout

    def _build_login_page(self) -> QWidget:
        page, layout = self._form_page("Sign in", f"Server: {self.server_url}")

        form = QFormLayout()
        form.setVerticalSpacing(10)
        self.login_email = QLineEdit()
        self.login_password = QLineEdit()
        self.login_password.setEchoMode(QLineEdit.Password)
        self.login_email.returnPressed.connect(self.login_password.setFocus)
        self.login_password.returnPressed.connect(self._submit_login)
        form.addRow("Email", self.login_email)
        form.addRow("Password", self.login_password)
        layout.addLayout(form)

        login_btn = make_button("Sign in", "primary")
        login_btn.clicked.connect(self._submit_login)
        layout.addWidget(login_btn)
        layout.addStretch()
        return page

    def _finish_login(self, result: dict):
        self.admin_name = result.get("name")
        self.role = result.get("role", "owner")
        self.client = ApiClient(self.server_url, token=result.get("token"))
        self.accept()

    def _submit_login(self):
        email = self.login_email.text().strip()
        password = self.login_password.text()
        if not email or not password:
            QMessageBox.warning(self, "Missing info", "Enter your email and password.")
            return
        try:
            result = admin_login(self.server_url, email, password)
        except ApiError as e:
            QMessageBox.warning(self, "Sign in failed", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Sign in failed", "Could not reach the server.")
            return
        self._finish_login(result)

    def _build_setup_page(self) -> QWidget:
        page, layout = self._form_page(
            "Create the owner account",
            "This server has no accounts yet. The first account is the owner and can manage everything.",
        )

        form = QFormLayout()
        form.setVerticalSpacing(10)
        self.setup_name = QLineEdit()
        self.setup_email = QLineEdit()
        self.setup_password = QLineEdit()
        self.setup_password.setEchoMode(QLineEdit.Password)
        self.setup_password.returnPressed.connect(self._submit_setup)
        form.addRow("Name", self.setup_name)
        form.addRow("Email", self.setup_email)
        form.addRow("Password", self.setup_password)
        layout.addLayout(form)
        layout.addWidget(make_label("Use at least 8 characters.", "HelpText"))

        create_btn = make_button("Create owner account", "primary")
        create_btn.clicked.connect(self._submit_setup)
        layout.addWidget(create_btn)
        layout.addStretch()
        return page

    def _submit_setup(self):
        name = self.setup_name.text().strip()
        email = self.setup_email.text().strip()
        password = self.setup_password.text()
        if not name or not email or not password:
            QMessageBox.warning(self, "Missing info", "Fill in all fields.")
            return
        if len(password) < 8:
            QMessageBox.warning(self, "Password too short", "Use at least 8 characters.")
            return
        try:
            admin_setup(self.server_url, name, email, password)
        except ApiError as e:
            QMessageBox.warning(self, "Setup failed", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Setup failed", "Could not reach the server.")
            return

        try:
            result = admin_login(self.server_url, email, password)
        except Exception:
            QMessageBox.information(self, "Account created", "Owner account created. Please sign in.")
            self.stack.setCurrentIndex(0)
            self.login_email.setText(email)
            return
        self._finish_login(result)


# ---------------------------------------------------------------------------
# Region rectangle-select widget + full-size image viewer
# ---------------------------------------------------------------------------

class RegionSelectLabel(QLabel):
    """Displays a reference screenshot; drag to select the availability region."""

    def __init__(self, pixmap: QPixmap):
        super().__init__()
        display_width = min(680, pixmap.width())
        self.display_pixmap = pixmap.scaledToWidth(display_width, Qt.SmoothTransformation)
        self.setPixmap(self.display_pixmap)
        self.setFixedSize(self.display_pixmap.size())
        self.setCursor(Qt.CrossCursor)
        self._origin = None
        self.selection = QRect()

    def mousePressEvent(self, event):
        self._origin = event.position().toPoint()
        self.selection = QRect(self._origin, self._origin)
        self.update()

    def mouseMoveEvent(self, event):
        if self._origin is None:
            return
        self.selection = QRect(self._origin, event.position().toPoint()).normalized()
        self.update()

    def mouseReleaseEvent(self, event):
        if self._origin is None:
            return
        self.selection = QRect(self._origin, event.position().toPoint()).normalized()
        self._origin = None
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.selection.isNull() or not self.selection.isValid():
            return
        painter = QPainter(self)
        painter.fillRect(self.selection, QColor(255, 60, 60, 50))
        pen = QPen(QColor(255, 60, 60))
        pen.setWidth(2)
        painter.setPen(pen)
        painter.drawRect(self.selection)

    def get_percent_rect(self):
        """Returns (x_pct, y_pct, w_pct, h_pct) or None if nothing was selected."""
        if self.selection.isNull() or self.selection.width() < 2 or self.selection.height() < 2:
            return None
        w, h = self.width(), self.height()
        r = self.selection
        return (
            round(r.x() / w * 100, 2),
            round(r.y() / h * 100, 2),
            round(r.width() / w * 100, 2),
            round(r.height() / h * 100, 2),
        )


class ImageViewerDialog(QDialog):
    def __init__(self, pixmap: QPixmap, title: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        scroll = QScrollArea()
        label = QLabel()
        label.setPixmap(pixmap)
        label.resize(pixmap.size())
        scroll.setWidget(label)
        layout.addWidget(scroll)
        self.resize(min(pixmap.width() + 48, 1280), min(pixmap.height() + 48, 820))


# ---------------------------------------------------------------------------
# Main admin window
# ---------------------------------------------------------------------------

class AdminWindow(QMainWindow):
    def __init__(self, client: ApiClient, admin_name: str, role: str):
        super().__init__()
        self.client = client
        self.admin_name = admin_name
        self.role = role  # 'owner' | 'manager'
        self.is_owner = role == "owner"

        self._last_employees = []
        self._employee_combos = []
        self._managers_by_id = {}
        self._saved_region_rect = None  # (x, y, w, h) already stored on the server
        self._worker = None
        self._busy = None
        self._export_context = None

        self.setWindowTitle(f"Watchtower Admin: {admin_name} ({role})")
        self.resize(1000, 800)

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 14, 16, 16)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.addWidget(make_label("Watchtower", "PageTitle"))
        header.addStretch()
        header.addWidget(make_label(f"{admin_name} ({role})", "HelpText"))
        header.addSpacing(12)
        self.conn_label = make_label("", "HelpText")
        header.addWidget(self.conn_label)
        root.addLayout(header)

        tabs = QTabWidget()
        tabs.addTab(self._build_employees_tab(), "Employees")
        tabs.addTab(self._build_eod_tab(), "Reports")
        tabs.addTab(self._build_screenshots_tab(), "Screenshots")
        if self.is_owner:
            tabs.addTab(self._build_region_tab(), "Availability region")
            tabs.addTab(self._build_managers_tab(), "Managers")
        root.addWidget(tabs)
        self.setCentralWidget(central)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(lambda: self._refresh_employees(silent=True))
        self.refresh_timer.start(EMPLOYEE_REFRESH_MS)

        self._refresh_employees()

    # -- shared employee data ------------------------------------------------

    def _fetch_employees(self, silent=False):
        """Returns the employee list, or None if it couldn't be loaded."""
        try:
            result = self.client.get("/employees")
        except ApiError as e:
            if not silent:
                QMessageBox.warning(self, "Couldn't load employees", e.detail)
            self.conn_label.setText("Can't load data. Retrying.")
            return None
        except Exception:
            if not silent:
                QMessageBox.warning(self, "Couldn't load employees", "Could not reach the server.")
            self.conn_label.setText("Can't reach server. Retrying.")
            return None
        self.conn_label.setText(f"Updated {datetime.datetime.now().strftime('%H:%M:%S')}")
        return result

    def _register_employee_combo(self, combo: QComboBox):
        self._employee_combos.append(combo)
        self._populate_employee_combo(combo, self._last_employees)

    def _populate_employee_combo(self, combo: QComboBox, employees):
        current_id = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for e in employees:
            combo.addItem(f"{e['name']} ({e['email']})", e["id"])
        if current_id is not None:
            idx = combo.findData(current_id)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        combo.blockSignals(False)

    # -- Employees tab -------------------------------------------------------

    def _build_employees_tab(self) -> QWidget:
        page = QWidget()
        layout = page_layout(page)

        self.emp_table = QTableWidget(0, 5)
        self.emp_table.setHorizontalHeaderLabels(["Name", "Email", "Status", "Last capture", "Region"])
        self.emp_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.emp_table.verticalHeader().setVisible(False)
        self.emp_table.setAlternatingRowColors(True)
        self.emp_table.setShowGrid(False)
        self.emp_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.emp_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.emp_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.emp_table)

        btn_row = QHBoxLayout()
        refresh_btn = make_button("Refresh")
        refresh_btn.clicked.connect(lambda: self._refresh_employees())
        btn_row.addWidget(refresh_btn)
        btn_row.addStretch()

        if self.is_owner:
            add_btn = make_button("Add employee", "primary")
            add_btn.clicked.connect(self._add_employee)
            btn_row.addWidget(add_btn)
            deactivate_btn = make_button("Deactivate selected", "danger")
            deactivate_btn.clicked.connect(self._deactivate_selected_employee)
            btn_row.addWidget(deactivate_btn)

        layout.addLayout(btn_row)
        return page

    def _refresh_employees(self, silent=False):
        employees = self._fetch_employees(silent)
        if employees is None:
            return
        self._last_employees = employees

        selected_id = None
        row_now = self.emp_table.currentRow()
        if row_now >= 0 and self.emp_table.item(row_now, 0):
            selected_id = self.emp_table.item(row_now, 0).data(Qt.UserRole)

        self.emp_table.setRowCount(len(employees))
        for row, e in enumerate(employees):
            status = e.get("status", "offline")
            region = e["last_region_status"]

            name_item = QTableWidgetItem(e["name"])
            name_item.setData(Qt.UserRole, e["id"])
            status_item = QTableWidgetItem(STATUS_TEXT.get(status, status))
            status_item.setForeground(QColor(STATUS_COLOR.get(status, theme.TEXT_PRIMARY)))
            region_item = QTableWidgetItem(REGION_TEXT.get(region, region) if region else "—")
            if region == "available":
                region_item.setForeground(QColor(theme.SUCCESS))
            elif region == "flagged":
                region_item.setForeground(QColor(theme.DANGER))

            self.emp_table.setItem(row, 0, name_item)
            self.emp_table.setItem(row, 1, QTableWidgetItem(e["email"]))
            self.emp_table.setItem(row, 2, status_item)
            self.emp_table.setItem(row, 3, QTableWidgetItem(fmt_dt(e["last_seen"])))
            self.emp_table.setItem(row, 4, region_item)

            if selected_id is not None and e["id"] == selected_id:
                self.emp_table.selectRow(row)

        for combo in self._employee_combos:
            self._populate_employee_combo(combo, employees)

    def _add_employee(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Add employee")
        dialog.setMinimumWidth(380)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)
        layout.addWidget(make_label("Add employee", "Heading"))
        form = QFormLayout()
        name_input = QLineEdit()
        email_input = QLineEdit()
        form.addRow("Name", name_input)
        form.addRow("Email", email_input)
        layout.addLayout(form)
        create_btn = make_button("Create employee", "primary")
        layout.addWidget(create_btn)

        def submit():
            name = name_input.text().strip()
            email = email_input.text().strip()
            if not name or not email:
                QMessageBox.warning(dialog, "Missing info", "Enter a name and email.")
                return
            try:
                result = self.client.post("/employees", {"name": name, "email": email})
            except ApiError as e:
                QMessageBox.warning(dialog, "Couldn't add employee", e.detail)
                return
            except Exception:
                QMessageBox.warning(dialog, "Couldn't add employee", "Could not reach the server.")
                return
            dialog.accept()
            self._refresh_employees()
            self._show_agent_token(result["name"], result["agent_token"])

        create_btn.clicked.connect(submit)
        email_input.returnPressed.connect(submit)
        dialog.exec()

    def _show_agent_token(self, name: str, token: str):
        box = QDialog(self)
        box.setWindowTitle("Employee created")
        box.setMinimumWidth(460)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)
        layout.addWidget(make_label(f"{name} was created", "Heading"))
        layout.addWidget(make_label(
            "Give them this agent token to enter during Employee setup on their computer. "
            "It is shown only once.", "HelpText", wrap=True))
        token_field = QLineEdit(token)
        token_field.setReadOnly(True)
        layout.addWidget(token_field)

        row = QHBoxLayout()
        copy_btn = make_button("Copy token")

        def copy_token():
            QApplication.clipboard().setText(token)
            copy_btn.setText("Copied")

        copy_btn.clicked.connect(copy_token)
        close_btn = make_button("Done", "primary")
        close_btn.clicked.connect(box.accept)
        row.addWidget(copy_btn)
        row.addStretch()
        row.addWidget(close_btn)
        layout.addLayout(row)
        box.exec()

    def _deactivate_selected_employee(self):
        row = self.emp_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "No selection", "Select an employee first.")
            return
        employee_id = self.emp_table.item(row, 0).data(Qt.UserRole)
        name = self.emp_table.item(row, 0).text()
        confirm = QMessageBox.question(
            self, "Deactivate employee",
            f"Deactivate {name}? Their agent token will stop working.",
        )
        if confirm != QMessageBox.Yes:
            return
        try:
            self.client.delete(f"/employees/{employee_id}")
        except ApiError as e:
            QMessageBox.warning(self, "Couldn't deactivate", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Couldn't deactivate", "Could not reach the server.")
            return
        self._refresh_employees()

    # -- Reports tab ---------------------------------------------------------

    def _build_eod_tab(self) -> QWidget:
        page = QWidget()
        layout = page_layout(page)

        controls = QHBoxLayout()
        self.eod_employee_combo = QComboBox()
        self.eod_employee_combo.setMinimumWidth(260)
        self._register_employee_combo(self.eod_employee_combo)
        controls.addWidget(self.eod_employee_combo)

        controls.addWidget(make_label("From", "SectionLabel"))
        self.eod_from = QDateEdit()
        self.eod_from.setCalendarPopup(True)
        self.eod_from.setDate(QDate.currentDate())
        controls.addWidget(self.eod_from)

        controls.addWidget(make_label("To", "SectionLabel"))
        self.eod_to = QDateEdit()
        self.eod_to.setCalendarPopup(True)
        self.eod_to.setDate(QDate.currentDate())
        controls.addWidget(self.eod_to)

        # Keep the two dates consistent: moving one past the other drags the other along.
        self.eod_from.dateChanged.connect(self._eod_from_changed)
        self.eod_to.dateChanged.connect(self._eod_to_changed)

        load_btn = make_button("Load report", "primary")
        load_btn.clicked.connect(self._load_eod)
        controls.addWidget(load_btn)
        controls.addStretch()
        layout.addLayout(controls)

        quick = QHBoxLayout()
        quick.addWidget(make_label("Quick range", "HelpText"))
        for text, days_back in (("Today", 0), ("Last 7 days", 6), ("Last 30 days", 29)):
            btn = make_button(text)
            btn.clicked.connect(lambda checked=False, d=days_back: self._set_quick_range(d))
            quick.addWidget(btn)
        quick.addStretch()
        layout.addLayout(quick)

        self.eod_output = QTextEdit()
        self.eod_output.setReadOnly(True)
        self.eod_output.setHtml(
            f"<p style='color:{theme.TEXT_SECONDARY}'>Choose an employee and one or more days, "
            f"then load the report.</p>"
        )
        layout.addWidget(self.eod_output)
        return page

    def _eod_from_changed(self, date: QDate):
        if self.eod_to.date() < date:
            self.eod_to.setDate(date)

    def _eod_to_changed(self, date: QDate):
        if self.eod_from.date() > date:
            self.eod_from.setDate(date)

    def _set_quick_range(self, days_back: int):
        today = QDate.currentDate()
        self.eod_to.setDate(today)
        self.eod_from.setDate(today.addDays(-days_back))
        if self.eod_employee_combo.currentData() is not None:
            self._load_eod()

    @staticmethod
    def _tile(label, value, caption=None, big=False):
        size = 28 if big else 20
        cap = ""
        if caption:
            cap = f"<br><span style='color:{theme.TEXT_MUTED}; font-size:11px;'>{html.escape(caption)}</span>"
        return (
            f"<td align='center' bgcolor='{theme.BG_SUBTLE}'>"
            f"<span style='color:{theme.TEXT_SECONDARY}; font-size:11px;'>{html.escape(label)}</span><br>"
            f"<span style='font-size:{size}px; font-weight:600;'>{html.escape(str(value))}</span>{cap}</td>"
        )

    def _load_eod(self):
        employee_id = self.eod_employee_combo.currentData()
        if employee_id is None:
            QMessageBox.information(self, "No employee", "Select an employee first.")
            return
        d_from, d_to = self.eod_from.date(), self.eod_to.date()
        if d_to < d_from:
            QMessageBox.warning(self, "Check the dates", "The 'To' date is before the 'From' date.")
            return
        if d_from.daysTo(d_to) + 1 > REPORT_MAX_DAYS:
            QMessageBox.warning(self, "Range too long", f"Pick a range of {REPORT_MAX_DAYS} days or fewer.")
            return

        params = {
            "date_from": d_from.toString("yyyy-MM-dd"),
            "date_to": d_to.toString("yyyy-MM-dd"),
            "tz_offset": local_utc_offset_minutes(),
        }
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            report = self.client.get(f"/eod/{employee_id}", params)
        except ApiError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Couldn't load report", e.detail)
            return
        except Exception:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Couldn't load report", "Could not reach the server.")
            return
        QApplication.restoreOverrideCursor()

        if "totals" not in report:
            self.eod_output.setHtml(
                f"<p style='color:{theme.DANGER}'>The server is running an older version and can't "
                f"produce this report. Update the server first.</p>"
            )
            return
        self.eod_output.setHtml(self._render_report(report))

    def _render_report(self, report: dict) -> str:
        t = report["totals"]
        name = html.escape(report["employee_name"])
        if report["date_from"] == report["date_to"]:
            span = report["date_from"]
        else:
            span = f"{report['date_from']} to {report['date_to']} ({report['n_days']} days)"

        total_table = (
            "<table width='100%' cellspacing='8' cellpadding='12'><tr>"
            + self._tile("Total time", fmt_dur(t["total_seconds"]), "Time clocked in", big=True)
            + "</tr></table>"
        )
        split_table = (
            "<table width='100%' cellspacing='8' cellpadding='10'><tr>"
            + self._tile("Work", fmt_dur(t["work_seconds"]), plural(t["sessions_count"], "work session"))
            + self._tile("Break", fmt_dur(t["break_seconds"]), plural(t["break_count"], "break"))
            + self._tile("Bathroom", fmt_dur(t["bathroom_seconds"]), plural(t["bathroom_count"], "visit"))
            + "</tr></table>"
        )
        extras_table = (
            "<table width='100%' cellspacing='8' cellpadding='8'><tr>"
            + self._tile("Clicks", t["clicks"])
            + self._tile("Clicks per minute", report["avg_clicks_per_min"])
            + self._tile("Screenshots", t["screenshot_count"])
            + "</tr></table>"
        )

        flag_color = theme.DANGER if report["flags"] else theme.SUCCESS
        parts = [
            f"<h2>{name}</h2>",
            f"<p style='color:{theme.TEXT_SECONDARY}'>{html.escape(span)}</p>",
            total_table,
            split_table,
            extras_table,
            f"<p style='color:{flag_color}; font-weight:600;'>{html.escape(report['flag_summary'])}</p>",
        ]

        if report["n_days"] > 1:
            head = "".join(
                f"<td bgcolor='{theme.BG_SUBTLE}'><b>{h}</b></td>"
                for h in ("Day", "Total", "Work", "Break", "Bathroom", "Clicks", "Screenshots")
            )
            rows = []
            for d in report["days"]:
                try:
                    label = datetime.date.fromisoformat(d["date"]).strftime("%a %b %d")
                except ValueError:
                    label = d["date"]
                rows.append(
                    "<tr>"
                    f"<td>{html.escape(label)}</td>"
                    f"<td align='right'>{fmt_dur(d['total_seconds'])}</td>"
                    f"<td align='right'>{fmt_dur(d['work_seconds'])}</td>"
                    f"<td align='right'>{fmt_dur(d['break_seconds'])} ({d['break_count']})</td>"
                    f"<td align='right'>{fmt_dur(d['bathroom_seconds'])} ({d['bathroom_count']})</td>"
                    f"<td align='right'>{d['clicks']}</td>"
                    f"<td align='right'>{d['screenshot_count']}</td>"
                    "</tr>"
                )
            parts.append("<h3>By day</h3>")
            parts.append(f"<table width='100%' cellspacing='0' cellpadding='6'><tr>{head}</tr>{''.join(rows)}</table>")

        parts.append("<h3>Breaks</h3>")
        if not report["breaks"]:
            parts.append(f"<p style='color:{theme.TEXT_SECONDARY}'>No breaks recorded.</p>")
        for b in report["breaks"]:
            end = fmt_dt(b["end_at"]) if b["end_at"] else "in progress"
            line = f"{b['break_type'].title()}: {fmt_dt(b['start_at'])} to {end}"
            if b["flagged"]:
                line += f" <span style='color:{theme.DANGER}'>({html.escape(b['flag_reason'] or 'flagged')})</span>"
            parts.append(f"<p>{line}</p>")

        hours = report["clicks_by_hour"]
        if hours:
            peak = max(hours.values()) or 1
            parts.append("<h3>Clicks by hour</h3>")
            for hour, count in hours.items():
                bar = "█" * max(1, round(count / peak * 24)) if count else ""
                parts.append(f"<p>{hour} &nbsp; <span style='color:{theme.ACCENT}'>{bar}</span> {count}</p>")

        return "".join(parts)

    # -- Screenshots tab -------------------------------------------------------

    def _build_screenshots_tab(self) -> QWidget:
        page = QWidget()
        layout = page_layout(page)

        controls = QHBoxLayout()
        self.shots_employee_combo = QComboBox()
        self.shots_employee_combo.setMinimumWidth(260)
        self._register_employee_combo(self.shots_employee_combo)
        controls.addWidget(self.shots_employee_combo)

        load_btn = make_button("Load screenshots", "primary")
        load_btn.clicked.connect(self._load_screenshots)
        controls.addWidget(load_btn)
        controls.addStretch()
        controls.addWidget(make_label("Double-click a screenshot to view it full size", "HelpText"))
        layout.addLayout(controls)

        self.shots_list = QListWidget()
        self.shots_list.setIconSize(QSize(224, 126))
        self.shots_list.itemDoubleClicked.connect(self._open_full_screenshot)
        layout.addWidget(self.shots_list, 1)

        layout.addWidget(self._build_archive_card())
        return page

    def _load_screenshots(self):
        employee_id = self.shots_employee_combo.currentData()
        if employee_id is None:
            QMessageBox.information(self, "No employee", "Select an employee first.")
            return
        try:
            shots = self.client.get(f"/employees/{employee_id}/screenshots", {"limit": 40})
        except ApiError as e:
            QMessageBox.warning(self, "Couldn't load screenshots", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Couldn't load screenshots", "Could not reach the server.")
            return

        self.shots_list.clear()
        if not shots:
            self.shots_list.addItem("No screenshots yet for this employee.")
            return

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for s in shots:
                region = REGION_TEXT.get(s["region_status"], s["region_status"])
                item = QListWidgetItem(f"{fmt_dt(s['ts'])}\nClicks: {s['clicks_last_minute']}   Region: {region}")
                item.setData(Qt.UserRole, s["file_url"])
                pixmap = self._fetch_pixmap(s["file_url"])
                if pixmap:
                    item.setIcon(QIcon(pixmap.scaledToWidth(224, Qt.SmoothTransformation)))
                self.shots_list.addItem(item)
        finally:
            QApplication.restoreOverrideCursor()

    def _fetch_pixmap(self, file_url: str):
        try:
            data = self.client.get_bytes(file_url)
        except Exception:
            return None
        pixmap = QPixmap()
        return pixmap if pixmap.loadFromData(data) else None

    def _open_full_screenshot(self, item: QListWidgetItem):
        file_url = item.data(Qt.UserRole)
        if not file_url:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            pixmap = self._fetch_pixmap(file_url)
        finally:
            QApplication.restoreOverrideCursor()
        if pixmap is None:
            QMessageBox.warning(self, "Couldn't open screenshot", "The image could not be downloaded.")
            return
        ImageViewerDialog(pixmap, item.text().split("\n")[0], self).exec()

    # -- Archive (PDF download + delete) --------------------------------------

    def _build_archive_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        layout.addWidget(make_label("Archive", "Heading"))
        layout.addWidget(make_label(
            "Download this employee's screenshots as a PDF, then delete them from the server to free disk space. "
            "Hours, clicks and breaks in the Reports tab are kept.",
            "HelpText", wrap=True))

        row = QHBoxLayout()
        row.addWidget(make_label("From", "SectionLabel"))
        self.arch_from = QDateEdit()
        self.arch_from.setCalendarPopup(True)
        self.arch_from.setDate(QDate.currentDate())
        row.addWidget(self.arch_from)
        row.addWidget(make_label("To", "SectionLabel"))
        self.arch_to = QDateEdit()
        self.arch_to.setCalendarPopup(True)
        self.arch_to.setDate(QDate.currentDate())
        row.addWidget(self.arch_to)
        check_btn = make_button("Check size")
        check_btn.clicked.connect(self._check_archive_size)
        row.addWidget(check_btn)
        row.addStretch()
        layout.addLayout(row)

        self.arch_summary = make_label("", "HelpText", wrap=True)
        layout.addWidget(self.arch_summary)

        btn_row = QHBoxLayout()
        self.arch_download_btn = make_button("Download PDF", "primary")
        self.arch_download_btn.clicked.connect(self._download_archive)
        btn_row.addWidget(self.arch_download_btn)
        if self.is_owner:
            self.arch_delete_btn = make_button("Delete from server", "danger")
            self.arch_delete_btn.clicked.connect(self._delete_archive_clicked)
            btn_row.addWidget(self.arch_delete_btn)
        else:
            self.arch_delete_btn = None
        btn_row.addStretch()
        layout.addLayout(btn_row)
        return card

    def _archive_params(self):
        """Returns (employee_id, employee_label, params) or None after telling the user why not."""
        employee_id = self.shots_employee_combo.currentData()
        if employee_id is None:
            QMessageBox.information(self, "No employee", "Select an employee first.")
            return None
        d_from, d_to = self.arch_from.date(), self.arch_to.date()
        if d_to < d_from:
            QMessageBox.warning(self, "Check the dates", "The 'To' date is before the 'From' date.")
            return None
        params = {
            "employee_id": employee_id,
            "date_from": d_from.toString("yyyy-MM-dd"),
            "date_to": d_to.toString("yyyy-MM-dd"),
            "tz_offset": local_utc_offset_minutes(),
        }
        label = self.shots_employee_combo.currentText().split(" (")[0]
        return employee_id, label, params

    def _fetch_archive_summary(self, params: dict):
        try:
            return self.client.get("/screenshots/archive/summary", params)
        except ApiError as e:
            QMessageBox.warning(self, "Couldn't check size", e.detail)
        except Exception:
            QMessageBox.warning(self, "Couldn't check size", "Could not reach the server.")
        return None

    def _describe_summary(self, summary: dict) -> str:
        if summary["count"] == 0:
            return "No screenshots in that date range."
        text = (f"{summary['count']} screenshots, about {fmt_bytes(summary['bytes'])} "
                f"({fmt_dt(summary['first'])} to {fmt_dt(summary['last'])}).")
        if summary["count"] > summary["max_export"]:
            text += f" Too many for one PDF (limit {summary['max_export']}). Pick a shorter date range."
        elif summary["count"] > ARCHIVE_SHOTS_PER_PDF:
            text += " This will download as a ZIP containing several PDFs."
        return text

    def _check_archive_size(self):
        ctx = self._archive_params()
        if ctx is None:
            return
        summary = self._fetch_archive_summary(ctx[2])
        if summary is None:
            return
        self.arch_summary.setText(self._describe_summary(summary))

    def _download_archive(self):
        ctx = self._archive_params()
        if ctx is None:
            return
        employee_id, label, params = ctx

        summary = self._fetch_archive_summary(params)
        if summary is None:
            return
        self.arch_summary.setText(self._describe_summary(summary))
        if summary["count"] == 0:
            return
        if summary["count"] > summary["max_export"]:
            return

        is_zip = summary["count"] > ARCHIVE_SHOTS_PER_PDF
        safe_label = "".join(ch if ch.isalnum() else "_" for ch in label).strip("_") or "employee"
        ext = "zip" if is_zip else "pdf"
        default_name = f"{safe_label}_{params['date_from']}_{params['date_to']}.{ext}"
        default_path = os.path.join(os.path.expanduser("~"), "Downloads", default_name)
        file_filter = "ZIP archive (*.zip)" if is_zip else "PDF document (*.pdf)"
        dest, _ = QFileDialog.getSaveFileName(self, "Save screenshots", default_path, file_filter)
        if not dest:
            return

        self._export_context = {
            "employee_id": employee_id, "label": label, "params": params,
            "count": summary["count"], "dest": dest,
        }

        self.arch_download_btn.setEnabled(False)
        if self.arch_delete_btn:
            self.arch_delete_btn.setEnabled(False)

        self._busy = QProgressDialog(
            "Building the PDF on the server. This can take a few minutes for large ranges.",
            None, 0, 0, self,
        )
        self._busy.setWindowTitle("Please wait")
        self._busy.setWindowModality(Qt.WindowModal)
        self._busy.setMinimumDuration(0)
        self._busy.setWindowFlags(self._busy.windowFlags() & ~Qt.WindowCloseButtonHint)
        self._busy.show()

        self._worker = DownloadWorker(self.client, "/screenshots/archive/export", params, dest)
        self._worker.done.connect(self._on_export_done)
        self._worker.failed.connect(self._on_export_failed)
        self._worker.start()

    def _end_export_ui(self):
        if self._busy is not None:
            self._busy.close()
            self._busy = None
        self.arch_download_btn.setEnabled(True)
        if self.arch_delete_btn:
            self.arch_delete_btn.setEnabled(True)

    def _on_export_failed(self, message: str):
        self._end_export_ui()
        ctx = self._export_context
        if ctx and os.path.exists(ctx["dest"]):
            try:
                os.remove(ctx["dest"])  # don't leave a half-written file behind
            except OSError:
                pass
        QMessageBox.warning(self, "Couldn't download", message)

    def _on_export_done(self, headers: dict):
        self._end_export_ui()
        ctx = self._export_context
        if not ctx:
            return
        h = {k.lower(): v for k, v in headers.items()}
        until = h.get("x-export-until")
        count = h.get("x-export-count", str(ctx["count"]))

        if not self.is_owner:
            QMessageBox.information(self, "Saved", f"Saved {count} screenshots to:\n{ctx['dest']}")
            return

        answer = QMessageBox.question(
            self, "Saved",
            f"Saved {count} screenshots to:\n{ctx['dest']}\n\n"
            "Delete these screenshots from the server now to free disk space?\n"
            "Only the ones in this download are removed. Open the PDF first if you want to check it.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            self._run_delete(ctx["params"], until)

    def _delete_archive_clicked(self):
        ctx = self._archive_params()
        if ctx is None:
            return
        employee_id, label, params = ctx
        summary = self._fetch_archive_summary(params)
        if summary is None:
            return
        self.arch_summary.setText(self._describe_summary(summary))
        if summary["count"] == 0:
            return

        answer = QMessageBox.warning(
            self, "Delete screenshots",
            f"Delete {summary['count']} screenshots (about {fmt_bytes(summary['bytes'])}) for {label} "
            f"from {params['date_from']} to {params['date_to']}?\n\n"
            "This cannot be undone. Download the PDF first if you want to keep a copy.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            self._run_delete(params, None)

    def _run_delete(self, params: dict, until):
        query = dict(params)
        if until:
            query["until"] = until
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            result = self.client.delete("/screenshots/archive", query)
        except ApiError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Couldn't delete", e.detail)
            return
        except Exception:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Couldn't delete", "Could not reach the server.")
            return
        QApplication.restoreOverrideCursor()

        self.shots_list.clear()
        self.arch_summary.setText(
            f"Deleted {result['deleted']} screenshots and freed about {fmt_bytes(result['freed_bytes'])}."
        )

    # -- Region tab (owner only) -----------------------------------------------

    def _build_region_tab(self) -> QWidget:
        page = QWidget()
        outer = page_layout(page)
        outer.addWidget(make_label("Availability region", "Heading"))
        outer.addWidget(make_label(
            "Pick an employee whose screen shows the availability indicator, load their latest screenshot, "
            "then drag a box around the indicator. Employee computers pick up changes within a minute.",
            "HelpText", wrap=True))

        load_row = QHBoxLayout()
        self.region_employee_combo = QComboBox()
        self.region_employee_combo.setMinimumWidth(260)
        self._register_employee_combo(self.region_employee_combo)
        load_row.addWidget(self.region_employee_combo)
        load_ref_btn = make_button("Load latest screenshot")
        load_ref_btn.clicked.connect(self._load_region_reference)
        load_row.addWidget(load_ref_btn)
        load_row.addStretch()
        outer.addLayout(load_row)

        self.region_image_container = QVBoxLayout()
        outer.addLayout(self.region_image_container)
        self.region_select_label = None

        self.saved_region_label = make_label("", "HelpText", wrap=True)
        outer.addWidget(self.saved_region_label)

        colors_row = QHBoxLayout()
        colors_row.setSpacing(32)

        avail_col = QVBoxLayout()
        avail_col.addWidget(make_label("Available color", "SectionLabel"))
        self.avail_color_btn = make_button("Pick color")
        self.avail_color_hex = None
        self.avail_color_btn.clicked.connect(lambda: self._pick_color("avail"))
        avail_col.addWidget(self.avail_color_btn)
        avail_col.addWidget(make_label("Tolerance", "HelpText"))
        self.avail_tolerance = QSpinBox()
        self.avail_tolerance.setRange(0, 255)
        self.avail_tolerance.setValue(40)
        avail_col.addWidget(self.avail_tolerance)
        colors_row.addLayout(avail_col)

        flagged_col = QVBoxLayout()
        flagged_col.addWidget(make_label("Flagged color (optional)", "SectionLabel"))
        flagged_btns = QHBoxLayout()
        self.flagged_color_btn = make_button("Pick color")
        self.flagged_color_hex = None
        self.flagged_color_btn.clicked.connect(lambda: self._pick_color("flagged"))
        flagged_btns.addWidget(self.flagged_color_btn)
        clear_flagged_btn = make_button("Clear")
        clear_flagged_btn.clicked.connect(self._clear_flagged_color)
        flagged_btns.addWidget(clear_flagged_btn)
        flagged_col.addLayout(flagged_btns)
        flagged_col.addWidget(make_label("Tolerance", "HelpText"))
        self.flagged_tolerance = QSpinBox()
        self.flagged_tolerance.setRange(0, 255)
        self.flagged_tolerance.setValue(40)
        flagged_col.addWidget(self.flagged_tolerance)
        colors_row.addLayout(flagged_col)

        colors_row.addStretch()
        outer.addLayout(colors_row)

        outer.addStretch()
        save_btn = make_button("Save region settings", "primary")
        save_btn.clicked.connect(self._save_region_config)
        outer.addWidget(save_btn)

        self._load_existing_region_config()
        return page

    def _load_existing_region_config(self):
        try:
            cfg = self.client.get("/region-config/admin")
        except Exception:
            cfg = None
        if not cfg:
            self.saved_region_label.setText("No region saved yet.")
            return

        self._saved_region_rect = (cfg["x_pct"], cfg["y_pct"], cfg["w_pct"], cfg["h_pct"])
        self.saved_region_label.setText(
            "A region is saved. Drag a new box to replace it, or just change the colors below."
        )
        self.avail_color_hex = cfg.get("expected_color_hex")
        self.avail_tolerance.setValue(cfg.get("color_tolerance", 40))
        self.flagged_color_hex = cfg.get("flagged_color_hex")
        self.flagged_tolerance.setValue(cfg.get("flagged_color_tolerance", 40))
        self._update_color_button(self.avail_color_btn, self.avail_color_hex)
        self._update_color_button(self.flagged_color_btn, self.flagged_color_hex)

    def _pick_color(self, which: str):
        if which == "avail":
            initial = QColor(self.avail_color_hex or "#00ff00")
        else:
            initial = QColor(self.flagged_color_hex or "#ff0000")
        color = QColorDialog.getColor(initial, self, "Pick color")
        if not color.isValid():
            return
        hex_value = color.name()  # '#rrggbb'
        if which == "avail":
            self.avail_color_hex = hex_value
            self._update_color_button(self.avail_color_btn, hex_value)
        else:
            self.flagged_color_hex = hex_value
            self._update_color_button(self.flagged_color_btn, hex_value)

    def _clear_flagged_color(self):
        self.flagged_color_hex = None
        self._update_color_button(self.flagged_color_btn, None)

    def _update_color_button(self, button: QPushButton, hex_value):
        if hex_value:
            button.setText(hex_value)
            button.setStyleSheet(
                f"background-color: {hex_value}; color: {text_color_for(hex_value)}; "
                f"border: 1px solid {theme.BORDER_STRONG};"
            )
        else:
            button.setText("Pick color")
            button.setStyleSheet("")

    def _load_region_reference(self):
        employee_id = self.region_employee_combo.currentData()
        if employee_id is None:
            QMessageBox.information(self, "No employee", "Select an employee first.")
            return
        try:
            shots = self.client.get(f"/employees/{employee_id}/screenshots", {"limit": 1})
        except ApiError as e:
            QMessageBox.warning(self, "Couldn't load screenshot", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Couldn't load screenshot", "Could not reach the server.")
            return

        if not shots:
            QMessageBox.information(self, "No screenshots", "This employee has no screenshots yet.")
            return

        pixmap = self._fetch_pixmap(shots[0]["file_url"])
        if pixmap is None:
            QMessageBox.warning(self, "Couldn't load screenshot", "The reference image could not be downloaded.")
            return

        while self.region_image_container.count():
            item = self.region_image_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        self.region_select_label = RegionSelectLabel(pixmap)
        self.region_image_container.addWidget(self.region_select_label)

    def _save_region_config(self):
        rect = None
        if self.region_select_label is not None:
            rect = self.region_select_label.get_percent_rect()
        if rect is None:
            rect = self._saved_region_rect
        if rect is None:
            QMessageBox.information(
                self, "No region drawn",
                "Load a reference screenshot and drag a box around the availability indicator.",
            )
            return
        if not self.avail_color_hex:
            QMessageBox.warning(self, "Missing color", "Pick an 'available' color first.")
            return

        x_pct, y_pct, w_pct, h_pct = rect
        body = {
            "label": "Availability indicator",
            "x_pct": x_pct, "y_pct": y_pct, "w_pct": w_pct, "h_pct": h_pct,
            "mode": "color",
            "expected_color_hex": self.avail_color_hex,
            "color_tolerance": self.avail_tolerance.value(),
            "flagged_color_hex": self.flagged_color_hex,
            "flagged_color_tolerance": self.flagged_tolerance.value(),
        }

        try:
            self.client.post("/region-config/admin", body)
        except ApiError as e:
            QMessageBox.warning(self, "Couldn't save", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Couldn't save", "Could not reach the server.")
            return

        self._saved_region_rect = rect
        self.saved_region_label.setText("Saved. Employee computers will pick this up within a minute.")

    # -- Managers tab (owner only) ---------------------------------------------

    def _build_managers_tab(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        left = QVBoxLayout()
        left.addWidget(make_label("Managers", "Heading"))
        self.managers_list = QListWidget()
        self.managers_list.currentItemChanged.connect(self._on_manager_selected)
        left.addWidget(self.managers_list)

        mgr_btn_row = QHBoxLayout()
        add_mgr_btn = make_button("Add manager", "primary")
        add_mgr_btn.clicked.connect(self._add_manager)
        mgr_btn_row.addWidget(add_mgr_btn)
        del_mgr_btn = make_button("Delete manager", "danger")
        del_mgr_btn.clicked.connect(self._delete_manager)
        mgr_btn_row.addWidget(del_mgr_btn)
        left.addLayout(mgr_btn_row)
        layout.addLayout(left, 1)

        right = QVBoxLayout()
        right.addWidget(make_label("Assigned employees", "Heading"))
        right.addWidget(make_label("A manager can only see the employees assigned here.", "HelpText", wrap=True))
        self.assigned_list = QListWidget()
        right.addWidget(self.assigned_list)

        assign_row = QHBoxLayout()
        self.assign_employee_combo = QComboBox()
        self._register_employee_combo(self.assign_employee_combo)
        assign_row.addWidget(self.assign_employee_combo, 1)
        assign_btn = make_button("Assign", "primary")
        assign_btn.clicked.connect(self._assign_employee)
        assign_row.addWidget(assign_btn)
        right.addLayout(assign_row)

        unassign_btn = make_button("Unassign selected")
        unassign_btn.clicked.connect(self._unassign_employee)
        right.addWidget(unassign_btn)
        layout.addLayout(right, 1)

        self._refresh_managers()
        return page

    def _refresh_managers(self, reselect_id=None):
        try:
            managers = self.client.get("/managers")
        except ApiError as e:
            QMessageBox.warning(self, "Couldn't load managers", e.detail)
            managers = []
        except Exception:
            QMessageBox.warning(self, "Couldn't load managers", "Could not reach the server.")
            managers = []

        self._managers_by_id = {m["id"]: m for m in managers}
        self.managers_list.blockSignals(True)
        self.managers_list.clear()
        reselect_row = -1
        for i, m in enumerate(managers):
            item = QListWidgetItem(f"{m['name']} ({m['email']})")
            item.setData(Qt.UserRole, m["id"])
            self.managers_list.addItem(item)
            if reselect_id is not None and m["id"] == reselect_id:
                reselect_row = i
        self.managers_list.blockSignals(False)

        if reselect_row >= 0:
            self.managers_list.setCurrentRow(reselect_row)
        self._on_manager_selected(self.managers_list.currentItem(), None)

    def _on_manager_selected(self, current, previous):
        self.assigned_list.clear()
        if current is None:
            return
        manager = self._managers_by_id.get(current.data(Qt.UserRole))
        if not manager:
            return
        employees_by_id = {e["id"]: e for e in self._last_employees}
        for emp_id in manager["assigned_employee_ids"]:
            name = employees_by_id.get(emp_id, {}).get("name", f"Employee #{emp_id}")
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, emp_id)
            self.assigned_list.addItem(item)

    def _selected_manager_id(self):
        item = self.managers_list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _add_manager(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Add manager")
        dialog.setMinimumWidth(380)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)
        layout.addWidget(make_label("Add manager", "Heading"))
        form = QFormLayout()
        name_input = QLineEdit()
        email_input = QLineEdit()
        password_input = QLineEdit()
        password_input.setEchoMode(QLineEdit.Password)
        form.addRow("Name", name_input)
        form.addRow("Email", email_input)
        form.addRow("Password", password_input)
        layout.addLayout(form)
        create_btn = make_button("Create manager", "primary")
        layout.addWidget(create_btn)

        def submit():
            name, email, password = name_input.text().strip(), email_input.text().strip(), password_input.text()
            if not name or not email or not password:
                QMessageBox.warning(dialog, "Missing info", "Fill in all fields.")
                return
            if len(password) < 8:
                QMessageBox.warning(dialog, "Password too short", "Use at least 8 characters.")
                return
            try:
                self.client.post("/managers", {"name": name, "email": email, "password": password})
            except ApiError as e:
                QMessageBox.warning(dialog, "Couldn't add manager", e.detail)
                return
            except Exception:
                QMessageBox.warning(dialog, "Couldn't add manager", "Could not reach the server.")
                return
            dialog.accept()
            self._refresh_managers()

        create_btn.clicked.connect(submit)
        password_input.returnPressed.connect(submit)
        dialog.exec()

    def _delete_manager(self):
        item = self.managers_list.currentItem()
        if not item:
            QMessageBox.information(self, "No selection", "Select a manager first.")
            return
        manager_id = item.data(Qt.UserRole)
        confirm = QMessageBox.question(self, "Delete manager", f"Delete {item.text()}?")
        if confirm != QMessageBox.Yes:
            return
        try:
            self.client.delete(f"/managers/{manager_id}")
        except ApiError as e:
            QMessageBox.warning(self, "Couldn't delete", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Couldn't delete", "Could not reach the server.")
            return
        self._refresh_managers()

    def _assign_employee(self):
        manager_id = self._selected_manager_id()
        if manager_id is None:
            QMessageBox.information(self, "No manager selected", "Select a manager first.")
            return
        employee_id = self.assign_employee_combo.currentData()
        if employee_id is None:
            QMessageBox.information(self, "No employee selected", "Select an employee first.")
            return
        try:
            self.client.post(f"/managers/{manager_id}/assignments", {"employee_id": employee_id})
        except ApiError as e:
            QMessageBox.warning(self, "Couldn't assign", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Couldn't assign", "Could not reach the server.")
            return
        self._refresh_managers(reselect_id=manager_id)

    def _unassign_employee(self):
        manager_id = self._selected_manager_id()
        assigned_item = self.assigned_list.currentItem()
        if manager_id is None or not assigned_item:
            QMessageBox.information(self, "No selection", "Select a manager and an assigned employee first.")
            return
        employee_id = assigned_item.data(Qt.UserRole)
        try:
            self.client.delete(f"/managers/{manager_id}/assignments/{employee_id}")
        except ApiError as e:
            QMessageBox.warning(self, "Couldn't unassign", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Couldn't unassign", "Could not reach the server.")
            return
        self._refresh_managers(reselect_id=manager_id) 