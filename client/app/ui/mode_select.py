from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QStackedWidget, QWidget, QMessageBox
)

from app.core.config import update_config
from app.core.api_client import ApiClient, ApiError, setup_status, normalize_server_url


def _label(text, name=None, wrap=False):
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


class ModeSelectDialog(QDialog):
    """
    Shown once, on first launch. Result: config.json has mode/server_url
    (and agent_token + employee_name, if Employee mode) written to it.
    """

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Watchtower setup")
        self.setMinimumWidth(440)
        self.chosen_mode = None

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_choice_page())
        self.stack.addWidget(self._build_admin_page())
        self.stack.addWidget(self._build_employee_page())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(self.stack)

    def _page_layout(self, page: QWidget) -> QVBoxLayout:
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        return layout

    def _build_choice_page(self) -> QWidget:
        page = QWidget()
        layout = self._page_layout(page)
        layout.addWidget(_label("Welcome to Watchtower", "PageTitle"))
        layout.addWidget(_label("Who will use this computer?", "HelpText"))
        layout.addSpacing(8)

        admin_btn = QPushButton("Admin: manage employees and view reports")
        admin_btn.setMinimumHeight(40)
        admin_btn.clicked.connect(lambda: self._go_to(1, "admin"))
        employee_btn = QPushButton("Employee: track my work time")
        employee_btn.setMinimumHeight(40)
        employee_btn.clicked.connect(lambda: self._go_to(2, "employee"))

        layout.addWidget(admin_btn)
        layout.addWidget(employee_btn)
        layout.addStretch()
        return page

    def _go_to(self, index: int, mode: str):
        self.chosen_mode = mode
        self.stack.setCurrentIndex(index)

    def _button_row(self, on_continue) -> QHBoxLayout:
        row = QHBoxLayout()
        back_btn = QPushButton("Back")
        back_btn.clicked.connect(lambda: self.stack.setCurrentIndex(0))
        continue_btn = QPushButton("Continue")
        continue_btn.setObjectName("PrimaryButton")
        continue_btn.clicked.connect(on_continue)
        row.addWidget(back_btn)
        row.addStretch()
        row.addWidget(continue_btn)
        return row

    # -- Admin ---------------------------------------------------------------

    def _build_admin_page(self) -> QWidget:
        page = QWidget()
        layout = self._page_layout(page)
        layout.addWidget(_label("Admin setup", "PageTitle"))
        layout.addWidget(_label("Server address", "SectionLabel"))
        self.admin_server_input = QLineEdit()
        self.admin_server_input.setPlaceholderText("http://192.168.1.25:4000")
        self.admin_server_input.returnPressed.connect(self._submit_admin)
        layout.addWidget(self.admin_server_input)
        layout.addWidget(_label("This is the address shown when the server starts.", "HelpText"))
        layout.addStretch()
        layout.addLayout(self._button_row(self._submit_admin))
        return page

    def _submit_admin(self):
        server_url = normalize_server_url(self.admin_server_input.text())
        if not server_url:
            QMessageBox.warning(self, "Missing info", "Enter the server address.")
            return
        try:
            setup_status(server_url)
        except ApiError as e:
            QMessageBox.warning(self, "Can't use this server", f"The server responded with an error:\n{e.detail}")
            return
        except Exception:
            QMessageBox.warning(
                self, "Can't reach server",
                "Check the address, and that the server is running and allowed through the firewall.",
            )
            return

        update_config(mode="admin", server_url=server_url)
        self.accept()

    # -- Employee --------------------------------------------------------------

    def _build_employee_page(self) -> QWidget:
        page = QWidget()
        layout = self._page_layout(page)
        layout.addWidget(_label("Employee setup", "PageTitle"))

        layout.addWidget(_label("Server address", "SectionLabel"))
        self.emp_server_input = QLineEdit()
        self.emp_server_input.setPlaceholderText("http://192.168.1.25:4000")
        layout.addWidget(self.emp_server_input)

        layout.addWidget(_label("Your name", "SectionLabel"))
        self.emp_name_input = QLineEdit()
        layout.addWidget(self.emp_name_input)

        layout.addWidget(_label("Agent token", "SectionLabel"))
        self.emp_token_input = QLineEdit()
        self.emp_token_input.setEchoMode(QLineEdit.Password)
        self.emp_token_input.returnPressed.connect(self._submit_employee)
        layout.addWidget(self.emp_token_input)
        layout.addWidget(_label("Your admin gives you this token when they add you.", "HelpText"))

        layout.addStretch()
        layout.addLayout(self._button_row(self._submit_employee))
        return page

    def _submit_employee(self):
        server_url = normalize_server_url(self.emp_server_input.text())
        name = self.emp_name_input.text().strip()
        token = self.emp_token_input.text().strip()
        if not server_url or not name or not token:
            QMessageBox.warning(self, "Missing info", "Fill in all three fields.")
            return

        try:
            # Verifies both the address and the token before anything is saved.
            ApiClient(server_url, token=token).get("/region-config/agent")
        except ApiError as e:
            if e.status_code == 401:
                QMessageBox.warning(
                    self, "Token not accepted",
                    "The server didn't accept that agent token. Check it with your admin.",
                )
            else:
                QMessageBox.warning(self, "Server error", e.detail)
            return
        except Exception:
            QMessageBox.warning(self, "Can't reach server", "Check the address, and that the server is running.")
            return

        update_config(mode="employee", server_url=server_url, employee_name=name, agent_token=token)
        self.accept()