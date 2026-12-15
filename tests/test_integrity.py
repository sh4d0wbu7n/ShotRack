import os
import sqlite3
import unittest
from unittest.mock import patch

from test_regressions import TempTests
from PySide6.QtWidgets import QApplication, QMessageBox
from shotrack.app import MainWindow
from shotrack.db import Database
from shotrack.media import (
    delete_scene_files_and_record, export_report, import_batch, import_take,
    move_take_to_bin, rename_selection, restore_take_from_bin,
)
from shotrack.utils import project_path


class IntegrityTests(TempTests):
    def setUp(self):
        super().setUp()
        self.project = self.root / "project"
        self.db = self.database(self.project)
        self.scene = self.db.create_scene()
        self.shot = self.db.create_shot(self.scene.id)
        self.take = import_take(self.db, self.project, self.shot, 1, [self.source()])

    def test_batch_and_failed_insert_clean_up(self):
        before = {p for p in self.project.rglob("*") if p.is_file()}
        with self.assertRaises(ValueError):
            import_batch(self.db, self.project, self.shot, 1, [[self.source()], [self.root / "missing"]])
        with patch.object(self.db, "create_take", side_effect=sqlite3.OperationalError("busy")):
            with self.assertRaises(sqlite3.OperationalError):
                import_take(self.db, self.project, self.shot, 1, [self.source()])
        self.assertEqual(self.db.project_takes(), [self.take])
        self.assertEqual(before, {p for p in self.project.rglob("*") if p.is_file()})

    @unittest.skipUnless(os.name == "nt", "Windows sharing semantics")
    def test_actual_lock_undoes_rename_bin_and_delete(self):
        with (self.project / self.take.thumbnail_path).open("rb"):
            for action in [
                lambda: rename_selection(self.db, self.project, self.scene, self.shot, 2, "new", 30, "new"),
                lambda: move_take_to_bin(self.db, self.project, self.take),
                lambda: delete_scene_files_and_record(self.db, self.project, self.scene.id),
            ]:
                with self.assertRaises(PermissionError):
                    action()
                self.assertEqual(self.db.shot(self.shot.id), self.shot)
                self.assertEqual(self.db.scene(self.scene.id), self.scene)
                self.assertEqual(self.db.take(self.take.id), self.take)
                self.assertTrue((self.project / self.take.media_path).is_file())

    def test_missing_restore_and_export(self):
        move_take_to_bin(self.db, self.project, self.take)
        binned = self.db.take(self.take.id)
        (self.project / binned.media_path).rename(self.root / "saved.png")
        with self.assertRaises(FileNotFoundError):
            restore_take_from_bin(self.db, self.project, binned)
        self.assertTrue(self.db.take(binned.id).is_binned)
        another = import_take(self.db, self.project, self.shot, 1, [self.source()])
        self.db.update_take_review(another.id, 4, "Approved")
        (self.project / another.media_path).rename(self.root / "aside.png")
        report = export_report(self.db, self.project)
        self.assertEqual(report.missing, [another.media_path])
        self.assertFalse(report.exported)

    def test_skip_is_grouped_with_workflow(self):
        video = self.root / "sample.mp4"
        video.write_bytes(b"fixture")
        with patch("shotrack.media.ffmpeg_thumbnail", return_value=False):
            t = import_take(self.db, self.project, self.shot, 1, [video, self.source()])
        self.db.update_take_review(t.id, 5, "Approved")
        folder = self.project / "exports/approved"
        dest = folder / ((self.project / t.media_path).stem + "_Approved.mp4")
        dest.write_bytes(b"previous")
        self.assertEqual(export_report(self.db, self.project, "skip").skipped, [t.id])
        self.assertEqual(list(folder.iterdir()), [dest])
        self.assertEqual(dest.read_bytes(), b"previous")
        self.assertEqual(export_report(self.db, self.project, "rename").exported, [t.id])
        self.assertEqual(len(list(folder.iterdir())), 3)

    def test_delete_leaves_unregistered_files(self):
        extra = (self.project / self.take.media_path).with_name("artist-notes.txt")
        extra.write_text("keep")
        delete_scene_files_and_record(self.db, self.project, self.scene.id)
        self.assertEqual(extra.read_text(), "keep")

    def test_project_boundary(self):
        for name in ("../sample.png", str(self.root / "sample.png"), "C:foo", r"\\folder\asset"):
            with self.assertRaises(ValueError):
                project_path(self.project, name)

    def test_scene_limit(self):
        self.db.update_scene_number(self.scene.id, 9999)
        with self.assertRaises(ValueError):
            self.db.create_scene()

    def test_parallel_edit_rejected(self):
        second = Database(self.db.db_path)
        self.addCleanup(second.close)
        second.update_shot(self.shot.id, 30, "revised")
        with self.assertRaises(ValueError):
            rename_selection(self.db, self.project, self.scene, self.shot, 2, "", 10, "new")
        self.assertEqual(self.db.shot(self.shot.id).number, 30)


