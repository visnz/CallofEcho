"""备份与恢复 CLI 核心：导出 / 离线校验 / 恢复到空目录（design-v1 §6）。

SQLite 用 Online Backup API 做一致性备份，纳入已提交 WAL。
清单 manifest.json 记录应用 commit、数据格式版本、UTC 时间、文件大小与 SHA-256。
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

from .cards import sha256_bytes
from .db import connect

EXCLUSIONS = ["cache（缩略图/索引/下载缓存，可重建，见 manifest exclusions）"]


def _git_commit(repo: Path) -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, timeout=10
        )
        return out.stdout.strip() if out.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


def export_snapshot(data_dir: Path, assets_dir: Path, out_dir: Path) -> dict:
    """导出一致性快照到新私有目录。失败非零退出。"""
    if out_dir.exists():
        raise SystemExit(f"输出目录必须不存在（避免覆盖）: {out_dir}")
    db_path = data_dir / "soundsea.sqlite3"
    if not db_path.exists():
        raise SystemExit(f"数据库不存在: {db_path}")
    out_dir.mkdir(parents=True)
    try:
        # SQLite 一致性备份（纳入已提交 WAL）
        src = connect(db_path)
        dst = sqlite3.connect(out_dir / "soundsea.sqlite3")
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        # 附件
        files = [{"path": "soundsea.sqlite3", "bytes": (out_dir / "soundsea.sqlite3").stat().st_size,
                  "sha256": sha256_bytes((out_dir / "soundsea.sqlite3").read_bytes())}]
        if assets_dir.exists():
            for src_file in sorted(assets_dir.rglob("*")):
                if not src_file.is_file():
                    continue
                rel = src_file.relative_to(assets_dir).as_posix()
                if ".." in rel:
                    continue
                dest = out_dir / "assets" / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dest)
                data = dest.read_bytes()
                files.append({"path": f"assets/{rel}", "bytes": len(data), "sha256": sha256_bytes(data)})
        conn = connect(out_dir / "soundsea.sqlite3")
        try:
            row = conn.execute("SELECT value FROM meta WHERE key='data_version'").fetchone()
            version = int(row["value"]) if row else -1
        finally:
            conn.close()
        manifest = {
            "app_commit": _git_commit(Path.cwd()),
            "data_version": version,
            "exported_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "files": files,
            "exclusions": EXCLUSIONS,
        }
        (out_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return manifest
    except BaseException:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise


def verify_snapshot(archive: Path) -> list[str]:
    """离线校验：清单哈希、数据库完整性、数据版本、附件引用、路径白名单。"""
    errors: list[str] = []
    manifest_path = archive / "manifest.json"
    if not manifest_path.exists():
        return ["缺少 manifest.json"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for item in manifest.get("files", []):
        path = item["path"]
        if ".." in path or path.startswith("/"):
            errors.append(f"路径越界: {path}")
            continue
        f = archive / path
        if not f.exists():
            errors.append(f"缺少文件: {path}")
            continue
        if sha256_bytes(f.read_bytes()) != item["sha256"]:
            errors.append(f"哈希不符: {path}")
    db_path = archive / "soundsea.sqlite3"
    if not db_path.exists():
        errors.append("缺少数据库 soundsea.sqlite3")
    else:
        try:
            conn = connect(db_path)
        except sqlite3.DatabaseError as exc:
            errors.append(f"数据库不可读: {exc}")
            return errors
        try:
            check = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if check != "ok":
                errors.append(f"数据库完整性失败: {check}")
            row = conn.execute("SELECT value FROM meta WHERE key='data_version'").fetchone()
            if row is None:
                errors.append("缺少 data_version")
            # 附件引用：库中记录的每个 rel_path 必须在包内存在
            for r in conn.execute("SELECT rel_path FROM card_assets").fetchall():
                if not (archive / "assets" / r[0]).exists():
                    errors.append(f"附件缺失: {r[0]}")
        finally:
            conn.close()
    return errors


def restore_snapshot(archive: Path, target: Path) -> dict:
    """恢复到新的空目录：先校验源归档，再写入并复核。"""
    errors = verify_snapshot(archive)
    if errors:
        raise SystemExit("归档校验失败，拒绝恢复:\n" + "\n".join(f"- {e}" for e in errors))
    if target.exists() and any(target.iterdir()):
        raise SystemExit(f"恢复目标必须是空目录: {target}")
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(archive / "soundsea.sqlite3", target / "soundsea.sqlite3")
    shutil.copy2(archive / "manifest.json", target / "manifest.json")
    assets_src = archive / "assets"
    if assets_src.exists():
        shutil.copytree(assets_src, target / "assets")
    # 复核恢复产物
    restored_errors = verify_snapshot(target)
    if restored_errors:
        raise SystemExit("恢复后复核失败:\n" + "\n".join(f"- {e}" for e in restored_errors))
    manifest = json.loads((archive / "manifest.json").read_text(encoding="utf-8"))
    return {
        "restored_to": str(target),
        "data_version": manifest["data_version"],
        "exported_utc": manifest["exported_utc"],
        "files": len(manifest["files"]),
    }
