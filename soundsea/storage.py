from __future__ import annotations

from contextlib import contextmanager
import sqlite3
from pathlib import Path


@contextmanager
def instance_lock(data_dir: Path):
    """Serialize cooperating server and maintenance processes across platforms."""
    if not data_dir.is_dir():
        raise ValueError("数据目录不存在")
    conn = sqlite3.connect(data_dir / ".instance-lock.sqlite3", timeout=0)
    try:
        try:
            conn.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            raise ValueError("实例仍在使用，先停 Web 服务和其他写入者") from exc
        yield
    finally:
        conn.close()
