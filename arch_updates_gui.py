#!/usr/bin/env python3
"""
Arch Linux Update Checker GUI (PyQt6) - Refactored
Modern, lightweight, Wayland-optimized PyQt6 GUI for update checking and management.
Eliminated terminal pop-ups and implemented non-blocking operations with QRunnable workers.
"""

import sys
import os
import asyncio
import subprocess
import json
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple
from functools import partial

from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLabel,
    QProgressBar,
    QInputDialog,
    QMessageBox,
    QMenuBar,
    QMenu,
    QFrame,
    QLineEdit,
)
from PyQt6.QtCore import (
    Qt,
    pyqtSignal,
    QObject,
    QRunnable,
    QThreadPool,
    QTimer,
    QEventLoop,
)
from PyQt6.QtGui import QIcon, QAction, QFont, QCloseEvent

# Import backend logic
from arch_updates_simple import ArchUpdateChecker

# Memory-based state management - no external dependencies required


class WorkerSignals(QObject):
    """Type-safe signal definitions for worker communication"""

    started = pyqtSignal()
    progress = pyqtSignal(int, str)  # progress_percent, status_message
    result = pyqtSignal(object)  # Generic result object
    error = pyqtSignal(str, Exception)  # error_message, exception
    finished = pyqtSignal()
    password_requested = pyqtSignal(str)  # password_prompt_message
    password_provided = pyqtSignal(str)  # password_value
    password_cancelled = pyqtSignal()  # password input cancelled


class CommandWorker(QRunnable):
    """QRunnable worker for executing commands asynchronously"""

    def __init__(
        self,
        command: List[str],
        working_directory: Optional[Path] = None,
        requires_password: bool = False,
    ):
        super().__init__()
        self.signals = WorkerSignals()
        self.command = command
        self.working_directory = working_directory or Path.cwd()
        self.requires_password = requires_password
        self._is_cancelled = False
        self.password = None
        self._event_loop = None
        self._waiting_for_password = False

    def cancel(self):
        """Cancel the running operation"""
        self._is_cancelled = True

    def set_password(self, password: str):
        """Set the password for sudo commands"""
        self.password = password

    def _wait_for_password(self):
        """Wait for password input using QEventLoop instead of busy waiting"""
        if self.password:
            return True

        self._event_loop = QEventLoop()
        self._waiting_for_password = True

        # Connect signals for password handling
        self.signals.password_provided.connect(self._on_password_provided)
        self.signals.password_cancelled.connect(self._on_password_cancelled)

        # Request password from main thread
        self.signals.password_requested.emit("Enter sudo password:")

        # Wait for password or cancellation
        self._event_loop.exec()

        # Clean up
        self.signals.password_provided.disconnect(self._on_password_provided)
        self.signals.password_cancelled.disconnect(self._on_password_cancelled)
        self._waiting_for_password = False

        return self.password is not None

    def _on_password_provided(self, password: str):
        """Handle password provided signal"""
        self.password = password
        if self._event_loop and self._waiting_for_password:
            self._event_loop.quit()

    def _on_password_cancelled(self):
        """Handle password cancelled signal"""
        if self._event_loop and self._waiting_for_password:
            self._event_loop.quit()

    def run(self):
        """Execute the command in a separate thread"""
        try:
            self.signals.started.emit()

            if self._is_cancelled:
                return

            # Handle password-requiring commands
            if self.requires_password and any("sudo" in arg for arg in self.command):
                if not self.password:
                    # Wait for password using proper event loop instead of busy waiting
                    if not self._wait_for_password():
                        raise RuntimeError("Password input was cancelled or timed out")

                self._execute_with_password()
            else:
                self._execute_normal_command()
        except Exception as e:
            self.signals.error.emit(str(e), e)
        finally:
            self.signals.finished.emit()

    def _execute_normal_command(self):
        """Execute a normal command without password"""
        try:
            self.signals.progress.emit(10, "Starting command execution...")

            process = subprocess.Popen(
                self.command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=str(self.working_directory),
            )

            self.signals.progress.emit(50, "Executing command...")

            stdout, stderr = process.communicate()

            if self._is_cancelled:
                process.terminate()
                return

            self.signals.progress.emit(90, "Processing results...")

            result = {
                "returncode": process.returncode,
                "stdout": stdout,
                "stderr": stderr,
                "command": " ".join(self.command),
            }

            self.signals.result.emit(result)

        except Exception as e:
            self.signals.error.emit(f"Command execution failed: {str(e)}", e)

    def _execute_with_password(self):
        """Execute a sudo command with password"""
        try:
            self.signals.progress.emit(10, "Preparing sudo command...")

            # Use Python to execute with password
            expect_script = f"""
import subprocess
import sys

password = {repr(self.password)}
command = {self.command!r}

try:
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )

    stdout, stderr = process.communicate(input=password + '\\n')
    print(f"RETURNCODE:{{process.returncode}}")
    print(stdout, end='')
    print(stderr, file=sys.stderr, end='')

except Exception as e:
    print(f"ERROR:{{str(e)}}", file=sys.stderr)
"""

            self.signals.progress.emit(30, "Executing sudo command...")

            process = subprocess.Popen(
                [sys.executable, "-c", expect_script],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=str(self.working_directory),
            )

            stdout, stderr = process.communicate()

            if self._is_cancelled:
                process.terminate()
                return

            self.signals.progress.emit(80, "Processing sudo results...")

            # Parse the output
            lines = stdout.split("\\n")
            returncode = 0
            actual_stdout = stdout
            actual_stderr = stderr

            for i, line in enumerate(lines):
                if line.startswith("RETURNCODE:"):
                    returncode = int(line.split(":")[1])
                    actual_stdout = "\\n".join(lines[i + 1 :])
                    break
                elif line.startswith("ERROR:"):
                    raise RuntimeError(line[6:])

            result = {
                "returncode": returncode,
                "stdout": actual_stdout,
                "stderr": actual_stderr,
                "command": " ".join(self.command),
            }

            self.signals.result.emit(result)

        except Exception as e:
            self.signals.error.emit(f"Sudo command execution failed: {str(e)}", e)


