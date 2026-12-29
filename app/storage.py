import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .engine import StockHistory


class SnapshotStore:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def transaction(self):
        self.path.parent.mkdir(exist_ok=True, parents=True)
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS snapshots (
                    id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    target_days INTEGER NOT NULL,
                    cabinet TEXT,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS stock_history (
                    mode TEXT NOT NULL,
                    sku TEXT NOT NULL,
                    cabinet TEXT NOT NULL,
                    available INTEGER NOT NULL,
                    PRIMARY KEY (mode, sku, cabinet)
                );
            """)
            connection.execute("BEGIN IMMEDIATE")
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def previous(connection: sqlite3.Connection, mode: str) -> StockHistory:
        return {(sku, cabinet): available for sku, cabinet, available in connection.execute(
            "SELECT sku, cabinet, available FROM stock_history WHERE mode = ?", (mode,)
        )}

    @staticmethod
    def save(connection: sqlite3.Connection, snapshot: dict, reliable: StockHistory) -> None:
        mode = snapshot["mode"]
        connection.execute(
            "INSERT INTO snapshots (created_at, mode, target_days, cabinet, payload) VALUES (?, ?, ?, ?, ?)",
            (snapshot["generated_at"], mode, snapshot["target_days"], snapshot["cabinet"],
             json.dumps(snapshot, ensure_ascii=False, allow_nan=False)),
        )
        connection.executemany("""
            INSERT INTO stock_history (mode, sku, cabinet, available) VALUES (?, ?, ?, ?)
            ON CONFLICT (mode, sku, cabinet) DO UPDATE SET available = excluded.available
        """, ((mode, sku, cabinet, quantity) for (sku, cabinet), quantity in reliable.items()))
