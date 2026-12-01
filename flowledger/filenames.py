"""Readable database labels, separate from file paths and dataset identities."""
from pathlib import Path


def database_name(name):
    """Hide a recognized final database extension, preserving other dots."""
    for suffix in ('.sqlite3', '.sqlite', '.db'):
        if name.lower().endswith(suffix) and len(name) > len(suffix):
            return name[:-len(suffix)]
    return name


def file_location(path):
    """Show a database's label and its actual containing directory."""
    if path == ':memory:':
        return path
    file = Path(path)
    return database_name(file.name) + ' | ' + str(file.parent)