class MemoryManager:
    """In-memory state management for command execution progress tracking"""

    def __init__(self, max_entries: int = 1000):
        self.max_entries = max_entries
        self._storage: Dict[str, Dict[str, Any]] = {}
        self._access_order: List[str] = []
        self._is_initialized = True

    @property
    def is_connected(self) -> bool:
        """Check if the memory manager is operational"""
        return self._is_initialized

    def store_state(self, key: str, data: Dict[str, Any]) -> bool:
        """Store state data in memory with automatic cleanup"""
        try:
            # Remove existing entry if present
            if key in self._storage:
                self._access_order.remove(key)

            # Add new entry
            self._storage[key] = {
                "key": key,
                "data": data,
                "timestamp": os.times()[4],
                "created_at": os.times()[4],
            }

            # Update access order
            self._access_order.append(key)

            # Cleanup if we exceed max entries
            self._cleanup_old_entries()

            return True
        except Exception as e:
            print(f"State storage failed: {e}", file=sys.stderr)
            return False

    def retrieve_state(self, key: str) -> Optional[Dict[str, Any]]:
        """Retrieve state data from memory"""
        try:
            if key in self._storage:
                # Update access order
                self._access_order.remove(key)
                self._access_order.append(key)

                return self._storage[key]["data"]

        except Exception as e:
            print(f"State retrieval failed: {e}", file=sys.stderr)

        return None

    def delete_state(self, key: str) -> bool:
        """Delete state data from memory"""
        try:
            if key in self._storage:
                del self._storage[key]
                self._access_order.remove(key)
                return True
            return False
        except Exception as e:
            print(f"State deletion failed: {e}", file=sys.stderr)
            return False

    def list_keys(self) -> List[str]:
        """List all stored keys"""
        return list(self._storage.keys())

    def get_stats(self) -> Dict[str, Any]:
        """Get memory manager statistics"""
        return {
            "total_entries": len(self._storage),
            "max_entries": self.max_entries,
            "memory_usage_mb": len(json.dumps(self._storage)) / (1024 * 1024),
            "oldest_entry": min(
                (entry["created_at"] for entry in self._storage.values()), default=None
            ),
            "newest_entry": max(
                (entry["created_at"] for entry in self._storage.values()), default=None
            ),
        }

    def clear_all(self) -> bool:
        """Clear all stored state data"""
        try:
            self._storage.clear()
            self._access_order.clear()
            return True
        except Exception as e:
            print(f"Clear all failed: {e}", file=sys.stderr)
            return False

    def _cleanup_old_entries(self):
        """Clean up old entries based on LRU policy"""
        try:
            while len(self._storage) > self.max_entries:
                # Remove the least recently used entry
                oldest_key = self._access_order.pop(0)
                del self._storage[oldest_key]
        except Exception as e:
            print(f"Cleanup failed: {e}", file=sys.stderr)


