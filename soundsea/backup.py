"""Portable application snapshots. Archives contain only business data."""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
from uuid import uuid4

from . import DATA_VERSION
from .storage import instance_lock

DB = "soundsea.sqlite3"
MANIFEST = "manifest.json"
PRIVATE_VERSION = 10000 + DATA_VERSION
MAX_MANIFEST = 16 * 1024**2
MAX_TOTAL = 64 * 1024**3
MAX_FILES = 100_000
EXCLUSIONS = ["cache", "可重建的外观缩略图", "未被业务记录引用的附件",
              "环境配置、API 密钥、对接口令、账号配置和会话 Cookie"]
ASSET_COLUMNS = {
    "card_assets": ("rel_path",), "card_entries": ("rel_path",),
    "v3_originals": ("rel_path",), "attachments": ("rel_path",),
    "module_assets": ("rel_path",), "library_assets": ("rel_path",),
    "appearance_source_images": ("rel_path",), "prompt_images": ("rel_path",),
    "prompt_revision_files": ("rel_path",),
    "filament_captures": ("image_path", "raw_path"),
    "poses": ("model_path", "thumbnail_path", "reference_path"), "pose_body": ("model_id",),
}
SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_path(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or "\\" in relative or any(ord(c) < 32 for c in relative):
        raise ValueError("归档路径无效")
    parts = relative.split("/")
    if any(not p or p in (".", "..") or p.endswith((".", " ")) or
           any(c in p for c in ':*?"<>|') or PureWindowsPath(p).is_reserved() for p in parts):
        raise ValueError("归档路径无效")
    path = root
    for part in parts:
        path = path / part
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError("归档包含链接")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("归档路径越界")
    return path


def open_read(path: Path, immutable: bool = False) -> sqlite3.Connection:
    suffix = "?mode=ro&immutable=1" if immutable else "?mode=ro"
    conn = sqlite3.connect(path.resolve().as_uri() + suffix, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def row_asset_paths(table: str, row) -> set[str]:
    return {f"poses/bodies/{row[key]}.glb" if table == "pose_body" else row[key]
            for key in ASSET_COLUMNS.get(table, ()) if row[key]}


def asset_paths(conn: sqlite3.Connection) -> set[str]:
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return {path for table in ASSET_COLUMNS if table in tables
            for row in conn.execute(f"SELECT {','.join(ASSET_COLUMNS[table])} FROM {table}")
            for path in row_asset_paths(table, row)}


def data_version(conn: sqlite3.Connection) -> int:
    version = int(conn.execute("SELECT value FROM meta WHERE key='data_version'").fetchone()[0])
    if not 1 <= version <= DATA_VERSION and version != PRIVATE_VERSION:
        raise ValueError("数据版本不受支持")
    return version


def reference_errors(conn: sqlite3.Connection, files: set[str]) -> list[str]:
    errors = []
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        errors.append("数据库存在失效外键")
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, revisions, key, current in (
        ("cards", "card_revisions", "card_id", "current_revision"),
        ("modules", "module_revisions", "module_id", "current_revision"),
        ("saves", "module_revisions", "module_id", "module_revision"),
    ):
        if table in tables and conn.execute(
            f"SELECT 1 FROM {table} a WHERE a.{key} IS NOT NULL AND NOT EXISTS "
            f"(SELECT 1 FROM {revisions} b WHERE b.{key}=a.{key} AND b.revision=a.{current}) LIMIT 1"
        ).fetchone():
            errors.append(f"{table} 存在失效的版本引用")
    missing = asset_paths(conn) - files
    if missing:
        errors.append(f"业务附件缺失 {len(missing)} 件")
    return errors


@contextmanager
def staging(target: Path, *, allow_empty: bool):
    if target.is_symlink() or getattr(target, "is_junction", lambda: False)():
        raise ValueError("目标目录不能是链接")
    if target.exists() and (not allow_empty or not target.is_dir() or any(target.iterdir())):
        raise ValueError("目标必须不存在或为空目录")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.parent / f".{target.name}.incomplete-{uuid4().hex}"
    temporary.mkdir(mode=0o777 if os.name == "nt" else 0o700)
    try:
        yield temporary
        if target.exists():
            if not allow_empty:
                raise ValueError("导出目标已存在")
            target.rmdir()
        temporary.rename(target)
    finally:
        if temporary.is_dir():
            shutil.rmtree(temporary)


def _code_commit() -> str:
    configured = os.environ.get("SOUNDSEA_APP_COMMIT", "")
    if re.fullmatch(r"[0-9a-f]{40,64}", configured):
        return configured
    try:
        repo = Path(__file__).resolve().parents[1]
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True, timeout=4).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain", "--", "soundsea", "requirements.lock", "package-lock.json"],
            cwd=repo, text=True, timeout=4,
        ).strip()
        return commit + ("+working-tree" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def export_snapshot(data_dir: Path, assets_dir: Path, out_dir: Path) -> dict:
    if not (data_dir / DB).is_file():
        raise ValueError("源数据库不存在")
    with instance_lock(data_dir), staging(out_dir, allow_empty=False) as work:
        at = utcnow()
        with closing(open_read(data_dir / DB)) as source, closing(sqlite3.connect(work / DB)) as dest:
            source.backup(dest)
            dest.execute("PRAGMA journal_mode=DELETE")
        with closing(open_read(work / DB, immutable=True)) as conn:
            version = data_version(conn)
            paths = asset_paths(conn)
            sync = None
            if version == PRIVATE_VERSION:
                row = conn.execute("SELECT baseline,epoch,owner,ack_revision FROM sync_state").fetchone()
                sync = dict(row)
                sync["revision"] = conn.execute("SELECT COALESCE(MAX(seq),0) FROM sync_log").fetchone()[0]
        if len(paths) >= MAX_FILES:
            raise ValueError("归档文件数量超限")
        for relative in sorted(paths):
            source = safe_path(assets_dir, relative)
            if not source.is_file():
                raise ValueError("源实例缺少业务附件")
            destination = safe_path(work / "assets", relative)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        files = []
        for relative in [DB, *("assets/" + p for p in sorted(paths))]:
            path = safe_path(work, relative)
            files.append({"path": relative, "bytes": path.stat().st_size, "sha256": digest(path)})
        manifest = {"snapshot_format": 2, "app_commit": _code_commit(), "data_version": version,
                    "exported_utc": at, "files": files, "exclusions": EXCLUSIONS}
        if sync is not None:
            manifest["sync"] = sync
        (work / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        errors = verify_snapshot(work)
        if errors:
            raise ValueError("；".join(errors))
    return manifest


def read_manifest(archive: Path) -> dict:
    path = safe_path(archive, MANIFEST)
    if not path.is_file() or path.stat().st_size > MAX_MANIFEST:
        raise ValueError("清单缺失或超限")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("snapshot_format", 1) not in (1, 2):
        raise ValueError("归档格式不受支持")
    commit, version, saved = manifest["app_commit"], manifest["data_version"], manifest["exported_utc"]
    if (not re.fullmatch(r"unknown|[0-9a-f]{40,64}(?:\+working-tree)?", commit) or
            type(version) is not int or
            datetime.fromisoformat(saved).utcoffset() != timezone.utc.utcoffset(None)):
        raise ValueError("清单版本、提交或数据时点无效")
    files = manifest.get("files")
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError("清单文件数量异常")
    names = set()
    total = 0
    for item in files:
        relative, size, sha = item["path"], item["bytes"], item["sha256"]
        safe_path(archive, relative)
        if relative != DB and not relative.startswith("assets/"):
            raise ValueError("清单包含非业务文件")
        key = relative.casefold()
        if key in names or type(size) is not int or size < 0 or not SHA256.fullmatch(sha):
            raise ValueError("清单文件记录无效或重复")
        names.add(key)
        total += size
    if total > MAX_TOTAL or DB not in names:
        raise ValueError("归档大小超限或数据库缺失")
    return manifest


def verify_snapshot(archive: Path) -> list[str]:
    try:
        if archive.is_symlink() or getattr(archive, "is_junction", lambda: False)():
            raise ValueError("归档根目录不能是链接")
        manifest = read_manifest(archive)
        declared = {item["path"] for item in manifest["files"]}
        observed = set()
        for directory, dirs, files in os.walk(archive):
            for name in dirs + files:
                relative = (Path(directory) / name).relative_to(archive).as_posix()
                path = safe_path(archive, relative)
                if name in files:
                    if not path.is_file() or len(observed) > MAX_FILES:
                        raise ValueError("归档文件类型或数量异常")
                    observed.add(relative)
        if observed != declared | {MANIFEST}:
            return ["归档有缺件或未列入清单的文件"]
        bad = 0
        for item in manifest["files"]:
            path = safe_path(archive, item["path"])
            bad += path.stat().st_size != item["bytes"] or digest(path) != item["sha256"]
        if bad:
            return [f"大小或哈希不符 {bad} 件"]
        with closing(open_read(archive / DB, immutable=True)) as conn:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                return ["SQLite 完整性校验失败"]
            if data_version(conn) != manifest["data_version"]:
                return ["清单与数据库版本不符"]
            if manifest["data_version"] == PRIVATE_VERSION:
                stored = dict(conn.execute(
                    "SELECT baseline,epoch,owner,ack_revision FROM sync_state"
                ).fetchone())
                stored["revision"] = conn.execute("SELECT COALESCE(MAX(seq),0) FROM sync_log").fetchone()[0]
                if manifest.get("sync") != stored:
                    return ["清单与同步修订状态不符"]
            return reference_errors(conn, {name[7:] for name in declared if name.startswith("assets/")})
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError, RecursionError, IndexError):
        return ["归档清单、路径、数据库或版本无效"]


def restore_snapshot(archive: Path, target: Path) -> dict:
    errors = verify_snapshot(archive)
    if errors:
        raise ValueError("；".join(errors))
    manifest = read_manifest(archive)
    with staging(target, allow_empty=True) as work:
        for relative in [MANIFEST, *(entry["path"] for entry in manifest["files"])]:
            dest = safe_path(work, relative)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(safe_path(archive, relative), dest)
        (work / "assets").mkdir(exist_ok=True)
        errors = verify_snapshot(work)
        if errors:
            raise ValueError("；".join(errors))
    return {"data_version": manifest["data_version"], "exported_utc": manifest["exported_utc"],
            "app_commit": manifest["app_commit"], "files": len(manifest["files"]),
            **({"sync": manifest["sync"]} if "sync" in manifest else {})}
