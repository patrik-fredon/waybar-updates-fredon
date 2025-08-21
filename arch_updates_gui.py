#!/usr/bin/env python3
"""
Arch Linux Update Checker GUI (PyQt6)
Modern, lightweight, Wayland-optimized PyQt6 GUI for update checking and management.
"""

import sys
import os
import threading
from pathlib import Path
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QPushButton,
    QLabel,
    QHBoxLayout,
    QMessageBox,
    QMenuBar,
    QMenu,
)
from PyQt6.QtCore import Qt, pyqtSignal, QObject
from PyQt6.QtGui import QIcon, QAction

# Import backend logic from the original script (assume same directory)
from arch_updates_simple import ArchUpdateChecker


class WorkerSignals(QObject):
    finished = pyqtSignal()
    error = pyqtSignal(str)
    result = pyqtSignal(object)


class UpdateWorker(threading.Thread):
    def __init__(self, checker: ArchUpdateChecker, action: str, signals: WorkerSignals):
        super().__init__()
        self.checker = checker
        self.action = action
        self.signals = signals

    def run(self):
        try:
            if self.action == "check":
                result = self.checker.check_all_updates()
                self.signals.result.emit(result)
            elif self.action == "update":
                self.checker.execute_terminal_update()
                self.signals.result.emit("Update process finished.")
            self.signals.finished.emit()
        except Exception as e:
            self.signals.error.emit(str(e))
            self.signals.finished.emit()