class GuiTests(TempTests):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.w = MainWindow()
        self.addCleanup(self.w.close)
        self.enterContext(patch("shotrack.settings.SETTINGS_PATH", self.root / "prefs"))
        self.project = self.root / "project"
        self.project.mkdir()
        self.w.load_project(self.project)
        self.w.add_scene()
        self.w.add_shot()
        self.shot = self.w.db.shot(self.w.current_shot_id)
        self.take = import_take(self.w.db, self.project, self.shot, 1, [self.source()])
        self.w.on_import_finished(self.take.id)

    def test_enabled_and_drafts(self):
        w = self.w
        self.assertTrue(w.shot_number.isEnabled() and w.take_list.isEnabled())
        self.assertTrue(w.stars.isEnabled() and w.comment_edit.isEnabled())
        w.model.setText("draft")
        w.comment_edit.setPlainText("comment")
        w.stars.setValue(4)
        self.assertEqual(w.model.text(), "draft")
        w.add_scene()
        self.assertEqual(w.take_list.count(), 0)
        self.assertEqual(w.title_label.text(), "No take selected")
        self.assertFalse(w.comment_edit.toPlainText())
        w.tree.setCurrentItem(w.tree.topLevelItem(0).child(0))
        w.take_list.setCurrentRow(0)
        self.assertEqual(w.comment_edit.toPlainText(), "comment")
        other = self.root / "other"
        other.mkdir()
        w.load_project(other)
        self.assertFalse(w.comment_edit.toPlainText())
        self.assertFalse(w.model.text())

    def test_open_never_creates(self):
        other = self.root / "empty"
        other.mkdir()
        with patch("shotrack.app.QFileDialog.getExistingDirectory", return_value=str(other)), \
                patch.object(QMessageBox, "critical") as error:
            self.w.open_project()
            error.assert_called_once()
        self.assertFalse(list(other.iterdir()))
        self.assertEqual(self.w.project_root, self.project)

    def test_concurrent_import_invalidates_delete_confirmation(self):
        db = Database(self.project / "project.db")
        self.addCleanup(db.close)

        def confirm(*_):
            import_take(db, self.project, self.shot, 1, [self.source()])
            return QMessageBox.Yes

        with patch.object(QMessageBox, "question", side_effect=confirm), \
                patch.object(QMessageBox, "critical") as error:
            self.w.delete_current_shot()
            error.assert_called_once()
        self.assertEqual(len(db.project_takes()), 2)
        for t in db.project_takes():
            self.assertTrue((self.project / t.media_path).is_file())

    def test_external_changes(self):
        db = Database(self.project / "project.db")
        self.addCleanup(db.close)
        db.update_take_review(self.take.id, 0, "Approved")
        self.w.stars.setValue(4)
        self.assertEqual(db.take(self.take.id).status, "Approved")
        db.create_shot(self.shot.scene_id)
        self.w.check_project_changes()
        self.assertEqual(self.w.tree.topLevelItem(0).childCount(), 2)
        db.change_review(self.take.id, "stars", 1, 4)
        with patch.object(QMessageBox, "warning") as warn:
            self.w.stars.setValue(2)
            warn.assert_called_once()
        self.assertEqual(db.take(self.take.id).stars, 1)

    def test_visible_thumbnails_render_and_reuse_cache(self):
        from shotrack.thumbnails import cached_icon
        cached_icon.cache_clear()
        self.w.refresh_all()
        self.assertEqual(cached_icon.cache_info().currsize, 0)
        self.w.show()
        self.app.processEvents()
        self.w.take_list.grab()
        self.w.workspace_tabs.setCurrentIndex(1)
        self.app.processEvents()
        self.w.pureref_asset_list.grab()
        self.assertEqual(cached_icon.cache_info().currsize, 1)
        self.assertGreater(cached_icon.cache_info().hits, 0)

    def test_background_import_and_export_finish(self):
        from PySide6.QtCore import QEventLoop, QTimer
        from PySide6.QtWidgets import QDialog
        from shotrack.app import ImportMetadataDialog

        def wait_for_worker():
            loop = QEventLoop()
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(loop.quit)
            self.w._import_thread.finished.connect(loop.quit)
            timer.start(8000)
            loop.exec()
            timer.stop()
            self.app.processEvents()
            self.assertIsNone(self.w._import_thread)

        with patch.object(ImportMetadataDialog, "exec", return_value=QDialog.Accepted), \
                patch.object(QMessageBox, "critical") as error, \
                patch.object(QMessageBox, "information") as info, \
                patch.object(self.w, "choose_export_conflict_mode", return_value="rename"):
            self.w.import_paths([self.source(), self.source()])
            wait_for_worker()
            self.assertTrue(self.w.status.isEnabled())
            self.assertEqual(self.w.take_list.count(), 3)
            self.w.status.setCurrentText("Approved")
            self.w.export_approved()
            wait_for_worker()
            error.assert_not_called()
            self.assertIn("Exported: 1", info.call_args.args[2])
            self.assertEqual(len(list((self.project / "exports/approved").glob("*.png"))), 1)

    def test_query_count_constant(self):
        w = self.w
        with w.db.atomic():
            w.db.conn.executemany(
                "INSERT INTO takes(shot_id,take_number,media_type,original_name,media_path,created_at) "
                "VALUES (?,?,'image','x.png','media/missing.png','2026-01-01')",
                [(self.shot.id, i) for i in range(2, 501)])
        for action, bound in [(w.refresh_all, 20), (lambda: w.stars.setValue(4), 4),
                              (w.refresh_pureref_assets, 3)]:
            queries = []
            w.db.conn.set_trace_callback(queries.append)
            action()
            w.db.conn.set_trace_callback(None)
            self.assertLessEqual(sum(q.strip().startswith("SELECT") for q in queries), bound)
