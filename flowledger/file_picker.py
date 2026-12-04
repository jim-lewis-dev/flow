"""Choose a local or shared flow file before opening a repository."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3
import tkinter as tk
from tkinter import filedialog, simpledialog, ttk

from .core import Repository
from .filenames import database_name
from .gui import BG, CARD, FONT, TEAL, FlowApp
from .peer_network import default_config_dir
from .peer_ui import PeerController, checked_copy, copy_path


def data_directory():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "flowledger"


def checked_file(path):
    """Inspect an existing file without creating or migrating it."""
    path = Path(path).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError("Choose a flow file.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=.15)) as conn:
        Repository._validate_database(conn)
    return path


def delete_local_file(path, identity):
    """Delete one closed, unshared file without opening a repository or migrating it."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("That local file is no longer available.")
    catalog = default_config_dir() / "devices.sqlite3"
    if catalog.is_file():
        with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True, timeout=.15)) as conn:
            registered = (conn.execute("SELECT path FROM files").fetchall()
                          if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='files'").fetchone()
                          else [])
        if any(Path(saved).resolve() == path for saved, in registered):
            raise ValueError("Stop sharing this file before deleting its local copy.")
    # A write transaction must finish before deletion. The confirmation also
    # asks the user to close other windows: idle SQLite connections hold no lock.
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=.15)) as conn:
        try:
            conn.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            raise ValueError("This file is busy. Close other flow windows using it and try again.") from exc
        Repository._validate_database(conn)
        current = path.stat()
        if (current.st_dev, current.st_ino) != identity:
            raise ValueError("This file changed while you were choosing. Select it again.")
        path.unlink()
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            path.with_name(path.name + suffix).unlink(missing_ok=True)
        except OSError:
            pass
    if catalog.is_file():
        try:
            with closing(sqlite3.connect(catalog, timeout=2)) as conn:
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='view_preferences'").fetchone():
                    conn.execute("DELETE FROM view_preferences WHERE file=?", (str(path),))
                    conn.commit()
        except sqlite3.Error:
            return "File deleted, but its display preferences could not be cleared."
    return "File deleted from this computer."


@dataclass(frozen=True)
class FileChoice:
    name: str
    path: Path | None
    dataset: str = ""
    device: str = ""
    peer: str = ""

    @property
    def kind(self):
        return "Shared" if self.dataset else "Local"

    @property
    def location(self):
        return "On this device" if self.path is not None else self.device


