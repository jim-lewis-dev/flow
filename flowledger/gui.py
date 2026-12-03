"""Flow: a local, keyboard-friendly desktop interface for the flow engine.

All entry methods ultimately call Repository.save_flow. Views use the same
balance and timeline functions; no screen stores an independent balance.
"""
from __future__ import annotations

import csv
import json
import io
import math
from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from . import __version__
from .core import (STATUSES, ledger_balance_at, normalize_flow_date, parse_quantity,
                   format_quantity, quantity_text, decimal_sum, normalize_date,
                   FLOW_SORT_FIELDS, flow_sort_key)
from .exchange import read_import, preview_import, commit_import, export_flows
from .filters import CheckFilter
from .calendar_widget import CalendarEntry
from .graphing import graph_timeline, normalize_graph_date
from .numeric_entry import evaluate_quantity
from .widgets import FilterCombo, TreeTooltip
from .selection_summary import format_selection_summary
from .selection_tooltip import SelectionTooltip
from .ledger_editor import LedgerEditor
from .account_editor import AccountEditor
from .history import SessionHistory
from .view_history import ViewHistory
from .experimental import ExperimentalView
from .units import decimal_places, format_display
from .table_columns import ColumnDrag, displayed_columns, sort_rows, enable_column_sort
from .table_selection import enable_multi_selection
from .filenames import file_location
from .view_preferences import ViewPreferences

BG = "#f2f5f2"
CARD = "#ffffff"
INK = "#18382f"
MUTED = "#6d8179"
TEAL = "#167d67"
LINE = "#dce5df"
FONT = "DejaVu Sans"
PALETTE = ["#16836c", "#e7a13b", "#447cbb", "#b95d75", "#7865b8", "#59a6a1", "#aa783e", "#a970ba", "#508640", "#697897"]
SUGGESTION_KINDS = {"from_account": "account", "to_account": "account",
                    "name": "name", "category": "category", "tags": "tag", "units": "unit"}
REQUIRED_FLOW_FIELDS = (("date", "Date"), ("to_account", "To"),
                        ("from_account", "From"), ("amount", "Amount"), ("units", "Units"))


class FlowInputError(ValueError):
    """A form error that can return focus to its input without losing the draft."""
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


class _NotesPeer(tk.Text):
    """Another view of the inline notes buffer, with no copied draft to lose.

    Tk supplies text peers; tkinter has no constructor for one. Register the
    peer as an ordinary child widget so standard Text methods and destruction
    still work. Text content is shared immediately, even before the next event.
    """
    def __init__(self, master, source, **options):
        self.widgetName = "text"
        self._setup(master, options)
        self._tclCommands = []
        self.tk.call(source._w, "peer", "create", self._w, *self._options(options))