class ArchUpdatesMainWindow(QMainWindow):
    """Main window for Arch Linux Updates GUI with modern threading"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Arch Linux Updates GUI")
        self.setWindowIcon(QIcon.fromTheme("system-software-update"))

        # Initialize components
        config_path = Path(__file__).parent / "update_config_gui.json"
        self.checker = ArchUpdateChecker(config_path=str(config_path))
        self.config = self.checker.config

        # Memory-based state management
        self.state_manager = MemoryManager()

        # Thread pool for async operations
        self.thread_pool = QThreadPool()
        self.thread_pool.setMaxThreadCount(4)

        # Worker management
        self.current_workers = {}
        self.worker_id_counter = 0

        # Setup UI
        self._setup_ui()

        # Load saved state
        self._load_saved_state()

    def _setup_ui(self):
        """Setup the main user interface"""
        central = QWidget()
        self.setCentralWidget(central)

        # Main layout
        main_layout = QVBoxLayout()
        central.setLayout(main_layout)

        # Window configuration
        gui_cfg = self.config.get("gui", {})
        width = gui_cfg.get("window_width", 420)
        height = gui_cfg.get("window_height", 260)
        self.setMinimumWidth(width)
        self.setMinimumHeight(height)
        self.resize(width, height)

        if gui_cfg.get("centered", True):
            self._center_on_screen(width, height)

        # Status section
        status_group = QFrame()
        status_group.setFrameStyle(QFrame.Shape.StyledPanel)
        status_layout = QVBoxLayout()
        status_group.setLayout(status_layout)

        self.status_label = QLabel("Welcome! Click a button to begin.")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumHeight(40)
        status_layout.addWidget(self.status_label)

        # Progress section
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setMinimumHeight(20)
        status_layout.addWidget(self.progress_bar)

        main_layout.addWidget(status_group)

        # Buttons section
        buttons_layout = QVBoxLayout()
        buttons_layout.setSpacing(gui_cfg.get("button_spacing", 5))

        # Dynamic command buttons
        self.command_buttons = []
        for btn_cfg in self.config.get("buttons", []):
            button = self._create_command_button(btn_cfg, gui_cfg)
            buttons_layout.addWidget(button)
            self.command_buttons.append(button)

        # Control buttons
        controls_layout = QHBoxLayout()

        self.cancel_button = QPushButton("Cancel Operation")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel_current_operations)
        controls_layout.addWidget(self.cancel_button)

        self.settings_btn = QPushButton("Settings")
        self.settings_btn.clicked.connect(self._on_settings)
        controls_layout.addWidget(self.settings_btn)

        self.reload_btn = QPushButton("Reload Config")
        self.reload_btn.clicked.connect(self._on_reload_config)
        controls_layout.addWidget(self.reload_btn)

        self.clear_cache_btn = QPushButton("Clear Cache")
        self.clear_cache_btn.clicked.connect(self._on_clear_cache)
        controls_layout.addWidget(self.clear_cache_btn)

        self.exit_btn = QPushButton("Exit")
        self.exit_btn.clicked.connect(self.close)
        controls_layout.addWidget(self.exit_btn)

        buttons_layout.addLayout(controls_layout)
        main_layout.addLayout(buttons_layout)

        # Menu bar
        self._setup_menu_bar()

        # Apply stylesheet
        try:
            self._apply_stylesheet()
        except Exception as e:
            print(f"Warning: Failed to apply stylesheet: {e}", file=sys.stderr)

    def _create_command_button(
        self, btn_cfg: Dict[str, Any], gui_cfg: Dict[str, Any]
    ) -> QPushButton:
        """Create a command button with proper configuration"""
        label = btn_cfg.get("label", "Button")
        icon = btn_cfg.get("icon", "")
        command = btn_cfg.get("command", [])
        requires_password = btn_cfg.get(
            "requires_password", any("sudo" in str(cmd) for cmd in command)
        )

        button_text = f"{icon} {label}" if icon else label
        button = QPushButton(button_text)
        button.setMinimumHeight(gui_cfg.get("button_height", 38))

        # Connect to command execution
        button.clicked.connect(
            partial(self._execute_command, command, requires_password)
        )

        # Store configuration
        button.setProperty("command", command)
        button.setProperty("requires_password", requires_password)

        return button

    def _setup_menu_bar(self):
        """Setup the application menu bar"""
        menubar = QMenuBar(self)
        self.setMenuBar(menubar)

        # File menu
        file_menu = QMenu("File", self)
        menubar.addMenu(file_menu)

        reload_action = QAction("Reload Config", self)
        reload_action.triggered.connect(self._on_reload_config)
        file_menu.addAction(reload_action)

        clear_cache_action = QAction("Clear Cache", self)
        clear_cache_action.triggered.connect(self._on_clear_cache)
        file_menu.addAction(clear_cache_action)

        file_menu.addSeparator()

        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

    def _apply_stylesheet(self):
        """Apply application stylesheet"""
        colors = self.config.get("update_settings", {}).get("colors", {})
        gui_cfg = self.config.get("gui", {})
        width = gui_cfg.get("window_width", 420)
        height = gui_cfg.get("window_height", 260)
        btn_height = gui_cfg.get("button_height", 38)

        stylesheet = f"""
            QMainWindow {{
                background: #232629;
                max-width: {width}px;
                height: auto;
                margin: 5px 5px;
            }}
            QLabel {{
                color: {colors.get('updates_available', '#f9c74f')};
                font-size: 16px;
            }}
            QPushButton {{
                background: {colors.get('button', '#277da1')};
                color: {colors.get('button_text', '#fff')};
                border-radius: 6px;
                font-size: 15px;
                margin: 2px;
                padding: 5px;
                min-height: {btn_height}px;
                border: 2px solid {colors.get('button_border', '#f9c74f')};
            }}
            QPushButton:hover {{
                background: {colors.get('button_hover', '#f9c74f')};
                color: #232629;
            }}
            QPushButton:pressed {{
                background: {colors.get('button_pressed', '#588157')};
            }}
            QPushButton:disabled {{
                background: #555;
                color: #999;
            }}
            QProgressBar {{
                border: 2px solid {colors.get('button_border', '#f9c74f')};
                border-radius: 5px;
                text-align: center;
                font-size: 12px;
            }}
            QProgressBar::chunk {{
                background: {colors.get('button_hover', '#f9c74f')};
            }}
            QMenuBar {{
                background: #232629;
                color: #fff;
            }}
            QMenu {{
                background: #232629;
                color: #fff;
            }}
            QFrame {{
                border: 1px solid {colors.get('button_border', '#f9c74f')};
                border-radius: 5px;
            }}
        """

        self.setStyleSheet(stylesheet)

    def _center_on_screen(self, width: int, height: int):
        """Center the window on the current screen"""
        try:
            screen = QApplication.primaryScreen()
            if screen:
                screen_geometry = screen.geometry()
                x = screen_geometry.x() + (screen_geometry.width() - width) // 2
                y = screen_geometry.y() + (screen_geometry.height() - height) // 2
                self.move(x, y)
            else:
                print(
                    "Warning: Could not access primary screen for centering",
                    file=sys.stderr,
                )
        except Exception as e:
            print(f"Warning: Failed to center window on screen: {e}", file=sys.stderr)

    def _load_saved_state(self):
        """Load saved application state from Qdrant"""
        if self.state_manager.is_connected:
            saved_state = self.state_manager.retrieve_state("gui_state")
            if saved_state:
                # Restore window geometry
                if "geometry" in saved_state:
                    self.restoreGeometry(saved_state["geometry"])

    def _save_current_state(self):
        """Save current application state to Qdrant"""
        if self.state_manager.is_connected:
            state = {
                "geometry": self.saveGeometry().data(),
                "last_update_check": getattr(self.checker, "last_check", 0),
                "window_size": (self.width(), self.height()),
            }
            self.state_manager.store_state("gui_state", state)

    def _execute_command(self, command: List[str], requires_password: bool = False):
        """Execute a command using QRunnable worker"""
        if not command:
            return

        # Disable buttons during execution
        self._set_buttons_enabled(False)
        self.cancel_button.setEnabled(True)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)

        # Update status
        self.status_label.setText(f"Executing: {' '.join(command)}")

        # Create worker
        worker = CommandWorker(command, requires_password=requires_password)
        worker_id = self.worker_id_counter
        self.worker_id_counter += 1
        self.current_workers[worker_id] = worker

        # Connect signals
        worker.signals.started.connect(lambda: self._on_worker_started(worker_id))
        worker.signals.progress.connect(
            lambda p, m: self._on_worker_progress(worker_id, p, m)
        )
        worker.signals.result.connect(lambda r: self._on_worker_result(worker_id, r))
        worker.signals.error.connect(
            lambda e, ex: self._on_worker_error(worker_id, e, ex)
        )
        worker.signals.finished.connect(lambda: self._on_worker_finished(worker_id))
        worker.signals.password_requested.connect(
            lambda m: self._on_password_requested(worker_id, m)
        )

        # Start worker
        self.thread_pool.start(worker)

    def _on_worker_started(self, worker_id: int):
        """Handle worker started signal"""
        self.status_label.setText("Command execution started...")

    def _on_worker_progress(self, worker_id: int, progress: int, message: str):
        """Handle worker progress signal"""
        self.progress_bar.setValue(progress)
        self.status_label.setText(message)

    def _on_worker_result(self, worker_id: int, result: Dict[str, Any]):
        """Handle worker result signal"""
        # Process command results
        returncode = result.get("returncode", -1)
        stdout = result.get("stdout", "")
        stderr = result.get("stderr", "")
        command = result.get("command", "")

        # Update status based on result
        if returncode == 0:
            self.status_label.setText("✅ Command completed successfully!")

            # Check for updates if this was an update-related command
            if any(
                keyword in command.lower()
                for keyword in ["checkupdates", "yay", "paru"]
            ):
                try:
                    QTimer.singleShot(1000, self._check_updates_after_command)
                except Exception as e:
                    print(
                        f"Warning: Failed to schedule update check timer: {e}",
                        file=sys.stderr,
                    )
        else:
            self.status_label.setText(f"❌ Command failed (exit code: {returncode})")
            if stderr:
                error_msg = stderr[:200] + "..." if len(stderr) > 200 else stderr
                self.status_label.setText(f"❌ Error: {error_msg}")

        # Hide progress bar
        self.progress_bar.setVisible(False)

    def _on_worker_error(self, worker_id: int, error_msg: str, exception: Exception):
        """Handle worker error signal"""
        self.status_label.setText(f"❌ Error: {error_msg}")
        self.progress_bar.setVisible(False)

        # Show detailed error dialog
        try:
            QMessageBox.critical(
                self,
                "Command Execution Error",
                f"An error occurred while executing the command:\n\n{error_msg}\n\nException: {str(exception)}",
            )
        except Exception as e:
            print(f"Warning: Failed to show error dialog: {e}", file=sys.stderr)

    def _on_worker_finished(self, worker_id: int):
        """Handle worker finished signal"""
        # Clean up worker
        if worker_id in self.current_workers:
            del self.current_workers[worker_id]

        # Re-enable buttons
        self._set_buttons_enabled(True)
        self.cancel_button.setEnabled(False)
        self.progress_bar.setVisible(False)

        # Save state
        self._save_current_state()

    def _on_password_requested(self, worker_id: int, message: str):
        """Handle password request from worker"""
        if worker_id in self.current_workers:
            worker = self.current_workers[worker_id]

            # Show password dialog
            try:
                password, ok = QInputDialog.getText(
                    self, "Password Required", message, QLineEdit.EchoMode.Password
                )

                if ok and password:
                    # Emit password provided signal to worker
                    worker.signals.password_provided.emit(password)
                else:
                    # Emit password cancelled signal to worker
                    worker.signals.password_cancelled.emit()
            except Exception as e:
                print(f"Warning: Failed to show password dialog: {e}", file=sys.stderr)
                worker.signals.password_cancelled.emit()

    def _check_updates_after_command(self):
        """Check for updates after a command completes"""
        try:
            update_counts = self.checker.check_all_updates()
            total = update_counts.get("total", 0)
            pacman = update_counts.get("pacman", 0)
            aur = max(update_counts.get("yay", 0), update_counts.get("paru", 0))

            if total == 0:
                self.status_label.setText("✅ System is up to date!")
            else:
                self.status_label.setText(
                    f"📦 Updates: {total} (Pacman: {pacman}, AUR: {aur})"
                )

        except Exception as e:
            self.status_label.setText(f"⚠️ Update check failed: {str(e)}")

    def _cancel_current_operations(self):
        """Cancel all current operations"""
        for worker_id, worker in self.current_workers.items():
            worker.cancel()

        self.current_workers.clear()
        self._set_buttons_enabled(True)
        self.cancel_button.setEnabled(False)
        self.progress_bar.setVisible(False)
        self.status_label.setText("Operations cancelled")

    def _set_buttons_enabled(self, enabled: bool):
        """Enable or disable all command buttons"""
        for button in self.command_buttons:
            button.setEnabled(enabled)

    def _on_settings(self):
        """Handle settings button click"""
        try:
            QMessageBox.information(
                self,
                "Settings",
                "Settings dialog not implemented yet.\n\nYou can modify the configuration file directly:\n"
                f"{Path(__file__).parent / 'update_config_gui.json'}",
            )
        except Exception as e:
            print(f"Warning: Failed to show settings dialog: {e}", file=sys.stderr)

    def _on_reload_config(self):
        """Reload configuration"""
        try:
            self.checker.config = self.checker.load_config()
            self.config = self.checker.config

            # Rebuild UI with new configuration
            self._rebuild_ui()

            try:
                QMessageBox.information(
                    self, "Config Reloaded", "Configuration reloaded successfully."
                )
            except Exception as e:
                print(
                    f"Warning: Failed to show config reloaded dialog: {e}",
                    file=sys.stderr,
                )

        except Exception as e:
            try:
                QMessageBox.warning(
                    self, "Error", f"Could not reload configuration: {e}"
                )
            except Exception as dialog_e:
                print(
                    f"Warning: Failed to show error dialog: {dialog_e}", file=sys.stderr
                )

    def _rebuild_ui(self):
        """Rebuild the UI with new configuration"""
        # Clear existing command buttons
        for button in self.command_buttons:
            button.deleteLater()
        self.command_buttons.clear()

        # Re-setup UI
        self._setup_ui()

    def _on_clear_cache(self):
        """Clear update cache"""
        try:
            if self.checker.cache_file.exists():
                self.checker.cache_file.unlink()

            # Clear memory state if available
            if self.state_manager.is_connected:
                self.state_manager.clear_all()

            try:
                QMessageBox.information(
                    self, "Cache Cleared", "Update cache cleared successfully."
                )
            except Exception as e:
                print(
                    f"Warning: Failed to show cache cleared dialog: {e}",
                    file=sys.stderr,
                )

        except Exception as e:
            try:
                QMessageBox.warning(self, "Error", f"Could not clear cache: {e}")
            except Exception as dialog_e:
                print(
                    f"Warning: Failed to show error dialog: {dialog_e}", file=sys.stderr
                )

    def closeEvent(self, event: QCloseEvent):
        """Handle application close event"""
        # Cancel all running operations
        self._cancel_current_operations()

        # Save current state
        self._save_current_state()

        # Clean up thread pool
        self.thread_pool.waitForDone(2000)  # Wait up to 2 seconds

        super().closeEvent(event)


def main():
    """Main application entry point"""
    app = QApplication(sys.argv)

    # Set application properties
    app.setApplicationName("Arch Updates GUI")
    app.setApplicationVersion("2.0")
    app.setOrganizationName("Arch Linux")

    # Create and show main window
    window = ArchUpdatesMainWindow()
    window.show()

    # Start event loop
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
