"""System tray integration with portable autostart support."""

import os
import platform
import plistlib
import sys
import webbrowser
from pathlib import Path
from xml.sax.saxutils import escape

from PyQt6.QtCore import QStandardPaths
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

from src.core.update import releases_page_url


class TrayManager:
    def __init__(self, app, hud) -> None:
        self.app, self.hud = app, hud

        # Resolve the icon relative to the package.
        icon = Path(__file__).parents[1] / "assets" / "icon.svg"
        self.tray = QSystemTrayIcon(QIcon(str(icon)), app)

        menu = QMenu()
        menu.addAction("Show Glint", self.show_hud)
        menu.addAction("Settings", hud.open_settings)
        menu.addAction("Edit Layout", hud.enter_edit_mode)

        self.get_update_action = QAction("Get update", menu)
        self.get_update_action.triggered.connect(self.open_releases)
        self.get_update_action.setVisible(False)
        menu.addAction(self.get_update_action)

        self.startup_action = QAction("Run on Startup", menu, checkable=True)
        self.startup_action.setChecked(self.startup_path().exists())
        self.startup_action.triggered.connect(self.toggle_startup)
        menu.addAction(self.startup_action)

        menu.addSeparator()
        menu.addAction("Exit", self.exit_app)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.on_activated)
        self.tray.show()

    @staticmethod
    def startup_path() -> Path:
        if platform.system() == "Linux" and os.environ.get("SNAP_USER_DATA"):
            return Path(os.environ["SNAP_USER_DATA"]) / ".config/autostart/glint.desktop"
        if platform.system() == "Windows":
            return (
                Path(os.environ.get("APPDATA", Path.home())) / "Microsoft/Windows/Start Menu/Programs/Startup/Glint.cmd"
            )

        if platform.system() == "Darwin":
            return Path.home() / "Library/LaunchAgents/dev.zford.glint.plist"

        return (
            Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.ConfigLocation))
            / "autostart/glint.desktop"
        )

    @staticmethod
    def _launch_arguments() -> list[str]:
        if platform.system() == "Linux" and os.environ.get("SNAP_NAME"):
            return [f"/snap/bin/{os.environ['SNAP_NAME']}.glint"]
        # Frozen builds run their bundled binary directly; source checkouts
        # must go through the interpreter with -m src.
        if getattr(sys, "frozen", False):
            return [sys.executable]

        return [sys.executable, "-m", "src"]

    @staticmethod
    def _startup_content() -> str:
        args = list(TrayManager._launch_arguments())
        system = platform.system()

        def shell_quote(value: str) -> str:
            # Quote Windows paths containing spaces or shell metacharacters.
            needs_quotes = " " in value

            if system == "Windows":
                needs_quotes = needs_quotes or any(char in value for char in "&|<>^()")

            return f'"{value}"' if needs_quotes else value

        if system == "Windows":
            # @start swallows the first quoted token as a window title.
            return '@start "" ' + " ".join(shell_quote(arg) for arg in args) + "\n"

        if system == "Darwin":
            entries = "".join(f"<string>{escape(arg)}</string>" for arg in args)
            return (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<plist version="1.0"><dict>'
                "<key>Label</key><string>dev.zford.glint</string>"
                f"<key>ProgramArguments</key><array>{entries}</array>"
                "<key>RunAtLoad</key><true/></dict></plist>"
            )

        # Linux desktop-entry Exec values have their own escaping rules.
        exec_value = " ".join(shell_quote(arg) for arg in args)
        return f"[Desktop Entry]\nType=Application\nName=Glint\nExec={exec_value}\nX-GNOME-Autostart-enabled=true\n"

    @staticmethod
    def sync_startup() -> None:
        """Point an existing autostart entry at this build.

        Release archives extract into a versioned folder, so the path saved
        when startup was enabled stops launching Glint after an upgrade.
        Refresh that entry on startup. A missing entry stays missing, and
        Linux and macOS entries keep their other keys, including a disabled
        state.
        """
        path = TrayManager.startup_path()
        if not path.is_file():
            return
        system = platform.system()
        if system == "Darwin":
            TrayManager._sync_launch_agent(path)
            return
        desired = TrayManager._startup_content()
        try:
            current = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return
        if system != "Windows":
            desired = TrayManager._refresh_desktop_exec(current, desired)
        if current == desired:
            return
        try:
            path.write_text(desired, encoding="utf-8")
        except OSError:
            return

    @staticmethod
    def _sync_launch_agent(path: Path) -> None:
        """Update only ProgramArguments in an existing macOS LaunchAgent plist."""
        try:
            raw = path.read_bytes()
            data = plistlib.loads(raw)
        except Exception:  # noqa: BLE001 - Corrupt or partial plists must not stop startup.
            return
        if not isinstance(data, dict) or "ProgramArguments" not in data:
            return
        args = list(TrayManager._launch_arguments())
        if data["ProgramArguments"] == args:
            return
        data["ProgramArguments"] = args
        fmt = plistlib.FMT_BINARY if raw.startswith(b"bplist") else plistlib.FMT_XML
        try:
            path.write_bytes(plistlib.dumps(data, fmt=fmt))
        except Exception:  # noqa: BLE001 - Unserializable or unwritable plists must not stop startup.
            return

    @staticmethod
    def _refresh_desktop_exec(current: str, generated: str) -> str:
        """Swap in the generated Exec line and keep every other key.

        A desktop entry can be disabled without being deleted (Hidden=true or
        X-GNOME-Autostart-enabled=false), so only the launch command changes.
        """
        exec_line = next(line for line in generated.splitlines() if line.startswith("Exec="))
        lines = current.splitlines(keepends=True)
        group = None
        for index, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith("["):
                group = stripped
            elif group == "[Desktop Entry]" and line.startswith("Exec="):
                lines[index] = exec_line + line[len(line.rstrip("\r\n")) :]
        return "".join(lines)

    def toggle_startup(self, enabled: bool) -> None:
        path = self.startup_path()

        try:
            if not enabled:
                path.unlink(missing_ok=True)
                return

            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self._startup_content(), encoding="utf-8")

        except OSError:
            self.startup_action.setChecked(not enabled)

    def show_hud(self) -> None:
        screen = self.app.primaryScreen()
        if screen is not None:
            # ZFordDev: Bring Glint back when its old monitor is gone.
            frame = self.hud.frameGeometry()
            frame.moveCenter(screen.availableGeometry().center())
            self.hud.move(frame.topLeft())
        self.hud.show()
        self.hud.raise_()
        self.hud.activateWindow()

    def set_update_available(self, available: bool) -> None:
        self.get_update_action.setVisible(available)

    def open_releases(self) -> None:
        # Glint never self-updates; opening the release page hands
        # the decision to the user.
        url = releases_page_url()

        if url is not None:
            webbrowser.open(url)

    def on_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_hud()

    def exit_app(self) -> None:
        # Keep the tray available until the shared shutdown path has
        # joined both workers.
        self.hud.shutdown()
