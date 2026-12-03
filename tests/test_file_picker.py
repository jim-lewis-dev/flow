"""Startup choices preserve file identities and do not create an unused database."""
from contextlib import closing
from contextlib import redirect_stderr
import io
import os
from pathlib import Path
from queue import Queue
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from gui_test_support import IsolatedGuiTestCase
from flowledger.core import Repository
from flowledger import peer_store
from flowledger.file_picker import FilePicker, FileChoice, known_files, delete_local_file
from flowledger.peer_network import default_config_dir


class QuietWorker:
    def __init__(self):
        self.results = Queue()
        self.closed = threading.Event()
        self.thread = None
        self.jobs = []

    def submit(self, action, args):
        self.jobs.append((action, args))

    def close(self):
        self.closed.set()


class _PickerCase(IsolatedGuiTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.cwd = patch("pathlib.Path.cwd", return_value=self.work)
        self.cwd.start()
        self.addCleanup(self.cwd.stop)
        self.data = Path(os.environ["XDG_DATA_HOME"]) / "flowledger"

    def make_file(self, path, shared=False):
        with closing(Repository(path)) as repo:
            if shared:
                return peer_store.share(repo, "Money")

    def register(self, path, dataset, name="Money"):
        catalog = default_config_dir() / "devices.sqlite3"
        catalog.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(catalog) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS files (dataset TEXT,name TEXT,path TEXT)")
            conn.execute("INSERT INTO files VALUES (?,?,?)", (dataset, name, str(path)))


class PickerFilesTests(_PickerCase):
    def test_lists_local_and_shared_names_separately_deduplicates_shortcut_and_ignores_other_files(self):
        local = self.work / "Money.sqlite3"
        shared = self.data / "shared" / "Money.sqlite3"
        self.make_file(local)
        dataset = self.make_file(shared, shared=True)
        self.register(shared, dataset, "Money.sqlite3")
        (self.data / "flow.sqlite3").symlink_to(shared)
        (self.work / "broken.sqlite3").write_text("Not a database")
        with sqlite3.connect(self.work / "unrelated.db") as conn:
            conn.execute("CREATE TABLE something (name TEXT)")
        before = {path: path.read_bytes() for path in (local, shared)}
        choices = known_files()
        self.assertEqual([(f.name, f.kind, f.path) for f in choices],
                         [("Money", "Local", local), ("Money", "Shared", shared)])
        for path, contents in before.items():
            self.assertEqual(path.read_bytes(), contents)

    def test_missing_or_replaced_registered_file_is_not_offered_as_shared(self):
        path = self.root / "outside" / "Money.sqlite3"
        self.make_file(path)
        self.register(path, "different-file")
        self.assertEqual(known_files(), [])
        path.unlink()
        self.assertEqual(known_files(), [])
        self.assertFalse(path.exists())

    def test_delete_refuses_busy_replaced_and_newly_shared_files(self):
        path = self.work / "Water.sqlite3"
        self.make_file(path)
        info = path.stat()
        identity = info.st_dev, info.st_ino
        with closing(sqlite3.connect(path)) as other:
            other.execute("BEGIN IMMEDIATE")
            with self.assertRaisesRegex(ValueError, "busy"):
                delete_local_file(path, identity)
            self.assertTrue(path.exists())
        path.rename(self.work / "previous.sqlite3")
        self.make_file(path)
        with self.assertRaisesRegex(ValueError, "changed"):
            delete_local_file(path, identity)
        info = path.stat()
        identity = info.st_dev, info.st_ino
        self.register(path, "now-shared")
        with self.assertRaisesRegex(ValueError, "Stop sharing"):
            delete_local_file(path, identity)
        self.assertTrue(path.exists())

    def test_delete_clears_only_selected_file_and_its_local_view_preferences(self):
        from flowledger.view_preferences import ViewPreferences
        first = self.work / "Water.sqlite3"
        other = self.data / "Water.sqlite3"
        self.make_file(first)
        self.make_file(other)
        saved = other.read_bytes()
        ViewPreferences(first).save("graphs", "last", [["Tank", "L"]])
        ViewPreferences(other).save("graphs", "last", [["Tank", "kg"]])
        info = first.stat()
        self.assertEqual(delete_local_file(first, (info.st_dev, info.st_ino)),
                         "File deleted from this computer.")
        self.assertFalse(first.exists())
        self.assertEqual(other.read_bytes(), saved)
        self.assertIsNone(ViewPreferences(first).load("graphs", "last"))
        self.assertEqual(ViewPreferences(other).load("graphs", "last"), [["Tank", "kg"]])


@unittest.skipUnless(os.environ.get("DISPLAY"), "Tk needs a display")
class FilePickerTests(_PickerCase):
    def setUp(self):
        super().setUp()
        self.worker_patch = patch("flowledger.peer_ui._Worker", QuietWorker)
        self.worker_patch.start()
        self.addCleanup(self.worker_patch.stop)
        self.app = None

    def launch(self):
        self.app = FilePicker()
        self.errors = []
        self.app.report_callback_exception = lambda typ, exc, tb: self.errors.append(str(exc))
        self.app.update()
        self.addCleanup(self.close)
        return self.app

    def close(self):
        if self.app is not None and self.app.winfo_exists():
            self.app.destroy()
        self.assertEqual(self.errors, [])

    def tick(self):
        self.app.after_cancel(self.app._tick_id)
        self.app._tick_id = None
        self.app._tick()
        self.app.update_idletasks()

    def test_empty_startup_and_cancel_do_not_create_a_database_or_device_catalog(self):
        app = self.launch()
        self.tick()
        app.request_close()
        self.assertIsNone(app.selected_path)
        self.assertIsNone(app.repo)
        self.assertFalse(self.data.exists())
        self.assertFalse(default_config_dir().exists())
        self.assertEqual(app.peer.worker.jobs, [])

    def test_open_existing_shared_copy_offline_uses_its_exact_path(self):
        path = self.data / "shared" / "Money.sqlite3"
        dataset = self.make_file(path, shared=True)
        self.register(path, dataset)
        app = self.launch()
        app.tree.selection_set(str(path))
        with patch("flowledger.peer_ui.open_copy") as spawned:
            app.open_selected()
        self.assertEqual(app.selected_path, path)
        self.assertTrue(app.peer.worker.closed.is_set())
        spawned.assert_not_called()
        self.assertFalse((self.data / "flow.sqlite3").exists())

    def test_validation_remains_visible_and_new_file_does_not_collide_with_shared_name(self):
        path = self.data / "shared" / "Money.sqlite3"
        self.make_file(path)
        app = self.launch()
        with patch("flowledger.file_picker.simpledialog.askstring", return_value="../other"):
            app.new_file()
        self.tick()
        self.assertIn("file name", app.message.get())
        with patch("flowledger.file_picker.simpledialog.askstring", return_value="Money.sqlite3"):
            app.new_file()
        self.assertEqual(app.selected_path, self.data / "Money.sqlite3")
        self.assertFalse(app.selected_path.exists())
        self.assertTrue(path.exists())

    def test_remote_join_reuses_worker_and_waits_for_teardown_before_open(self):
        app = self.launch()
        app.peer.remote = [dict(dataset="shared-id", name="Water.sqlite3", peer_name="Laptop", peer_id="other")]
        app._render_files()
        app.tree.selection_set("remote:shared-id")
        app.open_selected()
        app.open_selected()
        self.assertEqual(app.peer.worker.jobs, [("join", ("shared-id", "other", str(self.data / "shared" / "Water.sqlite3")))])
        with patch("flowledger.file_picker.simpledialog.askstring") as prompt:
            app.new_file()
            prompt.assert_not_called()
        running = threading.Event()
        running.set()
        class WorkerThread:
            def is_alive(self):
                return running.is_set()
        app.peer.worker.thread = WorkerThread()
        path = self.data / "shared" / "Water.sqlite3"
        app.finish(path)
        with patch.object(app, "quit") as quit_window:
            self.tick()
            quit_window.assert_not_called()
            running.clear()
            self.tick()
            quit_window.assert_called_once()

    def test_pairing_dialog_has_no_current_file_or_share_controls(self):
        app = self.launch()
        app.pair_device()
        app.update()
        self.assertFalse(app.peer.can_share())
        self.assertFalse(app.peer.share_button.winfo_ismapped())
        self.assertEqual(app.peer.worker.jobs, [("nearby_open", ())])
        self.assertFalse(self.data.exists())
        app.peer.worker.results.put(("nearby_open", {"open": True}, {}, ""))
        app.peer.poll(force=True)
        app._dialog.destroy()
        app.peer.poll(force=True)
        self.assertEqual(app.peer.worker.jobs[-1], ("nearby_close", ()))

    def test_selected_existing_file_that_disappears_is_not_recreated(self):
        from flowledger.__main__ import main
        path = self.work / "Water.sqlite3"
        self.make_file(path)
        def picker():
            app = self.launch()
            def choose():
                app.finish(path)
                path.unlink()
            app.after(0, choose)
            return app
        errors = io.StringIO()
        with patch.object(sys, "argv", ["flow"]), redirect_stderr(errors), \
                patch("flowledger.file_picker.FilePicker", side_effect=picker):
            self.assertEqual(main(), 1)
        self.app = None
        self.assertFalse(path.exists())
        self.assertIn("Cannot open dataset", errors.getvalue())

    def test_delete_cancel_keeps_file_and_delete_cell_keeps_open_behavior_separate(self):
        path = self.work / "Water.sqlite3"
        other = self.work / "Other.sqlite3"
        self.make_file(path)
        self.make_file(other)
        app = self.launch()
        app.tree.selection_set(str(path))
        with patch.object(app, "_confirm_delete", return_value=False):
            app.delete_selected()
        self.assertTrue(path.exists())
        self.assertIsNone(app.selected_path)
        x, y, width, height = app.tree.bbox(str(path), "delete")
        with patch.object(app, "_confirm_delete", return_value=True) as confirm:
            app.tree.event_generate("<ButtonPress-1>", x=x + width // 2, y=y + height // 2)
            app.tree.event_generate("<ButtonRelease-1>", x=x + width // 2, y=y + height // 2)
            app.update()
        confirm.assert_called_once()
        self.assertFalse(path.exists())
        self.assertNotIn(str(path), app.tree.get_children())
        self.assertIsNone(app.selected_path)
        self.assertEqual(app.message.get(), "File deleted from this computer.")
        x, y, width, height = app.tree.bbox(str(other), "name")
        app.tree.event_generate("<ButtonPress-1>", x=x + 10, y=y + height // 2)
        app.tree.event_generate("<ButtonRelease-1>", x=x + 10, y=y + height // 2)
        self.assertEqual(app.selected_path, other)

    def test_delete_key_refuses_registered_shared_copies_and_remote_offers(self):
        path = self.data / "shared" / "Money.sqlite3"
        dataset = self.make_file(path, shared=True)
        self.register(path, dataset)
        app = self.launch()
        app.peer.remote = [dict(dataset="remote-id", name="Energy", peer_name="Laptop", peer_id="other")]
        app._render_files()
        with patch.object(app, "_confirm_delete") as confirm:
            app.tree.selection_set("remote:remote-id")
            self.assertEqual(app.tree.set("remote:remote-id", "delete"), "")
            app.delete_selected()
            app.tree.selection_set(str(path))
            app.tree.focus_force()
            app.tree.event_generate("<Delete>")
            app.update()
            confirm.assert_not_called()
        self.assertTrue(path.exists())
        self.assertIn("Stop sharing", app.message.get())
        self.assertIsNone(app.selected_path)

    def test_no_argument_main_opens_picker_then_only_the_chosen_repository(self):
        from flowledger.__main__ import main
        path = self.work / "Water.sqlite3"
        self.make_file(path)
        selected = []
        class App:
            def __init__(self, repo, **kwargs): selected.append(repo.path)
            def after(self, *args): return "heartbeat"
            def after_cancel(self, *args): pass
            def mainloop(self): pass
            def winfo_exists(self): return False
            def destroy(self): pass
        def picker():
            app = self.launch()
            app.after(0, lambda: app.finish(path))
            return app
        with patch.object(sys, "argv", ["flow"]), \
                patch("flowledger.file_picker.FilePicker", side_effect=picker), \
                patch("flowledger.gui.FlowApp", App):
            self.assertEqual(main(), 0)
        # main owns destruction; keep the test cleanup from querying a closed Tk.
        self.app = None
        self.assertEqual(selected, [str(path)])
        self.assertFalse((self.data / "flow.sqlite3").exists())
