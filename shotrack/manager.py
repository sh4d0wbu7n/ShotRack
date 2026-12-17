"""Interactive host controller. Merely opening this window starts no listener."""
from __future__ import annotations

import sqlite3
import sys
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QLockFile, Qt, QThread, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QStackedWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .outbox import LEDGER, OUTBOX, cleanup
from .shares import Entry, INBOX, RETENTION, Settings, check_project
from .utils import snake_case

LOCAL = Path(__file__).resolve().parents[1] / ".local"
HOST, PORT = "192.168.250.1", 8765


RIGHTS = (
    ("enabled", "Aktiv", "Alle gewählten Rechte ein- oder ausschalten"),
    ("metadata", "Metadaten", "Szenen, Shots, Takes, Prompts und Diagnose lesen"),
    ("previews", "Vorschau", "Thumbnails und verkleinerte Videobilder direkt abrufen"),
    ("originals", "Originale", "Originalmedien, Workflow-PNG und Videobilder in voller Auflösung kopieren"),
    ("edit", "Bearbeiten", "Shots und Kommentare anlegen und freigegebene Takes exportieren"),
    ("imports", "Import", "Takes aus der Inbox hinzufügen"),
)


class Cleaner(QThread):
    def __init__(self, ledger):
        super().__init__()
        self.ledger = ledger
        self.recover = True
        self.notice = ""

    def run(self):
        try:
            waiting = cleanup(self.ledger, recover=self.recover)
            self.notice = f"Bereinigung ausstehend für {waiting} Datei(en)" if waiting else ""
        except (sqlite3.Error, OSError):
            self.notice = "Outbox-Protokoll prüfen"
        finally:
            self.recover = False


class ServerThread(QThread):
    def __init__(self, settings, kit):
        super().__init__()
        self.settings = settings
        self.kit = kit
        self.server = None
        self.error = ""

    def run(self):
        try:
            from .server import build_server, guest_address, https_server
            try:
                guest = guest_address(self.settings.guest_ip)
            except ValueError:
                raise ValueError("VM-Adresse zwischen 192.168.250.2 und 192.168.250.254 angeben.") from None
            credentials = [self.kit / name for name in ("token.txt", "server.pem", "server.key")]
            if not all(path.is_file() for path in credentials):
                raise ValueError("Zugangsdaten fehlen. Zuerst den Hyper-V-Demotest einrichten.")
            projects = self.settings.projects(self.kit.parent / LEDGER)
            mcp = build_server(projects, HOST, PORT)
            self.server = https_server(mcp, HOST, PORT, guest, *credentials)
            if not self.isInterruptionRequested():
                self.server.run()
        except ImportError:
            self.error = "MCP-Pakete fehlen. setup_shotrack.ps1 -WithMcp ausführen."
        except SystemExit:
            self.error = f"Start auf {HOST}:{PORT} fehlgeschlagen. Läuft der Demoserver noch?"
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__

    def stop(self):
        self.requestInterruption()
        if self.server:
            self.server.should_exit = True


