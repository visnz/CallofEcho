"""CLI 入口：db init / serve / backup export|verify|restore。"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from pathlib import Path

from . import backup
from .config import check_storage, load_settings
from .db import init_db


def main() -> None:
    parser = argparse.ArgumentParser(prog="soundsea", description="声海回廊")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("db", help="数据库操作")
    p_init.add_argument("action", choices=["init"])
    p_init.add_argument("--data", required=True, help="数据目录（显式初始化）")

    p_serve = sub.add_parser("serve", help="启动 Web 服务")
    p_serve.add_argument("--env", default="app.env")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.add_argument("--reload", action="store_true",
                         help="开发模式：监听代码改动自动重启")

    p_backup = sub.add_parser("backup", help="备份与恢复")
    p_backup.add_argument("action", choices=["export", "verify", "restore"])
    p_backup.add_argument("--data", default="./data")
    p_backup.add_argument("--assets", default="./assets")
    p_backup.add_argument("--out", help="导出输出目录（必须不存在）")
    p_backup.add_argument("--archive", help="归档目录（verify/restore）")
    p_backup.add_argument("--to", help="恢复目标（空目录）")

    args = parser.parse_args()

    if args.cmd == "db":
        if args.action == "init":
            init_db(Path(args.data) / "soundsea.sqlite3")
            print(f"已初始化: {Path(args.data) / 'soundsea.sqlite3'}")
        return

    if args.cmd == "serve":
        settings = load_settings(args.env)
        if args.host:
            settings.host = args.host
        if args.port:
            settings.port = args.port
        check_storage(settings)
        import uvicorn

        # 启动横幅：Python 3.6+ 在 Windows 控制台用 WriteConsoleW 直写 Unicode，
        # 不受 cmd 代码页影响，中文不会乱码。
        base_url = f"http://{settings.host}:{settings.port}"
        print("=" * 44)
        print("  声海回廊" + (" · 开发模式（改动代码自动重启）" if args.reload else ""))
        print(f"  页面     {base_url}/")
        print(f"  实时监控 {base_url}/monitor")
        print("=" * 44, flush=True)

        if args.reload:
            os.environ["SOUNDSEA_ENV_FILE"] = args.env
            uvicorn.run("soundsea.app:build_app", factory=True, reload=True,
                        host=settings.host, port=settings.port)
            return

        from .app import create_app

        uvicorn.run(create_app(settings), host=settings.host, port=settings.port)
        return

    if args.cmd == "backup":
        try:
            if args.action == "export":
                if not args.out:
                    parser.error("--out 必填")
                manifest = backup.export_snapshot(Path(args.data), Path(args.assets), Path(args.out))
            elif args.action == "verify":
                if not args.archive:
                    parser.error("--archive 必填")
                archive = Path(args.archive)
                errors = backup.verify_snapshot(archive)
                if errors:
                    raise SystemExit("；".join(errors))
                manifest = backup.read_manifest(archive)
            else:
                if not args.archive or not args.to:
                    parser.error("--archive 与 --to 必填")
                result = backup.restore_snapshot(Path(args.archive), Path(args.to))
                print(json.dumps({"ok": True, **result}, ensure_ascii=False))
                return
            summary = {key: manifest[key] for key in ("data_version", "app_commit", "exported_utc")}
            print(json.dumps({"ok": True, "files": len(manifest["files"]), **summary,
                              "sync": manifest.get("sync")}, ensure_ascii=False))
        except (OSError, ValueError, sqlite3.Error) as exc:
            raise SystemExit(str(exc) if isinstance(exc, ValueError) else "备份操作失败，请检查权限、空间和数据库状态")


if __name__ == "__main__":
    main()