class FlowApp(tk.Tk):
    """Desktop application; the caller owns and closes the repository."""
    suggestion_fields = SUGGESTION_KINDS
    def __init__(self, repo, demo=False):
        super().__init__()
        # Tk's own entry/dialog bindings can ring too. Silence this app's
        # interpreter only; leave the desktop's sound settings alone.
        self.tk.eval("proc bell {args} {}")
        self.repo = repo
        self.view_preferences = ViewPreferences(repo.path)
        self.history = SessionHistory(repo)
        self._committing = False
        self._loading = False
        self._active_edit = None
        self._active_edit_history = None
        self._draft_redo = None
        self._flow_input_error = None
        self.demo = demo
        self.title(f"flow {__version__}" + (" | Demo" if demo else ""))
        # Keep a modest restore size. The window manager chooses one monitor
        # for fullscreen, rather than sizing against a multi-monitor desktop.
        self.geometry(f"{max(1120, min(1280, self.winfo_screenwidth()-80))}x{max(700, min(850, self.winfo_screenheight()-100))}")
        self.minsize(1120, 700)
        self._fullscreen_requested = True
        self.attributes("-fullscreen", True)
        self.configure(bg=BG)
        self.current_view = "flows"
        self.editing_id = None
        self.account_editing = None
        self._flow_selection = None
        self._account_selection = None
        self._flow_selected_ids = ()
        self._account_selected_ids = ()
        self._ledger_order = []
        self._ledger_sort_pending = None
        self._ledger_sort_after = None
        self._confirming = False
        self.form_vars = {k: tk.StringVar(self) for k in ("date", "name", "from_account", "to_account", "amount", "units", "status", "category", "tags")}
        self.form_widgets = {}
        self.ledger_rows = {}
        self.sort_column = "date"
        self.sort_reverse = True
        self.account_sort_column = None
        self.account_sort_reverse = False
        self.status_message = tk.StringVar(self, "Ready")
        self._configure_styles()
        self._build_shell()
        self._build_flows()
        for variable in self.form_vars.values():
            variable.trace_add("write", self._sync_flow_draft)
        self.notes_text.bind("<<Modified>>", self._flow_notes_changed)
        self._build_accounts()
        for variable in self.account_vars.values():
            variable.trace_add("write", self._sync_account_draft)
        self._build_charts()
        self._build_data()
        self._build_experimental()
        for entry_class in ("TEntry", "Entry", "TCombobox"):
            self.bind_class(entry_class, "<Control-a>", self._select_all_entry)
        self.bind_class("Text", "<Control-a>", self._select_all_text)
        self.bind("<Control-n>", self._shortcut_new)
        self.bind("<Control-s>", self._shortcut_save)
        for cls in ("Text", "TEntry", "Entry", "TCombobox", "Treeview"):
            self.bind_class(cls, "<Control-z>", self.undo)
            self.bind_class(cls, "<Control-y>", self.redo)
        self.bind("<Control-z>", self.undo)
        self.bind("<Control-y>", self.redo)
        self.bind("<Escape>", self.exit_fullscreen)
        self.protocol("WM_DELETE_WINDOW", self.request_close)
        self.new_flow(focus=False, confirm=False)
        self.new_account(focus=False, confirm=False)
        self._bind_form_edits()
        self.refresh_all()
        self.show_view("flows")
        self._build_view_history()
        from .sync_ui import SyncController
        self.sync_controller = SyncController(self)

    def _configure_styles(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", font=(FONT, 10), foreground=INK, background=BG)
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD)
        style.configure("TLabel", background=BG, foreground=INK)
        style.configure("Card.TLabel", background=CARD)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("CardMuted.TLabel", background=CARD, foreground=MUTED, font=(FONT, 9))
        style.configure("Field.TLabel", background=CARD, foreground=MUTED, font=(FONT, 8, "bold"))
        style.configure("Title.TLabel", font=(FONT, 18, "bold"))
        style.configure("Section.TLabel", font=(FONT, 11, "bold"), background=CARD)
        style.configure("TEntry", fieldbackground="#fbfcfa", bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, padding=(7, 6), insertcolor=INK)
        style.map("TEntry", bordercolor=[("focus", TEAL)])
        style.configure("Ledger.TEntry", padding=(3, 3))
        style.configure("TCombobox", fieldbackground="#fbfcfa", bordercolor=LINE, padding=(6, 6), arrowsize=12)
        style.map("TCombobox", fieldbackground=[("readonly", "#fbfcfa")], selectbackground=[("readonly", "#fbfcfa")], selectforeground=[("readonly", INK)])
        style.configure("TButton", background="#e6eee8", foreground=INK, borderwidth=0, padding=(10, 7), font=(FONT, 9, "bold"))
        style.map("TButton", background=[("active", "#d5e7db")])
        style.configure("Primary.TButton", background=TEAL, foreground="white", padding=(14, 7))
        style.map("Primary.TButton", background=[("active", "#116752")])
        style.configure("AddFlow.Small.TButton", background=TEAL, foreground="white")
        style.map("AddFlow.Small.TButton", background=[("disabled", "#e6eee8"), ("active", "#116752")],
                  foreground=[("disabled", MUTED)])
        style.configure("Small.TButton", padding=(7, 5))
        style.configure("TCheckbutton", background=BG, font=(FONT, 9))
        style.configure("Card.TCheckbutton", background=CARD, indicatormargin=(0, 0, 7, 0))
        style.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=INK, borderwidth=0, rowheight=max(32, int(float(self.tk.call("tk", "scaling"))*20)), font=(FONT, 9))
        style.configure("Treeview.Heading", background="#edf3ed", foreground=MUTED, relief="flat", padding=(8, 8), font=(FONT, 9, "bold"))
        style.map("Treeview", background=[("selected", "#d4e9df")], foreground=[("selected", INK)])
        style.configure("Vertical.TScrollbar", background="#d6e2da", troughcolor=BG, arrowsize=10)
        style.configure("Horizontal.TScrollbar", background="#d6e2da", troughcolor=BG)
        self.option_add("*TCombobox*Listbox.font", (FONT, 10))
        self.option_add("*TCombobox*Listbox.background", "white")

    def _build_shell(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        bar = tk.Frame(self, bg=CARD, padx=20, pady=10)
        bar.grid(row=0, column=0, sticky="ew")
        tk.Label(bar, text="flow", bg=CARD, fg=TEAL, font=(FONT, 18, "bold")).pack(side="left", padx=(0, 25))
        self.nav_buttons = {}
        for key, title in (("flows", "Flows"), ("accounts", "Accounts"), ("charts", "Graphs"), ("data", "Data"), ("experimental", "Experimental")):
            button = tk.Button(bar, text=title, font=(FONT, 10, "bold"), padx=17, pady=8,
                               bg=CARD, fg=MUTED, relief="flat", borderwidth=0,
                               activebackground="#e5efe9", activeforeground=INK,
                               command=lambda k=key: self.show_view(k))
            button.pack(side="left", padx=2)
            self.nav_buttons[key] = button
        context = ttk.Frame(bar, style="Card.TFrame")
        context.pack(side="right")
        self.undo_button = ttk.Button(context, text="Undo", style="Small.TButton", command=self.undo, state="disabled")
        self.undo_button.pack(side="left", padx=3)
        self.redo_button = ttk.Button(context, text="Redo", style="Small.TButton", command=self.redo, state="disabled")
        self.redo_button.pack(side="left", padx=3)
        self.sync_button = ttk.Button(context, text="Sync", width=11, style="Small.TButton",
                                      command=lambda: self.sync_controller.show())
        self.sync_button.pack(side="left", padx=(10, 3))
        if self.demo:
            ttk.Label(context, text="Demo", style="CardMuted.TLabel").pack(side="left", padx=(0, 18))
        self.view_host = ttk.Frame(self, padding=(16, 14, 16, 0))
        self.view_host.grid(row=1, column=0, sticky="nsew")
        self.view_host.rowconfigure(0, weight=1)
        self.view_host.columnconfigure(0, weight=1)
        self.views = {}
        for name in ("flows", "accounts", "charts", "data", "experimental"):
            self.views[name] = ttk.Frame(self.view_host)
            self.views[name].grid(row=0, column=0, sticky="nsew")
        footer = self.footer = ttk.Frame(self, padding=(20, 7))
        footer.grid(row=2, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        ttk.Label(footer, textvariable=self.status_message, style="Muted.TLabel", font=(FONT, 8), width=1).grid(row=0, column=0, sticky="ew")
        self.file_context = tk.StringVar(self, "Local")
        ttk.Label(footer, textvariable=self.file_context, style="Muted.TLabel", font=(FONT, 8)).grid(row=0, column=2, sticky="e")

    def _close_popups(self):
        """Dismiss every transient suggestion, including those outside Flows."""
        active = getattr(self, "_flow_filter_combo", None)
        if active is not None:
            active.close_popup()
        check_filter = getattr(self, "_flow_check_filter", None)
        if check_filter is not None:
            check_filter.close_popup()
        calendar = getattr(self, "_flow_calendar", None)
        if calendar is not None:
            calendar.close_popup()
        for widget in (*self.form_widgets.values(), *getattr(self, "account_widgets", {}).values()):
            if isinstance(widget, FilterCombo):
                widget.close_popup()
        for attr in ("ledger_tooltip", "account_tooltip"):
            if hasattr(self, attr):
                getattr(self, attr).hide()

    def _prepare_dialog(self):
        # Native dialogs restore the previous focus on close. Never let that
        # be a suggestion field, or its FocusIn would reopen an old dropdown.
        self.focus_set()
        self._close_popups()

    def _flow_snapshot(self):
        return tuple(v.get() for v in self.form_vars.values()) + (self.notes_text.get("1.0", "end-1c"),)

    @staticmethod
    def _tags_text(tags):
        stream = io.StringIO()
        csv.writer(stream, lineterminator="").writerow(tags)
        return stream.getvalue()

    def _changed_form_fields(self, kind):
        keys = (*self.form_vars, "notes") if kind == "flow" else tuple(self.account_vars)
        current = self._flow_snapshot() if kind == "flow" else self._account_snapshot()
        clean = getattr(self, "_clean_" + kind, current)
        return {key for key, old, new in zip(keys, clean, current) if old != new}

    def _flow_display_values(self, flow):
        values = {key: flow[key] for key in self.form_vars}
        values["amount"] = format_quantity(flow["amount"]).replace(",", "")
        values["tags"] = self._tags_text(flow.get("tags", []))
        values["notes"] = flow.get("notes", "")
        return values

    def _record_edit_tokens(self, kind, record):
        sync = getattr(self.repo, "sync", None)
        if sync is None or not sync.tracking:
            return {}
        table, key = (("flows", (record["flow_id"],)) if kind == "flow" else
                      ("account_balances", (record["name"].casefold(), record["units"])))
        return sync.field_tokens(table, key)

    def _check_edit_tokens(self, kind, changed, record):
        previous = getattr(self, "_" + kind + "_edit_tokens", {})
        if not previous:
            return
        current = self._record_edit_tokens(kind, record)
        mapping = ({"from_account": "from_key", "to_account": "to_key", "category": "category_key"}
                   if kind == "flow" else {"opening": "opening_amount", "date": "opening_at"})
        if previous.get("__row__", "") != current.get("__row__", ""):
            raise ValueError("This record changed on another device. Reselect it before editing.")
        for key in changed:
            column = mapping.get(key, key)
            if previous.get(column, "") != current.get(column, ""):
                raise ValueError(f"{key.replace('_', ' ').title()} changed on another device. Reselect the record before editing this field.")

    def _refresh_synced_records(self):
        """Refresh received data without committing or replacing unfinished input."""
        loading, committing = self._loading, self._committing
        self._loading = self._committing = True
        try:
            for kind, identity in (("flow", self.editing_id), ("account", self.account_editing)):
                if not identity:
                    continue
                changed = self._changed_form_fields(kind)
                if kind == "flow":
                    record = self.repo.get_flow(identity)
                    keys = (*self.form_vars, "notes")
                    if record is None:
                        self.ledger_editor.close(commit=False)
                        self.form_feedback.set("Deleted on another device | Clear to continue")
                        continue
                    values = self._flow_display_values(record)
                else:
                    previous = getattr(self, "_account_edit_base", None)
                    record = self.repo.get_account(previous["name"], previous["units"]) if previous else None
                    keys = tuple(self.account_vars)
                    if record is None:
                        self.account_cell_editor.close(commit=False)
                        self.account_feedback.set("Deleted on another device | Clear to continue")
                        continue
                    values = {"name": record["name"], "units": record["units"],
                              "opening": "" if record["opening_amount"] is None else format_quantity(record["opening_amount"]).replace(",", ""),
                              "date": record["opening_at"]}
                clean = dict(zip(keys, getattr(self, "_clean_" + kind)))
                base = dict(getattr(self, "_" + kind + "_edit_base", None) or record)
                tokens = dict(getattr(self, "_" + kind + "_edit_tokens", {}))
                received_tokens = self._record_edit_tokens(kind, record)
                mapping = ({"from_account": "from_key", "to_account": "to_key", "category": "category_key"}
                           if kind == "flow" else {"opening": "opening_amount", "date": "opening_at"})
                for key in keys:
                    if key in changed:
                        continue
                    record_key = mapping.get(key, key) if kind == "account" else key
                    value = (self._field_value(kind, key) if base.get(record_key) == record[record_key]
                             else values[key])
                    if self._field_value(kind, key) != value:
                        self._put_field_value(kind, key, value)
                    clean[key] = normalize_date(value) if kind == "account" and key == "date" else value
                    base[record_key] = record[record_key]
                    column = mapping.get(key, key)
                    if column in received_tokens:
                        tokens[column] = received_tokens[column]
                if not changed:
                    tokens = received_tokens
                setattr(self, "_clean_" + kind, tuple(clean[key] for key in keys))
                setattr(self, "_" + kind + "_edit_base", base)
                setattr(self, "_" + kind + "_edit_tokens", tokens)
            self.experimental.merge_remote_positions()
            self.refresh_all(preserve_ledger=self._flow_field_has_focus(), preserve_accounts=True)
        finally:
            self._loading, self._committing = loading, committing
        self._sync_flow_draft()
        self._sync_account_draft()
        self._update_history_buttons()

    def _account_snapshot(self):
        values = [v.get() for v in self.account_vars.values()]
        try:
            # Compare instants, so pasting the existing timestamp or adding
            # optional zero seconds does not invent an unsaved change.
            values[list(self.account_vars).index("date")] = normalize_date(self._account_when())
        except ValueError:
            pass  # Invalid input still differs and remains available to fix.
        return tuple(values)

    def _account_when(self):
        return self.account_vars["date"].get().strip()

    def _build_view_history(self):
        """Register UI snapshots in the same session history as record edits."""
        view = self.view_history = ViewHistory(self)
        for kind in ("flow", "account"):
            view.register("draft:" + kind, lambda k=kind: self._draft_state(k),
                          lambda value, k=kind: self._put_draft_state(k, value))
        for key, choice in self.ledger_filters.items():
            view.register("filter:" + key, choice.get,
                          lambda values, c=choice: self._put_filter(c, values))
            view.register("query:" + key, choice.query_variable.get,
                          lambda text, c=choice: self._put_choice_query(c, text))
            choice.query_variable.trace_add("write", lambda *args, k=key:
                view.record("query:" + k, "Search filter choices", merge="typing"))
        view.register("search", self.search_var.get, self._put_search)
        view.watch_entry(self.search_entry)
        view.register("dates", lambda: (self.filter_start.get(), self.filter_end.get()),
                      self._put_date_filters)
        view.register("ledger_filters", self._ledger_filter_state, self._put_ledger_filter_state)
        view.register("sort", self._ledger_sort_state, self._put_sort)
        view.register("account_sort", lambda: (self.account_sort_column, self.account_sort_reverse),
                      self._put_account_sort)
        view.register("account_as_of", lambda: (self.account_as_of.get(), self._account_as_of_live), self._put_account_as_of)
        view.watch_entry(self.account_as_of_picker.entry)
        self.account_as_of.trace_add("write", self._account_as_of_changed)
        for key, tree in (("ledger", self.ledger), ("accounts", self.accounts_tree)):
            view.register("columns:" + key, lambda t=tree: displayed_columns(t),
                          lambda values, t=tree: self._put_column_order(t, values))
            view.register("widths:" + key,
                          lambda t=tree: tuple((c, t.column(c, "width")) for c in t["columns"]),
                          lambda values, t=tree: self._put_column_widths(t, values))
        view.register("graph", self._graph_state, self._put_graph_state)
        view.register("experimental", self.experimental.get_view_state, self.experimental.put_state)
        for variable, key in ((self.chart_basis, "basis"), (self.chart_start, "start"),
                              (self.chart_end, "end"), (self.chart_combined, "combined")):
            variable.trace_add("write", lambda *args, k=key:
                self._graph_setting_changed(k))
        for widget in (self.chart_basis_widget, self.chart_start_picker.entry,
                       self.chart_end_picker.entry):
            view.watch_entry(widget)
        self.chart_accounts.bind("<<ListboxSelect>>", self._graph_accounts_changed)
        self.chart_accounts.bind("<ButtonPress-1>", view.begin, add="+")
        self.chart_accounts.bind("<KeyPress>", view.begin, add="+")
        self._chart_limit_pending = None
        self.canvas.mpl_connect("button_press_event", lambda event: view.begin())
        self._watch_chart_limits()

    def _draft_state(self, kind):
        values = (self._flow_snapshot() if kind == "flow" else
                  tuple(v.get() for v in self.account_vars.values()))
        title = self.form_title if kind == "flow" else self.account_title
        # Undo restores the default timestamp too, so a cleared form stays clear.
        return (self._draft_identity(kind), values, getattr(self, "_clean_" + kind),
                title.cget("text"), self._cleared_flow if kind == "flow" else None)

    def _put_draft_state(self, kind, state):
        identity, values, clean, title, cleared = state
        self._close_popups()
        self._loading = True
        try:
            if kind == "flow":
                self._flow_input_error = None
                self._cleared_flow = cleared
                self.ledger_editor.close(commit=False)
                self._restore_draft_row()
                self.editing_id = identity
                for variable, value in zip(self.form_vars.values(), values):
                    variable.set(value)
                # Leave a shared Notes peer open; all views show this buffer.
                self.notes_text.delete("1.0", "end")
                self.notes_text.insert("1.0", values[-1])
                self.notes_text.edit_modified(False)
                self.form_title.configure(text=title)
                self.save_button.configure(state="disabled" if identity else "normal")
                self._update_flow_hint()
                self._set_flow_selection(identity)
            else:
                self.account_cell_editor.close(commit=False)
                self._restore_account_draft_row()
                self.account_editing = identity
                for variable, value in zip(self.account_vars.values(), values):
                    variable.set(value)
                self.account_title.configure(text=title)
                self.account_name_entry.configure(state="disabled" if identity else "normal")
                self.account_widgets["units"].entry.configure(state="disabled" if identity else "normal")
                self.account_widgets["units"].arrow.configure(state="disabled" if identity else "normal")
                self.account_save_button.configure(state="disabled" if identity else "normal")
                self.account_feedback.set("Blank starting balance = unknown")
                self._set_account_selection(identity)
            setattr(self, "_clean_" + kind, clean)
            self._active_edit = None
            self._draft_redo = None
        finally:
            self._loading = False
        (self._sync_flow_draft if kind == "flow" else self._sync_account_draft)()

    def _remember_draft(self, kind):
        if hasattr(self, "view_history"):
            self.view_history.remember("draft:" + kind)

    def _unadded_draft(self, kind):
        if not hasattr(self, "view_history") or self._draft_identity(kind):
            return None
        state = self._draft_state(kind)
        values = self._account_snapshot() if kind == "account" else state[1]
        if values != state[2] or state[3] == "Repeat Flow":
            return state

    def _record_discarded_draft(self, kind, before):
        if before is not None:
            self.view_history.record("draft:" + kind, "Discard new " + kind, before=before)

    def _record_draft(self, kind, args=()):
        if self._draft_identity(kind) or not hasattr(self, "view_history"):
            return
        variables = self.form_vars if kind == "flow" else self.account_vars
        key = next((key for key, variable in variables.items()
                    if args and str(variable) == args[0]), "notes")
        self.view_history.record("draft:" + kind, "Type " + kind, merge=key)

    def _put_filter(self, choice, values):
        choice.set_selected(values)
        self.refresh_ledger()

    def _ledger_filter_state(self):
        """One snapshot for Reset; regular selections keep their own history."""
        return (self.search_var.get(), self.filter_start.get(), self.filter_end.get(),
                tuple((key, choice.get(), choice.query_variable.get())
                      for key, choice in self.ledger_filters.items()))

    def _remember_ledger_filters(self):
        if hasattr(self, "view_history"):
            for key in self.ledger_filters:
                self.view_history.remember("filter:" + key)
                self.view_history.remember("query:" + key)
            for key in ("search", "dates", "ledger_filters"):
                self.view_history.remember(key)

    def _put_ledger_filter_state(self, state):
        search, start, end, choices = state
        for key, selected, query in choices:
            choice = self.ledger_filters[key]
            choice.set_selected(selected)
            choice.query_variable.set(query)
            choice._restore_query = bool(query) and choice.popup is None
        self.filter_start.set(start)
        self.filter_end.set(end)
        self.search_var.set(search)
        self.refresh_ledger()
        self._remember_ledger_filters()

    def reset_ledger_filters(self):
        before = self._ledger_filter_state()
        self._close_popups()
        with self.view_history.suspended():
            self._put_ledger_filter_state(("", "", "",
                tuple((key, (), "") for key in self.ledger_filters)))
        self.view_history.record("ledger_filters", "Reset filters", before=before)

    def _put_choice_query(self, choice, text):
        choice.query_variable.set(text)
        choice._restore_query = choice.popup is None

    def _open_filter_query(self, choice):
        if not choice._restore_query:
            with self.view_history.suspended():
                choice.query_variable.set("")
        choice._restore_query = False
        key = next(key for key, widget in self.ledger_filters.items() if widget is choice)
        self.view_history.remember("query:" + key)

    def _ledger_filter_changed(self, key):
        self.refresh_ledger()
        if hasattr(self, "view_history"):
            self.view_history.record("filter:" + key, key + " filter")

    def _search_changed(self, *args):
        self.refresh_ledger()
        if hasattr(self, "view_history"):
            self.view_history.record("search", "Ledger search", merge="typing")

    def _put_search(self, value):
        self.search_var.set(value)
        self.refresh_ledger()

    def _put_date_filters(self, values):
        self.filter_start.set(values[0])
        self.filter_end.set(values[1])
        self.refresh_ledger()

    def _put_sort(self, value):
        self.sort_column, self.sort_reverse = value[:2]
        if len(value) > 2:
            self._ledger_order = list(value[2])
        self.refresh_ledger()

    def _put_account_sort(self, value):
        self.account_sort_column, self.account_sort_reverse = value
        self.refresh_accounts()

    def _prepare_column_move(self, kind):
        self._finish_existing(kind)
        editor = self.ledger_editor if kind == "flow" else self.account_cell_editor
        editor.close(commit=False)
        self._close_popups()

    def _put_column_order(self, tree, order):
        editor = self.ledger_editor if tree is self.ledger else self.account_cell_editor
        editor.close(commit=False)
        tree.configure(displaycolumns=order)

    def _columns_moved(self, key, before):
        if hasattr(self, "view_history"):
            self.view_history.record("columns:" + key, "Move columns", before=before)

    def _put_column_widths(self, tree, widths):
        editor = self.ledger_editor if tree is self.ledger else self.account_cell_editor
        editor.close(commit=False)
        for key, width in widths:
            tree.column(key, width=width)

    def _columns_resized(self, key, before):
        if hasattr(self, "view_history"):
            self.view_history.record("widths:" + key, "Resize columns", before=before)

    def _bind_history_popup(self, popup):
        popup.bind("<Control-z>", self.undo)
        popup.bind("<Control-y>", self.redo)

    def _confirm_changes(self, kind):
        """Finish an existing edit; new drafts may be replaced without a prompt."""
        return self._finish_existing(kind)

    def _bind_form_edits(self):
        for key, widget in self.form_widgets.items():
            self._bind_field(self.flow_date_picker if key == "date" else widget, "flow", key)
        self._bind_field(self.notes_text, "flow", "notes")
        for key, widget in self.account_widgets.items():
            self._bind_field(widget, "account", key)

    def _bind_field(self, widget, kind, key):
        entry = widget.entry if isinstance(widget, (FilterCombo, CalendarEntry)) else widget
        entry.bind("<FocusIn>", lambda event: self._begin_field(kind, key), add="+")
        entry.bind("<FocusOut>", lambda event: self._defer_field_finish(widget, kind, key), add="+")
        entry.bind("<Escape>", lambda event: self._escape_field(widget, kind, key), add="+")
        if isinstance(widget, CalendarEntry):
            widget.button.bind("<FocusIn>", lambda event: self._begin_field(kind, key), add="+")
            widget.button.bind("<FocusOut>", lambda event: self._defer_field_finish(widget, kind, key), add="+")
            widget.button.bind("<Escape>", lambda event: self._escape_field(widget, kind, key), add="+")
        if key != "notes" and not isinstance(widget, FilterCombo):
            entry.bind("<Return>", lambda event: self._field_enter(kind, key))
            entry.bind("<KP_Enter>", lambda event: self._field_enter(kind, key))
        entry.bind("<Control-Return>", lambda event: self._field_enter(kind, key))
        if isinstance(widget, ttk.Combobox):
            widget.bind("<<ComboboxSelected>>", lambda event: self._field_enter(kind, key))

    def _draft_identity(self, kind):
        return self.editing_id if kind == "flow" else self.account_editing

    def _field_value(self, kind, key):
        if kind == "flow" and key == "notes":
            return self.notes_text.get("1.0", "end-1c")
        variables = self.form_vars if kind == "flow" else self.account_vars
        return variables[key].get()

    def _put_field_value(self, kind, key, value):
        if kind == "flow" and key == "notes":
            self.notes_text.delete("1.0", "end")
            self.notes_text.insert("1.0", value)
            return
        variables = self.form_vars if kind == "flow" else self.account_vars
        variables[key].set(value)

    def _begin_field(self, kind, key):
        if self._loading or self._committing:
            return
        identity = self._draft_identity(kind)
        token = (kind, key, identity)
        if self._active_edit is None or self._active_edit[:3] != token:
            before = self._field_value(kind, key)
            if identity and kind == "flow" and hasattr(self, "_clean_flow"):
                values = dict(zip(self.form_vars, self._clean_flow))
                before = (self._clean_flow[-1] if key == "notes" else
                          values[key])
            elif identity and kind == "account":
                saved = self._account_record(identity)
                if saved:
                    if key == "opening":
                        before = "" if saved["opening_amount"] is None else format_quantity(saved["opening_amount"]).replace(",", "")
                    elif key == "date":
                        before = saved["opening_at"]
            self._active_edit = token + (before,)
            self._active_edit_history = self.history.undo_token
            if hasattr(self, "view_history"):
                self.view_history.begin()

    def _defer_field_finish(self, widget, kind, key):
        identity = self._draft_identity(kind)
        def finish():
            if self._loading or self._committing or identity != self._draft_identity(kind):
                return
            focused = str(self.tk.call("focus"))
            entry = widget.entry if isinstance(widget, (FilterCombo, CalendarEntry)) else widget
            if focused == str(entry) or focused.startswith(str(widget) + "."):
                return
            popup = widget.popup if isinstance(widget, (FilterCombo, CalendarEntry)) else None
            if popup is not None and (focused == str(popup) or focused.startswith(str(popup) + ".")):
                return
            if key == "notes" and getattr(self, "notes_dialog", None) is not None:
                return
            if key == "date":
                self._normalize_date_field(kind)
            elif key == ("amount" if kind == "flow" else "opening"):
                if not self._normalize_numeric_field(kind):
                    return
            self._finish_existing(kind)
        self.after_idle(finish)

    def _field_enter(self, kind, key):
        if key == "date":
            self._normalize_date_field(kind)
        elif key == ("amount" if kind == "flow" else "opening"):
            if not self._normalize_numeric_field(kind):
                return "break"
        self._finish_existing(kind)
        return "break"

    def _normalize_numeric_field(self, kind):
        """Resolve new draft arithmetic without adding a record."""
        if self._draft_identity(kind):
            return True  # Existing edits evaluate in their atomic save path.
        variable = self.form_vars["amount"] if kind == "flow" else self.account_vars["opening"]
        raw = variable.get().strip()
        if not raw:
            return True  # An unfinished amount or unknown starting balance.
        try:
            value = quantity_text(evaluate_quantity(raw))
        except ValueError as exc:
            message = ("Amount: " if kind == "flow" else "Starting Balance: ") + str(exc)
            if kind == "flow":
                self._flow_error(FlowInputError("amount", message))
            else:
                self.account_feedback.set(message)
                self.status_message.set(message)
            return False
        try:
            parse_quantity(raw)
        except ValueError:
            variable.set(value)  # Replace calculations, preserving plain input formatting.
        if kind == "flow":
            self._update_flow_hint()
        else:
            self.account_feedback.set("Blank starting balance = unknown")
        self.status_message.set("Ready")
        return True

    def _escape_field(self, widget, kind, key):
        if isinstance(widget, FilterCombo) and widget.popup is not None:
            widget.close_popup()
            return "break"
        if not self._draft_identity(kind):
            return None  # A new draft survives Escape; the window may exit fullscreen.
        self._begin_field(kind, key)
        token = self._active_edit
        if token and self._field_value(kind, key) != token[3]:
            self._revert_field(kind, key)
            return "break"
        return None

    def _revert_field(self, kind, key):
        token = self._active_edit
        if token and token[:3] == (kind, key, self._draft_identity(kind)):
            self._put_field_value(kind, key, token[3])
        elif self._draft_identity(kind):
            self._reload_current(kind)
        self._draft_redo = None
        if kind == "flow":
            self._update_flow_hint()
        else:
            self.account_feedback.set("Blank starting balance = unknown")

    def _draft_is_dirty(self):
        token = self._active_edit
        return bool(token and token[2] is not None and
                    self._active_edit_history is self.history.undo_token and
                    token[2] == self._draft_identity(token[0]) and
                    self._field_value(token[0], token[1]) != token[3])

    def _update_history_buttons(self):
        draft = self._draft_is_dirty()
        if self._draft_redo:
            kind, key, identity, before, after = self._draft_redo
            if identity != self._draft_identity(kind) or self._field_value(kind, key) != before:
                self._draft_redo = None
        self.undo_button.configure(state="normal" if draft or self.history.can_undo else "disabled")
        redo = bool(self._draft_redo or self.history.can_redo)
        if draft and self.history.redo_affects_records:
            redo = False
        self.redo_button.configure(state="normal" if redo else "disabled")

    def _reload_current(self, kind):
        if kind == "flow":
            flow = self.repo.get_flow(self.editing_id) if self.editing_id else None
            if flow:
                self._load_form(flow)
            else:
                self.new_flow(focus=False, confirm=False)
        else:
            account = self._account_record(self.account_editing)
            if account:
                self._load_account(account)
            else:
                self.new_account(focus=False, confirm=False)

    def _undo_draft(self):
        token = self._active_edit
        if self._draft_is_dirty():
            kind, key, identity, before = token
            after = self._field_value(kind, key)
            if after != before:
                self._put_field_value(kind, key, before)
                self._draft_redo = (kind, key, identity, before, after)
                self.status_message.set("Undid typing")
                self._update_history_buttons()
                return True
        return False

    def _history_event_allowed(self, event):
        if event is None:
            return self.grab_current() is None
        top = str(self.tk.call("winfo", "toplevel", str(event.widget)))
        notes = getattr(self, "notes_dialog", None)
        allowed = {str(self), str(notes)}
        for attribute in ("_flow_check_filter", "_flow_filter_combo", "_flow_calendar"):
            control = getattr(self, attribute, None)
            popup = getattr(control, "popup", None)
            if popup is not None:
                allowed.add(str(popup))
        return self.grab_current() is None and top in allowed

    def undo(self, event=None):
        if not self._history_event_allowed(event):
            return "break"
        if self._undo_draft():
            return "break"
        return self._history_step(False)

    def redo(self, event=None):
        if not self._history_event_allowed(event):
            return "break"
        if self._draft_redo:
            kind, key, identity, before, after = self._draft_redo
            self._draft_redo = None
            if identity == self._draft_identity(kind) and self._field_value(kind, key) == before:
                self._put_field_value(kind, key, after)
                self.status_message.set("Redid typing")
                self._update_history_buttons()
                return "break"
        if self._draft_is_dirty() and self.history.redo_affects_records:
            return "break"
        return self._history_step(True)

    def _history_step(self, redo):
        if not (self.history.can_redo if redo else self.history.can_undo):
            return "break"
        records = self.history.redo_affects_records if redo else self.history.undo_affects_records
        self.view_history.begin()
        # Restoring a view must not reload or save a record's unfinished fields.
        self._committing = True
        try:
            if records:
                self.ledger_editor.close(commit=False)
                self.account_cell_editor.close(commit=False)
                self._close_notes_editor(commit=False)
                self._close_popups()
            label = self.history.redo() if redo else self.history.undo()
            if label is not None:
                if records:
                    self.refresh_all()
                    if self.editing_id:
                        self._reload_current("flow")
                    if self.account_editing:
                        self._reload_current("account")
                    self._active_edit = None
                self._restore_draft_row()
                self._restore_account_draft_row()
                self._sync_flow_draft()
                self._sync_account_draft()
                self.refresh_suggestions()
                self.status_message.set(("Redid: " if redo else "Undid: ") + label)
            self._update_history_buttons()
        except (ValueError, sqlite3.Error, OSError) as exc:
            self._feedback(str(exc), True)
        finally:
            self._committing = False
        self._begin_focused_field()
        return "break"

    def _begin_focused_field(self):
        focused = str(self.tk.call("focus"))
        for kind, widgets in (("flow", {**self.form_widgets, "notes": self.notes_text}),
                              ("account", self.account_widgets)):
            for key, widget in widgets.items():
                entry = widget.entry if isinstance(widget, FilterCombo) else widget
                if focused == str(entry):
                    self._begin_field(kind, key)

    @staticmethod
    def _active_tree_row(tree, previous=None):
        selected = tree.selection()
        focused = tree.focus()
        if focused in selected:
            return focused
        if previous in selected:
            return previous
        return selected[0] if selected else None

    def _set_flow_selection(self, flow_id, *, selection=None):
        selected = ((flow_id,) if flow_id else ()) if selection is None else selection
        selected = tuple(fid for fid in selected if self.ledger.exists(fid))
        self._flow_selection = flow_id if flow_id in selected else None
        self._flow_selected_ids = selected
        self.ledger.selection_set(selected)
        self.ledger.focus(self._flow_selection or "")

    def _set_account_selection(self, name, *, selection=None):
        selected = ((name,) if name else ()) if selection is None else selection
        selected = tuple(key for key in selected if self.accounts_tree.exists(key))
        self._account_selection = name if name in selected else None
        self._account_selected_ids = selected
        self.accounts_tree.selection_set(selected)
        self.accounts_tree.focus(self._account_selection or "")

    @staticmethod
    def _select_all_entry(event):
        event.widget.selection_range(0, "end")
        event.widget.icursor("end")
        return "break"

    @staticmethod
    def _select_all_text(event):
        event.widget.tag_add("sel", "1.0", "end-1c")
        event.widget.mark_set("insert", "end-1c")
        return "break"

    def _shortcut_save(self, event=None):
        if self.grab_current() is not None:
            return "break"
        # Ledger writes already commit immediately. Saving must never turn an
        # unadded draft into a record or validate it as though Add was pressed.
        self._close_popups()
        kind = {"flows": "flow", "accounts": "account"}.get(self.current_view)
        if kind and not self._finish_existing(kind):
            return "break"
        self.status_message.set("Saved")
        return "break"

    def _shortcut_new(self, event=None):
        if self.grab_current() is not None:
            return "break"
        if self.current_view == "accounts":
            self.new_account()
        else:
            self.new_flow()
        return "break"

    def exit_fullscreen(self, event=None):
        """Return to the normal, resizable window without changing a draft."""
        if self._fullscreen_requested:
            self._close_popups()
            self.attributes("-fullscreen", False)
            self._fullscreen_requested = False
            return "break"

    def request_close(self):
        if self._confirm_changes("flow") and self._confirm_changes("account"):
            self._remember_graph_view()
            self.sync_controller.close()
            self.experimental.close()
            self._close_popups()
            self.history.close()
            self.destroy()

    def show_view(self, name):
        if name != self.current_view:
            old_view = self.current_view
            if old_view in {"flows", "accounts"}:
                kind = "flow" if old_view == "flows" else "account"
                if not self._confirm_changes(kind):
                    return False
                # Navigation keeps the shared form and selection. Only New,
                # Add, or choosing another ledger row replaces its draft.
                if old_view == "flows":
                    self.ledger_editor.close(commit=False)
                    self._close_notes_editor(commit=False)
                else:
                    self.account_cell_editor.close(commit=False)
                self._active_edit = None
            if old_view == "charts":
                self._remember_graph_view()
            if old_view == "experimental":
                self.experimental.pause()
                self.experimental.hide_hover()
            self.focus_set()
        self._close_popups()
        self.current_view = name
        self.views[name].tkraise()
        if name == "flows":
            self.ledger_actions.grid()
        else:
            self.ledger_actions.grid_remove()
        for key, button in self.nav_buttons.items():
            button.configure(bg="#e1eee7" if key == name else CARD, fg=TEAL if key == name else MUTED)
        if name == "charts":
            if self._chart_auto_dates:
                self._fit_chart_dates()
            self.draw_chart()
        elif name == "accounts":
            self.refresh_accounts()
        elif name == "experimental":
            self.experimental.refresh()
        return True

    def _repeat_row_click(self, event):
        """A rapid second click must select its row, just like a first click."""
        tree = event.widget
        if event.state & (0x0001 | 0x0004):
            return  # Native Shift/Ctrl selection keeps its range or toggle.
        row = tree.identify_row(event.y)
        if not row and tree is self.ledger:
            return self._ledger_background_click(event)
        if row:
            tree.focus_set()
            tree.focus(row)
            tree.selection_set(row)
            return "break"

    def _fit_columns(self, tree, weights):
        """Use the available table width; long cell values remain in row details."""
        def fit(event):
            available = max(100, event.width - 4)
            total = sum(weights.values())
            used = 0
            for index, (key, weight) in enumerate(weights.items()):
                width = available-used if index == len(weights)-1 else int(available*weight/total)
                tree.column(key, width=width, minwidth=20, stretch=False)
                used += width
        tree.bind("<Configure>", fit, add="+")

    def _entry_cell(self, parent, label, variable=None, kind="entry", values=()):
        frame = ttk.Frame(parent, style="Card.TFrame")
        heading = ttk.Frame(frame, style="Card.TFrame")
        heading.pack(fill="x", pady=(0, 5))
        ttk.Label(heading, text=label, style="Field.TLabel").pack(side="left")
        if kind == "suggest":
            widget = FilterCombo(frame, variable=variable, values=values)
            widget.entry.configure(width=1)
        elif kind == "choice":
            widget = ttk.Combobox(frame, textvariable=variable, values=values, state="readonly", width=1)
        elif kind == "date":
            widget = CalendarEntry(frame, variable=variable, width=1, style="Card.TFrame",
                                   on_select=self._accept_flow_date)
        elif kind == "notes":
            widget = tk.Text(frame, height=1, width=1, wrap="word", font=(FONT, 10), bg="#fbfcfa", fg=INK,
                             relief="solid", borderwidth=1, highlightthickness=0, padx=7, pady=6)
            widget.bind("<Button-4>", lambda event: self._scroll_notes(event, -1))
            widget.bind("<Button-5>", lambda event: self._scroll_notes(event, 1))
            widget.bind("<MouseWheel>", self._scroll_notes)
        else:
            widget = ttk.Entry(frame, textvariable=variable, width=1)
        widget.pack(fill="x")
        return frame, heading, widget

    def _reflow_cells(self, parent, cells, weights, threshold=1500):
        """One desktop row, two balanced rows when the window is narrower."""
        previous = [None]
        def arrange(event):
            columns = len(cells) if event.width >= threshold else (len(cells)+1)//2
            if previous[0] == columns:
                return
            previous[0] = columns
            for col in range(len(cells)):
                parent.columnconfigure(col, weight=0, minsize=0, uniform="")
            for index, cell in enumerate(cells):
                row, col = divmod(index, columns)
                cell.grid(row=row, column=col, sticky="ew", padx=(0 if col == 0 else 8, 0), pady=(0, 8 if row == 0 and columns < len(cells) else 0))
                parent.columnconfigure(col, weight=weights[index] if columns == len(cells) else 1, uniform="fields")
        parent.bind("<Configure>", arrange, add="+")

    def _normalize_date_field(self, kind):
        variables = self.form_vars if kind == "flow" else self.account_vars
        try:
            when = normalize_flow_date(variables["date"].get().strip())
        except ValueError:
            return  # Leave invalid input for the ordinary visible validation.
        if variables["date"].get() != when:
            variables["date"].set(when)

    def _accept_flow_date(self):
        self._begin_field("flow", "date")
        self._field_enter("flow", "date")

    @staticmethod
    def _scroll_notes(event, direction=None):
        """Keep one-line notes readable using the wheel on each platform."""
        if direction is None:
            direction = -1 if event.delta > 0 else 1
        event.widget.yview_scroll(direction, "units")
        return "break"

    def _close_notes_editor(self, focus=False, commit=True):
        dialog = getattr(self, "notes_dialog", None)
        if dialog is None:
            return
        if commit and not self._finish_existing("flow"):
            return False
        self.notes_dialog = None
        if dialog.winfo_exists():
            self.notes_text.mark_set("insert", self.expanded_notes_text.index("insert"))
            self.notes_text.see("insert")
            dialog.destroy()
        if focus:
            self.notes_text.focus_set()

    def edit_notes(self):
        """Expand the current draft; edits already belong to the main form."""
        if getattr(self, "notes_dialog", None) is not None:
            self.notes_dialog.deiconify()
            self.notes_dialog.lift()
            self.expanded_notes_text.focus_set()
            return
        self._prepare_dialog()
        dialog = tk.Toplevel(self)
        self.notes_dialog = dialog
        dialog.title("Flow Notes")
        dialog.geometry("650x350")
        dialog.minsize(360, 220)
        # A normal window keeps native minimize/maximize controls available.
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        editor = ttk.Frame(body)
        editor.grid(row=0, column=0, sticky="nsew")
        text = _NotesPeer(editor, self.notes_text, wrap="word", font=(FONT, 11),
                          padx=12, pady=12, relief="flat", bg="#fbfcfa", fg=INK)
        self.expanded_notes_text = text
        scrollbar = ttk.Scrollbar(editor, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.mark_set("insert", self.notes_text.index("insert"))
        text.see("insert")
        buttons = ttk.Frame(body)
        buttons.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        ttk.Button(buttons, text="Close", command=lambda: self._close_notes_editor(focus=True)).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", lambda: self._close_notes_editor(focus=True))
        dialog.bind("<Escape>", lambda event: self._close_notes_editor(focus=True))
        dialog.bind("<Control-s>", self._shortcut_save)
        self._bind_field(text, "flow", "notes")
        text.bind("<Escape>", lambda event: (self._close_notes_editor(focus=True), "break")[1])
        text.bind("<Control-z>", self.undo)
        text.bind("<Control-y>", self.redo)
        text.focus_set()

    def _card(self, parent, **kwargs):
        return ttk.Frame(parent, style="Card.TFrame", padding=16, **kwargs)

    def _field(self, parent, label, variable, row, column=0, colspan=1, kind="entry", values=()):
        frame = ttk.Frame(parent, style="Card.TFrame")
        frame.grid(row=row, column=column, columnspan=colspan, sticky="ew", pady=(0, 12), padx=(0 if column == 0 else 9, 0))
        ttk.Label(frame, text=label.upper(), style="Field.TLabel").pack(anchor="w", pady=(0, 5))
        if kind == "suggest":
            widget = FilterCombo(frame, variable=variable, values=values)
            widget.entry.configure(width=1)
        elif kind == "choice":
            widget = ttk.Combobox(frame, textvariable=variable, values=values, state="readonly", width=1)
        else:
            widget = ttk.Entry(frame, textvariable=variable, width=1)
        widget.pack(fill="x")
        return widget

    def _build_flows(self):
        page = self.views["flows"]
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)
        editor = self._card(page)
        self.flow_editor = editor
        editor.grid(row=0, column=0, sticky="ew")
        editor.columnconfigure(0, weight=1)
        header = ttk.Frame(editor, style="Card.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self.form_title = ttk.Label(header, text="New Flow", style="Section.TLabel")
        self.form_title.pack(side="left")
        self.form_feedback = tk.StringVar(self)
        ttk.Label(header, textvariable=self.form_feedback, style="CardMuted.TLabel", width=1).pack(side="left", fill="x", expand=True, padx=18)
        self.save_button = ttk.Button(header, text="Add Flow", width=10, style="AddFlow.Small.TButton", command=self.save_flow)
        self.save_button.pack(side="right")
        self.new_flow_button = ttk.Button(header, text="Clear Flow", width=10, style="Small.TButton", command=self.new_flow)
        self.new_flow_button.pack(side="right", padx=(0, 6))
        form = ttk.Frame(editor, style="Card.TFrame")
        form.grid(row=1, column=0, sticky="ew")
        cells = []
        for key, label, kind in (("date", "Date/Time", "date"), ("name", "Name", "suggest"), ("from_account", "From", "suggest"), ("to_account", "To", "suggest"),
                                 ("amount", "Amount", "entry"), ("units", "Units", "suggest"), ("status", "Status", "choice"),
                                 ("category", "Category", "suggest"), ("tags", "Tags", "suggest"), ("notes", "Notes", "notes")):
            cell, heading, widget = self._entry_cell(form, label, self.form_vars.get(key), kind, STATUSES if key == "status" else ())
            cells.append(cell)
            if key == "notes":
                self.notes_text = widget
                widget.bind("<Tab>", lambda event: (event.widget.tk_focusNext().focus_set(), "break")[1])
                widget.bind("<Shift-Tab>", lambda event: (event.widget.tk_focusPrev().focus_set(), "break")[1])
                self.notes_button = tk.Button(heading, text="Expand", command=self.edit_notes, font=(FONT, 8), bg=CARD, fg=TEAL, relief="flat", borderwidth=0, padx=3, pady=0, takefocus=False)
                self.notes_button.pack(side="right")
            else:
                if key == "date":
                    self.flow_date_picker = widget
                    self.form_widgets[key] = widget.entry
                else:
                    self.form_widgets[key] = widget
            if key in SUGGESTION_KINDS:
                widget.on_open = self.refresh_suggestions
                widget.on_accept = lambda field=key: self._accept_suggestion(field)
        self.form_widgets["tags"].multi_value = True
        self.flow_cells = cells
        self._reflow_cells(form, cells, [17, 19, 16, 16, 11, 10, 11, 14, 16, 21])
        metrics = ttk.Frame(page, padding=(2, 12))
        metrics.grid(row=1, column=0, sticky="ew")
        self.metric_vars = []
        for index, label in enumerate(("Complete", "Pending", "Flows")):
            ttk.Label(metrics, text=label, style="Muted.TLabel", font=(FONT, 9)).pack(side="left", padx=(0 if index == 0 else 30, 9))
            value = tk.StringVar(self, "-")
            self.metric_vars.append(value)
            ttk.Label(metrics, textvariable=value, font=(FONT, 12, "bold")).pack(side="left")
        ttk.Label(metrics, text="Current ledger filter", style="Muted.TLabel", font=(FONT, 8)).pack(side="right")
        ledger_card = self._card(page)
        ledger_card.grid(row=2, column=0, sticky="nsew")
        ledger_card.columnconfigure(0, weight=1)
        ledger_card.rowconfigure(1, weight=1)
        top = ttk.Frame(ledger_card, style="Card.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        top.columnconfigure(1, weight=1)
        ledger_title = ttk.Label(top, text="Flow Ledger", style="Section.TLabel")
        ledger_title.grid(row=0, column=0, sticky="w", padx=(0, 16))
        self.search_var = tk.StringVar(self)
        self.search_var.trace_add("write", self._search_changed)
        self.filter_start = tk.StringVar(self)
        self.filter_end = tk.StringVar(self)
        self.ledger_filters = {}
        primary = ttk.Frame(top, style="Card.TFrame")
        primary.grid(row=0, column=1, sticky="ew")
        ttk.Label(primary, text="Search", style="CardMuted.TLabel").grid(row=0, column=0, padx=(0, 8))
        self.search_entry = ttk.Entry(primary, textvariable=self.search_var, width=12)
        self.search_entry.grid(row=0, column=1, sticky="ew")
        primary.columnconfigure(1, weight=1)
        for col, key, label, values in ((2, "From", "From", ()),
                                        (3, "To", "To", ()),
                                        (4, "Status", "Status", ()),
                                        (5, "Category", "Categories", ()),
                                        (6, "Tag", "Tags", ()),
                                        (7, "Units", "Units", ())):
            # Filters use their natural width; spare space belongs to Search.
            choice = CheckFilter(primary, label=label, values=values,
                                 all_label=f"{label}: All",
                                 case_sensitive=key in ("Status", "Units"),
                                 on_open=lambda k=key: self._refresh_filter_values(k),
                                 on_change=lambda k=key: self._ledger_filter_changed(k))
            choice.button.configure(width=0)
            primary.columnconfigure(col, minsize=choice.button.winfo_reqwidth() + 8)
            choice.button.configure(width=1)
            choice.grid(row=0, column=col, sticky="ew", padx=(8, 0))
            self.ledger_filters[key] = choice
        ttk.Button(primary, text="Dates", width=5, command=self.edit_date_filters).grid(row=0, column=8, padx=(8, 0))
        self.reset_filters_button = ttk.Button(primary, text="Reset", width=5,
                                               command=self.reset_ledger_filters)
        self.reset_filters_button.grid(row=0, column=9, padx=(6, 0))
        def fit_ledger_header(event=None):
            compact = top.winfo_width() >= ledger_title.winfo_reqwidth() + primary.winfo_reqwidth() + 16
            if compact:
                primary.grid_configure(row=0, column=1, columnspan=1, pady=0)
            else:
                primary.grid_configure(row=1, column=0, columnspan=2, pady=(12, 0))
        top.bind("<Configure>", fit_ledger_header)
        tree_box = ttk.Frame(ledger_card, style="Card.TFrame")
        tree_box.grid(row=1, column=0, sticky="nsew")
        tree_box.rowconfigure(0, weight=1)
        tree_box.columnconfigure(0, weight=1)
        specs = [("date", "Date/Time", 23), ("name", "Name", 20), ("from_account", "From", 15), ("to_account", "To", 15), ("amount", "Amount", 11), ("units", "Units", 9),
                 ("status", "Status", 10), ("category", "Category", 13), ("tags", "Tags", 17), ("notes", "Notes", 24)]
        self.ledger = ttk.Treeview(tree_box, columns=[spec[0] for spec in specs], show="headings", selectmode="extended")
        for key, label, weight in specs:
            self.ledger.heading(key, text=label, anchor="e" if key == "amount" else "w", command=lambda k=key: self.sort_ledger(k))
            self.ledger.column(key, width=80, minwidth=20, anchor="e" if key == "amount" else "w", stretch=False)
        self._fit_columns(self.ledger, {k: w for k, label, w in specs})
        self.ledger.grid(row=0, column=0, sticky="nsew")
        def scroll_ledger(*args):
            if self.ledger_editor.close(focus_tree=self.ledger_editor.widget is not None):
                self.ledger.yview(*args)
        ys = ttk.Scrollbar(tree_box, command=scroll_ledger)
        ys.grid(row=0, column=1, sticky="ns")
        def ledger_scrolled(*args):
            ys.set(*args)
            self.ledger_editor.queue_position()
        self.ledger.configure(yscrollcommand=ledger_scrolled)
        self.ledger.tag_configure("odd", background="#f6f9f6")
        self.ledger.tag_configure("Pending", foreground="#926413")
        self.ledger.tag_configure("Planned", foreground="#396f9f")
        self.ledger.tag_configure("Canceled", foreground="#92a098")
        self.ledger.bind("<<TreeviewSelect>>", self._select_flow)
        self.ledger.bind("<FocusOut>", lambda event: self._queue_ledger_sort(), add="+")
        self.ledger.bind("<Button-1>", self._ledger_background_click)
        self.ledger.bind("<Triple-1>", self._repeat_row_click)
        # Bind to the table only: Delete inside a form/cell/Notes edits text.
        self.ledger.bind("<Delete>", self.delete_selected)
        self.ledger.bind("<Control-c>", self.copy_selected)
        self.ledger.bind("<Control-v>", self.paste_flow)
        # Do not bind <<Paste>>: Tk also maps Ctrl+Y to it on X11,
        # which would intercept this application's Redo shortcut.
        self.ledger_tooltip = SelectionTooltip(self.ledger, self.flow_tooltip,
            lambda item: len(self.ledger.selection()) > 1 and item in self.ledger.selection())
        self.ledger_editor = LedgerEditor(self, _NotesPeer,
            font=FONT, background="#fbfcfa", foreground=INK)
        self.ledger_column_drag = ColumnDrag(self.ledger,
            prepare=lambda: self._prepare_column_move("flow"),
            changed=lambda before: self._columns_moved("ledger", before),
            resized=lambda before: self._columns_resized("ledger", before),
            click=self.sort_ledger)
        enable_multi_selection(self.ledger)
        self.ledger_actions = ttk.Frame(self.footer)
        self.ledger_actions.grid(row=0, column=1, padx=(12, 18))
        ttk.Button(self.ledger_actions, text="JSON record", command=self.show_flow_json,
                   style="Small.TButton").pack(side="left", padx=(0, 6))
        ttk.Button(self.ledger_actions, text="Category Totals", style="Small.TButton",
                   command=self.show_report).pack(side="left")

    def _ledger_background_click(self, event):
        """Empty ledger space starts a fresh entry; headings still sort/resize."""
        if (self.ledger.identify_region(event.x, event.y) == "nothing"
                and not self.ledger.identify_row(event.y)):
            before = self._unadded_draft("flow")
            self._finish_existing("flow")
            self.new_flow(confirm=False)
            self._record_discarded_draft("flow", before)
            self.status_message.set("Ready")
            return "break"

    def flow_tooltip(self, item):
        flow = self.ledger_rows.get(item)
        if not flow:
            return None
        selected = self.ledger.selection()
        if len(selected) > 1 and item in selected:
            return format_selection_summary(self.ledger_rows[fid] for fid in selected
                                            if fid in self.ledger_rows)
        when = flow["date"]
        return (f"{flow['name']}\n{when}\n{flow['from_account']} -> {flow['to_account']} | {format_quantity(flow['amount'])} {flow['units']}"
                f"\n{flow['status']} | {flow['category']}"
                + ("\nTags: " + ", ".join(flow['tags']) if flow['tags'] else "")
                + ("\n" + flow['notes'] if flow['notes'] else ""))

    def edit_date_filters(self):
        self._prepare_dialog()
        dialog = tk.Toplevel(self)
        dialog.title("Ledger Dates")
        dialog.transient(self)
        body = ttk.Frame(dialog, padding=18)
        body.pack(fill="both", expand=True)
        variables = []
        for label, original in (("From", self.filter_start), ("Through", self.filter_end)):
            variable = tk.StringVar(dialog, original.get())
            variables.append(variable)
            ttk.Label(body, text=label).pack(anchor="w")
            ttk.Entry(body, textvariable=variable, width=26).pack(fill="x", pady=(4, 12))
        ttk.Label(body, text="Blank = no limit | YYYY-MM-DD | Time optional", style="Muted.TLabel").pack(anchor="w")
        error = tk.StringVar(dialog)
        ttk.Label(body, textvariable=error, foreground="#a44545").pack(anchor="w", pady=6)
        def accept():
            try:
                values = [normalize_flow_date(v.get().strip()) if v.get().strip() else "" for v in variables]
                normalized = [normalize_date(v) if v else None for v in values]
                if normalized[1] and len(values[1]) == 10:
                    normalized[1] = normalized[1][:11] + "23:59:59"
                if all(normalized) and normalized[0] > normalized[1]:
                    raise ValueError("End must be on or after start.")
                self._put_date_filters(values)
                self.view_history.record("dates", "Ledger dates")
                dialog.destroy()
            except ValueError as exc:
                error.set(str(exc))
        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Clear", command=lambda: [v.set("") for v in variables]).pack(side="left")
        ttk.Button(buttons, text="Apply", style="Primary.TButton", command=accept).pack(side="right")
        dialog.grab_set()

    def _now(self):
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def _feedback(self, text, error=False):
        self.status_message.set(text)
        self._update_flow_hint()
        if error:
            self.form_feedback.set(text)

    def _missing_flow_fields(self):
        return [label for key, label in REQUIRED_FLOW_FIELDS if not self.form_vars[key].get().strip()]

    def _required_flow_hint(self):
        missing = self._missing_flow_fields()
        if not missing:
            return "Ready to add"
        if len(missing) == 1:
            names = missing[0]
        elif len(missing) == 2:
            names = " and ".join(missing)
        else:
            names = ", ".join(missing[:-1]) + ", and " + missing[-1]
        return names + " required"

    def _update_flow_hint(self):
        self.save_button.configure(state="disabled" if self.editing_id or self._missing_flow_fields() else "normal")
        can_clear = self.editing_id is not None or self._flow_snapshot() != self._cleared_flow
        self.new_flow_button.configure(state="normal" if can_clear else "disabled")
        self.form_feedback.set("Edits save automatically" if self.editing_id else self._required_flow_hint())
        error = self._flow_input_error
        if error:
            field, value, message = error
            current = self.notes_text.get("1.0", "end-1c") if field == "notes" else self.form_vars[field].get()
            if current == value:
                self.form_feedback.set(message)
            else:
                self._flow_input_error = None

    def _flow_error(self, exc, *, focus=False):
        if isinstance(exc, FlowInputError):
            value = self.notes_text.get("1.0", "end-1c") if exc.field == "notes" else self.form_vars[exc.field].get()
            self._flow_input_error = (exc.field, value, str(exc)) if value.strip() else None
        self._feedback(str(exc), True)
        if focus and isinstance(exc, FlowInputError):
            widget = self.notes_text if exc.field == "notes" else self.form_widgets[exc.field]
            if isinstance(widget, FilterCombo):
                widget.focus_set(open_popup=False)
            else:
                widget.focus_set()

    def new_flow(self, focus=True, confirm=True, clear_selection=True):
        before = self._draft_state("flow") if hasattr(self, "view_history") and not self.editing_id else None
        if confirm:
            self._finish_existing("flow")
        if focus and self.current_view != "flows" and not self.show_view("flows"):
            return False
        self._loading = True
        try:
            self._flow_input_error = None
            self.ledger_editor.close(commit=False)
            self._restore_draft_row()
            self._close_notes_editor(commit=False)
            self._close_popups()
            self.editing_id = None
            self._flow_edit_base = None
            self._active_edit = None
            self._draft_redo = None
            defaults = {"date": self._now(), "from_account": "", "to_account": "", "amount": "", "units": "USD", "status": "Complete", "name": "", "category": "Uncategorized", "tags": ""}
            for key, value in defaults.items():
                self.form_vars[key].set(value)
            self.notes_text.delete("1.0", "end")
            self.form_title.configure(text="New Flow")
            self.save_button.configure(text="Add Flow", state="normal")
            self.form_widgets["status"].configure(values=STATUSES)
            self._cleared_flow = self._flow_snapshot()
            self._update_flow_hint()
            self._clean_flow = self._flow_snapshot()
            if clear_selection:
                self._set_flow_selection(None)
        finally:
            self._loading = False
        if confirm and before is not None:
            self.view_history.record("draft:flow", "Clear new flow", before=before)
        self._remember_draft("flow")
        if focus:
            self.form_widgets["date"].focus_set()
            self._begin_field("flow", "date")
        return True

    def _flow_data(self):
        data = {key: var.get().strip() for key, var in self.form_vars.items()}
        data["notes"] = self.notes_text.get("1.0", "end-1c")
        labels = (("date", "Date/Time"), ("name", "Name"), ("from_account", "From"),
                  ("to_account", "To"), ("amount", "Amount"), ("units", "Units"),
                  ("status", "Status"), ("category", "Category"), ("tags", "Tags"), ("notes", "Notes"))
        required = {key for key, label in REQUIRED_FLOW_FIELDS}
        for key, label in labels:
            if key in required and not data[key]:
                raise FlowInputError(key, self._required_flow_hint())
            if "\x00" in data[key]:
                raise FlowInputError(key, f"{label}: cannot contain a null character.")
            try:
                if key == "date":
                    data[key] = normalize_flow_date(data[key])
                elif key == "amount":
                    data[key] = quantity_text(evaluate_quantity(data[key]))
                elif key == "status" and data[key] not in STATUSES:
                    raise ValueError("choose Complete, Pending, Planned, or Canceled.")
            except ValueError as exc:
                raise FlowInputError(key, f"{label}: {exc}") from exc
            if key == "tags":
                try:
                    data[key] = [tag.strip() for tag in next(csv.reader([data[key]], skipinitialspace=True, strict=True)) if tag.strip()]
                except csv.Error as exc:
                    raise FlowInputError(key, "Tags: use commas; quote a tag containing a comma.") from exc
        if self.editing_id:
            data["flow_id"] = self.editing_id
        return data

    def _finish_existing(self, kind):
        """Save a valid completed field, retaining selection and showing errors inline."""
        if kind == "flow":
            self._queue_ledger_sort()
        if self._loading or self._committing or not self._draft_identity(kind):
            return True
        snapshot = self._flow_snapshot() if kind == "flow" else self._account_snapshot()
        if snapshot == getattr(self, "_clean_" + kind, snapshot):
            return True
        try:
            self._committing = True
            if kind == "flow":
                data = self._flow_data()
                changed = self._changed_form_fields("flow")
                def save_changed_flow():
                    current = self.repo.get_flow(self.editing_id)
                    if current is None:
                        raise ValueError("This flow was deleted on another device. Clear the form to continue.")
                    base = getattr(self, "_flow_edit_base", None) or current
                    self._check_edit_tokens("flow", changed, current)
                    for key in changed:
                        if current[key] != base[key] and current[key] != data[key]:
                            raise FlowInputError(key, f"{key.replace('_', ' ').title()}: changed on another device. Reselect the flow before editing this field.")
                    return self.repo.save_flow({**current, **{key: data[key] for key in changed}})

                result = self.history.perform("Edit flow", save_changed_flow)
                self._loading = True
                try:
                    for key in ("date", "from_account", "to_account", "name", "units", "category", "status"):
                        self.form_vars[key].set(result[key])
                    self.form_vars["amount"].set(format_quantity(result["amount"]).replace(",", ""))
                    self.form_vars["tags"].set(self._tags_text(result["tags"]))
                    if self.notes_text.get("1.0", "end-1c") != result["notes"]:
                        self.notes_text.delete("1.0", "end")
                        self.notes_text.insert("1.0", result["notes"])
                finally:
                    self._loading = False
                self._flow_edit_base = result
                self._flow_edit_tokens = self._record_edit_tokens("flow", result)
                self._clean_flow = self._flow_snapshot()
                self.form_feedback.set("Edits save automatically")
                message = "Updated: " + result["name"]
            else:
                raw = self.account_vars["opening"].get().strip()
                try:
                    amount = quantity_text(evaluate_quantity(raw)) if raw else None
                except ValueError as exc:
                    raise ValueError(f"Starting Balance: {exc}") from exc
                when = normalize_date(self._account_when())
                changed = self._changed_form_fields("account")
                base = getattr(self, "_account_edit_base", None)

                def save_changed_account():
                    account = self._account_record(self.account_editing)
                    if account is None:
                        raise ValueError("This account balance no longer exists.")
                    self._check_edit_tokens("account", changed, account)
                    if ("opening" in changed and base and
                            account["opening_amount"] not in (base["opening_amount"], amount)):
                        raise ValueError("Starting Balance changed on another device. Reselect the account before editing it.")
                    if ("date" in changed and base and account["opening_at"] not in (base["opening_at"], when)):
                        raise ValueError("Starting Date changed on another device. Reselect the account before editing it.")
                    return self.repo.save_account(account["name"], units=account["units"],
                        opening_amount=amount if "opening" in changed else account["opening_amount"],
                        opening_at=when if "date" in changed else account["opening_at"])

                result = self.history.perform("Edit account", save_changed_account)
                self._loading = True
                try:
                    if "opening" not in changed and base and result["opening_amount"] != base["opening_amount"]:
                        self.account_vars["opening"].set("" if result["opening_amount"] is None else format_quantity(result["opening_amount"]).replace(",", ""))
                    else:
                        try:
                            if raw:
                                parse_quantity(raw)
                        except ValueError:
                            self.account_vars["opening"].set(result["opening_amount"])
                    if "date" not in changed and base and result["opening_at"] != base["opening_at"]:
                        self.account_vars["date"].set(result["opening_at"])
                finally:
                    self._loading = False
                self._account_edit_base = result
                self._account_edit_tokens = self._record_edit_tokens("account", result)
                self._clean_account = self._account_snapshot()
                self.account_feedback.set("Edits save automatically | Blank starting balance = unknown")
                message = "Updated: " + result["name"]
            # A commit establishes a fresh undo boundary for continued typing.
            token = self._active_edit
            if token and token[0] == kind and token[2] == self._draft_identity(kind):
                self._active_edit = token[:3] + (self._field_value(kind, token[1]),)
                self._active_edit_history = self.history.undo_token
            self._draft_redo = None
            if kind == "flow":
                # Persist each field now, but do not move or destroy the row's
                # editor while Tab/click is transferring to its next field.
                self._ledger_sort_pending = result["flow_id"]
            self.refresh_all(preserve_ledger=kind == "flow")
            if kind == "flow":
                self._queue_ledger_sort()
            self.status_message.set(message)
            self._update_history_buttons()
            return True
        except (ValueError, sqlite3.Error) as exc:
            if kind == "flow":
                self._flow_error(exc)
            else:
                self.account_feedback.set(str(exc))
                self.status_message.set(str(exc))
            return False
        finally:
            self._committing = False

    def save_flow(self):
        """Add a new/repeated draft; existing rows save as fields are finished."""
        self._close_popups()
        if self.editing_id:
            return self._finish_existing("flow")
        try:
            result = self.history.perform("Add flow", lambda: self.repo.save_flow(self._flow_data()))
            self.new_flow(focus=False, confirm=False)
            self.refresh_all()
            if self.ledger.exists(result["flow_id"]):
                self.ledger.see(result["flow_id"])
            self.form_widgets["date"].focus_set()
            self._begin_field("flow", "date")
            self._feedback(f"Added: {result['name']} | {format_quantity(result['amount'])} {result['units']}")
            self._update_history_buttons()
            return True
        except (ValueError, sqlite3.Error) as exc:
            self._flow_error(exc, focus=True)
            return False

    def _selected(self):
        selection = self.ledger.selection()
        if not selection:
            self.status_message.set("Select a flow first.")
            return None
        return self.ledger_rows.get(self._active_tree_row(self.ledger, self._flow_selection))

    def _load_form(self, flow, repeat=False, *, selection=None):
        if not self.show_view("flows"):
            return
        if selection is None:
            selected = self.ledger.selection()
            selection = selected if flow["flow_id"] in selected else (flow["flow_id"],)
        self.new_flow(focus=False, confirm=False, clear_selection=repeat)
        self._loading = True
        try:
            self.editing_id = None if repeat else flow["flow_id"]
            self._flow_edit_base = None if repeat else dict(flow)
            self._flow_edit_tokens = {} if repeat else self._record_edit_tokens("flow", flow)
            for key in ("date", "from_account", "to_account", "name", "units", "category", "status"):
                self.form_vars[key].set(flow[key])
            self.form_vars["amount"].set(format_quantity(flow["amount"]).replace(",", ""))
            tag_stream = io.StringIO()
            csv.writer(tag_stream, lineterminator="").writerow(flow.get("tags", []))
            self.form_vars["tags"].set(tag_stream.getvalue())
            self.notes_text.insert("1.0", flow.get("notes", ""))
            self.form_title.configure(text="Repeat Flow" if repeat else "Edit Flow")
            self.save_button.configure(state="normal" if repeat else "disabled")
            self._update_flow_hint()
            self._clean_flow = self._flow_snapshot()
            if not repeat:
                self._set_flow_selection(flow["flow_id"], selection=selection)
        finally:
            self._loading = False
        self._remember_draft("flow")
        self._active_edit = None
        self._close_popups()
        self._begin_focused_field()

    def _select_flow(self, event=None):
        if self._loading or self._committing:
            return
        selection = self.ledger.selection()
        selected = self._active_tree_row(self.ledger, self._flow_selection)
        if selected == self._flow_selection:
            self._flow_selected_ids = selection
            return
        before = self._unadded_draft("flow")
        old = self._flow_selection
        if not self._finish_existing("flow"):
            self._set_flow_selection(old, selection=self._flow_selected_ids)
            return
        self.ledger_editor.close(commit=False)
        self._set_flow_selection(selected, selection=selection)
        flow = self.repo.get_flow(selected) if selected else None
        if flow:
            self._load_form(flow, selection=selection)
        else:
            self.new_flow(focus=False, confirm=False)
        self._record_discarded_draft("flow", before)

    def repeat_selected(self):
        selected = self.ledger.selection()
        if not selected or not self._finish_existing("flow"):
            return
        flow = self.repo.get_flow(selected[0])
        if flow:
            before = self._draft_state("flow")
            self._load_form(flow, repeat=True)
            self.view_history.record("draft:flow", "Repeat flow", before=before)

    def copy_selected(self, event=None):
        selected = self.ledger.selection()
        if not selected:
            self.status_message.set("Select a flow first.")
            return "break"
        if not self._finish_existing("flow"):
            return "break"
        flows = [flow for fid in selected if (flow := self.repo.get_flow(fid)) is not None]
        if flows:
            self.clipboard_clear()
            self.clipboard_append(json.dumps(flows[0] if len(flows) == 1 else flows, ensure_ascii=False))
            self.status_message.set("Flow copied" if len(flows) == 1 else f"{len(flows)} flows copied")
        return "break"

    def paste_flow(self, event=None):
        """Save selected clipboard rows under fresh IDs as one undoable action."""
        try:
            data = json.loads(self.clipboard_get())
            fields = {"date", "name", "from_account", "to_account", "amount", "units",
                      "status", "category", "tags", "notes"}
            records = data if isinstance(data, list) else [data]
            if not records or any(not isinstance(row, dict) or set(row) not in (fields, fields | {"flow_id"})
                                  for row in records):
                raise ValueError("Clipboard must contain complete flow rows.")
            sources = [row.get("flow_id") if isinstance(row.get("flow_id"), str) else None
                       for row in records]
            records = [{key: value for key, value in row.items() if key != "flow_id"} for row in records]
            if not self._finish_existing("flow"):
                return "break"
            def insert():
                with self.repo.atomic():
                    return [self.repo.save_flow(row) for row in records]
            results = self.history.perform("Paste flow" if len(records) == 1 else "Paste flows", insert)
            self._place_pasted_rows(sources, results)
            self.new_flow(focus=False, confirm=False)
            self.refresh_all()
            selection = tuple(row["flow_id"] for row in results if self.ledger.exists(row["flow_id"]))
            result = next((row for row in reversed(results) if row["flow_id"] in selection), results[-1])
            self._load_form(result, selection=selection)
            message = "Flow pasted" if len(results) == 1 else f"{len(results)} flows pasted"
            if selection:
                self.ledger.see(result["flow_id"])
                self.status_message.set(message if len(selection) == len(results)
                                        else message + " | Some hidden by current filters")
            else:
                self.status_message.set(message + " | Hidden by current filters")
            self._update_history_buttons()
        except (tk.TclError, json.JSONDecodeError):
            self._feedback("Clipboard must contain complete flow rows.", True)
        except (ValueError, sqlite3.Error) as exc:
            self._feedback(str(exc), True)
        return "break"

    def _place_pasted_rows(self, sources, results):
        """Keep identical-key copies next to their sources without stored fields."""
        preceding = {}
        for source, result in zip(sources, results):
            fid = result["flow_id"]
            original = self.repo.get_flow(source) if source else None
            same_key = original and self._ledger_sort_key(original) == self._ledger_sort_key(result)
            after = preceding.get(source, source)
            if same_key and after in self._ledger_order:
                self._ledger_order.insert(self._ledger_order.index(after) + 1, fid)
                preceding[source] = fid
            else:
                self._ledger_order.append(fid)

    def delete_selected(self, event=None):
        """Remove selected saved rows together; undo restores every record."""
        selected = self.ledger.selection()
        if not selected:
            self.status_message.set("Select a flow first.")
            return "break"
        self.ledger_editor.close(commit=False)
        self._committing = True
        try:
            def remove():
                with self.repo.atomic():
                    for fid in selected:
                        if self._sync_enabled() and self.repo.get_flow(fid) != self.ledger_rows.get(fid):
                            raise ValueError("A selected flow changed. Review the updated rows before deleting them.")
                        self.repo.delete_flow(fid)
            self.history.perform("Delete flow" if len(selected) == 1 else "Delete flows", remove)
            self.new_flow(focus=False, confirm=False)
            self.refresh_all()
            self._update_history_buttons()
            self.status_message.set("Flow deleted | Ctrl+Z to undo" if len(selected) == 1
                                    else f"{len(selected)} flows deleted | Ctrl+Z to undo")
        except (ValueError, sqlite3.Error) as exc:
            self._feedback(str(exc), True)
        finally:
            self._committing = False
        return "break"

    def sort_ledger(self, key):
        before = self._ledger_sort_state()
        self.sort_reverse = not self.sort_reverse if self.sort_column == key else False
        self.sort_column = key
        self.refresh_ledger()
        if hasattr(self, "view_history"):
            self.view_history.record("sort", "Sort ledger", before=before)

    def _ledger_sort_state(self):
        return self.sort_column, self.sort_reverse, tuple(self._ledger_order)

    @staticmethod
    def _flow_row_values(flow):
        return (flow["date"], flow["name"], flow["from_account"], flow["to_account"],
                format_display(flow["amount"], flow["units"]), flow["units"], flow["status"],
                flow["category"], ", ".join(flow["tags"]),
                flow["notes"].replace("\n", " | "))

    def _ledger_sort_key(self, flow):
        """Use the chosen heading first, then the standard field tie-breakers."""
        values = flow_sort_key(flow)
        if self.sort_column in FLOW_SORT_FIELDS:
            index = FLOW_SORT_FIELDS.index(self.sort_column)
            return (values[index], *values[:index], *values[index + 1:])
        primary = flow.get(self.sort_column, "")
        if isinstance(primary, str):
            primary = primary.casefold()
        elif isinstance(primary, list):
            primary = tuple(value.casefold() for value in primary)
        return (primary, *values)

    def _restore_draft_row(self):
        """Put the saved row back when its shared draft is discarded."""
        flow = self.ledger_rows.get(self.editing_id)
        if flow and self.ledger.exists(self.editing_id):
            stripe = self.ledger.item(self.editing_id, "tags")[0]
            self.ledger.item(self.editing_id, values=self._flow_row_values(flow),
                             tags=(stripe, flow["status"]))

    def _sync_flow_draft(self, *args):
        """Render the selected form draft without changing stored flow data."""
        if self._loading:
            return
        self._update_flow_hint()
        self._record_draft("flow", args)
        self._update_history_buttons()
        row = self.editing_id
        if not row or not self.ledger.exists(row):
            return
        values = self.form_vars
        amount = values["amount"].get()
        try:
            amount = format_display(parse_quantity(amount), values["units"].get())
        except ValueError:
            pass  # Show incomplete input exactly; Save supplies validation.
        notes = self.notes_text.get("1.0", "end-1c")
        displayed = (values["date"].get(), values["name"].get(), values["from_account"].get(),
            values["to_account"].get(), amount, values["units"].get(), values["status"].get(),
            values["category"].get(),
            values["tags"].get(), notes.replace("\n", " | "))
        stripe = self.ledger.item(row, "tags")[0]
        self.ledger.item(row, values=displayed, tags=(stripe, values["status"].get()))

    def _flow_notes_changed(self, event=None):
        if self.notes_text.edit_modified():
            self.notes_text.edit_modified(False)
            self._sync_flow_draft()

    def _queue_ledger_sort(self, *, finish_row=False):
        """Wait for focus to reach the next field before deciding the row is done."""
        if finish_row and self._ledger_sort_after is not None:
            self.after_cancel(self._ledger_sort_after)
            self._ledger_sort_after = None
        if self._ledger_sort_pending and self._ledger_sort_after is None:
            self._ledger_sort_after = self.after_idle(
                lambda: self._finish_ledger_sort(finish_row=finish_row))

    def _flow_field_has_focus(self):
        focused = str(self.tk.call("focus"))
        widgets = [self.flow_date_picker, *self.form_widgets.values(), self.notes_text,
                   self.ledger_editor.widget, getattr(self, "notes_dialog", None)]
        for widget in widgets:
            if widget is None:
                continue
            if focused == str(widget) or focused.startswith(str(widget) + "."):
                return True
            popup = getattr(widget, "popup", None)
            if popup is not None and (not focused or focused == str(popup)
                                      or focused.startswith(str(popup) + ".")):
                return True
        return False

    def _finish_ledger_sort(self, *, finish_row=False):
        self._ledger_sort_after = None
        row = self._ledger_sort_pending
        if not row or self.ledger_editor.widget is not None:
            # A fast double-click may already have opened the next row before
            # this idle callback runs. Its editor must remain usable too.
            return
        if row == self.editing_id and self.current_view == "flows":
            if self._flow_snapshot() != self._clean_flow:
                return  # Still editing this row, or correcting invalid input.
            if not finish_row and (self._flow_field_has_focus() or
                    (str(self.tk.call("focus")) == str(self.ledger) and self.ledger.focus() == row)):
                return  # A first click on this row may be starting a double-click.
        self.refresh_ledger()

    def refresh_ledger(self, *, preserve_edit=False):
        if not hasattr(self, "ledger"):
            return
        if not preserve_edit and not self.ledger_editor.close(commit=not self._committing):
            return
        pending = self._ledger_sort_pending
        if not preserve_edit:
            self._ledger_sort_pending = None
            if self._ledger_sort_after is not None:
                self.after_cancel(self._ledger_sort_after)
                self._ledger_sort_after = None
        self.ledger_tooltip.hide()
        selection = self.ledger.selection()
        active = self._active_tree_row(self.ledger, self._flow_selection)
        query = self.search_var.get().strip().casefold()
        try:
            query_quantity = parse_quantity(query)
        except ValueError:
            query_quantity = None
        from_accounts = {value.casefold() for value in self.ledger_filters["From"].get()}
        to_accounts = {value.casefold() for value in self.ledger_filters["To"].get()}
        categories = {value.casefold() for value in self.ledger_filters["Category"].get()}
        tags = {value.casefold() for value in self.ledger_filters["Tag"].get()}
        statuses = set(self.ledger_filters["Status"].get())
        units = set(self.ledger_filters["Units"].get())
        try:
            start_text = normalize_flow_date(self.filter_start.get()) if self.filter_start.get().strip() else ""
            end_text = normalize_flow_date(self.filter_end.get()) if self.filter_end.get().strip() else ""
            date_start = normalize_date(start_text) if start_text else None
            date_end = normalize_date(end_text) if end_text else None
            if date_end and len(end_text) == 10:
                date_end = date_end[:11] + "23:59:59"
            if date_start and date_end and date_end < date_start:
                raise ValueError("Filter end must be on or after its start.")
        except ValueError as exc:
            self.status_message.set(str(exc))
            return
        flows = self.repo.list_flows()
        known = set(self._ledger_order)
        self._ledger_order.extend(flow["flow_id"] for flow in flows if flow["flow_id"] not in known)
        order = {fid: index for index, fid in enumerate(self._ledger_order)}
        def matches(flow):
            haystack = " ".join(str(flow.get(key, "")) for key in ("date", "name", "from_account", "to_account", "category", "tags", "notes", "amount", "units")).casefold()
            haystack += " " + format_quantity(flow["amount"]) + " " + format_quantity(flow["amount"]).replace(",", "")
            shown = format_display(flow["amount"], flow["units"])
            haystack += " " + shown + " " + shown.replace(",", "")
            return ((query in haystack or (query_quantity is not None and query_quantity == parse_quantity(flow["amount"])))
                    and (not from_accounts or flow["from_account"].casefold() in from_accounts)
                    and (not to_accounts or flow["to_account"].casefold() in to_accounts)
                    and (not units or flow["units"] in units)
                    and (not categories or flow["category"].casefold() in categories)
                    and (not tags or tags.intersection(value.casefold() for value in flow["tags"]))
                    and (not date_start or normalize_date(flow["date"]) >= date_start)
                    and (not date_end or normalize_date(flow["date"]) <= date_end)
                    and (not statuses or flow["status"] in statuses))
        if preserve_edit:
            # Refresh values and tooltip data in place. Apply sort/filter
            # changes on row exit, so even a newly filtered-out row can finish.
            saved = {flow["flow_id"]: flow for flow in flows}
            visible = self.ledger.get_children()
            flows = [saved[fid] for fid in visible if fid in saved]
            flows.extend(flow for fid, flow in saved.items() if fid not in visible and matches(flow))
            for fid in visible:
                if fid not in saved:
                    self.ledger.delete(fid)
        else:
            flows.sort(key=lambda flow: order[flow["flow_id"]])
            sort_rows(flows, self._ledger_sort_key, self.sort_reverse)
            live = {flow["flow_id"] for flow in flows}
            reordered = iter(flow["flow_id"] for flow in flows)
            # Retain deleted IDs' slots for undo, while each new sort preserves
            # the existing visible order among equal keys.
            self._ledger_order = [next(reordered) if fid in live else fid for fid in self._ledger_order]
            flows = [flow for flow in flows if matches(flow)]
            self.ledger.delete(*self.ledger.get_children())
        self.ledger_rows = {}
        for index, flow in enumerate(flows):
            fid = flow["flow_id"]
            self.ledger_rows[fid] = flow
            values = self._flow_row_values(flow)
            tags = ("odd" if index % 2 else "even", flow["status"])
            if preserve_edit and self.ledger.exists(fid):
                self.ledger.item(fid, values=values, tags=tags)
            else:
                self.ledger.insert("", "end", iid=fid, values=values, tags=tags)
        selected = [fid for fid in selection if fid in self.ledger_rows]
        active = active if active in selected else selected[0] if selected else None
        if not preserve_edit:
            self._set_flow_selection(active, selection=selected)
            if active:
                self.ledger.see(active)
            elif pending and pending == self.editing_id and pending not in self.ledger_rows:
                self.status_message.set("Updated flow | Hidden by current filters")
        self._sync_flow_draft()
        self.metric_vars[2].set(str(len(flows)))
        self.report_rows = [flow for flow in flows if flow["status"] != "Canceled"]
        for index, status in enumerate(("Complete", "Pending")):
            self.metric_vars[index].set(str(sum(f["status"] == status for f in self.report_rows)))
        if self.current_view == "experimental" and hasattr(self, "experimental"):
            self.experimental.refresh()

    def _accept_suggestion(self, field, widget=None, record_kind="flow"):
        """Accept the current input; reusable choices come only from saved flows."""
        self._finish_existing(record_kind)

    def refresh_suggestions(self):
        """Refresh entry choices from current saved flows."""
        accounts = self.repo.list_accounts(referenced_only=True)
        names = list(dict.fromkeys(account["name"] for account in accounts))
        # Most-used values remain first; both directions still accept every name.
        flows = self.repo.list_flows()
        counts = {name: 0 for name in names}
        for flow in flows:
            for key in ("from_account", "to_account"):
                if flow[key] in counts:
                    counts[flow[key]] += 1
        names.sort(key=lambda name: (-counts[name], name.casefold()))
        for key in ("from_account", "to_account"):
            self.form_widgets[key].set_values(names)
        categories = list(dict.fromkeys(["Uncategorized", *self.repo.list_categories(referenced_only=True)]))
        for key, values in [("category", categories), ("tags", self.repo.list_tags(referenced_only=True)), ("name", self.repo.list_names()), ("units", self.repo.list_units(referenced_only=True))]:
            self.form_widgets[key].set_values(values)
        self.account_widgets["units"].set_values(self.repo.list_units(referenced_only=True))
        self.ledger_editor.refresh_suggestions()

    def _refresh_filter_values(self, key):
        flows = self.repo.list_flows()
        fields = {"From": "from_account", "To": "to_account", "Category": "category",
                  "Units": "units", "Status": "status"}
        values = {tag for flow in flows for tag in flow["tags"]} if key == "Tag" else {
            flow[fields[key]] for flow in flows}
        ordered = [status for status in STATUSES if status in values] if key == "Status" else sorted(
            values, key=None if key == "Units" else str.casefold)
        if self.ledger_filters[key].set_values(ordered):
            self._ledger_filter_changed(key)

    def refresh_all(self, *, preserve_ledger=False, preserve_accounts=False):
        self.refresh_suggestions()
        flows = self.repo.list_flows()
        pruned = []
        for key, field in (("From", "from_account"), ("To", "to_account")):
            if self.ledger_filters[key].set_values(sorted({flow[field] for flow in flows}, key=str.casefold)):
                pruned.append(key)
        for key, values in (("Category", self.repo.list_categories(referenced_only=True)),
                            ("Tag", self.repo.list_tags(referenced_only=True)),
                            ("Units", sorted({flow["units"] for flow in flows})),
                            ("Status", [status for status in STATUSES if any(flow["status"] == status for flow in flows)])):
            if self.ledger_filters[key].set_values(values):
                pruned.append(key)
        if hasattr(self, "view_history"):
            for key in pruned:
                self.view_history.remember("filter:" + key)
            if pruned:
                self.view_history.remember("ledger_filters")
        self.refresh_ledger(preserve_edit=preserve_ledger)
        self.refresh_accounts(preserve_edit=preserve_accounts)
        self.refresh_chart_accounts()
        if hasattr(self, "db_path_label"):
            self.db_path_label.configure(text=file_location(self.repo.path))
        if self.current_view == "charts":
            if self._chart_auto_dates:
                self._fit_chart_dates()
            self.draw_chart()

    def _build_experimental(self):
        self.experimental = ExperimentalView(self.views["experimental"], self.repo,
            get_flows=lambda: list(self.ledger_rows.values()),
            on_select_flow=self._open_experimental_flow,
            on_view_change=self._experimental_view_changed,
            on_save_positions=self._save_experimental_positions)
        self.experimental.pack(fill="both", expand=True)

    def _experimental_view_changed(self, before, label):
        if hasattr(self, "view_history"):
            if self._sync_enabled():
                if label.startswith("Move "):
                    self.view_history.remember("experimental")
                    self._update_history_buttons()
                    return
                before = {key: value for key, value in before.items() if key != "positions"}
            self.view_history.record("experimental", label, before=before)
            self._update_history_buttons()

    def _sync_enabled(self):
        sync = getattr(self.repo, "sync", None)
        return sync is not None and sync.tracking

    def _save_experimental_positions(self, save):
        if self._sync_enabled():
            result = self.history.perform("Move account in flow map", save)
            self._update_history_buttons()
            return result
        return save()

    def _open_experimental_flow(self, flow_id):
        if not self.show_view("flows") or not self.ledger.exists(flow_id):
            return
        flow = self.repo.get_flow(flow_id)
        if flow:
            self._load_form(flow)
            self.ledger.see(flow_id)
            self.ledger.focus_force()

    def _build_accounts(self):
        page = self.views["accounts"]
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        editor = self._card(page)
        self.account_editor = editor
        editor.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        editor.columnconfigure(0, weight=1)
        header = ttk.Frame(editor, style="Card.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self.account_title = ttk.Label(header, text="New Account", style="Section.TLabel")
        self.account_title.pack(side="left")
        self.account_feedback = tk.StringVar(self, "Blank starting balance = unknown")
        ttk.Label(header, textvariable=self.account_feedback, style="CardMuted.TLabel", width=1).pack(side="left", fill="x", expand=True, padx=18)
        self.account_save_button = ttk.Button(header, text="Add Account", style="Primary.TButton", command=self.save_account)
        self.account_save_button.pack(side="right")
        self.account_new_button = ttk.Button(header, text="New Account", style="Small.TButton", command=self.new_account)
        self.account_new_button.pack(side="right")
        ttk.Button(header, text="JSON record", style="Small.TButton", command=self.show_account_json).pack(side="right", padx=8)
        form = ttk.Frame(editor, style="Card.TFrame")
        form.grid(row=1, column=0, sticky="ew")
        self.account_vars = {key: tk.StringVar(self) for key in ("name", "units", "opening", "date")}
        self.account_vars["units"].set("USD")
        self.account_vars["date"].set("2026-10-01")
        self.account_widgets = {}
        cells = []
        for key, label in (("name", "Account Name"), ("units", "Units"), ("opening", "Starting Balance"), ("date", "Starting Date/Time")):
            cell, heading, widget = self._entry_cell(form, label, self.account_vars[key], "suggest" if key == "units" else "entry")
            self.account_widgets[key] = widget
            cells.append(cell)
            if key == "name":
                self.account_name_entry = widget
            elif key == "units":
                widget.on_open = self.refresh_suggestions
                widget.on_accept = lambda w=widget: self._accept_suggestion("units", w, "account")
            elif key == "opening":
                widget.bind("<FocusIn>", self._starting_balance_focus, add="+")
        self.account_cells = cells
        self._reflow_cells(form, cells, [35, 15, 25, 25], threshold=700)
        card = self._card(page)
        card.grid(row=1, column=0, sticky="nsew")
        card.columnconfigure(0, weight=1)
        card.rowconfigure(1, weight=1)
        top = ttk.Frame(card, style="Card.TFrame")
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        ttk.Label(top, text="Accounts", style="Section.TLabel").pack(side="left")
        self.account_summary = tk.StringVar(self)
        ttk.Label(top, textvariable=self.account_summary, style="CardMuted.TLabel").pack(side="left", padx=14)
        self._account_as_of_live = True
        self._setting_account_as_of = False
        self.account_as_of = tk.StringVar(self, self._now())
        self._account_as_of_display = self.account_as_of.get()
        self._account_as_of_pending = None
        self.account_as_of_picker = CalendarEntry(top, variable=self.account_as_of,
            width=28, on_select=self._apply_account_as_of, style="Card.TFrame")
        self.account_as_of_picker.pack(side="right")
        ttk.Label(top, text="As of", style="CardMuted.TLabel").pack(side="right", padx=(8, 6))
        self.account_as_of_picker.entry.bind("<Return>", self._apply_account_as_of)
        self.account_as_of_picker.entry.bind("<FocusOut>", self._apply_account_as_of, add="+")
        specs = [("name", "Account", 24), ("units", "Units", 10), ("balance", "Starting Balance", 18), ("anchor", "Starting Date", 18),
                 ("confirmed", "Confirmed", 18), ("pending", "Including Pending", 18)]
        self.accounts_tree = ttk.Treeview(card, columns=[s[0] for s in specs], show="headings", selectmode="extended")
        for key, label, weight in specs:
            self.accounts_tree.heading(key, text=label, anchor="e" if key in {"balance", "confirmed", "pending"} else "w",
                                       command=lambda k=key: self.sort_accounts(k))
            self.accounts_tree.column(key, width=80, minwidth=20, stretch=False, anchor="e" if key in {"balance", "confirmed", "pending"} else "w")
        self._fit_columns(self.accounts_tree, {k: w for k, label, w in specs})
        self.accounts_tree.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(card, command=self._accounts_yview)
        scroll.grid(row=1, column=1, sticky="ns")
        def accounts_scrolled(*args):
            scroll.set(*args)
            self.account_cell_editor.queue_position()
        self.accounts_tree.configure(yscrollcommand=accounts_scrolled)
        self.accounts_tree.tag_configure("odd", background="#f6f9f6")
        self.accounts_tree.bind("<<TreeviewSelect>>", self._select_account)
        self.accounts_tree.bind("<Triple-1>", self._repeat_row_click)
        self.account_cell_editor = AccountEditor(self, font=FONT, background=CARD, foreground=INK)
        self.account_column_drag = ColumnDrag(self.accounts_tree,
            prepare=lambda: self._prepare_column_move("account"),
            changed=lambda before: self._columns_moved("accounts", before),
            resized=lambda before: self._columns_resized("accounts", before),
            click=self.sort_accounts)
        self.account_rows = {}
        self.account_tooltip = TreeTooltip(self.accounts_tree, lambda row: "Starting balance immediately before " + self._account_record(row)["opening_at"] if self._account_record(row) else None)
        enable_multi_selection(self.accounts_tree)
        self.account_as_of_error = tk.StringVar(self)
        self.account_as_of_error_label = ttk.Label(card, textvariable=self.account_as_of_error,
            style="CardMuted.TLabel", foreground="#9b3434", wraplength=900)
        self.account_as_of_error_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.account_as_of_error_label.grid_remove()
        ttk.Label(card, text="Click a row | Double-click Starting Balance or Starting Date | Changes save automatically", style="CardMuted.TLabel").grid(row=3, column=0, columnspan=2, sticky="w", pady=(12, 0))

    def _account_as_of_changed(self, *args):
        if self._setting_account_as_of or self._loading or self._committing or self.view_history.depth:
            return
        value = self.account_as_of.get().strip()
        self._account_as_of_live = not value or value.casefold() == "now"
        if self._account_as_of_pending is not None:
            self.after_cancel(self._account_as_of_pending)
        self._account_as_of_pending = self.after(140, self._apply_account_as_of)

    def _apply_account_as_of(self, event=None):
        if self._account_as_of_pending is not None:
            self.after_cancel(self._account_as_of_pending)
            self._account_as_of_pending = None
        value = self.account_as_of.get().strip()
        if (not value or value.casefold() == "now") and (
                event is not None or self.focus_get() is not self.account_as_of_picker.entry):
            # Resolve shorthand when committed, without rewriting an active
            # entry while the user is clearing or typing it.
            with self.view_history.suspended():
                self.account_as_of.set(self._now())
                self._account_as_of_display = self.account_as_of.get()
        self.refresh_accounts()
        if hasattr(self, "view_history"):
            self.view_history.record("account_as_of", "Accounts As of", merge="typing")
        if event is not None and event.type == tk.EventType.KeyPress:
            return "break"

    def _put_account_as_of(self, state):
        value, self._account_as_of_live = state
        if self._account_as_of_pending is not None:
            self.after_cancel(self._account_as_of_pending)
            self._account_as_of_pending = None
        self.account_as_of.set(value)
        self._account_as_of_display = value
        self.refresh_accounts()

    def _account_balance_time(self):
        value = self.account_as_of.get().strip()
        if self._account_as_of_live:
            at = self._now()
            if self.focus_get() is not self.account_as_of_picker.entry or value == self._account_as_of_display:
                self._setting_account_as_of = True
                try:
                    self.account_as_of.set(at)
                    self._account_as_of_display = at
                finally:
                    self._setting_account_as_of = False
            return at
        return self._now() if not value or value.casefold() == "now" else normalize_date(value)

    def _starting_balance_focus(self, event):
        # Mouse entry bindings place the caret after FocusIn; wait until they
        # finish. Later clicks in the already-focused field can place it freely.
        widget = event.widget
        def move_to_end():
            if widget.winfo_exists() and self.focus_get() is widget:
                widget.icursor("end")
                widget.xview_moveto(1)
        widget.after_idle(move_to_end)

    def _accounts_yview(self, *args):
        if self.account_cell_editor.close():
            self.accounts_tree.yview(*args)

    @staticmethod
    def _account_key(account):
        """A widget key for one named account/resource pair, never stored data."""
        return json.dumps([account["name"], account["units"]], ensure_ascii=False)

    def _account_record(self, key):
        if not key:
            return None
        try:
            name, units = json.loads(key)
        except (ValueError, TypeError):
            return None
        return self.repo.get_account(name, units)

    def _restore_account_draft_row(self):
        name = self.account_editing
        if not name or not self.accounts_tree.exists(name):
            return
        account = self._account_record(name)
        if account:
            opening = account["opening_amount"]
            self.accounts_tree.set(name, "balance", "Unknown" if opening is None else format_display(opening, account["units"]))
            self.accounts_tree.set(name, "anchor", account["opening_at"][:10])

    def _sync_account_draft(self, *args):
        """Preview only starting values; calculated balances remain saved values."""
        if self._loading:
            return
        self._record_draft("account", args)
        self._update_history_buttons()
        name = self.account_editing
        if not name or not self.accounts_tree.exists(name):
            return
        raw = self.account_vars["opening"].get().strip()
        try:
            opening = format_display(parse_quantity(raw, allow_negative=True), self.account_vars["units"].get()) if raw else "Unknown"
        except ValueError:
            opening = raw  # Keep mistakes visible without writing a record.
        self.accounts_tree.set(name, "balance", opening)
        self.accounts_tree.set(name, "anchor", self.account_vars["date"].get()[:10])

    def sort_accounts(self, key):
        if not self._finish_existing("account") or not self.account_cell_editor.close():
            return
        self.account_sort_reverse = (not self.account_sort_reverse
                                     if self.account_sort_column == key else False)
        self.account_sort_column = key
        self.refresh_accounts()
        if hasattr(self, "view_history"):
            self.view_history.record("account_sort", "Sort accounts")

    @staticmethod
    def _sorted_account_rows(rows, column, reverse):
        """Sort numeric balances by value and leave unknown balances last."""
        if column in {"balance", "confirmed", "pending"}:
            index = {"balance": 1, "confirmed": 2, "pending": 3}[column]
            known = [row for row in rows if row[index] is not None]
            unknown = [row for row in rows if row[index] is None]
            known.sort(key=lambda row: parse_quantity(row[index], allow_negative=True),
                       reverse=reverse)
            return known + unknown
        if column == "anchor":
            return sorted(rows, key=lambda row: row[0]["opening_at"], reverse=reverse)
        if column in {"name", "units"}:
            return sorted(rows, key=lambda row: row[0][column].casefold(), reverse=reverse)
        return rows

    def refresh_accounts(self, *, preserve_edit=False):
        if not hasattr(self, "accounts_tree"):
            return
        if not preserve_edit and not self.account_cell_editor.close(commit=not self._committing):
            return
        try:
            at = self._account_balance_time()
        except ValueError as exc:
            self.account_as_of_error.set(f"As of: {exc}")
            self.account_as_of_error_label.grid()
            for row in self.accounts_tree.get_children():
                self.accounts_tree.set(row, "confirmed", "")
                self.accounts_tree.set(row, "pending", "")
            return
        self.account_as_of_error.set("")
        self.account_as_of_error_label.grid_remove()
        self.account_tooltip.hide()
        selection = self.accounts_tree.selection()
        selected = self._active_tree_row(self.accounts_tree, self._account_selection)
        if not preserve_edit:
            self.accounts_tree.delete(*self.accounts_tree.get_children())
        self.account_rows = {}
        accounts = self.repo.list_accounts(referenced_only=True)
        flows = self.repo.list_flows()
        def quantity(value, units):
            return "Unknown" if value is None else format_display(value, units)
        rows = [(account, account["opening_amount"],
                 ledger_balance_at(account, flows, at, ("Complete",)),
                 ledger_balance_at(account, flows, at, ("Complete", "Pending")))
                for account in accounts]
        if self.account_sort_column is not None:
            rows = self._sorted_account_rows(rows, self.account_sort_column,
                                             self.account_sort_reverse)
        for index, (account, opening, confirmed, pending) in enumerate(rows):
            key = self._account_key(account)
            self.account_rows[key] = account
            values = (account["name"], account["units"], quantity(opening, account["units"]), account["opening_at"][:10], quantity(confirmed, account["units"]), quantity(pending, account["units"]))
            tags = ("odd" if index % 2 else "even",)
            if preserve_edit and self.accounts_tree.exists(key):
                self.accounts_tree.item(key, values=values, tags=tags)
            else:
                self.accounts_tree.insert("", "end", iid=key, values=values, tags=tags)
        if preserve_edit:
            for key in self.accounts_tree.get_children():
                if key not in self.account_rows and key != self.account_editing:
                    self.accounts_tree.delete(key)
        if self.account_editing and not self.accounts_tree.exists(self.account_editing):
            self.new_account(focus=False, confirm=False)
            selection = tuple(key for key in selection if self.accounts_tree.exists(key))
            if selection:
                self._load_account(self._account_record(selection[0]), selection=selection)
        else:
            self._set_account_selection(selected, selection=selection)
            self._sync_account_draft()
        self.account_summary.set(f"{len({a['name'] for a in accounts})} accounts | {len(accounts)} balances")

    def _select_account(self, event=None):
        if self._loading or self._committing:
            return
        selection = self.accounts_tree.selection()
        name = self._active_tree_row(self.accounts_tree, self._account_selection)
        if name == self._account_selection:
            self._account_selected_ids = selection
            return
        before = self._unadded_draft("account")
        if not self._finish_existing("account"):
            self._set_account_selection(self._account_selection, selection=self._account_selected_ids)
            return
        self.account_cell_editor.close(commit=False)
        self._restore_account_draft_row()
        self._close_popups()
        account = self._account_record(name)
        if account:
            self._load_account(account, selection=selection)
        else:
            self.new_account(focus=False, confirm=False)
        self._record_discarded_draft("account", before)

    def _load_account(self, account, *, selection=None):
        self._loading = True
        try:
            name = account["name"]
            key = self._account_key(account)
            if selection is None:
                selected = self.accounts_tree.selection()
                selection = selected if key in selected else (key,)
            self._set_account_selection(key, selection=selection)
            self.account_editing = key
            self._account_edit_base = dict(account)
            self._account_edit_tokens = self._record_edit_tokens("account", account)
            self.account_vars["name"].set(name)
            self.account_vars["units"].set(account["units"])
            self.account_name_entry.configure(state="disabled")
            self.account_widgets["units"].entry.configure(state="disabled")
            self.account_widgets["units"].arrow.configure(state="disabled")
            self.account_vars["opening"].set("" if account["opening_amount"] is None else format_quantity(account["opening_amount"]).replace(",", ""))
            self.account_vars["date"].set(account["opening_at"])
            self.account_title.configure(text="Edit Account")
            self.account_save_button.configure(state="disabled")
            self.account_feedback.set("Edits save automatically | Blank starting balance = unknown")
            self._clean_account = self._account_snapshot()
            self._active_edit = None
            self._draft_redo = None
        finally:
            self._loading = False
        self._remember_draft("account")
        self._begin_focused_field()

    def new_account(self, focus=True, confirm=True):
        before = self._draft_state("account") if hasattr(self, "view_history") and not self.account_editing else None
        if confirm and not self._finish_existing("account"):
            return False
        self._loading = True
        try:
            self.account_cell_editor.close(commit=False)
            self._restore_account_draft_row()
            self._close_popups()
            self.account_editing = None
            self._account_edit_base = None
            self._active_edit = None
            self._draft_redo = None
            self.account_name_entry.configure(state="normal")
            self.account_widgets["units"].entry.configure(state="normal")
            self.account_widgets["units"].arrow.configure(state="normal")
            for key, value in {"name": "", "units": "USD", "opening": "", "date": "2026-10-01"}.items():
                self.account_vars[key].set(value)
            self.account_title.configure(text="New Account")
            self.account_save_button.configure(state="normal")
            self.account_feedback.set("Blank starting balance = unknown")
            self._clean_account = self._account_snapshot()
            self._set_account_selection(None)
        finally:
            self._loading = False
        if confirm and before is not None:
            self.view_history.record("draft:account", "Clear new account", before=before)
        self._remember_draft("account")
        if focus:
            self.account_name_entry.focus_set()
            self._begin_field("account", "name")
        return True

    def save_account(self):
        if self.account_editing:
            return self._finish_existing("account")
        self._close_popups()
        try:
            raw = self.account_vars["opening"].get().strip()
            try:
                amount = quantity_text(evaluate_quantity(raw)) if raw else None
            except ValueError as exc:
                raise ValueError(f"Starting Balance: {exc}") from exc
            at = normalize_date(self._account_when())
            name = self.account_vars["name"].get().strip()
            units = self.account_vars["units"].get().strip()
            existing = self.repo.get_account(name, units)
            if existing:
                if self.accounts_tree.exists(self._account_key(existing)):
                    raise ValueError("That account/unit balance already exists. Select it to edit.")
                raise ValueError("That account/unit balance already exists. Use it in a flow to show it here.")
            account = self.history.perform("Add account", lambda: self.repo.save_account(name, opening_amount=amount, opening_at=at, units=units))
            self.new_account(focus=False, confirm=False)
            self.refresh_all()
            self.status_message.set(f"Saved: {account['name']} | {account['units']} | Appears when used in a flow")
            self.account_name_entry.focus_set()
            self._begin_field("account", "name")
            self._update_history_buttons()
            return True
        except (ValueError, sqlite3.Error) as exc:
            self.account_feedback.set(str(exc))
            self.status_message.set(str(exc))
            return False

    def _build_charts(self):
        from matplotlib import rcParams
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
        rcParams["axes.unicode_minus"] = False
        page = self.views["charts"]
        page.rowconfigure(0, weight=1)
        page.columnconfigure(1, weight=1)
        control_width = max(290, int(290 * float(self.tk.call("tk", "scaling")) / 1.39))
        control_host = ttk.Frame(page, width=control_width, style="Card.TFrame")
        control_host.grid(row=0, column=0, sticky="ns", padx=(0, 18))
        control_host.grid_propagate(False)
        control_host.pack_propagate(False)
        controls = self._card(control_host)
        controls.pack(fill="both", expand=True)
        controls.columnconfigure(0, weight=1)
        controls.rowconfigure(2, weight=1)
        ttk.Label(controls, text="Graph Controls", style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 16))
        ttk.Label(controls, text="ACCOUNTS / UNITS", style="Field.TLabel").grid(row=1, column=0, sticky="w")
        account_list = ttk.Frame(controls, style="Card.TFrame")
        account_list.grid(row=2, column=0, sticky="nsew", pady=(7, 7))
        self.chart_accounts = tk.Listbox(account_list, selectmode="extended", exportselection=False, height=7, width=1, bg="#f8faf7", fg=INK, selectbackground="#d6eade", selectforeground=INK, relief="flat", highlightthickness=1, highlightbackground=LINE, font=(FONT, 10), activestyle="none")
        self.chart_accounts.pack(side="left", fill="both", expand=True)
        account_scroll = ttk.Scrollbar(account_list, command=self.chart_accounts.yview)
        account_scroll.pack(side="right", fill="y")
        self.chart_accounts.configure(yscrollcommand=account_scroll.set)
        def scroll_accounts(event, steps=None):
            if steps is None:
                delta = getattr(event, "delta", 0)
                if not delta:
                    return "break"
                steps = -int(delta / 120) if abs(delta) >= 120 else (-1 if delta > 0 else 1)
            self.chart_accounts.yview_scroll(steps, "units")
            return "break"
        self.chart_accounts.bind("<MouseWheel>", scroll_accounts)
        self.chart_accounts.bind("<Button-4>", lambda event: scroll_accounts(event, -1))
        self.chart_accounts.bind("<Button-5>", lambda event: scroll_accounts(event, 1))
        enable_multi_selection(self.chart_accounts)
        account_buttons = ttk.Frame(controls, style="Card.TFrame")
        account_buttons.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        ttk.Button(account_buttons, text="All", width=5, style="Small.TButton", command=lambda: self._select_graph_accounts(True)).pack(side="left", padx=5)
        ttk.Button(account_buttons, text="None", width=5, style="Small.TButton", command=lambda: self._select_graph_accounts(False)).pack(side="left")
        self.chart_basis = tk.StringVar(self, "Confirmed")
        self.chart_basis_widget = self._field(controls, "Balance basis", self.chart_basis, 4, kind="choice", values=("Confirmed", "Including Pending", "Including Planned"))
        self.chart_start = tk.StringVar(self, "")
        self.chart_end = tk.StringVar(self, "")
        self._chart_auto_dates = True
        self._chart_preference_key = None
        self._chart_saved_limits = None
        self._chart_setting_dates = False
        self._chart_restoring = False
        self._chart_redraw_pending = None
        for label, variable, row, attribute in (
                ("From", self.chart_start, 5, "chart_start_picker"),
                ("Through", self.chart_end, 6, "chart_end_picker")):
            key = "start" if attribute == "chart_start_picker" else "end"
            frame = ttk.Frame(controls, style="Card.TFrame")
            frame.grid(row=row, column=0, sticky="ew", pady=(0, 12))
            ttk.Label(frame, text=label.upper(), style="Field.TLabel").pack(anchor="w", pady=(0, 5))
            picker = CalendarEntry(frame, variable=variable, style="Card.TFrame",
                                   on_select=lambda k=key: self._finish_graph_date(k))
            picker.pack(fill="x")
            setattr(self, attribute, picker)
            for sequence in ("<Return>", "<KP_Enter>", "<FocusOut>"):
                picker.entry.bind(sequence,
                    lambda event, k=key: self._finish_graph_date(k, event), add="+")
        self.chart_combined = tk.BooleanVar(self, False)
        ttk.Checkbutton(controls, text="Show combined balances\nwithin each unit", variable=self.chart_combined, style="Card.TCheckbutton").grid(row=7, column=0, sticky="w", pady=4)
        self.chart_fit_dates_button = ttk.Button(controls, text="Fit Dates", command=self.fit_chart_dates)
        self.chart_fit_dates_button.grid(row=8, column=0, sticky="ew", pady=(14, 0))
        ttk.Button(controls, text="Export Graph...", command=self.export_chart).grid(row=9, column=0, sticky="ew", pady=(8, 0))
        chart_card = self._card(page)
        chart_card.grid(row=0, column=1, sticky="nsew")
        chart_card.columnconfigure(0, weight=1)
        chart_card.rowconfigure(2, weight=1)
        self.chart_title = ttk.Label(chart_card, text="Account Balances", style="Section.TLabel")
        self.chart_title.grid(row=0, column=0, sticky="w", pady=(0, 24))
        self.chart_message = tk.StringVar(self, "")
        self.chart_message_label = ttk.Label(chart_card, textvariable=self.chart_message,
                                            background=CARD, foreground="#a23838",
                                            font=(FONT, 10, "bold"), wraplength=650)
        self.chart_message_label.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.chart_message_label.grid_remove()
        self.figure = Figure(figsize=(9, 6), dpi=100, facecolor="white")
        self.axes = self.figure.add_subplot(111)
        self.chart_axes = {"": self.axes}
        self.chart_account_pairs = []
        self.canvas = FigureCanvasTkAgg(self.figure, master=chart_card)
        canvas_widget = self.canvas.get_tk_widget()
        canvas_widget.grid(row=2, column=0, sticky="nsew")
        canvas_widget.bind("<Map>", self._fit_chart_canvas, add="+")
        canvas_widget.bind("<Unmap>", self._hide_chart_tooltip, add="+")
        toolbar_frame = ttk.Frame(chart_card, style="Card.TFrame")
        toolbar_frame.grid(row=3, column=0, sticky="ew")
        self.chart_toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame, pack_toolbar=False)
        self.chart_toolbar.pack(fill="x")
        self.chart_note = tk.StringVar(self, "Select accounts to see their balances. Scroll to zoom; drag with the toolbar to pan.")
        ttk.Label(chart_card, textvariable=self.chart_note, style="CardMuted.TLabel", wraplength=750).grid(row=4, column=0, sticky="w", pady=(10, 0))
        self.chart_inspect = tk.StringVar(self, "")
        ttk.Label(chart_card, textvariable=self.chart_inspect, style="CardMuted.TLabel", wraplength=750).grid(row=5, column=0, sticky="w", pady=(5, 0))
        self.canvas.mpl_connect("draw_event", self._fit_chart_margins)
        self.canvas.mpl_connect("button_press_event", self.inspect_chart)
        self.canvas.mpl_connect("pick_event", self.toggle_chart_line)
        self.canvas.mpl_connect("motion_notify_event", self.hover_chart)
        self.canvas.mpl_connect("scroll_event", self._scroll_chart)
        self.canvas.mpl_connect("figure_leave_event", self._hide_chart_tooltip)
        self.canvas.mpl_connect("axes_leave_event", self._hide_chart_tooltip)
        self.chart_line_map = {}
        self.chart_series = {}
        self.chart_line_units = {}
        self.chart_tooltip = None
        self.chart_tooltips = {}
        self.chart_inspection_context = None
        self._chart_rendered_controls = None

    def _fit_chart_canvas(self, event=None):
        """Fit the mapped figure after Tk applies its display scaling."""
        widget = self.canvas.get_tk_widget()
        width, height = widget.winfo_width(), widget.winfo_height()
        if width > 1 and height > 1:
            # Mapping may change Matplotlib's DPI without a Tk resize event
            # when grid already constrains the canvas to its available space.
            self.figure.set_size_inches(width / self.figure.dpi,
                                        height / self.figure.dpi, forward=False)
            self.canvas.draw_idle()

    def _fit_chart_margins(self, event):
        """Fit the unit/tick gutter and keep the first legend inside the canvas."""
        if event.canvas is not self.canvas or event.canvas.is_saving():
            return
        width, height = self.figure.bbox.width, self.figure.bbox.height
        if width <= 1 or height <= 1 or not self.chart_axes:
            return
        needed = 12
        for axes in self.chart_axes.values():
            bounds = axes.yaxis.get_tightbbox(event.renderer)
            if bounds is not None:
                needed = max(needed, axes.bbox.x0 - bounds.x0 + 12)
        left = min(.8, max(.04, needed / width))
        first_axes = next(iter(self.chart_axes.values()))
        legend = first_axes.get_legend()
        top = .88
        if legend is not None:
            legend_height = legend.get_window_extent(event.renderer).y1 - first_axes.bbox.y1
            top = max(.3, min(top, 1 - (legend_height + 12) / height))
        if (abs(self.figure.subplotpars.left - left) * width > 1 or
                abs(self.figure.subplotpars.top - top) * height > 1):
            self.figure.subplots_adjust(left=left, top=top)
            # Tk suppresses draw_idle during an active idle paint.
            self.after_idle(self.canvas.draw_idle)

    def _graph_controls(self):
        return (tuple(self.chart_account_pairs[i] for i in self.chart_accounts.curselection()),
                self.chart_basis.get(), self.chart_start.get(), self.chart_end.get(),
                self.chart_combined.get())

    def _put_graph_controls(self, values):
        pairs, basis, start, end, combined = values
        self.chart_accounts.selection_clear(0, "end")
        for index, pair in enumerate(self.chart_account_pairs):
            if pair in pairs:
                self.chart_accounts.selection_set(index)
        self.chart_basis.set(basis)
        self.chart_start.set(start)
        self.chart_end.set(end)
        self.chart_combined.set(combined)

    def _remember_graph_view(self):
        if self._chart_restoring or self._chart_setting_dates or self._chart_rendered_controls is None:
            return
        pairs, basis, start, end, combined = self._graph_controls()
        try:
            if not pairs:
                self.view_preferences.save("graphs", "last", [])
                return
            if set(pairs) != set(self._chart_rendered_controls[0]):
                return
            normalize_graph_date(start)
            if end.casefold() != "present":
                normalize_graph_date(end)
            key = ViewPreferences.selection(pairs)
            self.view_preferences.save("graphs", key, {
                "start": start, "end": end, "basis": basis, "combined": combined,
                "limits": [[unit, list(ax.get_xlim()), list(ax.get_ylim())]
                           for unit, ax in self.chart_axes.items()]
            })
            self.view_preferences.save("graphs", "last", pairs)
            self._chart_preference_key = key
        except ValueError:
            pass  # Incomplete input does not replace the last usable view.
        except (sqlite3.Error, OSError) as exc:
            self.status_message.set(f"Could not remember graph view: {exc}")

    def _restore_graph_view(self):
        pairs = self._graph_controls()[0]
        key = ViewPreferences.selection(pairs)
        if key == self._chart_preference_key:
            return
        self._chart_preference_key = key
        saved = self.view_preferences.load("graphs", key)
        self._chart_saved_limits = None
        if not isinstance(saved, dict):
            self._chart_auto_dates = True
            return
        self._chart_setting_dates = True
        try:
            self.chart_start.set(saved["start"])
            self.chart_end.set(saved["end"])
            self.chart_basis.set(saved.get("basis", "Confirmed"))
            self.chart_combined.set(bool(saved.get("combined", False)))
            self._chart_auto_dates = False
            self._chart_saved_limits = saved.get("limits")
        finally:
            self._chart_setting_dates = False

    def _graph_state(self):
        visible = tuple(((line.get_label(), self.chart_line_units[line]), line.get_visible())
                        for line in self.chart_series)
        limits = tuple((units, tuple(axes.get_xlim()), tuple(axes.get_ylim()))
                       for units, axes in self.chart_axes.items())
        return self._graph_controls(), self._chart_rendered_controls, visible, limits, self._chart_auto_dates

    def _put_graph_state(self, state):
        controls, rendered, visible, limits, auto_dates = state
        if self._chart_redraw_pending is not None:
            self.after_cancel(self._chart_redraw_pending)
            self._chart_redraw_pending = None
        self._chart_restoring = True
        try:
            self._chart_auto_dates = auto_dates
            self._put_graph_controls(rendered or controls)
            self.draw_chart()
            visibility = dict(visible)
            for legend, line in self.chart_line_map.items():
                line.set_visible(visibility.get((line.get_label(), self.chart_line_units[line]), True))
                legend.set_alpha(1 if line.get_visible() else .25)
            for units, xlim, ylim in limits:
                axes = self.chart_axes.get(units)
                if axes is not None:
                    axes.set_xlim(xlim)
                    axes.set_ylim(ylim)
            self._put_graph_controls(controls)
            self._chart_rendered_controls = rendered
            self.canvas.draw_idle()
        finally:
            self._chart_restoring = False
        self._remember_graph_view()

    def _fit_chart_dates(self):
        """Use the selected accounts' anchors and eligible flow instants."""
        selected = {self.chart_account_pairs[i] for i in self.chart_accounts.curselection()}
        pairs = {(name.casefold(), units) for name, units in selected}
        dates = [normalize_date(account["opening_at"])
                 for name, units in selected
                 if (account := self.repo.get_account(name, units)) is not None]
        statuses = {"Confirmed": ("Complete",),
                    "Including Pending": ("Complete", "Pending"),
                    "Including Planned": ("Complete", "Pending", "Planned")}[self.chart_basis.get()]
        for flow in self.repo.list_flows():
            if flow["status"] in statuses and (
                    (flow["from_account"].casefold(), flow["units"]) in pairs or
                    (flow["to_account"].casefold(), flow["units"]) in pairs):
                dates.append(normalize_date(flow["date"]))
        def display(when):
            return when[:-9] if when.endswith(" 00:00:00") else when
        self._chart_setting_dates = True
        try:
            self.chart_start.set(display(min(dates)) if dates else "")
            self.chart_end.set(display(max(dates)) if dates else "")
        finally:
            self._chart_setting_dates = False

    def fit_chart_dates(self):
        """Return to a live range after manually choosing From or Through."""
        if not hasattr(self, "view_history"):
            return
        before = self.view_history.before["graph"]
        self._chart_auto_dates = True
        self._fit_chart_dates()
        self.draw_chart(remember=False)
        self.view_history.record("graph", "Fit graph dates", before=before)
        self._remember_graph_view()

    def _graph_setting_changed(self, key):
        if self._chart_setting_dates or self._chart_restoring or self.view_history.depth:
            return
        if key in ("start", "end"):
            self._chart_auto_dates = False
            if self._chart_redraw_pending is not None:
                self.after_cancel(self._chart_redraw_pending)
            self._chart_redraw_pending = self.after(140, lambda k=key: self._apply_graph_settings(k))
        else:
            self._apply_graph_settings(key)

    def _apply_graph_settings(self, key):
        if self._chart_redraw_pending is not None:
            self.after_cancel(self._chart_redraw_pending)
            self._chart_redraw_pending = None
        before = self.view_history.before["graph"]
        if self._chart_auto_dates:
            self._fit_chart_dates()
        self.draw_chart(remember=False)
        self.view_history.record("graph", "Graph settings", merge=key, before=before)
        self._remember_graph_view()

    def _finish_graph_date(self, key, event=None):
        """Format completed input; redraws must never rewrite active typing."""
        if self._chart_restoring or self.view_history.depth:
            return
        if self._chart_redraw_pending is not None:
            self.after_cancel(self._chart_redraw_pending)
            self._chart_redraw_pending = None
        variable = self.chart_start if key == "start" else self.chart_end
        try:
            value = "Present" if key == "end" and variable.get().strip().casefold() == "present" else normalize_graph_date(variable.get())
        except ValueError:
            pass  # Keep invalid text so the graph's inline error can explain it.
        else:
            if value != variable.get():
                self._chart_setting_dates = True
                try:
                    variable.set(value)
                finally:
                    self._chart_setting_dates = False
        before = self.view_history.before["graph"]
        controls = self._graph_controls()
        if controls != before[0] or self._chart_auto_dates != before[4]:
            def canonical(values):
                pairs, basis, start, end, combined = values
                return (pairs, basis, normalize_graph_date(start),
                        ("Present" if end.casefold() == "present" else normalize_graph_date(end)), combined)
            try:
                same_range = (self._chart_rendered_controls is not None
                              and canonical(controls) == canonical(self._chart_rendered_controls)
                              and self._chart_auto_dates == before[4])
            except ValueError:
                same_range = False
            if same_range:
                # Padding the same date must not reset a user's zoom or pan.
                self._chart_rendered_controls = controls
                self.view_history.record("graph", "Graph settings", merge=key, before=before)
            else:
                self._apply_graph_settings(key)
        if event is not None and event.type == tk.EventType.KeyPress:
            return "break"

    def _graph_accounts_changed(self, event=None):
        self._restore_graph_view()
        if hasattr(self, "view_history"):
            self._apply_graph_settings("accounts")

    def _select_graph_accounts(self, all_accounts):
        if hasattr(self, "view_history"):
            self.view_history.begin()
        if all_accounts:
            self.chart_accounts.selection_set(0, "end")
        else:
            self.chart_accounts.selection_clear(0, "end")
        self._graph_accounts_changed()

    def update_chart(self):
        """Compatibility for callers that ask to redraw; controls already redraw."""
        self.draw_chart()

    def _watch_chart_limits(self):
        for axes in self.chart_axes.values():
            for signal in ("xlim_changed", "ylim_changed"):
                axes.callbacks.connect(signal, self._chart_limits_changed)

    def _chart_limits_changed(self, axes):
        view = self.view_history
        if view.depth or self._loading or self._committing:
            return
        if self._chart_limit_pending is None:
            self._chart_limit_pending = self.after_idle(self._record_chart_limits)

    def _record_chart_limits(self):
        self._chart_limit_pending = None
        from matplotlib.dates import num2date
        self._chart_setting_dates = True
        try:
            low, high = self.axes.get_xlim()
            self.chart_start.set(num2date(low).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S"))
            self.chart_end.set(num2date(high).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S"))
            self._chart_auto_dates = False
        finally:
            self._chart_setting_dates = False
        self._chart_rendered_controls = self._graph_controls()
        self.view_history.record("graph", "Pan or zoom graph", merge="limits")
        self._remember_graph_view()

    def refresh_chart_accounts(self):
        if not hasattr(self, "chart_accounts"):
            return
        selected = {self.chart_account_pairs[i] for i in self.chart_accounts.curselection()}
        initial = self.chart_accounts.size() == 0
        saved = self.view_preferences.load("graphs", "last") if initial else None
        if saved is not None:
            selected = {tuple(pair) for pair in saved}
        accounts = self.repo.list_accounts(referenced_only=True)
        self.chart_accounts.delete(0, "end")
        self.chart_account_pairs = [(account["name"], account["units"]) for account in accounts]
        for index, pair in enumerate(self.chart_account_pairs):
            self.chart_accounts.insert("end", pair[0] + " | " + pair[1])
            if pair in selected or (initial and saved is None and index == 0):
                self.chart_accounts.selection_set(index)
        if initial:
            self._restore_graph_view()
        if hasattr(self, "view_history"):
            self.view_history.remember("graph")

    def draw_chart(self, *, remember=True):
        if self._chart_redraw_pending is not None:
            self.after_cancel(self._chart_redraw_pending)
            self._chart_redraw_pending = None
        if hasattr(self, "view_history"):
            with self.view_history.suspended():
                self._draw_chart()
            self._watch_chart_limits()
            if remember:
                self.view_history.remember("graph")
        else:
            self._draw_chart()
        if self._chart_saved_limits:
            limits, self._chart_saved_limits = self._chart_saved_limits, None
            for unit, xlim, ylim in limits:
                axes = self.chart_axes.get(unit)
                if axes is not None:
                    with self.view_history.suspended():
                        if self.chart_end.get().casefold() != "present":
                            axes.set_xlim(xlim)
                        axes.set_ylim(ylim)
        self._chart_rendered_controls = self._graph_controls()
        if remember and hasattr(self, "view_history"):
            self.view_history.remember("graph")

    def _draw_chart(self):
        from matplotlib import dates as mdates, ticker
        self._hide_chart_tooltip()
        self.chart_tooltip = None
        self.chart_tooltips = {}
        self.chart_series = {}
        self.chart_line_units = {}
        self.chart_line_map = {}
        self.chart_inspection_context = None
        self.chart_inspect.set("")
        self.chart_message.set("")
        self.chart_message_label.grid_remove()
        self.figure.clear()
        self.chart_axes = {}
        self.chart_toolbar.update()
        try:
            selected = [self.chart_account_pairs[i] for i in self.chart_accounts.curselection()]
            normalized = []
            for label, variable in (("From", self.chart_start), ("Through", self.chart_end)):
                try:
                    raw = variable.get() or (datetime.now().date().isoformat() if not selected else "")
                    if label == "Through" and raw.casefold() == "present":
                        raw = self._now()
                    normalized.append(normalize_graph_date(raw))
                except ValueError as exc:
                    raise ValueError(f"{label}: invalid date {variable.get()!r}. Use YYYY-MM-DD; time is optional.") from exc
            start, end = map(normalize_date, normalized)
            if len(normalized[1]) == 10 and not self._chart_auto_dates:
                end = end[:11] + "23:59:59"
            if end < start:
                raise ValueError("Through must be on or after From.")
            accounts = [self.repo.get_account(name, units) for name, units in selected]
            accounts = [account for account in accounts if account is not None]
            statuses = {"Confirmed": ("Complete",),
                        "Including Pending": ("Complete", "Pending"),
                        "Including Planned": ("Complete", "Pending", "Planned")}[self.chart_basis.get()]
            flows = self.repo.list_flows()
            groups = {}
            for account in accounts:
                groups.setdefault(account["units"], []).append(account)
            units_order = sorted(groups) or [""]
            unknown = [a["name"] + " | " + a["units"] for a in accounts if a["opening_amount"] is None]
            if unknown:
                self.chart_message.set("Missing starting balance: " + ", ".join(unknown) + ".")
                self.chart_message_label.grid()
            first_axes = None
            for plot_index, units in enumerate(units_order):
                axes = self.figure.add_subplot(len(units_order), 1, plot_index + 1, sharex=first_axes)
                if first_axes is None:
                    first_axes = axes
                    self.axes = axes
                self.chart_axes[units] = axes
                axes.set_facecolor("white")
                axes.spines[["top", "right", "left"]].set_visible(False)
                axes.spines["bottom"].set_color(LINE)
                axes.grid(axis="y", color="#e8eee8", linewidth=.8)
                axes.tick_params(axis="both", labelsize=9, colors=MUTED, length=0, pad=8)
                def format_y_tick(value, pos, u=units, plotted_axes=axes):
                    places = decimal_places(u)
                    span = abs(plotted_axes.get_ylim()[1] - plotted_axes.get_ylim()[0])
                    step = span / 8 or span
                    needed = (max(places, math.ceil(-math.log10(step)) + 1)
                              if step else places)
                    if needed > 15:
                        return f"{value:.15g}"
                    if value and abs(value) < 10.0 ** -places:
                        significant = max(4, needed + math.floor(math.log10(abs(value))) + 1)
                        return f"{value:.{min(15, significant)}g}"
                    return f"{value:,.{needed}f}"
                axes.yaxis.set_major_formatter(ticker.FuncFormatter(format_y_tick))
                axes.set_ylabel(units, color=INK, fontsize=10)
                locator = mdates.AutoDateLocator(minticks=3, maxticks=8)
                axes.xaxis.set_major_locator(locator)
                axes.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
                axes.tick_params(axis="x", labelbottom=plot_index == len(units_order) - 1)
                unit_accounts = groups.get(units, [])
                valid = [a for a in unit_accounts if a["opening_amount"] is not None]
                unit_unknown = [a for a in unit_accounts if a["opening_amount"] is None]
                if not accounts:
                    axes.text(.5, .5, "Choose accounts and units to see their balances", ha="center", va="center", transform=axes.transAxes, color=MUTED, fontsize=14)
                elif unit_unknown and not valid:
                    axes.text(.5, .5, "Starting balance required\nSet a starting balance in Accounts.", ha="center", va="center", transform=axes.transAxes, color=MUTED, fontsize=13)
                series = list(graph_timeline(valid, flows, start, end, statuses).items())
                if self.chart_combined.get() and not unit_unknown:
                    combined = graph_timeline(valid, flows, start, end, statuses, combined=True)
                    combined_name = "Combined: " + " + ".join(account["name"] for account in valid)
                    series.extend(((combined_name, series_units), rows)
                                  for (_, series_units), rows in combined.items())
                all_lines = []
                all_values = []
                for index, ((name, series_units), rows) in enumerate(series):
                    xs = [datetime.fromisoformat(date) for date, value in rows]
                    ys = [float(value) for date, value in rows]
                    if any(not math.isfinite(plotted) or (exact != 0 and plotted == 0)
                           for (_, exact), plotted in zip(rows, ys)):
                        raise ValueError(f"Outside graph display range: {name} | {series_units}.")
                    line, = axes.step(xs, ys, where="post", label=name,
                                      color=PALETTE[index % len(PALETTE)], linewidth=2.2,
                                      marker="o", markevery=[0], markersize=5)
                    self.chart_series[line] = rows
                    self.chart_line_units[line] = series_units
                    all_lines.append(line)
                    all_values.extend(ys)
                if all_lines:
                    labels = [line.get_label() for line in all_lines]
                    legend = axes.legend(all_lines, labels, loc="lower left",
                                         bbox_to_anchor=(0, 1.005), frameon=False,
                                         fontsize=9, ncol=1 if len(all_lines) < 6 else 2)
                    for legline, origline in zip(legend.get_lines(), all_lines):
                        legline.set_picker(6)
                        self.chart_line_map[legline] = origline
                start_dt, end_dt = datetime.fromisoformat(start), datetime.fromisoformat(end)
                padding = max((end_dt - start_dt) * .02,
                              timedelta(hours=1 if self._chart_auto_dates else 12)
                              if start_dt == end_dt else timedelta(seconds=1))
                # Keep the opening marker inside the hit-testable plot area.
                # The limited leading margin will not expose a preceding
                # midnight tick; the end stays on its selected calendar day.
                first_day = start_dt.replace(hour=0, minute=0, second=0, microsecond=0)
                last_day = end_dt.replace(hour=23, minute=59, second=59, microsecond=999999)
                leading = min(padding, timedelta(minutes=1)) if start_dt == end_dt else padding
                x_low = max(start_dt - leading, first_day - timedelta(hours=12))
                x_high = min(end_dt + padding, last_day)
                axes.set_xlim(x_low, x_high)
                if all_values:
                    low, high = min(all_values), max(all_values)
                    padding_y = ((high - low) * .1 if high > low else
                                 abs(low) * .1 if low else 10.0 ** -decimal_places(units))
                    low_limit, high_limit = low - padding_y, high + padding_y
                    if not all(math.isfinite(value) for value in (low_limit, high_limit)):
                        raise ValueError(f"Outside graph display range: {units}.")
                    if low_limit <= 0 <= high_limit:
                        axes.axhline(0, color="#b4c7bb", linewidth=.8)
                    axes.set_ylim(low_limit, high_limit)
                now = datetime.now()
                if start_dt <= now <= end_dt:
                    axes.axvline(now, color="#b4c7bb", linewidth=1, linestyle=":")
                    if plot_index == 0:
                        axes.text(mdates.date2num(now), 1.01, "NOW", transform=axes.get_xaxis_transform(), color=MUTED, fontsize=8, ha="center")
                tooltip = axes.annotate("", xy=(0, 0), xytext=(12, 12), textcoords="offset points",
                                        fontsize=9, color=INK, zorder=20,
                                        bbox=dict(boxstyle="round,pad=.55", fc="white", ec=LINE, alpha=.98))
                tooltip.set_visible(False)
                tooltip.set_in_layout(False)
                self.chart_tooltips[axes] = tooltip
                axes.callbacks.connect("xlim_changed", self._hide_chart_tooltip)
                axes.callbacks.connect("ylim_changed", self._hide_chart_tooltip)
            self.chart_tooltip = self.chart_tooltips[self.axes]
            self.figure.subplots_adjust(left=.14, bottom=.11, right=.97, top=.88, hspace=.48)
            self.chart_toolbar.push_current()
            self.chart_title.configure(text="Account Balances | " + self.chart_basis.get())
            self.chart_note.set("Hover for exact balances; scroll to zoom, toolbar Home to fit; click legend lines to hide/show.")
            self.chart_inspection_context = (accounts, flows, statuses, ledger_balance_at)
        except (ValueError, sqlite3.Error) as exc:
            self.chart_message.set(str(exc))
            self.chart_message_label.grid()
            if not self.chart_axes:
                self.axes = self.figure.add_subplot(111)
                self.chart_axes = {"": self.axes}
            self.axes.text(.5, .5, "Unable to draw graph\nCheck the controls above.", ha="center", va="center", transform=self.axes.transAxes, color=MUTED, fontsize=13)
            self.chart_note.set("")
        self.canvas.draw_idle()

    def _scroll_chart(self, event):
        """Wheel zooms in or out around the cursor, including the date axis."""
        if (event.inaxes not in self.chart_axes.values() or event.xdata is None
                or event.ydata is None or self.chart_toolbar.mode):
            return
        direction = getattr(event, "button", None)
        if direction not in ("up", "down"):
            return
        if hasattr(self, "view_history"):
            self.view_history.begin()
        factor = .8 if direction == "up" else 1.25
        axes = event.inaxes
        for getter, setter, cursor in ((axes.get_xlim, axes.set_xlim, event.xdata),
                                       (axes.get_ylim, axes.set_ylim, event.ydata)):
            low, high = getter()
            setter(cursor + (low - cursor) * factor,
                   cursor + (high - cursor) * factor)
        self.canvas.draw_idle()

    def _hide_chart_tooltip(self, event=None):
        changed = False
        for tooltip in getattr(self, "chart_tooltips", {}).values():
            if tooltip.get_visible():
                tooltip.set_visible(False)
                changed = True
        if changed and getattr(event, "type", None) != tk.EventType.Unmap:
            self.canvas.draw_idle()

    def hover_chart(self, event):
        """Hit-test rendered steps; inspect exact stored quantities, never interpolation."""
        if (event.inaxes not in self.chart_tooltips or event.xdata is None
                or self.chart_toolbar.mode):
            self._hide_chart_tooltip()
            return
        import numpy as np
        axes = event.inaxes
        hits = []
        cursor = np.array([event.x, event.y])
        for line, rows in self.chart_series.items():
            if line.axes is not axes or not line.get_visible() or not rows:
                continue
            units = self.chart_line_units[line]
            points = axes.transData.transform(line.get_xydata())
            if len(points) == 1:
                distance = float(np.linalg.norm(cursor - points[0]))
                text = f"{line.get_label()}: {format_quantity(rows[0][1])} {units}"
            else:
                starts = np.empty((2 * (len(points) - 1), 2))
                ends = np.empty_like(starts)
                starts[::2] = points[:-1]
                ends[::2, 0] = points[1:, 0]
                ends[::2, 1] = points[:-1, 1]
                starts[1::2] = ends[::2]
                ends[1::2] = points[1:]
                vectors = ends - starts
                lengths = (vectors * vectors).sum(axis=1)
                fractions = np.divide(((cursor - starts) * vectors).sum(axis=1), lengths,
                                      out=np.zeros_like(lengths), where=lengths != 0)
                fractions = np.clip(fractions, 0, 1)
                nearest = starts + vectors * fractions[:, None]
                distances = np.linalg.norm(nearest - cursor, axis=1)
                index = int(np.argmin(distances))
                distance = float(distances[index])
                row_index = index // 2
                before, after = rows[row_index][1], rows[row_index + 1][1]
                value = f"{format_quantity(before)} {units}"
                if index % 2 and before != after:
                    if 0 < fractions[index] < 1:
                        value += f" -> {format_quantity(after)} {units}"
                    elif fractions[index] == 1:
                        value = f"{format_quantity(after)} {units}"
                text = f"{line.get_label()}: {value}"
                if index % 2 and before != after and 0 < fractions[index] < 1:
                    text += "\n" + rows[row_index + 1][0]
            if distance <= 7:
                hits.append((distance, text))
        if not hits:
            self._hide_chart_tooltip()
            return
        self._hide_chart_tooltip()
        tooltip = self.chart_tooltips[axes]
        self.chart_tooltip = tooltip
        tooltip.set_text("\n".join(text for distance, text in sorted(hits)))
        tooltip.xy = (event.xdata, event.ydata)
        right_half = event.x > (axes.bbox.x0 + axes.bbox.x1) / 2
        top_half = event.y > (axes.bbox.y0 + axes.bbox.y1) / 2
        tooltip.set_position((-12 if right_half else 12, -12 if top_half else 12))
        tooltip.set_ha("right" if right_half else "left")
        tooltip.set_va("top" if top_half else "bottom")
        tooltip.set_visible(True)
        self.canvas.draw_idle()

    def inspect_chart(self, event):
        if event.inaxes not in self.chart_axes.values() or event.xdata is None or not self.chart_inspection_context:
            return
        from matplotlib.dates import num2date
        at = num2date(event.xdata).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")
        accounts, flows, statuses, calculate = self.chart_inspection_context
        parts = []
        units = next(unit for unit, axes in self.chart_axes.items() if axes is event.inaxes)
        for account in accounts:
            if account["units"] != units:
                continue
            value = calculate(account, flows, at, statuses)
            parts.append(f"{account['name']}: " + ("unknown" if value is None else format_quantity(value) + " " + units))
        self.chart_inspect.set(at + "  |  " + " | ".join(parts))

    def toggle_chart_line(self, event):
        line = self.chart_line_map.get(event.artist)
        if line:
            self._hide_chart_tooltip()
            line.set_visible(not line.get_visible())
            event.artist.set_alpha(1 if line.get_visible() else .25)
            self.canvas.draw_idle()
            self.view_history.record("graph", "Show or hide graph line")

    def export_chart(self):
        self._hide_chart_tooltip()
        self._prepare_dialog()
        path = filedialog.asksaveasfilename(parent=self, title="Export graph", defaultextension=".png", filetypes=[("PNG image", "*.png"), ("PDF", "*.pdf"), ("SVG", "*.svg")], initialfile="flow_balances.png")
        if path:
            try:
                self.figure.savefig(path, dpi=160, facecolor="white", bbox_inches="tight")
                self.status_message.set(f"Graph exported: {path}")
            except OSError as exc:
                messagebox.showerror("Could not export graph", str(exc), parent=self)

    def _build_data(self):
        page = self.views["data"]
        page.columnconfigure(0, weight=1)
        page.columnconfigure(1, weight=1)
        cards = [
            ("Import", "Preview CSV or JSON records before saving.", "Import Records...", self.import_records),
            ("Export", "Export flows, including their IDs.", "Export Records...", self.export_records),
            ("Backup", "Copy all accounts, flows, and history.", "Create Backup...", self.backup_database),
            ("Restore", "Restore a backup. The current database is copied first.", "Restore Backup...", self.restore_database),
        ]
        for index, (title, desc, button, command) in enumerate(cards):
            card = self._card(page)
            card.grid(row=index//2, column=index%2, sticky="nsew", padx=(0 if index%2 == 0 else 16, 0), pady=(0, 16))
            ttk.Label(card, text=title, style="Section.TLabel").pack(anchor="w", pady=(0, 10))
            ttk.Label(card, text=desc, style="CardMuted.TLabel", wraplength=450).pack(anchor="w", pady=(0, 20))
            ttk.Button(card, text=button, command=command).pack(anchor="w")
        card = self._card(page)
        card.grid(row=2, column=0, columnspan=2, sticky="ew")
        ttk.Label(card, text="DATABASE", style="Field.TLabel").pack(anchor="w")
        self.db_path_label = ttk.Label(card, text=file_location(self.repo.path), style="CardMuted.TLabel", wraplength=950)
        self.db_path_label.pack(anchor="w", pady=(6, 16))
        ttk.Button(card, text="View Schema", command=self.show_schema).pack(anchor="w", pady=(0, 16))
        ttk.Label(card, text=f"Version {__version__} | Local desktop | SQLite", style="CardMuted.TLabel").pack(anchor="w")

    def _show_text(self, title, content):
        """Inspect saved records or the live database schema without changing them."""
        self._prepare_dialog()
        dialog = tk.Toplevel(self)
        dialog.title(title)
        dialog.geometry("850x600")
        dialog.transient(self)
        dialog.rowconfigure(0, weight=1)
        dialog.columnconfigure(0, weight=1)
        text = tk.Text(dialog, wrap="none", font=("DejaVu Sans Mono", 10), padx=14, pady=14)
        text.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(dialog, command=text.yview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(dialog, orient="horizontal", command=text.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        text.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        text.insert("1.0", content)
        text.configure(state="disabled")
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        text.focus_set()
        return dialog

    def show_flow_json(self):
        selected = set(self.ledger.selection())
        rows = [fid for fid in self.ledger.get_children() if fid in selected]
        if not rows:
            self.status_message.set("Select a saved flow.")
            return
        if not self._finish_existing("flow"):
            return
        flows = [flow for fid in rows if (flow := self.repo.get_flow(fid)) is not None]
        if not flows:
            self.status_message.set("Select a saved flow.")
            return
        content = flows[0] if len(flows) == 1 else flows
        title = "Saved Flow JSON" if len(flows) == 1 else "Selected Flows JSON"
        return self._show_text(title, json.dumps(content, indent=2, ensure_ascii=False))

    def show_account_json(self):
        account = self._account_record(self.account_editing)
        if account is None:
            self.status_message.set("Select a saved account.")
            return
        return self._show_text("Saved Account JSON", json.dumps(account, indent=2, ensure_ascii=False))

    def show_schema(self):
        rows = self.repo.conn.execute("SELECT sql FROM sqlite_master WHERE type IN ('table', 'index') AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL ORDER BY type DESC, name").fetchall()
        version = self.repo.conn.execute("PRAGMA user_version").fetchone()[0]
        return self._show_text("SQLite Schema", f"-- Schema version {version}\n\n" + "\n\n".join(row[0] + ";" for row in rows))

    def _sortable_popup(self, tree, numeric=(), raw_values=None):
        raw_values = raw_values or {}
        columns = tuple(tree["columns"])

        def value(row, column):
            raw = raw_values.get(row, {}).get(column, tree.set(row, column))
            if column in numeric:
                try:
                    return (0, parse_quantity(raw))
                except ValueError:
                    return (1, str(raw).casefold())  # Invalid import values remain inspectable.
            if column == "status":
                return STATUSES.index(raw)
            return str(raw) if column == "units" else str(raw).casefold()

        enable_column_sort(tree, lambda row, key:
            (value(row, key), *(value(row, column) for column in columns if column != key)))

    def import_records(self):
        self._prepare_dialog()
        path = filedialog.askopenfilename(parent=self, title="Import flow records", filetypes=[("Flow records", "*.json *.csv"), ("JSON", "*.json"), ("CSV", "*.csv")])
        if not path:
            return
        try:
            rows = read_import(path)
            preview = preview_import(self.repo, rows)
        except (ValueError, OSError, sqlite3.Error) as exc:
            messagebox.showerror("Could not read import", str(exc), parent=self)
            return
        dialog = tk.Toplevel(self)
        dialog.title("Review import")
        dialog.geometry("1040x580")
        dialog.transient(self)
        dialog.configure(bg=BG)
        dialog.rowconfigure(2, weight=1)
        dialog.columnconfigure(0, weight=1)
        ttk.Label(dialog, text="Review before saving", font=(FONT, 20, "bold")).grid(row=0, column=0, sticky="w", padx=22, pady=(20, 10))
        counts = {state: sum(row["state"] == state for row in preview) for state in ("New", "Duplicate", "Similar", "Conflict", "Error")}
        ttk.Label(dialog, text="  |  ".join(f"{count} {state.lower()}" for state, count in counts.items()), style="Muted.TLabel").grid(row=1, column=0, sticky="w", padx=22, pady=(0, 16))
        columns = ("row", "state", "name", "from", "to", "amount", "units", "message")
        tree = ttk.Treeview(dialog, columns=columns, show="headings")
        enable_multi_selection(tree)
        for key, width in [("row", 45), ("state", 85), ("name", 145), ("from", 110), ("to", 110), ("amount", 90), ("units", 75), ("message", 250)]:
            tree.heading(key, text=key.upper())
            tree.column(key, width=width, stretch=key == "message")
        tree.grid(row=2, column=0, sticky="nsew", padx=22)
        raw_values = {}
        for row in preview:
            data = row.get("data") if isinstance(row.get("data"), dict) else {}
            try:
                amount = format_display(data.get("amount", ""), data.get("units", ""))
            except (ValueError, TypeError):
                amount = data.get("amount", "")
            item = tree.insert("", "end", values=(row["row"], row["state"], data.get("name", ""), data.get("from_account", ""), data.get("to_account", ""), amount, data.get("units", ""), row["message"]))
            raw_values[item] = {"amount": data.get("amount", "")}
        self._sortable_popup(tree, ("row", "amount"), raw_values)
        include_similar = tk.BooleanVar(dialog, False)
        ttk.Checkbutton(dialog, text="Include similar rows as separate flows (possible legitimate repeats)", variable=include_similar).grid(row=3, column=0, sticky="w", padx=22, pady=14)
        bottom = ttk.Frame(dialog)
        bottom.grid(row=4, column=0, sticky="ew", padx=22, pady=(0, 20))
        blocked = bool(counts["Error"] or counts["Conflict"])
        ttk.Label(bottom, text="Fix errors and ID conflicts in the source file first." if blocked else "Duplicate IDs are skipped. All accepted rows save together.", style="Muted.TLabel").pack(side="left")
        def commit():
            try:
                result = self.history.perform("Import flows", lambda: commit_import(self.repo, preview, include_similar.get()))
                dialog.destroy()
                self.refresh_all()
                self._update_history_buttons()
                self.status_message.set(f"Imported {result['imported']} flows; skipped {result['skipped']}.")
            except (ValueError, sqlite3.Error) as exc:
                messagebox.showerror("Import was not saved", str(exc), parent=dialog)
        ttk.Button(bottom, text="Commit import", style="Primary.TButton", command=commit, state="disabled" if blocked else "normal").pack(side="right")
        ttk.Button(bottom, text="Cancel", command=dialog.destroy).pack(side="right", padx=10)
        dialog.grab_set()

    def export_records(self):
        self._prepare_dialog()
        path = filedialog.asksaveasfilename(parent=self, title="Export flow records", defaultextension=".json", filetypes=[("JSON", "*.json"), ("CSV", "*.csv")], initialfile="flows.json")
        if path:
            try:
                count = export_flows(self.repo, path)
                self.status_message.set(f"Exported {count} flows to {path}")
            except (ValueError, OSError, sqlite3.Error) as exc:
                messagebox.showerror("Could not export", str(exc), parent=self)

    def backup_database(self):
        self._prepare_dialog()
        path = filedialog.asksaveasfilename(parent=self, title="Back up entire database", defaultextension=".sqlite3", filetypes=[("SQLite database", "*.sqlite3")], initialfile="flow_backup_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".sqlite3")
        if path:
            try:
                self.repo.backup(path)
                self.status_message.set(f"Backup saved: {path}")
            except (ValueError, OSError, sqlite3.Error) as exc:
                messagebox.showerror("Could not back up", str(exc), parent=self)

    def restore_database(self):
        self._prepare_dialog()
        path = filedialog.askopenfilename(parent=self, title="Restore flow backup", filetypes=[("SQLite database", "*.sqlite3 *.db"), ("All files", "*")])
        if path and messagebox.askyesno("Restore this backup?", "Replace the current database with this backup? The current database will first be copied to a safety backup.", parent=self):
            try:
                self.repo.restore(path)
                self.history.clear()
                self.experimental.reload_positions()
                self._update_history_buttons()
                self.new_flow(focus=False, confirm=False)
                self.new_account(focus=False, confirm=False)
                self.refresh_all()
                self.status_message.set("Backup restored. A safety copy preserves the previous database.")
            except (ValueError, OSError, sqlite3.Error) as exc:
                messagebox.showerror("Could not restore", str(exc), parent=self)

    def show_history(self, all_records=False):
        self._prepare_dialog()
        flow = None if all_records else self._selected()
        if not all_records and not flow:
            return
        rows = self.repo.history(None if all_records else flow["flow_id"])
        dialog = tk.Toplevel(self)
        dialog.title("Change history")
        dialog.geometry("1040x680")
        dialog.transient(self)
        dialog.configure(bg=BG)
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(1, weight=1)
        dialog.rowconfigure(2, weight=1)
        ttk.Label(dialog, text="Change history" + (" | " + flow["name"] if flow else ""), font=(FONT, 18, "bold")).grid(row=0, column=0, sticky="w", padx=20, pady=20)
        tree = ttk.Treeview(dialog, columns=("time", "entity", "action", "key"), show="headings")
        enable_multi_selection(tree)
        for key, width in [("time", 180), ("entity", 110), ("action", 100), ("key", 500)]:
            tree.heading(key, text=key.upper())
            tree.column(key, width=width)
        tree.grid(row=1, column=0, sticky="nsew", padx=20)
        detail = tk.Text(dialog, wrap="word", font=("DejaVu Sans Mono", 10), bg="white", fg=INK, relief="flat", padx=12, pady=12)
        detail.grid(row=2, column=0, sticky="nsew", padx=20, pady=15)
        for index, record in enumerate(rows):
            tree.insert("", "end", iid=str(index), values=(record["changed_at"], record["entity"], record["action"], record["entity_key"]))
        self._sortable_popup(tree)
        def select(event=None):
            if not tree.selection():
                return
            record = rows[int(self._active_tree_row(tree))]
            parts = []
            for key, title in [("before_json", "BEFORE"), ("after_json", "AFTER")]:
                value = record.get(key)
                try:
                    value = json.dumps(json.loads(value), indent=2, ensure_ascii=False) if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False)
                except (ValueError, TypeError):
                    value = str(value)
                parts.append(title + "\n" + value)
            detail.configure(state="normal")
            detail.delete("1.0", "end")
            detail.insert("1.0", "\n\n".join(parts))
            detail.configure(state="disabled")
        tree.bind("<<TreeviewSelect>>", select)
        if rows:
            tree.selection_set("0")
            select()

    def show_report(self):
        """Group each visible flow by category, status, and exact unit."""
        self._prepare_dialog()
        groups = {}
        for flow in self.report_rows:
            key = (flow["category"], flow["status"], flow["units"])
            groups.setdefault(key, []).append(parse_quantity(flow["amount"]))
        dialog = tk.Toplevel(self)
        dialog.title("Category totals | current ledger filter")
        dialog.geometry("850x560")
        dialog.configure(bg=BG)
        dialog.transient(self)
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(2, weight=1)
        ttk.Label(dialog, text="Category totals", font=(FONT, 20, "bold")).grid(row=0, column=0, sticky="w", padx=22, pady=(20, 8))
        ttk.Label(dialog, text="Signed totals | Current ledger filter", style="Muted.TLabel", wraplength=800).grid(row=1, column=0, sticky="w", padx=22, pady=(0, 18))
        tree = ttk.Treeview(dialog, columns=("category", "status", "amount", "units", "count"), show="headings")
        enable_multi_selection(tree)
        for key, title, width in [("category", "Category", 230), ("status", "Status", 140), ("amount", "Net Amount", 190), ("units", "Units", 100), ("count", "Flows", 90)]:
            tree.heading(key, text=title)
            tree.column(key, width=width, anchor="e" if key in {"amount", "count"} else "w")
        tree.grid(row=2, column=0, sticky="nsew", padx=22, pady=(0, 22))
        raw_values = {}
        for (category, status, units), amounts in sorted(groups.items()):
            total = decimal_sum(amounts)
            item = tree.insert("", "end", values=(category, status, format_display(total, units), units, len(amounts)))
            raw_values[item] = {"amount": total}
        self._sortable_popup(tree, ("amount", "count"), raw_values)

