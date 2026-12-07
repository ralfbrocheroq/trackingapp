import sys
import hashlib
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon, QMenu
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QIcon, QAction
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from app.core.config import load_config, is_configured, CONFIG_DIR
from app.core.updater import Updater
from app.resources.icon import make_icon
from app.resources.theme import apply_theme
from app.ui.mode_select import ModeSelectDialog
from app.ui.employee_window import EmployeeWindow
from app.ui.admin_window import AdminLoginDialog, AdminWindow


class SingleInstance(QObject):
    """
    Makes sure only one Watchtower runs per config folder. A second launch pokes the first one
    (which brings its window to the front) and exits.
    """
    activated = Signal()

    def __init__(self, key: str):
        super().__init__()
        digest = hashlib.md5(key.encode("utf-8")).hexdigest()[:12]
        self.name = f"watchtower-{digest}"
        self.server = None

    def already_running(self) -> bool:
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if socket.waitForConnected(300):
            socket.write(b"show")
            socket.flush()
            socket.waitForBytesWritten(300)
            socket.disconnectFromServer()
            return True

        QLocalServer.removeServer(self.name)  # clears a leftover from a crashed run
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._on_connection)
        self.server.listen(self.name)
        return False

    def _on_connection(self):
        connection = self.server.nextPendingConnection()
        if connection is not None:
            connection.disconnectFromServer()
        self.activated.emit()


def bring_to_front(window):
    if window is None:
        return
    window.showNormal()
    window.raise_()
    window.activateWindow()


def build_tray(app: QApplication, window, icon: QIcon) -> QSystemTrayIcon:
    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip("Watchtower")

    menu = QMenu()
    open_action = QAction("Open Watchtower", menu)
    open_action.triggered.connect(lambda: bring_to_front(window))
    menu.addAction(open_action)
    menu.addSeparator()
    quit_action = QAction("Quit", menu)

    def quit_app():
        request_quit = getattr(window, "request_quit", None)
        allowed = request_quit() if request_quit else True
        if allowed:
            tray.hide()
            app.quit()

    quit_action.triggered.connect(quit_app)
    menu.addAction(quit_action)

    tray.setContextMenu(menu)
    tray._menu = menu  # keep a reference, or Qt drops the menu

    def on_activated(reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            bring_to_front(window)

    tray.activated.connect(on_activated)

    if hasattr(window, "hidden_to_tray"):
        notified = {"done": False}

        def on_hidden():
            if notified["done"]:
                return
            notified["done"] = True
            tray.showMessage(
                "Watchtower is still running",
                "It keeps working in the background. Use the tray icon to open it or quit.",
                QSystemTrayIcon.Information,
                5000,
            )

        window.hidden_to_tray.connect(on_hidden)

    tray.show()
    return tray


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Watchtower")
    app.setQuitOnLastWindowClosed(True)
    apply_theme(app)
    icon = make_icon()
    app.setWindowIcon(icon)

    instance = SingleInstance(CONFIG_DIR)
    if instance.already_running():
        sys.exit(0)

    config = load_config()

    if not is_configured(config):
        setup_dialog = ModeSelectDialog()
        if setup_dialog.exec() != ModeSelectDialog.Accepted:
            sys.exit(0)
        config = load_config()

    window = None
    tray = None
    start_hidden = "--minimized" in sys.argv

    if config["mode"] == "employee":
        window = EmployeeWindow()
        tray_ok = QSystemTrayIcon.isSystemTrayAvailable()
        window.tray_available = tray_ok
        if tray_ok:
            app.setQuitOnLastWindowClosed(False)  # closing the window keeps tracking in the tray
            tray = build_tray(app, window, icon)
        if not (tray_ok and start_hidden):
            window.show()

    elif config["mode"] == "admin":
        login = AdminLoginDialog(config["server_url"])
        if login.exec() != AdminLoginDialog.Accepted:
            sys.exit(0)
        window = AdminWindow(login.client, login.admin_name, login.role)
        window.show()

    else:
        QMessageBox.critical(
            None, "Watchtower",
            "Your config file has an unrecognized mode. Delete ~/.watchtower/config.json and restart.",
        )
        sys.exit(1)

    instance.activated.connect(lambda: bring_to_front(window))

    def quit_for_update():
        """Called by the updater right after it launches the installer."""
        if tray is not None:
            tray.hide()
        app.quit()

    # The updater only runs the installer when window.is_working() is False
    # (AdminWindow has no is_working, so it counts as "not working").
    updater = Updater(window, quit_callback=quit_for_update)
    updater.start()

    app._keep = (instance, tray, updater)  # keep references alive for the life of the app
    sys.exit(app.exec())


if __name__ == "__main__":
    main()