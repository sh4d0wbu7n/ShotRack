from __future__ import annotations

import os
import sqlite3
from functools import lru_cache
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QMimeData, QThread, QTimer, QUrl, Qt, QSize, Slot
from PySide6.QtGui import QAction, QBrush, QColor, QDrag, QIcon, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QMenu,
    QProgressDialog,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QSlider,
    QStackedWidget,
    QToolBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .clipboard import copy_files
from .db import Database, STATUSES, Take
from .media import (
    delete_scene_files_and_record,
    delete_shot_files_and_record,
    delete_take_files_and_record,
    ensure_project_dirs,
    export_report,
    import_batch,
    move_take_to_bin,
    rename_selection,
    restore_take_from_bin,
)
from . import __version__
from .workers import MediaWorker
from .settings import load_last_project, save_last_project
from .utils import project_path, quoted_path, scene_code, shot_code, snake_case


PURE_REF_EXECUTABLE = Path(r"C:\Program Files\PureRef\PureRef.exe")
PURE_REF_BOARD_NAME = "ShotRack Canvas.pur"


class TakeList(QListWidget):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__()
        self.window = window
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setViewMode(QListWidget.IconMode)
        self.setIconSize(QSize(180, 104))
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setSpacing(10)

    def dragEnterEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.window.import_paths(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def startDrag(self, supported_actions) -> None:  # type: ignore[no-untyped-def]
        urls = []
        for item in self.selectedItems():
            take_id = item.data(Qt.UserRole)
            take = self.window.db.take(take_id) if self.window.db else None
            if take:
                media = project_path(self.window.project_root_path(), take.media_path)
                if media and media.exists():
                    urls.append(QUrl.fromLocalFile(str(media)))
        if not urls:
            return
        mime_data = QMimeData()
        mime_data.setUrls(urls)
        drag = QDrag(self)
        drag.setMimeData(mime_data)
        drag.exec(Qt.CopyAction)


class PureRefAssetList(QListWidget):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__()
        self.window = window
        self.setObjectName("pureRefAssetList")
        self.setViewMode(QListWidget.IconMode)
        self.setIconSize(QSize(120, 68))
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setSpacing(6)

class ImportMetadataDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Import Generation Info")
        self.resize(520, 340)

        self.model = QLineEdit()
        self.model.setPlaceholderText("Model used for this take")
        self.prompt = QTextEdit()
        self.prompt.setPlaceholderText("Prompt used for this take")
        self.prompt.setMinimumHeight(180)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignLeft)
        form.addRow("Model", self.model)
        form.addRow("Prompt", self.prompt)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> tuple[str, str]:
        return self.model.text().strip(), self.prompt.toPlainText().strip()