def known_files():
    """Read saved shared locations and ordinary data folders; never create files."""
    found = {}
    catalog = default_config_dir() / "devices.sqlite3"
    if catalog.is_file():
        try:
            with closing(sqlite3.connect(catalog.resolve().as_uri() + "?mode=ro", uri=True,
                                         timeout=.15)) as conn:
                shared = conn.execute("SELECT dataset,name,path FROM files ORDER BY name,dataset").fetchall()
            for dataset, name, saved in shared:
                try:
                    path = checked_copy(saved, dataset)
                    checked_file(path)
                    found[path] = FileChoice(database_name(name), path, dataset)
                except (OSError, ValueError, sqlite3.Error):
                    continue
        except sqlite3.Error:
            pass
    root = data_directory()
    for directory in (Path.cwd(), root, root / "shared"):
        try:
            entries = sorted(directory.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.suffix.lower() not in (".sqlite3", ".sqlite", ".db"):
                continue
            try:
                path = checked_file(entry)
                found.setdefault(path, FileChoice(database_name(entry.name), path))
            except (OSError, ValueError, sqlite3.Error):
                continue
    return sorted(found.values(), key=lambda f: (f.name.casefold(), f.kind, str(f.path)))


class FilePicker(tk.Tk):
    """Small startup window using the existing device pairing and join controls."""
    def __init__(self):
        super().__init__()
        self.repo = None
        self.demo = False
        self.selected_path = None
        self.selected_dataset = ""
        self.create_file = False
        self._finishing = False
        self._tick_id = None
        self._dialog = None
        self._rows = {}
        self._actions = []
        self._local = known_files()
        self._listed_files = None
        self._scan_requested = True
        self.title("flow")
        self.configure(background=BG)
        self.tk.eval("proc bell {args} {}")
        FlowApp._configure_styles(self)
        width, height = 820, 550
        self.geometry(f"{width}x{height}+{max(0, (self.winfo_screenwidth()-width)//2)}"
                      f"+{max(0, (self.winfo_screenheight()-height)//2)}")
        self.minsize(640, 430)
        self.protocol("WM_DELETE_WINDOW", self.request_close)
        self.bind("<Escape>", lambda event: self.request_close() if event.widget is self else None)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        header = ttk.Frame(self, style="Card.TFrame", padding=(24, 18))
        header.grid(row=0, sticky="ew")
        ttk.Label(header, text="flow", foreground=TEAL, background=CARD,
                  font=(FONT, 22, "bold")).pack(side="left")
        ttk.Label(header, text="Open flow", style="CardMuted.TLabel").pack(side="left", padx=18)
        content = ttk.Frame(self, padding=(24, 20, 24, 10))
        content.grid(row=1, sticky="nsew")
        content.columnconfigure(0, weight=1)
        content.rowconfigure(1, weight=1)
        bar = ttk.Frame(content)
        bar.grid(row=0, sticky="ew", pady=(0, 14))
        for label, command, side, pad in (("New file", self.new_file, "left", 0),
                                          ("Open file...", self.browse, "left", 8),
                                          ("Pair device", self.pair_device, "right", 0)):
            button = ttk.Button(bar, text=label, command=command)
            button.pack(side=side, padx=pad)
            self._actions.append(button)
        self.find_button = ttk.Button(bar, text="Find shared files", command=self.find_shared)
        self.find_button.pack(side="right", padx=8)
        table = ttk.Frame(content)
        table.grid(row=1, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("name", "kind", "location", "delete"),
                                 show="headings", selectmode="browse", height=8)
        for column, label, size in (("name", "Name", 330), ("kind", "Type", 100),
                                    ("location", "Location", 190), ("delete", "", 75)):
            self.tree.heading(column, text=label)
            self.tree.column(column, width=size, minwidth=75, stretch=column not in ("kind", "delete"),
                             anchor="center" if column == "delete" else "w")
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(table, command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<ButtonRelease-1>", self._click)
        self.tree.bind("<Return>", lambda event: self.open_selected())
        self.tree.bind("<Delete>", self.delete_selected)
        self.tree.bind("<<TreeviewSelect>>", lambda event: self._selection())
        self.detail = tk.StringVar(self)
        ttk.Label(content, textvariable=self.detail, style="Muted.TLabel",
                  wraplength=720).grid(row=2, sticky="w", pady=(10, 0))
        footer = ttk.Frame(self, padding=(24, 8, 24, 18))
        footer.grid(row=2, sticky="ew")
        footer.columnconfigure(0, weight=1)
        self.message = tk.StringVar(self)
        ttk.Label(footer, textvariable=self.message, style="Muted.TLabel", justify="left",
                  wraplength=590).grid(row=0, column=0, sticky="w")
        self.open_button = ttk.Button(footer, text="Open", style="Primary.TButton",
                                      command=self.open_selected, state="disabled", width=12)
        self.open_button.grid(row=0, column=1, sticky="e", padx=(12, 0))
        self.peer = PeerController(self, on_open=self.finish)
        self._render_files()
        self._tick_id = self.after(100, self._tick)

    def _render_files(self):
        rows = {str(choice.path): choice for choice in self._local}
        joined = {choice.dataset for choice in self._local if choice.dataset}
        for item in self.peer.remote:
            dataset = item["dataset"]
            if dataset not in joined:
                rows.setdefault("remote:" + dataset, FileChoice(database_name(item["name"]), None,
                                dataset, item["peer_name"], item["peer_id"]))
        rows = dict(sorted(rows.items(), key=lambda item: (item[1].name.casefold(), item[1].kind,
                                                           item[1].location, item[0])))
        if rows != self._rows:
            selected = self.tree.selection()
            self.tree.delete(*self.tree.get_children())
            for key, choice in rows.items():
                self.tree.insert("", "end", iid=key,
                                 values=(choice.name, choice.kind, choice.location,
                                         "Delete" if choice.path is not None else ""))
            self._rows = rows
            if selected and selected[0] in rows:
                self.tree.selection_set(selected[0])
        self._selection()
        if not rows:
            self.detail.set("No files here yet. Create a file, open one, or find a shared file.")

    def _selection(self):
        choice = self._rows.get(next(iter(self.tree.selection()), ""))
        self.detail.set(str(choice.path.parent) if choice and choice.path else "")
        self.open_button.configure(text="Join and open" if choice and choice.path is None else "Open",
                                   state="normal" if choice and not self.busy else "disabled")

    @property
    def busy(self):
        return self._finishing or self.peer.pending == "join" or bool(
            self.peer.deferred and self.peer.deferred[0] == "join")

    def _error(self, exc):
        self.peer.error = str(exc)
        self.message.set(str(exc))

    def _click(self, event):
        if self.tree.identify_region(event.x, event.y) == "cell":
            if self.tree.identify_column(event.x) == "#4":
                self.delete_selected()
            else:
                self.open_selected()

    def _confirm_delete(self, choice):
        result = False
        dialog = tk.Toplevel(self)
        dialog.title("Delete local file?")
        dialog.configure(background=BG)
        dialog.resizable(False, False)
        dialog.transient(self)
        body = ttk.Frame(dialog, padding=20)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=f"Delete {choice.name} from this computer?", font=(FONT, 12, "bold"),
                  wraplength=420).pack(anchor="w")
        ttk.Label(body, text="Close any other flow window using this file.\n"
                  "Other devices keep their copies. This cannot be undone.",
                  wraplength=420, justify="left").pack(anchor="w", pady=(12, 18))
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        def accept():
            nonlocal result
            result = True
            dialog.destroy()
        cancel = ttk.Button(buttons, text="Cancel", command=dialog.destroy)
        cancel.pack(side="left")
        ttk.Button(buttons, text="Delete", command=accept).pack(side="right")
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        dialog.update_idletasks()
        dialog.geometry(f"+{self.winfo_rootx() + (self.winfo_width() - dialog.winfo_reqwidth()) // 2}"
                        f"+{self.winfo_rooty() + (self.winfo_height() - dialog.winfo_reqheight()) // 2}")
        dialog.grab_set()
        cancel.focus_set()
        self.wait_window(dialog)
        return result

    def delete_selected(self, event=None):
        choice = self._rows.get(next(iter(self.tree.selection()), ""))
        if choice is None or choice.path is None or self.busy:
            return "break"
        self.peer.error = ""
        try:
            if choice.dataset:
                raise ValueError("Stop sharing this file before deleting its local copy.")
            info = choice.path.stat()
            identity = (info.st_dev, info.st_ino)
            if not self._confirm_delete(choice):
                return "break"
            message = delete_local_file(choice.path, identity)
            self._local = known_files()
            self._render_files()
            self.peer.notice.set(message)
            self.message.set(self.peer.notice.get())
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(exc)
        return "break"

    def open_selected(self):
        choice = self._rows.get(next(iter(self.tree.selection()), ""))
        if choice is None or self.busy:
            return
        self.peer.error = ""
        try:
            if choice.path is not None:
                if choice.dataset:
                    self.peer._open(choice.path, choice.dataset)
                else:
                    self.finish(checked_file(choice.path))
            else:
                path = copy_path(choice.name)
                if path.exists() or path.is_symlink():
                    raise ValueError("A shared file named " + choice.name + " already exists here.")
                self.peer._submit("join", choice.dataset, choice.peer, str(path))
        except (OSError, ValueError, sqlite3.Error) as exc:
            self._error(exc)

    def browse(self):
        if self.busy:
            return
        self.peer.error = ""
        filename = filedialog.askopenfilename(parent=self, title="Open flow",
                    filetypes=(("flow files", "*.sqlite3 *.sqlite *.db"), ("All files", "*")))
        if filename:
            try:
                self.finish(checked_file(filename))
            except (OSError, ValueError, sqlite3.Error) as exc:
                self._error(exc)

    def new_file(self):
        if self.busy:
            return
        self.peer.error = ""
        name = simpledialog.askstring("New file", "Name", parent=self)
        if name is None:
            return
        try:
            name = database_name(name.strip())
            if (not name or name.startswith(".") or name.endswith((".", " "))
                    or not name.isascii() or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name)):
                raise ValueError("Enter a file name without path separators.")
            path = data_directory() / (name + ".sqlite3")
            if path.exists() or path.is_symlink():
                raise ValueError("That local file already exists. Open it from the list.")
            self.finish(path, create=True)
        except (OSError, ValueError) as exc:
            self._error(exc)

    def find_shared(self):
        if self.busy:
            return
        self.peer.error = ""
        self._local = known_files()
        self._render_files()
        self._scan_requested = True

    def pair_device(self):
        if self.busy:
            return
        self.peer.error = ""
        if self._dialog is not None and self._dialog.winfo_exists():
            self._dialog.lift()
            return
        dialog = self._dialog = tk.Toplevel(self)
        dialog.title("Devices")
        dialog.geometry("680x590")
        dialog.minsize(580, 450)
        dialog.transient(self)
        book = ttk.Notebook(dialog)
        book.pack(fill="both", expand=True, padx=12, pady=12)
        self.peer.attach(book)
        book.select(self.peer.devices)
        ttk.Label(dialog, textvariable=self.peer.notice, wraplength=640,
                  justify="left").pack(fill="x", padx=16, pady=(0, 12))
        if not self.peer.pending:
            self.peer._toggle_nearby()
        else:
            self.peer.deferred = ("nearby_open", ())

    def _tick(self):
        self._tick_id = None
        if self._finishing:
            thread = self.peer.worker.thread
            if thread is None or not thread.is_alive():
                self.quit()
                return
        else:
            self.peer.poll()
            files = tuple((f["dataset"], f["name"], f["path"])
                          for f in self.peer.state.get("files", ()))
            if files != self._listed_files:
                self._listed_files = files
                self._local = known_files()
            if self._scan_requested and not self.peer.pending:
                self._scan_requested = False
                if self.peer.state.get("peers"):
                    self.peer._submit("available")
                elif self.peer.worker.thread is None:
                    self.peer.notice.set("Pair a device to find its shared files.")
            self._render_files()
            busy = self.peer.pending not in (None, "nearby_poll", "status", "resume")
            self.find_button.configure(state="disabled" if busy or self.busy else "normal")
            for button in self._actions:
                button.configure(state="disabled" if self.busy else "normal")
            self.message.set(self.peer.error or self.peer.state.get("error") or self.peer.notice.get())
        self._tick_id = self.after(100, self._tick)

    def finish(self, path, dataset="", *, create=False):
        if self._finishing:
            return
        self.selected_path = Path(path)
        self.selected_dataset = dataset
        self.create_file = create
        self._finishing = True
        self.peer.close()
        self.message.set("Opening " + database_name(self.selected_path.name) + "...")
        self.open_button.configure(state="disabled")
        self.find_button.configure(state="disabled")
        for button in self._actions:
            button.configure(state="disabled")
        # Wait in Tk for the existing listener to finish before FlowApp starts one.

    def request_close(self):
        self.selected_path = None
        self.quit()

    def destroy(self):
        if self._tick_id is not None:
            self.after_cancel(self._tick_id)
            self._tick_id = None
        if hasattr(self, "peer"):
            self.peer.close()
        super().destroy()
