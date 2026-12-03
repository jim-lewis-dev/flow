"""Device-local display preferences; never part of a shared flow database."""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import sqlite3

from .peer_network import default_config_dir


class ViewPreferences:
    def __init__(self, path):
        self.file = str(Path(path).expanduser().resolve()) if path != ':memory:' else ''
        self.catalog = default_config_dir() / 'devices.sqlite3'

    @staticmethod
    def selection(values):
        return json.dumps(sorted(set(tuple(v) if isinstance(v, (list, tuple)) else v
                                     for v in values)), ensure_ascii=True, separators=(',', ':'))

    def load(self, view, selection):
        if not self.file or not self.catalog.exists():
            return None
        try:
            with closing(sqlite3.connect(self.catalog, timeout=2)) as db:
                row = db.execute('SELECT value FROM view_preferences WHERE file=? AND view=? AND selection=?',
                                 (self.file, view, selection)).fetchone()
            return json.loads(row[0]) if row else None
        except (sqlite3.Error, ValueError):
            return None

    def save(self, view, selection, value):
        if not self.file:
            return
        payload = json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
        self.catalog.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(sqlite3.connect(self.catalog, timeout=2)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS view_preferences ('
                       'file TEXT NOT NULL, view TEXT NOT NULL, selection TEXT NOT NULL, value TEXT NOT NULL, '
                       'PRIMARY KEY(file, view, selection))')
            db.execute('INSERT INTO view_preferences VALUES(?,?,?,?) '
                       'ON CONFLICT(file,view,selection) DO UPDATE SET value=excluded.value '
                       'WHERE value<>excluded.value', (self.file, view, selection, payload))
            db.commit()
