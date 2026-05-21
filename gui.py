import sys
import asyncio
import subprocess
from pathlib import Path
from typing import Optional
from dataclasses import dataclass
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QTabWidget, QLabel, QLineEdit, QPushButton, QCheckBox, QSpinBox,
    QFileDialog, QTextEdit, QGroupBox, QFormLayout, QProgressBar,
    QMessageBox
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer
from PyQt6.QtGui import QFont, QIcon, QColor
from PyQt6.QtCore import QSize


@dataclass
class ParserConfig:
    input_file: str
    output_file: str
    max_channels: int
    workers: int
    headful: bool
    skip_twitter: bool
    proxy_enabled: bool
    proxy_host: str
    proxy_port: int
    proxy_user: str
    proxy_pass: str


class ParserWorker(QThread):
    """Worker thread for running parser asynchronously."""
    output_signal = pyqtSignal(str)
    finished_signal = pyqtSignal()
    error_signal = pyqtSignal(str)
    
    def __init__(self, config: ParserConfig):
        super().__init__()
        self.config = config
        self.process: Optional[subprocess.Popen] = None
        self._stop_event = False
    
    def run(self):
        """Run the parser as a subprocess."""
        try:
            cmd = self._build_command()
            self.output_signal.emit(f"Starting parser with: {' '.join(cmd)}\n")
            
            self.process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1
            )
            
            # Read output line by line
            if self.process.stdout:
                for line in self.process.stdout:
                    if self._stop_event:
                        self.process.terminate()
                        break
                    self.output_signal.emit(line)
            
            self.process.wait()
            
            if self._stop_event:
                self.output_signal.emit("\n[Parser stopped by user]\n")
            else:
                self.output_signal.emit("\n[Parser finished]\n")
            
        except Exception as e:
            self.error_signal.emit(f"Error: {str(e)}")
        finally:
            self.finished_signal.emit()
    
    def _build_command(self) -> list[str]:
        """Build the command line for parser subprocess."""
        cmd = ["python", "parser.py"]
        
        if self.config.input_file and self.config.input_file != "input.txt":
            cmd.extend(["--input", self.config.input_file])
        
        if self.config.output_file and self.config.output_file != "output.txt":
            cmd.extend(["--output", self.config.output_file])
        
        if self.config.max_channels > 0:
            cmd.extend(["--max", str(self.config.max_channels)])
        
        if self.config.workers > 1:
            cmd.extend(["--workers", str(self.config.workers)])
        
        if self.config.headful:
            cmd.append("--headful")
        
        if self.config.skip_twitter:
            cmd.append("--skip-twitter")
        
        if self.config.proxy_enabled and self.config.proxy_host:
            cmd.append("--proxy-enabled")
            cmd.extend(["--proxy-host", self.config.proxy_host])
            cmd.extend(["--proxy-port", str(self.config.proxy_port)])
        
        return cmd
    
    def stop(self):
        """Stop the parser."""
        self._stop_event = True
        if self.process:
            self.process.terminate()


class ProxyTesterWorker(QThread):
    """Worker thread for testing proxy connection."""
    success_signal = pyqtSignal(str)
    error_signal = pyqtSignal(str)
    
    def __init__(self, proxy_host: str, proxy_port: int):
        super().__init__()
        self.proxy_host = proxy_host
        self.proxy_port = proxy_port
    
    def run(self):
        """Test proxy connection."""
        try:
            from playwright.async_api import async_playwright
            
            async def test_proxy():
                try:
                    proxy_url = f"socks5://{self.proxy_host}:{self.proxy_port}"
                    
                    async with async_playwright() as p:
                        # Try to launch browser with proxy
                        browser = await p.chromium.launch(
                            headless=True,
                            proxy={"server": proxy_url}
                        )
                        
                        # Try to open a page
                        context = await browser.new_context()
                        page = await context.new_page()
                        
                        # Set timeout for page navigation
                        page.set_default_timeout(10000)
                        
                        try:
                            # Try to navigate to a simple site
                            await page.goto("https://www.google.com", wait_until="load")
                            result = "✅ Proxy is working!\nSuccessfully connected through SOCKS5 proxy."
                            self.success_signal.emit(result)
                        except Exception as e:
                            result = f"⚠️ Proxy connection issue:\n{str(e)[:100]}"
                            self.error_signal.emit(result)
                        finally:
                            await page.close()
                            await context.close()
                            await browser.close()
                
                except Exception as e:
                    self.error_signal.emit(f"❌ Proxy test failed:\n{str(e)[:150]}")
            
            # Run async test
            asyncio.run(test_proxy())
        
        except Exception as e:
            self.error_signal.emit(f"❌ Error: {str(e)}")


class ParserGUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("YouTube → Instagram Dead Profile Parser")
        self.setGeometry(100, 100, 1000, 700)
        self.worker: Optional[ParserWorker] = None
        self.proxy_tester: Optional[ProxyTesterWorker] = None
        
        # Apply modern stylesheet
        self.setStyleSheet(self._get_stylesheet())
        
        self.init_ui()
    
    def init_ui(self):
        """Initialize the user interface."""
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        
        main_layout = QVBoxLayout(central_widget)
        main_layout.setSpacing(15)
        main_layout.setContentsMargins(20, 20, 20, 20)
        
        # Create tabs
        tabs = QTabWidget()
        tabs.addTab(self.create_parser_tab(), "Parser Settings")
        tabs.addTab(self.create_proxy_tab(), "Proxy Settings")
        tabs.addTab(self.create_output_tab(), "Output")
        
        main_layout.addWidget(tabs)
    
    def create_parser_tab(self) -> QWidget:
        """Create the parser settings tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(12)
        
        # Input/Output files section
        files_group = QGroupBox("Files")
        files_layout = QFormLayout()
        
        self.input_file_input = QLineEdit("input.txt")
        input_btn = QPushButton("Browse...")
        input_btn.clicked.connect(self.browse_input_file)
        input_layout = QHBoxLayout()
        input_layout.addWidget(self.input_file_input)
        input_layout.addWidget(input_btn)
        files_layout.addRow("Input File:", input_layout)
        
        self.output_file_input = QLineEdit("output.txt")
        output_btn = QPushButton("Browse...")
        output_btn.clicked.connect(self.browse_output_file)
        output_layout = QHBoxLayout()
        output_layout.addWidget(self.output_file_input)
        output_layout.addWidget(output_btn)
        files_layout.addRow("Output File:", output_layout)
        
        files_group.setLayout(files_layout)
        layout.addWidget(files_group)
        
        # Settings section
        settings_group = QGroupBox("Settings")
        settings_layout = QFormLayout()
        
        self.max_channels_spin = QSpinBox()
        self.max_channels_spin.setMinimum(0)
        self.max_channels_spin.setMaximum(10000)
        self.max_channels_spin.setValue(0)
        self.max_channels_spin.setToolTip("0 = unlimited")
        settings_layout.addRow("Max Channels:", self.max_channels_spin)
        
        self.workers_spin = QSpinBox()
        self.workers_spin.setMinimum(1)
        self.workers_spin.setMaximum(20)
        self.workers_spin.setValue(3)
        settings_layout.addRow("Workers:", self.workers_spin)
        
        self.headful_check = QCheckBox("Show Browser Window")
        settings_layout.addRow(self.headful_check)
        
        self.skip_twitter_check = QCheckBox("Skip Twitter/X Check")
        settings_layout.addRow(self.skip_twitter_check)
        
        settings_group.setLayout(settings_layout)
        layout.addWidget(settings_group)
        
        layout.addStretch()
        
        return widget
    
    def create_proxy_tab(self) -> QWidget:
        """Create the proxy settings tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(12)
        
        proxy_group = QGroupBox("SOCKS5 Proxy Configuration")
        proxy_layout = QFormLayout()
        
        self.proxy_enabled_check = QCheckBox("Enable Proxy")
        self.proxy_enabled_check.toggled.connect(self.on_proxy_toggled)
        proxy_layout.addRow(self.proxy_enabled_check)
        
        self.proxy_host_input = QLineEdit()
        self.proxy_host_input.setPlaceholderText("e.g., 127.0.0.1")
        self.proxy_host_input.setEnabled(False)
        proxy_layout.addRow("Proxy Host:", self.proxy_host_input)
        
        self.proxy_port_spin = QSpinBox()
        self.proxy_port_spin.setMinimum(1)
        self.proxy_port_spin.setMaximum(65535)
        self.proxy_port_spin.setValue(1080)
        self.proxy_port_spin.setEnabled(False)
        proxy_layout.addRow("Proxy Port:", self.proxy_port_spin)
        
        self.proxy_user_input = QLineEdit()
        self.proxy_user_input.setPlaceholderText("Optional")
        self.proxy_user_input.setEnabled(False)
        proxy_layout.addRow("Username:", self.proxy_user_input)
        
        self.proxy_pass_input = QLineEdit()
        self.proxy_pass_input.setPlaceholderText("Optional")
        self.proxy_pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.proxy_pass_input.setEnabled(False)
        proxy_layout.addRow("Password:", self.proxy_pass_input)
        
        # Test proxy button
        test_btn = QPushButton("🧪 Test Proxy")
        test_btn.setMaximumWidth(150)
        test_btn.setStyleSheet("""
            QPushButton {
                background-color: #2196F3;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 6px 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #1976D2;
            }
            QPushButton:pressed {
                background-color: #1565C0;
            }
        """)
        test_btn.clicked.connect(self.test_proxy)
        proxy_layout.addRow("", test_btn)
        
        proxy_group.setLayout(proxy_layout)
        layout.addWidget(proxy_group)
        
        # Info section
        info_group = QGroupBox("Information")
        info_layout = QVBoxLayout()
        info_label = QLabel(
            "SOCKS5 Proxy Configuration\n\n"
            "• Direct SOCKS5 proxy support\n"
            "• Enable to route browser traffic through proxy\n"
            "• Useful for bypassing rate limiting\n"
            "• Common port: 1080"
        )
        info_label.setStyleSheet("color: #666;")
        info_layout.addWidget(info_label)
        info_group.setLayout(info_layout)
        layout.addWidget(info_group)
        
        layout.addStretch()
        
        return widget
    
    def create_output_tab(self) -> QWidget:
        """Create the output/console tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(12)
        
        # Control buttons
        btn_layout = QHBoxLayout()
        
        self.start_btn = QPushButton("▶ Start Parser")
        self.start_btn.setMinimumHeight(40)
        self.start_btn.setStyleSheet("""
            QPushButton {
                background-color: #4CAF50;
                color: white;
                border: none;
                border-radius: 4px;
                font-weight: bold;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #45a049;
            }
            QPushButton:pressed {
                background-color: #3d8b40;
            }
        """)
        self.start_btn.clicked.connect(self.start_parser)
        btn_layout.addWidget(self.start_btn)
        
        self.stop_btn = QPushButton("⏹ Stop Parser")
        self.stop_btn.setMinimumHeight(40)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setStyleSheet("""
            QPushButton {
                background-color: #f44336;
                color: white;
                border: none;
                border-radius: 4px;
                font-weight: bold;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #da190b;
            }
            QPushButton:pressed {
                background-color: #ba0a00;
            }
            QPushButton:disabled {
                background-color: #cccccc;
            }
        """)
        self.stop_btn.clicked.connect(self.stop_parser)
        btn_layout.addWidget(self.stop_btn)
        
        clear_btn = QPushButton("Clear")
        clear_btn.setMaximumWidth(100)
        clear_btn.clicked.connect(self.clear_output)
        btn_layout.addWidget(clear_btn)
        
        layout.addLayout(btn_layout)
        
        # Output text area
        output_label = QLabel("Parser Output:")
        output_label.setFont(QFont("Arial", 10, QFont.Weight.Bold))
        layout.addWidget(output_label)
        
        self.output_text = QTextEdit()
        self.output_text.setReadOnly(True)
        self.output_text.setStyleSheet("""
            QTextEdit {
                background-color: #1e1e1e;
                color: #00ff00;
                font-family: 'Courier New', monospace;
                font-size: 13px;
                border: 1px solid #333;
                border-radius: 4px;
                padding: 5px;
            }
        """)
        layout.addWidget(self.output_text)
        
        return widget
    
    def on_proxy_toggled(self, checked: bool):
        """Enable/disable proxy input fields."""
        self.proxy_host_input.setEnabled(checked)
        self.proxy_port_spin.setEnabled(checked)
    
    def test_proxy(self):
        """Test SOCKS5 proxy connection."""
        proxy_host = self.proxy_host_input.text().strip()
        proxy_port = self.proxy_port_spin.value()
        
        if not proxy_host:
            QMessageBox.warning(self, "Proxy Test", "❌ Please enter proxy host address")
            return
        
        # Show info message
        QMessageBox.information(
            self, 
            "Testing Proxy", 
            f"🔄 Testing SOCKS5 proxy: {proxy_host}:{proxy_port}\n\nThis may take a few seconds..."
        )
        
        # Create and start proxy tester
        self.proxy_tester = ProxyTesterWorker(proxy_host, proxy_port)
        self.proxy_tester.success_signal.connect(self.on_proxy_test_success)
        self.proxy_tester.error_signal.connect(self.on_proxy_test_error)
        self.proxy_tester.start()
    
    def on_proxy_test_success(self, message: str):
        """Handle successful proxy test."""
        QMessageBox.information(self, "Proxy Test Result", message)
    
    def on_proxy_test_error(self, message: str):
        """Handle failed proxy test."""
        QMessageBox.critical(self, "Proxy Test Result", message)
    
    def browse_input_file(self):
        """Open file browser for input file."""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Select Input File", "", "Text Files (*.txt);;All Files (*)"
        )
        if file_path:
            self.input_file_input.setText(file_path)
    
    def browse_output_file(self):
        """Open file browser for output file."""
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Select Output File", "", "Text Files (*.txt);;All Files (*)"
        )
        if file_path:
            self.output_file_input.setText(file_path)
    
    def start_parser(self):
        """Start the parser."""
        # Validate input
        input_file = self.input_file_input.text().strip()
        if not input_file or not Path(input_file).exists():
            self.output_text.append("❌ Error: Input file does not exist\n")
            return
        
        # Create config
        config = ParserConfig(
            input_file=input_file,
            output_file=self.output_file_input.text().strip(),
            max_channels=self.max_channels_spin.value(),
            workers=self.workers_spin.value(),
            headful=self.headful_check.isChecked(),
            skip_twitter=self.skip_twitter_check.isChecked(),
            proxy_enabled=self.proxy_enabled_check.isChecked(),
            proxy_host=self.proxy_host_input.text().strip(),
            proxy_port=self.proxy_port_spin.value()
        )
        
        # Validate proxy if enabled
        if config.proxy_enabled and not config.proxy_host:
            self.output_text.append("❌ Error: Proxy enabled but host not specified\n")
            return
        
        # Create and start worker
        self.worker = ParserWorker(config)
        self.worker.output_signal.connect(self.append_output)
        self.worker.finished_signal.connect(self.on_parser_finished)
        self.worker.error_signal.connect(self.on_parser_error)
        
        self.output_text.clear()
        self.output_text.append("🚀 Parser started...\n")
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        
        self.worker.start()
    
    def stop_parser(self):
        """Stop the parser."""
        if self.worker:
            self.worker.stop()
            self.stop_btn.setEnabled(False)
    
    def append_output(self, text: str):
        """Append text to output area."""
        self.output_text.insertPlainText(text)
        # Auto-scroll to bottom
        scrollbar = self.output_text.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
    
    def on_parser_finished(self):
        """Handle parser finished."""
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
    
    def on_parser_error(self, error: str):
        """Handle parser error."""
        self.output_text.append(f"❌ {error}\n")
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
    
    def clear_output(self):
        """Clear output text."""
        self.output_text.clear()
    
    def _get_stylesheet(self) -> str:
        """Get modern stylesheet."""
        return """
        QMainWindow {
            background-color: #f5f5f5;
        }
        QWidget {
            background-color: #f5f5f5;
            color: #333;
        }
        QGroupBox {
            border: 2px solid #ddd;
            border-radius: 4px;
            margin-top: 10px;
            padding-top: 10px;
            font-weight: bold;
        }
        QGroupBox::title {
            subcontrol-origin: margin;
            left: 10px;
            padding: 0 3px 0 3px;
        }
        QLineEdit, QSpinBox {
            border: 1px solid #ddd;
            border-radius: 4px;
            padding: 6px;
            background-color: white;
            selection-background-color: #4CAF50;
        }
        QLineEdit:focus, QSpinBox:focus {
            border: 2px solid #4CAF50;
        }
        QCheckBox {
            spacing: 5px;
            color: #333;
        }
        QCheckBox::indicator {
            width: 18px;
            height: 18px;
            border-radius: 3px;
            border: 1px solid #ddd;
        }
        QCheckBox::indicator:unchecked {
            background-color: white;
        }
        QCheckBox::indicator:checked {
            background-color: #4CAF50;
            image: url(none);
        }
        QTabWidget::pane {
            border: 1px solid #ddd;
        }
        QTabBar::tab {
            background-color: #e0e0e0;
            color: #333;
            padding: 8px 20px;
            margin-right: 2px;
            border: 1px solid #ddd;
            border-bottom: none;
            border-radius: 4px 4px 0 0;
        }
        QTabBar::tab:selected {
            background-color: white;
            border-bottom: 2px solid #4CAF50;
        }
        QLabel {
            color: #333;
        }
        """


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("YouTube Parser GUI")
    
    window = ParserGUI()
    window.show()
    
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