class ArchUpdatesMainWindow(QMainWindow):

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Arch Linux Updates GUI")
        # Explicitly load config from update_config_gui.json
        config_path = str(Path(__file__).parent / "update_config_gui.json")
        self.checker = ArchUpdateChecker(config_path=config_path)
        self.config = self.checker.config

        # Window size and centering from config
        gui_cfg = self.config.get("gui", {})
        width = gui_cfg.get("window_width", 420)
        height = gui_cfg.get("window_height", 260)
        self.setMinimumWidth(width)
        self.setMinimumHeight(height)
        self.resize(width, height)
        self._window_width = width
        self._window_height = height
        self.setWindowFlag(Qt.WindowType.Window)
        self.setWindowIcon(QIcon.fromTheme("system-software-update"))
        if gui_cfg.get("centered", True):
            self.center_on_screen(width, height)

        # Central widget and layout
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout()
        layout.setSpacing(gui_cfg.get("button_spacing", 5))
        central.setLayout(layout)

        # Status label
        self.status_label = QLabel("Welcome! Click a button to begin.")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status_label)

        # Dynamic command buttons from config
        from functools import partial

        self.command_buttons = []
        for btn_cfg in self.config.get("buttons", []):
            label = btn_cfg.get("label", "Button")
            icon = btn_cfg.get("icon", "")
            cmd = btn_cfg.get("command", [])
            # Allow per-button override for show_post_command_info
            btn_show_post_info = btn_cfg.get(
                "show_post_command_info",
                self.config.get("show_post_command_info", True),
            )
            btn = QPushButton(f"{icon} {label}" if icon else label)
            btn.setMinimumHeight(gui_cfg.get("button_height", 38))
            btn.clicked.connect(partial(self.run_in_terminal, cmd, btn_show_post_info))
            layout.addWidget(btn)
            self.command_buttons.append(btn)

        # Settings, reload config, clear cache, exit
        self.settings_btn = QPushButton("Settings")
        self.settings_btn.setMinimumHeight(gui_cfg.get("button_height", 38))
        self.settings_btn.clicked.connect(self.on_settings)
        layout.addWidget(self.settings_btn)

        self.reload_btn = QPushButton("Reload Config")
        self.reload_btn.setMinimumHeight(gui_cfg.get("button_height", 38))
        self.reload_btn.clicked.connect(self.on_reload_config)
        layout.addWidget(self.reload_btn)

        self.clear_cache_btn = QPushButton("Clear Cache")
        self.clear_cache_btn.setMinimumHeight(gui_cfg.get("button_height", 38))
        self.clear_cache_btn.clicked.connect(self.on_clear_cache)
        layout.addWidget(self.clear_cache_btn)

        self.exit_btn = QPushButton("Exit")
        self.exit_btn.setMinimumHeight(gui_cfg.get("button_height", 38))
        self.exit_btn.clicked.connect(self.close)
        layout.addWidget(self.exit_btn)

        # Menu bar (for config/cache management)
        menubar = QMenuBar(self)
        self.setMenuBar(menubar)
        file_menu = QMenu("File", self)
        menubar.addMenu(file_menu)
        reload_action = QAction("Reload Config", self)
        reload_action.triggered.connect(self.on_reload_config)
        file_menu.addAction(reload_action)
        clear_cache_action = QAction("Clear Cache", self)
        clear_cache_action.triggered.connect(self.on_clear_cache)
        file_menu.addAction(clear_cache_action)
        file_menu.addSeparator()
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        # Stylesheet from config colors
        colors = self.config.get("update_settings", {}).get("colors", {})
        gui_cfg = self.config.get("gui", {})
        width = gui_cfg.get("window_width", 420)
        height = gui_cfg.get("window_height", 260)
        btn_height = gui_cfg.get("button_height", 38)
        button_width = gui_cfg.get("button_width", 20)
        button_border_width = gui_cfg.get("button_border_width", 2)
        button_shadow_blur = gui_cfg.get("button_shadow_blur", 8)
        self.setStyleSheet(
            f"""
            QMainWindow {{
                background: #232629;
                max-width: {width}px;
                height: auto ;
                margin: 5px 5px;
              }}
            QLabel {{ color: {colors.get('updates_available', '#f9c74f')}; font-size: 16px; }}
            QPushButton {{
                background: {colors.get('button', '#277da1')};
                color: {colors.get('button_text', '#fff')};
                border-radius: 6px;
                font-size: 15px;
                margin: 0 auto;
                padding: 5px;
                max-width: {button_width}px;
                border: {button_border_width}px solid {colors.get('button_border', '#f9c74f')};
                box-shadow: 0 2px {button_shadow_blur}px {colors.get('button_shadow', 'rgba(0,0,0,0.2)')};
            }}
            QPushButton:hover {{ background: {colors.get('button_hover', '#f9c74f')}; color: #232629; }}
            QPushButton:pressed {{ background: {colors.get('button_pressed', '#588157')}; color: #fff; }}
            QMenuBar {{ background: #232629; color: #fff; }}
            QMenu {{ background: #232629; color: #fff; }}
        """
        )

        # Threading signals
        self.worker_signals = WorkerSignals()
        self.worker_signals.result.connect(self.on_worker_result)
        self.worker_signals.error.connect(self.on_worker_error)
        self.worker_signals.finished.connect(self.on_worker_finished)
        self._worker = None

    def center_on_screen(self, width, height):
        # Center the window on the current screen (Wayland/Hyprland compatible)
        screen = QApplication.primaryScreen()
        if screen:
            screen_geometry = screen.geometry()
            x = screen_geometry.x() + (screen_geometry.width() - width) // 2
            y = screen_geometry.y() + (screen_geometry.height() - height) // 2
            self.move(x, y)

    def run_in_terminal(self, cmd, show_post_info=None):
        """Open the default terminal emulator and run the given command list, wait for completion, then optionally show post-command info."""
        from PyQt6.QtCore import QProcess
        import shutil
        import json

        # show_post_info is now passed per-button
        if show_post_info is None:
            show_post_info = self.config.get("show_post_command_info", True)
        # Try common terminal emulators for Wayland/Arch
        terminal_cmds = [
            ["xdg-terminal", "-e"] + cmd,
            ["foot", "-e"] + cmd,
            ["kitty", "-e"] + cmd,
            ["alacritty", "-e"] + cmd,
            ["gnome-terminal", "--"] + cmd,
            ["konsole", "-e"] + cmd,
            ["xterm", "-e"] + cmd,
        ]
        for tcmd in terminal_cmds:
            if shutil.which(tcmd[0]):
                self.status_label.setText(
                    f"Launched: {' '.join(cmd)} (waiting for completion...)"
                )
                self.process = QProcess(self)
                # Set process to open terminal and run command
                self.process.finished.connect(
                    lambda exitCode, exitStatus: self.on_terminal_finished(
                        cmd, show_post_info
                    )
                )
                self.process.start(tcmd[0], tcmd[1:])
                return
        self.status_label.setText(
            "<span style='color:#e63946'>No supported terminal emulator found.</span>"
        )

    def on_terminal_finished(self, cmd, show_post_info):
        """Called when the terminal process finishes. Optionally run --check and update status label. Bring GUI to front."""
        # Clean up process reference
        if hasattr(self, "process"):
            self.process = None
        # Bring window to front
        self.activateWindow()
        self.raise_()
        if show_post_info:
            import subprocess
            import json

            try:
                # Run this script with --check and parse output
                script_path = str(Path(__file__).absolute())
                config_path = str(Path(__file__).parent / "update_config_gui.json")
                result = subprocess.run(
                    [sys.executable, script_path, "--config", config_path, "--check"],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                output = result.stdout.strip()
                # Try to parse JSON output
                try:
                    data = json.loads(output)
                    # If output is a dict with 'text', show it
                    if isinstance(data, dict) and "text" in data:
                        self.status_label.setText(data["text"])
                    else:
                        self.status_label.setText(str(data))
                except Exception:
                    self.status_label.setText(output)
            except Exception as e:
                self.status_label.setText(
                    f"<span style='color:#e63946'>Error: {e}</span>"
                )
        else:
            self.status_label.setText("Command finished.")

    def on_worker_result(self, result):
        if isinstance(result, dict):
            total = result.get("total", 0)
            pacman = result.get("pacman", 0)
            yay = result.get("yay", 0)
            paru = result.get("paru", 0)
            self.status_label.setText(
                f"<b>Updates:</b> {total} (Pacman: {pacman}, AUR: {max(yay, paru)})"
            )
        else:
            self.status_label.setText(str(result))

    # No check_btn or update_btn; just update status label

    def on_worker_error(self, error):
        self.status_label.setText(f"<span style='color:#e63946'>Error: {error}</span>")

    # No check_btn or update_btn; just update status label

    def on_worker_finished(self):
        pass

    def on_settings(self):
        QMessageBox.information(
            self, "Settings", "Settings dialog not implemented yet."
        )

    def on_reload_config(self):
        self.checker.config = self.checker.load_config()
        self.config = self.checker.config
        gui_cfg = self.config.get("gui", {})
        width = gui_cfg.get("window_width", 420)
        height = gui_cfg.get("window_height", 260)
        self.setMinimumWidth(width)
        self.setMinimumHeight(height)
        self.resize(width, height)
        self._window_width = width
        self._window_height = height
        QMessageBox.information(self, "Config Reloaded", "Configuration reloaded.")

    def on_clear_cache(self):
        try:
            if self.checker.cache_file.exists():
                self.checker.cache_file.unlink()
            QMessageBox.information(self, "Cache Cleared", "Update cache cleared.")
        except Exception as e:
            QMessageBox.warning(self, "Error", f"Could not clear cache: {e}")


def main():
    app = QApplication(sys.argv)
    window = ArchUpdatesMainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