class Manager(QWidget):
    def __init__(self, local=LOCAL):
        super().__init__()
        self.path = local / "shares.json"
        self.settings = Settings.load(self.path)
        self.worker = None
        self.closing = False
        self.setWindowTitle("ShotRack  ·  Codex in Hyper-V")
        self.resize(1120, 560)
        self.setMinimumSize(900, 420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        top = QHBoxLayout()
        title = QLabel("Projektfreigaben")
        title.setObjectName("title")
        top.addWidget(title)
        top.addStretch()
        self.status = QLabel("Server aus")
        top.addWidget(self.status)
        layout.addLayout(top)
        self.editor = QWidget()
        edit = QVBoxLayout(self.editor)
        edit.setContentsMargins(0, 0, 0, 0)
        edit.setSpacing(12)
        connections = QHBoxLayout()
        connections.addWidget(QLabel("VM-IP"))
        self.ip = QLineEdit(self.settings.guest_ip)
        self.ip.setMaximumWidth(145)
        self.ip.editingFinished.connect(self.save_ip)
        connections.addWidget(self.ip)
        connections.addSpacing(12)
        connections.addWidget(QLabel("Hostordner für S:"))
        self.share = QLineEdit(self.settings.share)
        self.share.setReadOnly(True)
        self.share.setPlaceholderText("Für Originale und Importe erforderlich")
        connections.addWidget(self.share, 1)
        browse = QPushButton("Auswählen…")
        browse.clicked.connect(self.choose_share)
        connections.addWidget(browse)
        edit.addLayout(connections)
        self.table = QTableWidget(0, 2 + len(RIGHTS))
        self.table.setHorizontalHeaderLabels(["Alias", "Projektordner am Host", *[r[1] for r in RIGHTS]])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 145)
        for column, (_, title, hint) in enumerate(RIGHTS, 2):
            header = self.table.horizontalHeaderItem(column)
            header.setTextAlignment(Qt.AlignCenter)
            header.setToolTip(hint)
            self.table.setColumnWidth(column, max(68, self.fontMetrics().horizontalAdvance(title) + 32))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.table)
        empty = QLabel("Noch keine Projekte ausgewählt\n\nÜber „Projekt hinzufügen“ die project.db auswählen.\n"
                       "Neue Projekte zuerst in ShotRack mit „New Project“ anlegen.")
        empty.setAlignment(Qt.AlignCenter)
        empty.setObjectName("empty")
        self.stack.addWidget(empty)
        edit.addWidget(self.stack, 1)
        buttons = QHBoxLayout()
        add = QPushButton("+  Projekt hinzufügen")
        add.clicked.connect(self.add_project)
        buttons.addWidget(add)
        self.remove = QPushButton("Aus Liste entfernen")
        self.remove.clicked.connect(self.remove_project)
        buttons.addWidget(self.remove)
        buttons.addStretch()
        self.count = QLabel()
        buttons.addWidget(self.count)
        edit.addLayout(buttons)
        expiration = QHBoxLayout()
        expiration.addWidget(QLabel("Outbox-Kopien entfernen nach"))
        self.retention = QComboBox()
        for minutes, label in RETENTION.items():
            self.retention.addItem(label, minutes)
        self.retention.setCurrentIndex(self.retention.findData(self.settings.retention_minutes))
        self.retention.currentIndexChanged.connect(self.change_retention)
        expiration.addWidget(self.retention)
        expiration.addStretch()
        self.notice = QLabel()
        expiration.addWidget(self.notice)
        edit.addLayout(expiration)
        layout.addWidget(self.editor, 1)
        footer = QHBoxLayout()
        hint = QLabel(f"HTTPS   {HOST}:{PORT}   ·   Zugriff nur für die angegebene VM\n"
                      "Vor Änderungen den Server stoppen. Auf dem NAS parallele Bearbeitung vermeiden.")
        hint.setObjectName("hint")
        footer.addWidget(hint)
        footer.addStretch()
        self.toggle = QPushButton("Server starten")
        self.toggle.setObjectName("primary")
        self.toggle.clicked.connect(self.toggle_server)
        footer.addWidget(self.toggle)
        layout.addLayout(footer)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check_started)
        self.populate()
        self.cleaner = Cleaner(local / LEDGER)
        self.cleaner.finished.connect(self.show_cleanup_notice)
        self.sweep = QTimer(self)
        self.sweep.timeout.connect(self.cleaner.start)
        self.sweep.start(60_000)
        if self.cleaner.ledger.is_file():
            self.cleaner.start()
        else:
            self.cleaner.recover = False

    def show_cleanup_notice(self):
        self.notice.setText(self.cleaner.notice)

    def change_retention(self):
        if not self.save(retention_minutes=self.retention.currentData()):
            self.retention.blockSignals(True)
            self.retention.setCurrentIndex(self.retention.findData(self.settings.retention_minutes))
            self.retention.blockSignals(False)

    def save(self, **changes):
        settings = replace(self.settings, **changes)
        try:
            settings.save(self.path)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Speichern fehlgeschlagen", str(exc))
            return False
        self.settings = settings
        return True

    def save_ip(self):
        if self.ip.text() != self.settings.guest_ip:
            self.save(guest_ip=self.ip.text().strip())
            self.ip.setText(self.settings.guest_ip)

    def choose_share(self):
        folder = QFileDialog.getExistingDirectory(self, "Hostordner der bestehenden S:-Freigabe",
                                                  self.settings.share)
        if folder and self.save(share=str(Path(folder))):
            self.share.setText(self.settings.share)

    def add_project(self):
        name, _ = QFileDialog.getOpenFileName(self, "ShotRack-Projekt auswählen", "Z:/",
                                              "ShotRack (project.db)")
        if not name or Path(name).name.lower() != "project.db":
            return
        try:
            root = check_project(Path(name).parent)
        except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Projekt kann nicht gelesen werden", str(exc))
            return
        suggested = root.parent.name if root.name.lower() == "shotrack" else root.name
        alias, ok = QInputDialog.getText(self, "Projekt hinzufügen", "Alias für Codex in der VM",
                                         text=snake_case(suggested)[:60])
        if ok and self.save(entries=[*self.settings.entries, Entry(alias.strip(), str(root))]):
            self.populate()
            self.table.selectRow(len(self.settings.entries) - 1)

    def remove_project(self):
        row = self.table.currentRow()
        if row < 0:
            return
        items = self.settings.entries.copy()
        item = items.pop(row)
        if QMessageBox.question(self, "Eintrag entfernen",
                                f"„{item.alias}“ aus der Liste entfernen?\n"
                                "Projekt und Importordner bleiben erhalten.") == QMessageBox.Yes:
            if self.save(entries=items):
                self.populate()

    def populate(self):
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.settings.entries))
        for row, item in enumerate(self.settings.entries):
            self.cell(row, 0, item.alias)
            self.cell(row, 1, item.root)
            for column, (key, title, hint) in enumerate(RIGHTS, 2):
                holder = QWidget()
                holder.setObjectName("permissionCell")
                box = QCheckBox()
                box.setAccessibleName(f"{item.alias} – {title}")
                box.setToolTip(hint)
                box.setChecked(getattr(item, key))
                box.setEnabled(key == "enabled" or item.enabled)
                box.toggled.connect(lambda checked, r=row, k=key: self.change_right(r, k, checked))
                center = QHBoxLayout(holder)
                center.setContentsMargins(0, 0, 0, 0)
                center.addWidget(box, 0, Qt.AlignCenter)
                self.table.setCellWidget(row, column, holder)
        self.stack.setCurrentIndex(0 if self.settings.entries else 1)
        if self.settings.entries:
            self.table.selectRow(0)
        self.remove.setEnabled(bool(self.settings.entries))
        self.update_count()

    def cell(self, row, column, value):
        cell = QTableWidgetItem(value)
        cell.setToolTip(value)
        self.table.setItem(row, column, cell)

    def checkbox(self, row, key):
        column = next(i for i, right in enumerate(RIGHTS, 2) if right[0] == key)
        return self.table.cellWidget(row, column).findChild(QCheckBox)

    def change_right(self, row, key, checked):
        items = self.settings.entries.copy()
        items[row] = replace(items[row], **{key: checked})
        if self.save(entries=items):
            if key == "enabled":
                for field, _, _ in RIGHTS[1:]:
                    self.checkbox(row, field).setEnabled(checked)
            self.table.selectRow(row)
            self.update_count()
        else:
            box = self.checkbox(row, key)
            box.blockSignals(True)
            box.setChecked(not checked)
            box.blockSignals(False)

    def update_count(self):
        active = [item for item in self.settings.entries if item.active]
        self.count.setText(f"{len(active)} aktiv   ·   {sum(item.writable for item in active)} mit Schreibzugriff")
        self.toggle.setEnabled(bool(active))

    def toggle_server(self):
        if self.worker:
            self.timer.stop()
            self.toggle.setEnabled(False)
            self.status.setText("Server wird beendet …")
            self.worker.stop()
            return
        self.save_ip()
        active = [item for item in self.settings.entries if item.active]
        edit = [item.alias for item in active if item.edit]
        imports = [item.alias for item in active if item.imports]
        originals = [item.alias for item in active if item.originals]
        if (imports or originals) and not self.settings.share:
            QMessageBox.warning(self, "Medienaustausch", "Zuerst den Hostordner für S: auswählen.")
            return
        notes = []
        if edit:
            notes.append("Bearbeiten – " + ", ".join(edit))
        if imports:
            notes.append("Neue Takes importieren – " + ", ".join(imports) +
                         f"\nQuelle im Ordner {Path(self.settings.share) / INBOX}")
        if edit or imports:
            notes.append("Vor Schreibzugriffen auf dem NAS Sicherung prüfen und parallele Bearbeitung "
                         "beenden. Verbindungs- oder Sperrfehler können SQLite-Daten beschädigen.")
        if originals:
            notes.append("Originale abrufen – " + ", ".join(originals) +
                         f"\nKopien in {Path(self.settings.share) / OUTBOX} sind auf der Freigabe sichtbar. "
                         f"Aufbewahrung für neue Kopien – {self.retention.currentText()}.")
        if notes and QMessageBox.warning(self, "Freigaben aktivieren?", "\n\n".join(notes),
                                         QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.editor.setEnabled(False)
        self.toggle.setText("Server stoppen")
        self.status.setText("Projekte werden geprüft …")
        self.worker = ServerThread(self.settings, self.path.parent / "vm")
        self.worker.finished.connect(self.stopped)
        self.worker.start()
        self.timer.start(150)

    def check_started(self):
        if self.worker and self.worker.server and self.worker.server.started:
            self.status.setText("●  Server läuft")
            self.timer.stop()

    def stopped(self):
        self.timer.stop()
        error = self.worker.error
        self.worker.wait()
        self.worker.deleteLater()
        self.worker = None
        self.editor.setEnabled(True)
        self.toggle.setEnabled(True)
        self.toggle.setText("Server starten")
        self.status.setText("Server aus")
        if self.closing:
            self.close()
        elif error:
            QMessageBox.warning(self, "Server beendet", error)

    def closeEvent(self, event):
        if self.worker:
            self.closing = True
            self.toggle_server()
            event.ignore()
        else:
            self.sweep.stop()
            self.cleaner.wait()
            event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet("""
        QWidget {font: 10pt "Segoe UI"; color: #e6ecf5; background: #1c222c}
        QLabel#title {font-size: 17pt; font-weight: 600}
        QLabel#hint {color: #acbbcd}
        QTableWidget, QLabel#empty {background: #151a22; alternate-background-color: #202734;
            border: 1px solid #364153; border-radius: 6px; selection-background-color: #284862}
        QTableWidget::item {padding: 0 6px}
        QWidget#permissionCell, QCheckBox {background: transparent}
        QCheckBox::indicator {width: 17px; height: 17px}
        QCheckBox::indicator:unchecked {background: #151a22; border: 1px solid #687991; border-radius: 4px}
        QCheckBox::indicator:checked {image: url("CHECK_ICON"); background: #205a52;
            border: 1px solid #79ddc3; border-radius: 4px}
        QCheckBox::indicator:disabled {background: #283241; border-color: #39475c}
        QHeaderView::section {background: #283241; border: 0; padding: 8px; font-weight: 600}
        QPushButton, QComboBox, QLineEdit {background: #2b3646; padding: 7px;
            border: 1px solid #46546a; border-radius: 5px}
        QPushButton:hover, QComboBox:hover {background: #39475c}
        QPushButton#primary {font-weight: 600; background: #79ddc3; color: #142a29; padding: 10px 20px}
        QPushButton#primary:hover {background: #a4ead9}
        QPushButton:disabled, QPushButton#primary:disabled {background: #252e3c; color: #8996a9}
        QToolTip {color: #151a22; background: #e6ecf5}
    """.replace("CHECK_ICON", Path(__file__).with_name("check.svg").as_posix()))
    LOCAL.mkdir(exist_ok=True)
    lock = QLockFile(str(LOCAL / "manager.lock"))
    if not lock.tryLock(0):
        QMessageBox.warning(None, "ShotRack", "Verwaltung bereits geöffnet oder Ordner gesperrt.")
        return 1
    try:
        window = Manager()
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as exc:
        QMessageBox.warning(None, "Freigabeliste nicht lesbar", str(exc))
        return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