class PromptDialog(QDialog):
    def __init__(self, prompt: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Take Prompt")
        self.resize(720, 520)

        self.prompt = QTextEdit()
        self.prompt.setPlainText(prompt)

        layout = QVBoxLayout(self)
        layout.addWidget(self.prompt)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def value(self) -> str:
        return self.prompt.toPlainText().strip()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"ShotRack {__version__}")
        self.resize(1280, 760)
        self.setAcceptDrops(True)
        self.project_root: Path | None = None
        self.db: Database | None = None
        self.current_scene_id: int | None = None
        self.current_shot_id: int | None = None
        self.current_take_id: int | None = None
        self._building_ui = False
        self._import_thread: QThread | None = None
        self._import_worker: MediaWorker | None = None
        self._import_progress: QProgressDialog | None = None

        self._version = None
        self._edit_scene = self._edit_shot = self._shown_take = None
        self._drafts = {}
        self._watch = QTimer(self)
        self._watch.timeout.connect(self.check_project_changes)
        self._watch.start(1500)

        self.tree = QTreeWidget()
        self.tree.setObjectName("sceneTree")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(18)
        self.tree.itemSelectionChanged.connect(self.on_tree_selection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.show_tree_context_menu)

        self.take_list = TakeList(self)
        self.take_list.setObjectName("takeGrid")
        self.take_list.itemSelectionChanged.connect(self.on_take_selection)
        self.take_list.itemDoubleClicked.connect(lambda _item: self.open_media())
        self.take_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.take_list.customContextMenuRequested.connect(self.show_take_context_menu)

        self.preview_label = QLabel("Open or create a project.")
        self.preview_label.setObjectName("previewSurface")
        self.preview_label.setAlignment(Qt.AlignCenter)
        self.preview_label.setMinimumHeight(190)

        self.video_widget = QVideoWidget()
        self.video_widget.setObjectName("previewSurface")
        self.video_widget.setMinimumHeight(190)

        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.setVideoOutput(self.video_widget)
        self.player.durationChanged.connect(self.on_duration_changed)
        self.player.positionChanged.connect(self.on_position_changed)
        self.player.playbackStateChanged.connect(self.on_playback_state_changed)

        self.preview_stack = QStackedWidget()
        self.preview_stack.addWidget(self.preview_label)
        self.preview_stack.addWidget(self.video_widget)

        self.play_button = QPushButton("Play")
        self.play_button.setObjectName("primaryButton")
        self.play_button.clicked.connect(self.toggle_playback)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setObjectName("secondaryButton")
        self.stop_button.clicked.connect(self.stop_playback)
        self.position_slider = QSlider(Qt.Horizontal)
        self.position_slider.setRange(0, 0)
        self.position_slider.sliderMoved.connect(self.seek_playback)
        self.time_label = QLabel("00:00 / 00:00")

        self.title_label = QLabel("No take selected")
        self.title_label.setObjectName("assetTitle")
        self.title_label.setWordWrap(True)

        self.stars = QSpinBox()
        self.stars.setRange(0, 5)
        self.stars.valueChanged.connect(lambda _: self.save_review("stars"))

        self.status = QComboBox()
        self.status.addItems(STATUSES)
        self.status.currentTextChanged.connect(lambda _: self.save_review("status"))

        self.model = QLineEdit()
        self.model.setPlaceholderText("Model used")
        self.prompt_button = QPushButton("View / Edit Prompt")
        self.prompt_button.setObjectName("secondaryButton")
        self.prompt_button.clicked.connect(self.edit_current_prompt)
        self.save_generation_button = QPushButton("Save Model")
        self.save_generation_button.setObjectName("primaryButton")
        self.save_generation_button.clicked.connect(self.save_generation_info)

        self.comments = QListWidget()
        self.comments.setObjectName("commentList")
        self.comments.setMinimumHeight(170)
        self.comments.setWordWrap(True)
        self.comment_edit = QTextEdit()
        self.comment_edit.setObjectName("commentEdit")
        self.comment_edit.setPlaceholderText("Add comment...")
        self.comment_edit.setFixedHeight(58)
        self.add_comment_button = QPushButton("Add Comment")
        self.add_comment_button.setObjectName("primaryButton")
        self.add_comment_button.clicked.connect(self.add_comment)

        self.open_media_button = QPushButton("Open Media")
        self.open_media_button.setObjectName("secondaryButton")
        self.open_media_button.clicked.connect(self.open_media)
        self.open_sidecar_button = QPushButton("Open PNG/Image")
        self.open_sidecar_button.setObjectName("secondaryButton")
        self.open_sidecar_button.clicked.connect(self.open_sidecar)
        self.add_pureref_button = QPushButton("Add to PureRef")
        self.add_pureref_button.setObjectName("primaryButton")
        self.add_pureref_button.clicked.connect(self.add_current_take_to_pureref)
        self.bin_button = QPushButton("Move to Bin")
        self.bin_button.setObjectName("secondaryButton")
        self.bin_button.clicked.connect(self.bin_current_take)
        self.delete_take_button = QPushButton("Delete Asset")
        self.delete_take_button.setObjectName("dangerButton")
        self.delete_take_button.clicked.connect(self.delete_current_take)

        self.scene_number = QSpinBox()
        self.scene_number.setRange(1, 9999)
        self.scene_description = QLineEdit()
        self.scene_description.setPlaceholderText("scene_description")
        self.shot_number = QSpinBox()
        self.shot_number.setRange(1, 9999)
        self.shot_number.setSingleStep(1)
        self.shot_description = QLineEdit()
        self.shot_description.setPlaceholderText("human_description")
        self.save_shot_button = QPushButton("Save Scene/Shot")
        self.save_shot_button.setObjectName("primaryButton")
        self.save_shot_button.clicked.connect(self.save_scene_shot)
        self.delete_scene_button = QPushButton("Delete Scene")
        self.delete_scene_button.setObjectName("dangerButton")
        self.delete_scene_button.clicked.connect(self.delete_current_scene)
        self.delete_shot_button = QPushButton("Delete Shot")
        self.delete_shot_button.setObjectName("dangerButton")
        self.delete_shot_button.clicked.connect(self.delete_current_shot)
        self.open_scene_folder_button = QPushButton("Open Scene Folder")
        self.open_scene_folder_button.setObjectName("secondaryButton")
        self.open_scene_folder_button.clicked.connect(self.open_scene_folder)

        self.bin_list = QListWidget()
        self.bin_list.setObjectName("binList")
        self.restore_button = QPushButton("Restore Selected")
        self.restore_button.setObjectName("primaryButton")
        self.restore_button.clicked.connect(self.restore_selected_take)

        self.pureref_asset_list = PureRefAssetList(self)
        self.pureref_asset_list.itemSelectionChanged.connect(self.update_enabled_state)
        self.pureref_asset_list.itemDoubleClicked.connect(
            lambda item: self.add_take_to_pureref(int(item.data(Qt.UserRole)))
        )
        self.pureref_open_button = QPushButton("Open Project Board")
        self.pureref_open_button.setObjectName("primaryButton")
        self.pureref_open_button.clicked.connect(self.open_pureref_board)
        self.pureref_add_button = QPushButton("Add Selected")
        self.pureref_add_button.setObjectName("secondaryButton")
        self.pureref_add_button.clicked.connect(self.add_selected_asset_to_pureref)
        self.pureref_status = QLabel("No project open.")
        self.pureref_status.setObjectName("pureRefStatus")
        self.pureref_status.setWordWrap(True)
        self.pureref_status.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self.build_layout()
        self.build_actions()
        self.apply_theme()
        self.update_enabled_state()

    def build_layout(self) -> None:
        self.workspace_tabs = QTabWidget()
        self.workspace_tabs.setObjectName("workspaceTabs")

        assets_workspace = QWidget()
        assets_layout = QVBoxLayout(assets_workspace)
        assets_layout.setContentsMargins(0, 0, 0, 0)
        assets_layout.setSpacing(0)

        splitter = QSplitter()
        splitter.setObjectName("mainSplitter")
        splitter.addWidget(self.tree)

        center = QWidget()
        center.setObjectName("assetPanel")
        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(16, 14, 16, 16)
        center_layout.setSpacing(12)
        center_layout.addWidget(self.section_label("Takes"))
        center_layout.addWidget(self.take_list, 1)
        splitter.addWidget(center)

        self.detail_tabs = QTabWidget()
        self.detail_tabs.setObjectName("detailTabs")
        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(16, 16, 16, 16)
        details_layout.setSpacing(12)
        details_layout.addWidget(self.preview_stack)
        playback_row = QHBoxLayout()
        playback_row.setSpacing(8)
        playback_row.addWidget(self.play_button)
        playback_row.addWidget(self.stop_button)
        playback_row.addWidget(self.position_slider, 1)
        playback_row.addWidget(self.time_label)
        details_layout.addLayout(playback_row)
        details_layout.addWidget(self.title_label)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignLeft)
        form.setFormAlignment(Qt.AlignTop)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.addRow("Stars", self.stars)
        form.addRow("Status", self.status)
        form.addRow("Model", self.model)
        form.addRow("Prompt", self.prompt_button)
        details_layout.addLayout(form)
        details_layout.addWidget(self.save_generation_button)

        button_row = QHBoxLayout()
        button_row.setSpacing(8)
        button_row.addWidget(self.open_media_button)
        button_row.addWidget(self.open_sidecar_button)
        button_row.addWidget(self.add_pureref_button)
        details_layout.addLayout(button_row)
        manage_row = QHBoxLayout()
        manage_row.setSpacing(8)
        manage_row.addWidget(self.bin_button)
        manage_row.addWidget(self.delete_take_button)
        details_layout.addLayout(manage_row)
        details_layout.addWidget(self.section_label("Comments"))
        details_layout.addWidget(self.comments, 1)
        details_layout.addWidget(self.comment_edit)
        details_layout.addWidget(self.add_comment_button)
        self.detail_tabs.addTab(details, "Take")

        shot_editor = QWidget()
        shot_layout = QFormLayout(shot_editor)
        shot_layout.setContentsMargins(16, 18, 16, 16)
        shot_layout.setHorizontalSpacing(14)
        shot_layout.setVerticalSpacing(12)
        shot_layout.addRow("Scene", self.scene_number)
        shot_layout.addRow("Scene Description", self.scene_description)
        shot_layout.addRow("Shot", self.shot_number)
        shot_layout.addRow("Description", self.shot_description)
        shot_layout.addRow(self.save_shot_button)
        shot_layout.addRow(self.open_scene_folder_button)
        shot_layout.addRow(self.delete_shot_button)
        shot_layout.addRow(self.delete_scene_button)
        self.detail_tabs.addTab(shot_editor, "Shot")

        bin_tab = QWidget()
        bin_layout = QVBoxLayout(bin_tab)
        bin_layout.setContentsMargins(16, 16, 16, 16)
        bin_layout.setSpacing(12)
        bin_layout.addWidget(self.bin_list)
        bin_layout.addWidget(self.restore_button)
        self.detail_tabs.addTab(bin_tab, "Bin")

        splitter.addWidget(self.detail_tabs)
        splitter.setSizes([280, 610, 430])
        assets_layout.addWidget(splitter)
        self.workspace_tabs.addTab(assets_workspace, "Assets")

        pureref_workspace = QWidget()
        pureref_workspace.setObjectName("pureRefWorkspace")
        pureref_workspace_layout = QHBoxLayout(pureref_workspace)
        pureref_workspace_layout.setContentsMargins(16, 16, 16, 16)
        pureref_workspace_layout.setSpacing(20)

        pureref_library = QWidget()
        pureref_library.setObjectName("pureRefLibrary")
        pureref_library.setMinimumWidth(360)
        pureref_library_layout = QVBoxLayout(pureref_library)
        pureref_library_layout.setContentsMargins(0, 0, 0, 0)
        pureref_library_layout.setSpacing(10)
        pureref_library_layout.addWidget(self.section_label("Project Assets"))
        pureref_library_layout.addWidget(self.pureref_asset_list, 1)
        pureref_library_layout.addWidget(self.pureref_add_button)

        pureref_controls = QWidget()
        pureref_controls.setObjectName("pureRefControls")
        pureref_controls_layout = QVBoxLayout(pureref_controls)
        pureref_controls_layout.setContentsMargins(16, 8, 16, 8)
        pureref_controls_layout.setSpacing(12)
        pureref_title = QLabel("PureRef Project Board")
        pureref_title.setObjectName("assetTitle")
        pureref_controls_layout.addWidget(pureref_title)
        pureref_controls_layout.addWidget(self.pureref_status)
        pureref_controls_layout.addWidget(self.pureref_open_button)
        pureref_controls_layout.addStretch(1)

        pureref_workspace_layout.addWidget(pureref_library, 2)
        pureref_workspace_layout.addWidget(pureref_controls, 1)
        self.workspace_tabs.addTab(pureref_workspace, "PureRef Board")
        self.setCentralWidget(self.workspace_tabs)

    def build_actions(self) -> None:
        toolbar = QToolBar("Main")
        toolbar.setObjectName("mainToolbar")
        toolbar.setMovable(False)
        toolbar.setIconSize(QSize(18, 18))
        self.addToolBar(toolbar)

        new_project = QAction("New Project", self)
        new_project.triggered.connect(self.new_project)
        toolbar.addAction(new_project)

        open_project = QAction("Open Project", self)
        open_project.triggered.connect(self.open_project)
        toolbar.addAction(open_project)

        add_scene = QAction("Add Scene", self)
        add_scene.triggered.connect(self.add_scene)
        toolbar.addAction(add_scene)

        add_shot = QAction("Add Shot", self)
        add_shot.triggered.connect(self.add_shot)
        toolbar.addAction(add_shot)

        self.open_scene_folder_action = QAction("Open Scene Folder", self)
        self.open_scene_folder_action.triggered.connect(self.open_scene_folder)
        toolbar.addAction(self.open_scene_folder_action)

        delete_scene = QAction("Delete Scene", self)
        delete_scene.triggered.connect(self.delete_current_scene)
        toolbar.addAction(delete_scene)

        delete_shot = QAction("Delete Shot", self)
        delete_shot.triggered.connect(self.delete_current_shot)
        toolbar.addAction(delete_shot)

        import_media = QAction("Import Media", self)
        import_media.triggered.connect(self.choose_import_files)
        toolbar.addAction(import_media)

        export = QAction("Export Approved", self)
        export.triggered.connect(self.export_approved)
        toolbar.addAction(export)

        for key in range(1, 6):
            action = QAction(str(key), self)
            action.setShortcut(QKeySequence(str(key)))
            action.triggered.connect(lambda checked=False, value=key: self.set_stars(value))
            self.addAction(action)

        shortcuts = {
            "A": "Approved",
            "R": "Rejected",
            "N": "Needs Fix",
        }
        for key, status in shortcuts.items():
            action = QAction(status, self)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(lambda checked=False, value=status: self.set_status(value))
            self.addAction(action)

        prev_action = QAction("Previous Take", self)
        prev_action.setShortcut(QKeySequence(Qt.Key_Left))
        prev_action.triggered.connect(lambda: self.select_relative_take(-1))
        self.addAction(prev_action)

        next_action = QAction("Next Take", self)
        next_action.setShortcut(QKeySequence(Qt.Key_Right))
        next_action.triggered.connect(lambda: self.select_relative_take(1))
        self.addAction(next_action)

        copy_file_action = QAction("Copy Media File", self)
        copy_file_action.setShortcut(QKeySequence.Copy)
        copy_file_action.setShortcutContext(Qt.ApplicationShortcut)
        copy_file_action.triggered.connect(self.copy_current_media_file)
        self.addAction(copy_file_action)

        copy_path_action = QAction("Copy Media Path", self)
        copy_path_action.setShortcut(QKeySequence("Ctrl+Shift+C"))
        copy_path_action.setShortcutContext(Qt.ApplicationShortcut)
        copy_path_action.triggered.connect(self.copy_current_media_path)
        self.addAction(copy_path_action)

    def section_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("sectionLabel")
        return label

    def apply_theme(self) -> None:
        QApplication.instance().setStyleSheet(
            """
            QMainWindow {
                background: #181916;
                color: #f1f0e8;
                font-family: "Segoe UI";
                font-size: 10pt;
            }
            QToolBar#mainToolbar {
                background: #20211d;
                border: 0;
                border-bottom: 1px solid #383a32;
                spacing: 6px;
                padding: 8px 10px;
            }
            QToolButton {
                background: #2b2d27;
                color: #f1f0e8;
                border: 1px solid #41443b;
                border-radius: 6px;
                padding: 7px 10px;
            }
            QToolButton:hover {
                background: #36392f;
                border-color: #6f7f4f;
            }
            QSplitter::handle {
                background: #2c2e28;
            }
            QSplitter::handle:horizontal {
                width: 2px;
            }
            QTreeWidget#sceneTree,
            QListWidget#takeGrid,
            QListWidget#pureRefAssetList,
            QListWidget#binList,
            QListWidget {
                background: #20211d;
                color: #f1f0e8;
                border: 1px solid #383a32;
                border-radius: 8px;
                outline: 0;
                padding: 6px;
            }
            QTreeWidget#sceneTree {
                border-radius: 0;
                border-left: 0;
                border-top: 0;
                border-bottom: 0;
                padding: 10px 8px;
            }
            QTreeWidget::item,
            QListWidget::item {
                border-radius: 6px;
                padding: 7px;
                margin: 2px;
            }
            QListWidget#takeGrid::item {
                background: #282a24;
                border: 1px solid #383a32;
                padding: 8px;
                margin: 4px;
            }
            QListWidget#pureRefAssetList::item {
                background: #282a24;
                border: 1px solid #383a32;
                padding: 6px;
                margin: 3px;
            }
            QTreeWidget::item:selected,
            QListWidget::item:selected {
                background: #4d6b3c;
                color: #ffffff;
                border: 1px solid #7f9f5f;
            }
            QTreeWidget::item:hover,
            QListWidget::item:hover {
                background: #32352c;
            }
            QWidget#assetPanel {
                background: #181916;
            }
            QLabel#sectionLabel {
                color: #b8c0a4;
                font-size: 9pt;
                font-weight: 700;
                letter-spacing: 0;
                text-transform: uppercase;
            }
            QLabel#assetTitle {
                color: #f6f4ea;
                font-size: 11pt;
                font-weight: 700;
                padding: 2px 0 6px 0;
            }
            QLabel#pureRefStatus {
                color: #c9c7ba;
                background: #20211d;
                border: 1px solid #383a32;
                border-radius: 6px;
                padding: 12px;
            }
            QLabel#previewSurface,
            QVideoWidget#previewSurface {
                background: #10110f;
                color: #c9c7ba;
                border: 1px solid #45483c;
                border-radius: 8px;
            }
            QTabWidget::pane {
                background: #20211d;
                border: 1px solid #383a32;
                border-right: 0;
                border-top: 0;
            }
            QTabBar::tab {
                background: #252721;
                color: #b8c0a4;
                border: 1px solid #383a32;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                padding: 9px 16px;
                margin-right: 3px;
            }
            QTabBar::tab:selected {
                background: #303329;
                color: #ffffff;
                border-bottom-color: #303329;
            }
            QLineEdit,
            QTextEdit,
            QComboBox,
            QSpinBox {
                background: #141511;
                color: #f1f0e8;
                border: 1px solid #45483c;
                border-radius: 6px;
                padding: 6px 8px;
                selection-background-color: #6f8f47;
            }
            QTextEdit {
                min-height: 48px;
            }
            QListWidget#commentList {
                min-height: 170px;
            }
            QListWidget#commentList::item {
                background: #282a24;
                border: 1px solid #383a32;
                border-radius: 6px;
                padding: 0;
                margin: 4px 2px;
            }
            QListWidget#commentList::item:selected {
                background: #303329;
                border-color: #6f8f47;
            }
            QLabel#commentTimestamp {
                color: #b8c0a4;
                font-size: 8pt;
            }
            QLabel#commentBody {
                color: #f6f4ea;
                font-size: 10pt;
            }
            QLineEdit:focus,
            QTextEdit:focus,
            QComboBox:focus,
            QSpinBox:focus {
                border-color: #8fae68;
            }
            QPushButton {
                min-height: 24px;
                border-radius: 6px;
                padding: 4px 8px;
                font-weight: 600;
            }
            QPushButton#primaryButton {
                background: #6f8f47;
                color: #ffffff;
                border: 1px solid #8dad60;
            }
            QPushButton#primaryButton:hover {
                background: #7d9d55;
            }
            QPushButton#secondaryButton {
                background: #2b2d27;
                color: #f1f0e8;
                border: 1px solid #45483c;
            }
            QPushButton#secondaryButton:hover {
                background: #373a31;
            }
            QPushButton#dangerButton {
                background: #3b2524;
                color: #ffd8d4;
                border: 1px solid #79433f;
            }
            QPushButton#dangerButton:hover {
                background: #4b2d2b;
            }
            QPushButton:disabled,
            QToolButton:disabled,
            QLineEdit:disabled,
            QTextEdit:disabled,
            QComboBox:disabled,
            QSpinBox:disabled {
                color: #6f7166;
                background: #20211d;
                border-color: #303229;
            }
            QSlider::groove:horizontal {
                height: 5px;
                background: #3a3d34;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #d2a64b;
                border: 1px solid #f0c76e;
                width: 14px;
                margin: -5px 0;
                border-radius: 7px;
            }
            QMenu {
                background: #24261f;
                color: #f1f0e8;
                border: 1px solid #45483c;
                border-radius: 6px;
                padding: 5px;
            }
            QMenu::item {
                padding: 7px 22px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background: #4d6b3c;
            }
            """
        )

    def update_enabled_state(self) -> None:
        has_project = self.db is not None
        has_scene = self.current_scene_id is not None
        has_shot = self.current_shot_id is not None
        has_take = self.current_take_id is not None
        for widget in [
            self.take_list,
        ]:
            widget.setEnabled(has_project and has_shot)
        for widget in [
            self.scene_number,
            self.scene_description,
            self.delete_scene_button,
            self.save_shot_button,
            self.open_scene_folder_button,
        ]:
            widget.setEnabled(has_project and has_scene)
        self.open_scene_folder_action.setEnabled(has_project and has_scene)
        for widget in [
            self.shot_number,
            self.shot_description,
            self.delete_shot_button,
        ]:
            widget.setEnabled(has_project and has_shot)
        for widget in [
            self.stars,
            self.status,
            self.model,
            self.prompt_button,
            self.save_generation_button,
            self.comment_edit,
            self.add_comment_button,
            self.open_media_button,
            self.add_pureref_button,
            self.bin_button,
            self.delete_take_button,
            self.play_button,
            self.stop_button,
            self.position_slider,
        ]:
            widget.setEnabled(has_take)
        self.pureref_asset_list.setEnabled(has_project)
        self.pureref_add_button.setEnabled(
            has_project and self.pureref_asset_list.currentItem() is not None
        )
        self.pureref_open_button.setEnabled(has_project)
        take = self.current_take()
        self.open_sidecar_button.setEnabled(bool(take and (take.sidecar_path or take.media_type == "image")))
        can_play = bool(take and take.media_type in {"video", "audio"})
        self.play_button.setEnabled(can_play)
        self.stop_button.setEnabled(can_play)
        self.position_slider.setEnabled(can_play)
        self.restore_button.setEnabled(has_project)

    def new_project(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose New Project Folder")
        if not folder:
            return
        root = Path(folder)
        if (root / "project.db").exists():
            QMessageBox.warning(self, "Existing project", "Select Open Project for this folder.")
            return
        if any(root.iterdir()):
            reply = QMessageBox.question(
                self,
                "Use Non-empty Folder?",
                "This folder is not empty. Create a ShotRack project here?",
            )
            if reply != QMessageBox.Yes:
                return
        self.load_project(root)

    def open_project(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Open ShotRack Project Folder")
        if folder:
            self.load_project(Path(folder), existing=True)

    def load_project(self, root: Path, *, existing: bool = False) -> None:
        if self._import_thread is not None:
            QMessageBox.information(self, "Import in Progress", "Wait for the current import to finish.")
            return
        root = root.resolve()
        try:
            path = project_path(root, "project.db")
            new_db = Database(path, existing=existing)
            try:
                ensure_project_dirs(root)
                for take in new_db.project_takes(True):
                    for name in (take.media_path, take.thumbnail_path, take.sidecar_path):
                        project_path(root, name)
            except Exception:
                new_db.close()
                raise
        except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
            QMessageBox.critical(self, "Open Project Failed", str(exc))
            return
        self.stop_playback()
        if self.db:
            self.db.close()
        self._drafts.clear()
        self._shown_take = self._edit_scene = self._edit_shot = None
        self.comment_edit.clear()
        self.scene_description.clear()
        self.shot_description.clear()
        self.scene_number.setValue(1)
        self.shot_number.setValue(10)
        self.pureref_asset_list.clearSelection()
        self.pureref_asset_list.setCurrentRow(-1)
        self.project_root = root
        self.db = new_db
        self._version = new_db.data_version
        try:
            save_last_project(root)
        except OSError as exc:
            self.statusBar().showMessage(f"Project opened; could not remember it: {exc}", 15000)
        self.current_scene_id = None
        self.current_shot_id = None
        self.current_take_id = None
        self.setWindowTitle(f"ShotRack {__version__} - {root.name}")
        self.refresh_all()

    def check_project_changes(self):
        if not self.db or self._import_thread or QApplication.activeModalWidget():
            return
        try:
            version = self.db.data_version
            if version == self._version:
                return
            self._version = version
            scene = self._edit_scene
            shot = self._edit_shot
            dirty = (scene and (self.scene_number.value(), self.scene_description.text()) !=
                     (scene.number, scene.description)) or (
                shot and (self.shot_number.value(), self.shot_description.text()) !=
                (shot.number, shot.description))
            if self.current_shot_id and not self.db.conn.execute(
                "SELECT 1 FROM shots WHERE id=?", (self.current_shot_id,)
            ).fetchone():
                self.current_shot_id = self.current_take_id = None
                dirty = False
            if self.current_scene_id and not self.db.conn.execute(
                "SELECT 1 FROM scenes WHERE id=?", (self.current_scene_id,)
            ).fetchone():
                self.current_scene_id = self.current_shot_id = self.current_take_id = None
                dirty = False
            if not dirty:
                if self.current_shot_id:
                    self.populate_shot_editor()
                elif self.current_scene_id:
                    self.populate_scene_editor()
            self.refresh_all()
            self.statusBar().showMessage("Project updated externally", 4000)
        except (sqlite3.Error, ValueError, OSError) as exc:
            self._version = None
            self.statusBar().showMessage(str(exc), 4000)

    def refresh_all(self) -> None:
        self.refresh_tree()
        self.refresh_takes()
        self.refresh_bin()
        self.refresh_pureref_assets()
        self.refresh_pureref_status()
        self.update_enabled_state()

    def refresh_tree(self) -> None:
        blocked = self.tree.blockSignals(True)
        try:
            self.tree.clear()
            if not self.db:
                return
            for scene in self.db.scenes():
                scene_label = scene_code(scene.number, self.db.scene_digits)
                if scene.description:
                    scene_label = f"{scene_label}  {scene.description}"
                scene_item = QTreeWidgetItem([scene_label])
                scene_item.setData(0, Qt.UserRole, ("scene", scene.id))
                self.tree.addTopLevelItem(scene_item)
                for shot in self.db.shots_for_scene(scene.id):
                    label = f"{shot_code(shot.number)}  {shot.description}"
                    shot_item = QTreeWidgetItem([label])
                    shot_item.setData(0, Qt.UserRole, ("shot", shot.id))
                    scene_item.addChild(shot_item)
                    if shot.id == self.current_shot_id:
                        self.tree.setCurrentItem(shot_item)
                if self.current_shot_id is None and scene.id == self.current_scene_id:
                    self.tree.setCurrentItem(scene_item)
                scene_item.setExpanded(True)
        finally:
            self.tree.blockSignals(blocked)

    def update_item(self, item, take, count):
        marker = f"\nComments: {count}" if count else ""
        item.setText(f"TK_{take.take_number:03d}  {asset_type_label(take)}\n"
                     f"{take.status}\n{'*' * take.stars}{marker}")
        item.setData(Qt.UserRole, take.id)
        approved = take.status == "Approved"
        item.setBackground(QBrush(QColor("#1f7a3a" if approved else "#3a4658"))
                           if approved or count else QBrush())
        item.setForeground(QBrush(QColor("#ffffff")) if approved else QBrush())
        thumb = project_path(self.project_root_path(), take.thumbnail_path)
        if thumb and thumb.is_file():
            item.setIcon(cached_icon(thumb, thumb.stat().st_mtime_ns, approved, bool(count), take.media_type))

    def refresh_takes(self) -> None:
        selected = self.current_take_id
        self.current_take_id = None
        self.take_list.blockSignals(True)
        try:
            self.take_list.clear()
            if self.db and self.current_shot_id:
                counts = self.db.shot_counts(self.current_shot_id)
                for take in self.db.takes_for_shot(self.current_shot_id):
                    item = QListWidgetItem()
                    self.update_item(item, take, counts.get(take.id, 0))
                    self.take_list.addItem(item)
                    if take.id == selected:
                        self.take_list.setCurrentItem(item)
                        self.current_take_id = selected
        finally:
            self.take_list.blockSignals(False)
        self.refresh_take_detail()
        self.update_enabled_state()

    def refresh_bin(self) -> None:
        self.bin_list.clear()
        if not self.db:
            return
        for take in self.db.binned_takes():
            item = QListWidgetItem(Path(take.media_path).name)
            item.setData(Qt.UserRole, take.id)
            self.bin_list.addItem(item)

    def refresh_pureref_assets(self) -> None:
        selected_id = None
        current = self.pureref_asset_list.currentItem()
        if current:
            selected_id = current.data(Qt.UserRole)
        self.pureref_asset_list.clear()
        if not self.db:
            return
        for row in self.db.assets():
            item = QListWidgetItem(
                f"{scene_code(row['scene'], self.db.scene_digits)} / {shot_code(row['shot'])}\n"
                f"TK_{row['take_number']:03d}  {row['media_type'].upper()}"
            )
            item.setData(Qt.UserRole, row["id"])
            thumb = project_path(self.project_root_path(), row["thumbnail_path"])
            if thumb and thumb.is_file():
                item.setIcon(cached_icon(thumb, thumb.stat().st_mtime_ns, False, False, row["media_type"]))
            self.pureref_asset_list.addItem(item)
            if row["id"] == selected_id:
                self.pureref_asset_list.setCurrentItem(item)
        self.pureref_add_button.setEnabled(self.pureref_asset_list.currentItem() is not None)

    def on_tree_selection(self) -> None:
        item = self.tree.currentItem()
        if not item:
            return
        kind, item_id = item.data(0, Qt.UserRole)
        if kind == "scene":
            self.current_scene_id = item_id
            self.current_shot_id = None
            self.current_take_id = None
            self.populate_scene_editor()
        elif kind == "shot":
            self.current_shot_id = item_id
            shot = self.db.shot(item_id) if self.db else None
            self.current_scene_id = shot.scene_id if shot else None
            self.current_take_id = None
            self.populate_shot_editor()
        self.refresh_takes()
        self.update_enabled_state()

    def on_take_selection(self) -> None:
        item = self.take_list.currentItem()
        self.current_take_id = item.data(Qt.UserRole) if item else None
        self.refresh_take_detail()
        self.update_enabled_state()

    def show_tree_context_menu(self, position) -> None:  # type: ignore[no-untyped-def]
        if not self.db:
            return
        item = self.tree.itemAt(position)
        menu = QMenu(self)
        add_scene = menu.addAction("Add Scene")
        add_scene.triggered.connect(self.add_scene)
        if item:
            self.tree.setCurrentItem(item)
            kind, _item_id = item.data(0, Qt.UserRole)
            if kind == "scene":
                add_shot = menu.addAction("Add Shot")
                add_shot.triggered.connect(self.add_shot)
                menu.addSeparator()
                delete_scene = menu.addAction("Delete Scene")
                delete_scene.triggered.connect(self.delete_current_scene)
            elif kind == "shot":
                import_media = menu.addAction("Import Media")
                import_media.triggered.connect(self.choose_import_files)
                menu.addSeparator()
                delete_shot = menu.addAction("Delete Shot")
                delete_shot.triggered.connect(self.delete_current_shot)
        menu.exec(self.tree.viewport().mapToGlobal(position))

    def show_take_context_menu(self, position) -> None:  # type: ignore[no-untyped-def]
        if not self.db:
            return
        item = self.take_list.itemAt(position)
        if not item:
            return
        self.take_list.setCurrentItem(item)
        take = self.current_take()
        if not take:
            return
        menu = QMenu(self)
        open_media = menu.addAction("Open Media")
        open_media.triggered.connect(self.open_media)
        open_sidecar = menu.addAction("Open PNG/Image")
        open_sidecar.setEnabled(bool(take.sidecar_path or take.media_type == "image"))
        open_sidecar.triggered.connect(self.open_sidecar)
        add_pureref = menu.addAction("Add to PureRef")
        add_pureref.triggered.connect(self.add_current_take_to_pureref)
        menu.addSeparator()
        move_to_bin = menu.addAction("Move to Bin")
        move_to_bin.triggered.connect(self.bin_current_take)
        delete_asset = menu.addAction("Delete Asset")
        delete_asset.triggered.connect(self.delete_current_take)
        menu.exec(self.take_list.viewport().mapToGlobal(position))

    def populate_shot_editor(self) -> None:
        if not self.db or not self.current_shot_id:
            return
        shot = self.db.shot(self.current_shot_id)
        scene = self.db.scene(shot.scene_id)
        self._edit_scene, self._edit_shot = scene, shot
        self._building_ui = True
        self.scene_number.setValue(scene.number)
        self.scene_description.setText(scene.description)
        self.shot_number.setValue(shot.number)
        self.shot_description.setText(shot.description)
        self._building_ui = False

    def populate_scene_editor(self) -> None:
        if not self.db or not self.current_scene_id:
            return
        scene = self.db.scene(self.current_scene_id)
        self._edit_scene, self._edit_shot = scene, None
        self._building_ui = True
        self.scene_number.setValue(scene.number)
        self.scene_description.setText(scene.description)
        self.shot_number.setValue(10)
        self.shot_description.clear()
        self._building_ui = False

    def refresh_take_detail(self) -> None:
        previous = self._shown_take
        if previous:
            draft = self.model.text() if self.model.text() != previous.model else None
            self._drafts[previous.id] = (self.comment_edit.toPlainText(), draft)
        take = self.current_take()
        self._shown_take = take
        comment, draft = self._drafts.get(take.id, ("", None)) if take else ("", None)
        self.comment_edit.setPlainText(comment)
        self._building_ui = True
        self.comments.clear()
        self.stop_playback(reset_source=False)
        if not take:
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText("No take selected")
            self.preview_stack.setCurrentWidget(self.preview_label)
            self.player.setSource(QUrl())
            self.title_label.setText("No take selected")
            self.stars.setValue(0)
            self.status.setCurrentText("New")
            self.model.clear()
            self._building_ui = False
            return
        self.title_label.setText(Path(take.media_path).name)
        self.stars.setValue(take.stars)
        self.status.setCurrentText(take.status)
        self.model.setText(take.model if draft is None else draft)
        media = project_path(self.project_root_path(), take.media_path)
        if take.media_type in {"video", "audio"} and media and media.exists():
            self.preview_stack.setCurrentWidget(self.video_widget)
            self.player.setSource(QUrl.fromLocalFile(str(media)))
            if take.media_type == "audio":
                self.video_widget.hide()
                self.preview_label.setPixmap(QPixmap())
                self.preview_label.setText("AUDIO")
                self.preview_stack.setCurrentWidget(self.preview_label)
            else:
                self.video_widget.show()
        else:
            self.player.setSource(QUrl())
            self.preview_stack.setCurrentWidget(self.preview_label)
            thumb = project_path(self.project_root_path(), take.thumbnail_path)
            if thumb and thumb.exists():
                pixmap = QPixmap(str(thumb)).scaled(
                    self.preview_label.width(),
                    220,
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation,
                )
                self.preview_label.setPixmap(pixmap)
                self.preview_label.setText("")
            else:
                self.preview_label.setPixmap(QPixmap())
                self.preview_label.setText(take.media_type.upper())
        if self.db:
            for comment in self.db.comments(take.id):
                body = str(comment["body"])
                item = QListWidgetItem()
                item.setSizeHint(QSize(0, comment_item_height(body)))
                item.setToolTip(body)
                self.comments.addItem(item)
                self.comments.setItemWidget(
                    item,
                    self.comment_item_widget(str(comment["created_at"]), body),
                )
        self._building_ui = False

    def comment_item_widget(self, created_at: str, body: str) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(3)

        timestamp = QLabel(created_at)
        timestamp.setObjectName("commentTimestamp")
        timestamp.setTextInteractionFlags(Qt.TextSelectableByMouse)
        content = QLabel(body)
        content.setObjectName("commentBody")
        content.setWordWrap(True)
        content.setTextInteractionFlags(Qt.TextSelectableByMouse)

        layout.addWidget(timestamp)
        layout.addWidget(content)
        return widget

    def add_scene(self) -> None:
        if not self.db:
            QMessageBox.information(self, "No Project", "Create or open a project first.")
            return
        try:
            scene = self.db.create_scene()
        except (ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Add Scene Failed", str(exc))
            return
        self.current_scene_id = scene.id
        self.current_shot_id = None
        self.current_take_id = None
        self.refresh_tree()
        self.populate_scene_editor()
        self.refresh_takes()

    def add_shot(self) -> None:
        if not self.db:
            QMessageBox.information(self, "No Project", "Create or open a project first.")
            return
        scene_id = self.current_scene_id
        try:
            with self.db.atomic():
                if scene_id is None:
                    scene_id = self.db.create_scene().id
                shot = self.db.create_shot(scene_id)
        except (ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Add Shot Failed", str(exc))
            return
        self.current_scene_id = scene_id
        self.current_shot_id = shot.id
        self.current_take_id = None
        self.refresh_tree()
        self.populate_shot_editor()
        self.refresh_takes()

    def save_scene_shot(self) -> None:
        if not self.db or not self.current_scene_id:
            return
        new_scene_number = self.scene_number.value()
        scene_description = self.scene_description.text().strip()
        try:
            self.stop_playback()
            rename_selection(self.db, self.project_root_path(), self._edit_scene, self._edit_shot,
                             new_scene_number, scene_description, self.shot_number.value(),
                             snake_case(self.shot_description.text()))
            if self.current_shot_id:
                self.populate_shot_editor()
            else:
                self.populate_scene_editor()
        except Exception as exc:
            QMessageBox.critical(self, "Rename Failed", str(exc))
        self.refresh_all()

    def import_paths(self, paths: list[Path]) -> None:
        if not self.db or not self.current_shot_id:
            QMessageBox.information(self, "No Shot Selected", "Select a shot before importing.")
            return
        if self._import_thread is not None:
            QMessageBox.information(self, "Import in Progress", "Wait for the current import to finish.")
            return
        missing = [str(path) for path in paths if not path.exists()]
        if missing:
            QMessageBox.warning(self, "Missing File", "\n".join(missing))
            return
        dialog = ImportMetadataDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        model, prompt = dialog.values()
        shot = self.db.shot(self.current_shot_id)
        scene = self.db.scene(shot.scene_id)

        groups = [paths] if (len(paths) == 2 and
            {p.suffix.lower() for p in paths} in ({".mp4", ".png"}, {".mov", ".png"})) else [[p] for p in paths]
        root = self.project_root_path()
        self.start_operation("Importing media", lambda db: import_batch(
            db, root, shot, scene.number, groups, model, prompt)[-1].id, self.on_import_finished)

    def start_operation(self, title, operation, finished):
        if self._import_thread is not None:
            return
        progress = QProgressDialog(title + "...", "", 0, 0, self)
        progress.setWindowTitle(title)
        progress.setCancelButton(None)
        progress.setWindowFlag(Qt.WindowCloseButtonHint, False)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.show()

        thread = QThread(self)
        worker = MediaWorker(self.db.db_path, operation)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(finished)
        worker.failed.connect(self.on_import_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self.on_import_thread_finished)
        self._import_thread = thread
        self._import_worker = worker
        self._import_progress = progress
        thread.start()

    @Slot(object)
    def on_import_finished(self, take_id: int) -> None:
        self.current_take_id = take_id
        self.refresh_takes()
        self.refresh_pureref_assets()
        self.refresh_pureref_status()
        if self._import_progress is not None:
            self._import_progress.close()

    @Slot(str)
    def on_import_failed(self, message: str) -> None:
        if self._import_progress is not None:
            self._import_progress.close()
        QMessageBox.critical(self, "Media operation failed", message)

    @Slot()
    def on_import_thread_finished(self) -> None:
        if self._import_thread is not None:
            self._import_thread.deleteLater()
        self._import_thread = None
        self._import_worker = None
        if self._import_progress:
            self._import_progress.deleteLater()
        self._import_progress = None

    def choose_import_files(self) -> None:
        if not self.db or not self.current_shot_id:
            QMessageBox.information(self, "No Shot Selected", "Select a shot before importing.")
            return
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Import Media",
            "",
            "Media or sidecar files (*.*)",
        )
        if files:
            self.import_paths([Path(file) for file in files])

    def dragEnterEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.import_paths(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def save_review(self, field: str) -> None:
        if self._building_ui or not self.db or not self.current_take_id or not self._shown_take:
            return
        value = self.stars.value() if field == "stars" else self.status.currentText()
        try:
            self.db.change_review(self.current_take_id, field, value, getattr(self._shown_take, field))
            current = self.current_take()
            self._shown_take = current
            self._building_ui = True
            self.stars.setValue(current.stars)
            self.status.setCurrentText(current.status)
            self._building_ui = False
            item = self.take_list.currentItem()
            if item:
                self.update_item(item, current, self.db.comment_count(current.id))
        except (ValueError, sqlite3.Error) as exc:
            self.refresh_takes()
            QMessageBox.warning(self, "Review changed", str(exc))

    def save_generation_info(self) -> None:
        if self._building_ui or not self.db or not self.current_take_id:
            return
        try:
            self.db.change_generation(self._shown_take, self.model.text().strip())
            self._shown_take = self.current_take()
            self.model.setText(self._shown_take.model)
        except (ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Model changed", str(exc))

    def edit_current_prompt(self) -> None:
        take = self.current_take()
        if not self.db or not take:
            return
        dialog = PromptDialog(take.prompt, self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            self.db.change_generation(take, self.model.text().strip(), dialog.value())
            self._shown_take = self.current_take()
            self.model.setText(self._shown_take.model)
        except (ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Prompt changed", str(exc))

    def add_comment(self) -> None:
        body = self.comment_edit.toPlainText().strip()
        if not body or not self.db or not self.current_take_id:
            return
        try:
            self.db.add_comment(self.current_take_id, body)
        except sqlite3.Error as exc:
            QMessageBox.warning(self, "Comment not saved", str(exc))
            return
        self.comment_edit.clear()
        self.refresh_take_detail()
        item = self.take_list.currentItem()
        if item:
            self.update_item(item, self.current_take(), self.comments.count())

    def open_media(self) -> None:
        take = self.current_take()
        if not take:
            return
        self.open_take_media(take.id)

    def open_take_media(self, take_id: int) -> None:
        if not self.db:
            return
        take = self.db.take(take_id)
        self.open_path(project_path(self.project_root_path(), take.media_path))

    def open_sidecar(self) -> None:
        take = self.current_take()
        if not take:
            return
        if take.sidecar_path:
            self.open_folder_selecting(project_path(self.project_root_path(), take.sidecar_path))
            return
        if take.media_type == "image":
            self.open_folder_selecting(project_path(self.project_root_path(), take.media_path))

    def open_scene_folder(self) -> None:
        if not self.db or not self.current_scene_id:
            return
        scene = self.db.scene(self.current_scene_id)
        folder = self.project_root_path() / "media" / scene_code(scene.number, self.db.scene_digits)
        folder.mkdir(parents=True, exist_ok=True)
        self.open_folder(folder)

    def open_path(self, path: Path | None) -> None:
        if not path or not path.exists():
            QMessageBox.warning(self, "Missing File", "The file does not exist.")
            return
        os.startfile(path)  # type: ignore[attr-defined]

    def open_folder(self, path: Path | None) -> None:
        if not path or not path.exists():
            QMessageBox.warning(self, "Missing Folder", "The folder does not exist.")
            return
        subprocess.Popen(["explorer", str(path)])

    def open_folder_selecting(self, path: Path | None) -> None:
        if not path or not path.exists():
            QMessageBox.warning(self, "Missing File", "The file does not exist.")
            return
        subprocess.Popen(["explorer", "/select,", str(path)])

    def bin_current_take(self) -> None:
        take = self.current_take()
        if not self.db or not take:
            return
        reply = QMessageBox.question(self, "Move to Bin", "Move this take to the project bin?")
        if reply != QMessageBox.Yes:
            return
        try:
            self.stop_playback()
            move_take_to_bin(self.db, self.project_root_path(), take)
            self.current_take_id = None
            self.refresh_all()
        except Exception as exc:
            QMessageBox.critical(self, "Move Failed", str(exc))

    def delete_current_take(self) -> None:
        take = self.current_take()
        if not self.db or not take:
            return
        reply = QMessageBox.question(
            self,
            "Delete Asset",
            "Permanently delete this asset from the database and filesystem?",
        )
        if reply != QMessageBox.Yes:
            return
        try:
            self.stop_playback()
            self._shown_take = None
            self._drafts.pop(take.id, None)
            delete_take_files_and_record(self.db, self.project_root_path(), take)
            self.current_take_id = None
            self.refresh_all()
        except Exception as exc:
            QMessageBox.critical(self, "Delete Failed", str(exc))

    def delete_current_shot(self) -> None:
        if not self.db or not self.current_shot_id:
            return
        shot = self.db.shot(self.current_shot_id)
        scene = self.db.scene(shot.scene_id)
        reply = QMessageBox.question(
            self,
            "Delete Shot",
            f"Permanently delete {scene_code(scene.number, self.db.scene_digits)} {shot_code(shot.number)} and all of its assets?",
        )
        if reply != QMessageBox.Yes:
            return
        try:
            self.stop_playback()
            delete_shot_files_and_record(self.db, self.project_root_path(), shot, scene.number)
            self.current_shot_id = None
            self.current_take_id = None
            self.refresh_all()
        except Exception as exc:
            QMessageBox.critical(self, "Delete Failed", str(exc))

    def delete_current_scene(self) -> None:
        if not self.db or not self.current_scene_id:
            return
        scene = self.db.scene(self.current_scene_id)
        reply = QMessageBox.question(
            self,
            "Delete Scene",
            f"Permanently delete {scene_code(scene.number, self.db.scene_digits)} and all shots/assets in it?",
        )
        if reply != QMessageBox.Yes:
            return
        try:
            self.stop_playback()
            delete_scene_files_and_record(self.db, self.project_root_path(), scene.id, scene)
            self.current_scene_id = None
            self.current_shot_id = None
            self.current_take_id = None
            self.refresh_all()
        except Exception as exc:
            QMessageBox.critical(self, "Delete Failed", str(exc))

    def restore_selected_take(self) -> None:
        if not self.db:
            return
        item = self.bin_list.currentItem()
        if not item:
            return
        take = self.db.take(item.data(Qt.UserRole))
        try:
            restore_take_from_bin(self.db, self.project_root_path(), take)
            self.refresh_all()
        except Exception as exc:
            QMessageBox.critical(self, "Restore Failed", str(exc))

    def export_approved(self) -> None:
        if not self.db:
            QMessageBox.information(self, "No Project", "Create or open a project first.")
            return
        approved = self.db.approved_takes()
        if not approved:
            QMessageBox.information(self, "Nothing to Export", "No approved takes found.")
            return
        conflict_mode = self.choose_export_conflict_mode()
        if not conflict_mode:
            return
        root = self.project_root_path()
        self.start_operation("Exporting approved takes",
                             lambda db: export_report(db, root, conflict_mode), self.on_export_finished)

    @Slot(object)
    def on_export_finished(self, report):
        if self._import_progress:
            self._import_progress.close()
        text = f"Exported: {len(report.exported)}. Skipped: {len(report.skipped)}."
        if report.skipped:
            text += "\nSkipped take IDs: " + ", ".join(map(str, report.skipped))
        if report.missing:
            QMessageBox.warning(self, "Export incomplete", text + "\nMissing:\n" + "\n".join(report.missing))
        else:
            QMessageBox.information(self, "Export complete", text)

    def choose_export_conflict_mode(self) -> str | None:
        modes = ["rename", "overwrite", "skip", "cancel"]
        mode, ok = QInputDialog.getItem(
            self,
            "Export Conflicts",
            "If an export file already exists:",
            modes,
            0,
            False,
        )
        if not ok or mode == "cancel":
            return None
        return mode

    def pure_ref_board_path(self) -> Path:
        return self.project_root_path() / PURE_REF_BOARD_NAME

    def pure_ref_source_path(self, take: Take) -> Path | None:
        candidates = []
        if take.media_type == "image":
            candidates.append(take.media_path)
        else:
            candidates.extend([take.sidecar_path, take.thumbnail_path])
        for relative_path in candidates:
            path = project_path(self.project_root_path(), relative_path)
            if path and path.exists():
                return path.resolve()
        return None

    def refresh_pureref_status(self, message: str | None = None) -> None:
        if not self.db or not self.project_root:
            self.pureref_status.setText("No project open.")
            return
        board = self.pure_ref_board_path()
        synced = len(self.db.pureref_item_ids())
        state = "Ready" if board.exists() else "Not created yet"
        text = f"{state}\n{board}\n{synced} project asset(s) sent"
        if message:
            text = f"{message}\n{text}"
        self.pureref_status.setText(text)

    def pure_ref_command(self, take_ids: list[int], load_board: bool) -> list[str]:
        board = self.pure_ref_board_path().resolve()
        paths = []
        if self.db:
            for take_id in take_ids:
                source = self.pure_ref_source_path(self.db.take(take_id))
                if source:
                    paths.append(source)
        command = [str(PURE_REF_EXECUTABLE)]
        if load_board:
            command.extend(["-c", f"load;{board}"])
        else:
            command.extend(["-c", "clearScene"])
        for path in paths:
            command.extend(["-c", f"load;{path}"])
        if paths or not load_board:
            command.extend(["-c", f"save;{board}"])
        return command

    def launch_pureref(self, take_ids: list[int], load_board: bool) -> None:
        if not self.db:
            return
        if not PURE_REF_EXECUTABLE.exists():
            QMessageBox.critical(
                self,
                "PureRef Not Found",
                f"PureRef was not found at:\n{PURE_REF_EXECUTABLE}",
            )
            return
        valid_ids = [
            take_id
            for take_id in take_ids
            if self.pure_ref_source_path(self.db.take(take_id)) is not None
        ]
        try:
            subprocess.Popen(
                self.pure_ref_command(valid_ids, load_board),
                cwd=str(self.project_root_path()),
                close_fds=True,
            )
        except OSError as exc:
            QMessageBox.critical(self, "PureRef Launch Failed", str(exc))
            return
        if valid_ids:
            self.db.mark_pureref_items(valid_ids)
        self.refresh_pureref_status("PureRef launched")
        QTimer.singleShot(1500, self.refresh_pureref_status)

    def open_pureref_board(self) -> None:
        if not self.db:
            return
        board_exists = self.pure_ref_board_path().exists()
        if board_exists:
            self.launch_pureref([], True)
            return
        self.db.clear_pureref_items()
        self.launch_pureref([], False)

    def add_current_take_to_pureref(self) -> None:
        take = self.current_take()
        if not take:
            return
        self.add_take_to_pureref(take.id)

    def add_selected_asset_to_pureref(self) -> None:
        item = self.pureref_asset_list.currentItem()
        if not item:
            return
        self.add_take_to_pureref(int(item.data(Qt.UserRole)))

    def add_take_to_pureref(self, take_id: int) -> None:
        if not self.db:
            return
        self.workspace_tabs.setCurrentIndex(1)
        if not self.pure_ref_board_path().exists():
            self.db.clear_pureref_items()
            self.launch_pureref([take_id], False)
            return
        if take_id in self.db.pureref_item_ids():
            self.open_pureref_board()
            return
        self.launch_pureref([take_id], True)

    def current_take(self) -> Take | None:
        if not self.db or not self.current_take_id:
            return None
        return self.db.take(self.current_take_id)

    def project_root_path(self) -> Path:
        if not self.project_root:
            raise RuntimeError("No project is open.")
        return self.project_root

    def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if self._import_thread is not None and self._import_thread.isRunning():
            QMessageBox.information(self, "Import in Progress", "Wait for the current import to finish.")
            event.ignore()
            return
        self.stop_playback()
        if self.db:
            self.db.close()
            self.db = None
        super().closeEvent(event)

    def set_stars(self, value: int) -> None:
        if self.current_take_id:
            self.stars.setValue(value)

    def set_status(self, value: str) -> None:
        if self.current_take_id:
            self.status.setCurrentText(value)

    def selected_media_path(self) -> Path | None:
        take = self.current_take()
        if not take:
            return None
        media = project_path(self.project_root_path(), take.media_path)
        if media and media.exists() and media.is_file():
            return media.resolve()
        return None

    def copy_current_media_file(self) -> None:
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QTextEdit)):
            focus.copy()
            return
        media = self.selected_media_path()
        if media is None:
            return
        try:
            copy_files([media], int(self.winId()))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Copy Failed", str(exc))

    def copy_current_media_path(self) -> None:
        media = self.selected_media_path()
        if media is None:
            return
        QApplication.clipboard().setText(quoted_path(media))

    def select_relative_take(self, offset: int) -> None:
        row = self.take_list.currentRow()
        if row < 0 and self.take_list.count():
            self.take_list.setCurrentRow(0)
            return
        target = row + offset
        if 0 <= target < self.take_list.count():
            self.take_list.setCurrentRow(target)

    def toggle_playback(self) -> None:
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def stop_playback(self, reset_source: bool = True) -> None:
        self.player.stop()
        if reset_source:
            self.player.setSource(QUrl())
            self.position_slider.setRange(0, 0)
            self.time_label.setText("00:00 / 00:00")

    def seek_playback(self, position: int) -> None:
        self.player.setPosition(position)

    def on_duration_changed(self, duration: int) -> None:
        self.position_slider.setRange(0, duration)
        self.update_time_label(self.player.position(), duration)

    def on_position_changed(self, position: int) -> None:
        if not self.position_slider.isSliderDown():
            self.position_slider.setValue(position)
        self.update_time_label(position, self.player.duration())

    def on_playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        self.play_button.setText("Pause" if state == QMediaPlayer.PlayingState else "Play")

    def update_time_label(self, position: int, duration: int) -> None:
        self.time_label.setText(f"{format_ms(position)} / {format_ms(duration)}")


def format_ms(value: int) -> str:
    seconds = max(0, value // 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def comment_item_height(body: str) -> int:
    return min(150, max(68, 58 + (len(body) // 48) * 18))


def asset_type_label(take: Take) -> str:
    labels = {
        "audio": "AUDIO",
        "video": "VIDEO",
        "image": "IMAGE",
    }
    return labels.get(take.media_type, take.media_type.upper() or "FILE")


@lru_cache(maxsize=256)
def cached_icon(path, mtime_ns, approved, comment, media_type):
    return make_take_icon(path, approved, comment, media_type)


def make_take_icon(thumb: Path, approved: bool, has_comment: bool, media_type: str) -> QIcon:
    pixmap = QPixmap(str(thumb)).scaled(180, 104, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    canvas = QPixmap(180, 104)
    canvas.fill(QColor("#20242b"))

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing)
    x = (canvas.width() - pixmap.width()) // 2
    y = (canvas.height() - pixmap.height()) // 2
    painter.drawPixmap(x, y, pixmap)
    badge_text, badge_color = asset_badge(media_type)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QBrush(QColor(badge_color)))
    painter.drawRoundedRect(8, 8, 54, 20, 5, 5)
    painter.setPen(QColor("#ffffff"))
    font = painter.font()
    font.setBold(True)
    font.setPointSize(8)
    painter.setFont(font)
    painter.drawText(8, 8, 54, 20, Qt.AlignCenter, badge_text)
    if approved:
        pen = QPen(QColor("#27ae60"))
        pen.setWidth(5)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(2, 2, canvas.width() - 5, canvas.height() - 5)
    if has_comment:
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#ffd166")))
        painter.drawEllipse(canvas.width() - 28, 8, 18, 18)
        painter.setPen(QColor("#111418"))
        painter.drawText(canvas.width() - 28, 8, 18, 18, Qt.AlignCenter, "C")
    painter.end()
    return QIcon(canvas)


def placeholder_pixmap(media_type: str) -> QPixmap:
    canvas = QPixmap(240, 135)
    canvas.fill(QColor("#2b3038"))
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor("#5b6472")))
    painter.drawRect(0, 0, canvas.width() - 1, canvas.height() - 1)
    painter.setPen(QColor("#f1f3f5"))
    font = painter.font()
    font.setBold(True)
    font.setPointSize(18)
    painter.setFont(font)
    painter.drawText(canvas.rect(), Qt.AlignCenter, asset_badge(media_type)[0])
    painter.end()
    return canvas


def asset_badge(media_type: str) -> tuple[str, str]:
    badges = {
        "audio": ("AUD", "#7864d8"),
        "video": ("VID", "#2d80b3"),
        "image": ("IMG", "#c46a27"),
    }
    return badges.get(media_type, ("FILE", "#69707a"))


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("ShotRack")
    app.setApplicationVersion(__version__)
    window = MainWindow()
    last_project = load_last_project()
    if last_project:
        try:
            window.load_project(last_project, existing=True)
        except Exception as exc:
            QMessageBox.warning(window, "Open Last Project Failed", str(exc))
    window.show()
    return app.exec()
