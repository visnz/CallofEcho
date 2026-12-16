"""FastAPI 应用：导航（人设卡/模组卡/记忆库+设置）、主从布局、双模式编辑、
模组导入、框架 JSON、健康检查与监控（design-v1 §1/§2/§5）。"""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import time
from collections import deque
from contextlib import asynccontextmanager, closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

import jinja2
from fastapi import FastAPI, Form, HTTPException, Query, Request, UploadFile
from starlette.datastructures import UploadFile as StarletteUploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import (
    DATA_VERSION, __version__, card_groups, cards, exporters as exporters_mod, filaments,
    library as library_mod, merge as merge_mod, modules as modules_mod,
    poses as poses_mod, prompts, showcase, v3 as v3mod,
)
from .config import Settings, check_storage, load_settings
from .db import connect, ensure_filament_schema, migrate
from .seiyuu import SeiyuuClient, SeiyuuError
from .storage import instance_lock

TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"
EXAMPLES_DIR = Path(__file__).parent.parent / "examples"
SOURCE_LABELS = {"manual": "自建", "v3": "V3", "seiyuu": "图谱", "module": "模组"}


def _filename_part(value: object, fallback: str) -> str:
    text = str(value or "").strip()
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text)
    text = re.sub(r"\s+", "_", text).strip(" ._-")
    return (text[:80] or fallback)


def _export_filename(prefix: str, type_label: str, name: str, version: str,
                     item_id: str, extension: str, format_label: str = "") -> str:
    parts = [prefix]
    if format_label:
        parts.extend(("格式", _filename_part(format_label, "数据")))
    parts.extend((
        type_label,
        _filename_part(name, "未命名"),
        "版本",
        _filename_part(version, "未填写"),
        "编号",
        _filename_part(item_id, "无编号"),
    ))
    return "-".join(parts) + f".{extension}"


def _attachment_headers(filename: str, fallback: str) -> dict[str, str]:
    encoded_name = quote(filename, safe="._-")
    return {
        "Content-Disposition": (
            f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{encoded_name}'
        )
    }


def _card_export_filename(card: dict, card_id: str, extension: str,
                          format_label: str = "") -> str:
    payload = card["payload"]
    version = payload.get("character_version") or f"修订{card['current_revision']}"
    return _export_filename(
        "card", "人设卡", payload.get("name") or card.get("name", ""),
        str(version), card_id, extension, format_label,
    )

# 页面模式编辑器字段（通用模型顶层），按语义分组以承载分组表单
PAGE_GROUPS = [
    ("身份", [
        ("name", "名字"), ("nickname", "昵称"), ("species", "种族"),
        ("gender", "性别"), ("identity", "身份"), ("age", "年龄/生命阶段"),
        ("birthday", "生日"),
    ]),
    ("人设", [
        ("appearance", "外貌"), ("background", "背景"), ("personality", "性格"),
        ("inner_core", "精神内核"), ("highlight_moments", "高光时刻"),
        ("speech_style", "说话方式"), ("description", "人设正文"),
    ]),
    ("情境", [
        ("scenario", "情境"), ("first_mes", "开场"), ("mes_example", "示例对话"),
    ]),
    ("关系", [
        ("player_relationship", "与玩家初始关系"), ("player_address", "称呼玩家"),
        ("player_calls_character", "玩家称呼角色"),
        ("friendship_response", "亲密好友行为反应"), ("intimacy_response", "恋爱行为反应"),
        ("behavior_response", "一般行为反应"),
    ]),
    ("创作与系统", [
        ("creator_notes", "创作者备注"), ("creator", "作者"),
        ("character_version", "卡版本"), ("system_prompt", "系统提示词"),
        ("post_history_instructions", "历史后指令"),
    ]),
]
PAGE_FIELDS = [pair for _, group in PAGE_GROUPS for pair in group]
WIDE_FIELDS = {"appearance", "background", "personality", "inner_core", "highlight_moments", "speech_style",
               "description", "scenario", "first_mes", "mes_example",
               "player_relationship", "friendship_response", "intimacy_response", "behavior_response",
               "creator_notes", "system_prompt", "post_history_instructions"}
# 以「键｜值」逐行格式书写、用键值对照表呈现的字段
KV_FIELDS = ("friendship_response", "intimacy_response", "behavior_response")
# 单行输入但占满一行的字段
FULL_FIELDS = {"identity"}


def _group_kv_pairs(pairs: list[tuple[str, str]] | None) -> list[dict]:
    groups = []
    by_name = {}
    for key, value in pairs or []:
        category, separator, label = key.partition("·")
        if not separator:
            category, label = "其他", key
        category = category.strip() or "其他"
        if category not in by_name:
            by_name[category] = {"category": category, "items": []}
            groups.append(by_name[category])
        by_name[category]["items"].append({"key": label.strip(), "value": value})
    return groups

# 视觉栏四槽位（顺序即展示顺序）；自定义图片走 slot=custom
GALLERY_SLOTS = [
    ("avatar", "视觉图", "用作头像与图标，上传后自动居中裁剪为 1:1"),
    ("portrait", "立绘图", "角色全身或半身立绘"),
    ("expression", "表情组", "可上传多张，封面展示第一张，点开查看全部"),
    ("illustration", "角色插画", "插画或纪念图"),
]


def _square_avatar(data: bytes, size: int = 512) -> tuple[bytes, str]:
    """居中裁剪为正方形并缩放到 size 以内，输出 PNG。"""
    import io

    from PIL import Image

    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        raise ValueError("文件不是可识别的图片")
    img = img.convert("RGBA") if img.mode in ("RGBA", "LA", "P") else img.convert("RGB")
    w, h = img.size
    side = min(w, h)
    img = img.crop(((w - side) // 2, (h - side) // 2,
                    (w + side) // 2, (h + side) // 2))
    if side > size:
        img = img.resize((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue(), "image/png"


def _safe_fromjson(value, fallback=None):
    """模板过滤器：解析数据库里的 JSON 文本，失败时给出空列表/指定兜底。"""
    if fallback is None:
        fallback = []
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value or "[]")
    except (TypeError, ValueError):
        return fallback


def _format_dt(value, fmt="%Y-%m-%d %H:%M"):
    """模板过滤器：把 UTC ISO 时间（…Z）转成本地时区的可读写法。"""
    if not value:
        return ""
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone().strftime(fmt)


def create_app(settings: Settings, *, private: bool = False, replica_status=None,
               showcase_enabled: bool = False, showcase_url: str = "/showcase") -> FastAPI:
    if showcase_enabled and not private:
        raise ValueError("公开展览需要启用带登录保护的私有站点")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        from .backup import open_read
        with closing(open_read(settings.db_path)) as reader:
            actual = int(reader.execute("SELECT value FROM meta WHERE key='data_version'").fetchone()[0])
        if (private and actual != 10000 + DATA_VERSION) or (not private and actual > DATA_VERSION):
            raise ValueError("当前运行版本无法打开此数据库")
        with instance_lock(settings.data_dir):
            with closing(connect(settings.db_path)) as conn:
                migrate(conn, private=private)
                ensure_filament_schema(conn, private=private)
                if showcase_enabled:
                    showcase.initialize(conn, settings)
                if not private:
                    cards.ensure_sample_card(conn, v3mod.sample_payload)
            yield

    app = FastAPI(title="声海回廊", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.started_at = time.time()
    app.state.request_log = deque(maxlen=200)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True
    )
    env.filters["tojson"] = lambda v, indent=None: json.dumps(v, ensure_ascii=False, indent=indent)
    env.filters["fromjson"] = lambda v, fallback=None: _safe_fromjson(v, fallback)
    env.filters["dt"] = _format_dt

    def db() -> sqlite3.Connection:
        conn = connect(settings.db_path)
        try:
            migrate(conn, private=private)
            if not private:
                cards.ensure_sample_card(conn, v3mod.sample_payload)
            return conn
        except BaseException:
            conn.close()
            raise

    def seiyuu() -> SeiyuuClient:
        return SeiyuuClient(settings.seiyuu_base_url, settings.seiyuu_token)

    def render(name: str, active: str = "", **ctx):
        # 静态资源版本跟随文件 mtime：改了 app.css/app.js 浏览器必然拉新，
        # 不会被 ?v=固定版本号 的旧缓存卡住
        try:
            static_v = str(int(max(
                (STATIC_DIR / f).stat().st_mtime for f in ("app.css", "app.js", "showcase.css", "filaments.css"))))
        except OSError:
            static_v = __version__
        return HTMLResponse(env.get_template(name).render(
            banner=None, active=active, version=__version__, static_v=static_v,
            replica=replica_status() if replica_status else None, showcase_enabled=showcase_enabled,
            showcase_url=showcase_url, **ctx))

    def preview_cache_path(key: str) -> Path | None:
        kind, _, token = key.partition(":")
        if kind.endswith("-preview") and re.fullmatch(r"[0-9a-f]{32}", token):
            return settings.cache_dir / "import-previews" / token / f"{kind}.json"
        return None

    def check_idempotent(conn: sqlite3.Connection, key: str) -> dict | None:
        if "-preview:" in key:
            path = preview_cache_path(key)
            try:
                if path and time.time() - path.stat().st_mtime < 86400:
                    return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            return None
        row = conn.execute(
            "SELECT result_json FROM idempotency_keys WHERE key=?", (key,)
        ).fetchone()
        return json.loads(row["result_json"]) if row else None

    def record_idempotent(conn: sqlite3.Connection, key: str, result: dict, *, commit=True) -> None:
        path = preview_cache_path(key)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            pending = path.with_suffix(".part")
            pending.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            pending.replace(path)
            return
        conn.execute(
            "INSERT OR IGNORE INTO idempotency_keys(key, result_json, created_at)"
            " VALUES (?,?,?)",
            (key, json.dumps(result, ensure_ascii=False), cards.utcnow()),
        )
        if commit:
            conn.commit()

    async def upload_library_item(collection: str, request: Request):
        form = await request.form()
        upload = form.get("file")
        if not (isinstance(upload, StarletteUploadFile) and upload.filename):
            return _back_with_toast(request, "请选择图片")
        data = await upload.read(library_mod.MAX_BYTES + 1)
        conn = db()
        try:
            try:
                library_mod.create_item(
                    conn, settings.assets_dir, collection,
                    str(form.get("title", "")), str(form.get("notes", "")),
                    str(form.get("tags", "")), data,
                )
            except ValueError as exc:
                return _back_with_toast(request, str(exc))
        finally:
            conn.close()
        return _back_with_toast(request, f"{library_mod.COLLECTIONS[collection]}图片已加入图库", "ok")

    def sidebar(conn: sqlite3.Connection, q: str = "", group: str = "",
                source: str = "", trash: bool = False) -> dict:
        card_list = cards.list_cards(conn, q, source, group, trash)
        avatars = cards.list_avatars(conn, [c["card_id"] for c in card_list])
        entry_counts = dict(conn.execute(
            "SELECT card_id, COUNT(*) FROM card_entries GROUP BY card_id"
        ))
        for c in card_list:
            c["avatar_asset_id"] = avatars.get(c["card_id"])
            c["root_entry_count"] = entry_counts.get(c["root_card_id"], 0)
        return {
            "sidebar_cards": card_list,
            "groups": cards.list_groups(conn),
            "group_counts": cards.group_counts(conn),
            "ungrouped": cards.UNGROUPED,
            "q": q, "group": group, "source": source, "trash": trash,
            "source_labels": SOURCE_LABELS,
            "sample_card_id": cards.SAMPLE_CARD_ID,
        }

    # ------------------------------------------------------------ 监控

    @app.middleware("http")
    async def _request_monitor(request: Request, call_next):
        t0 = time.time()
        status, error = 500, None
        try:
            resp = await call_next(request)
            status = resp.status_code
            return resp
        except Exception as exc:
            error = str(exc)
            raise
        finally:
            app.state.request_log.appendleft({
                "ts": time.strftime("%H:%M:%S", time.localtime(t0)),
                "method": request.method, "path": request.url.path,
                "status": status, "ms": round((time.time() - t0) * 1000, 1),
                "error": error,
            })

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "version": __version__}

    @app.get("/readyz")
    def readyz():
        try:
            conn = db()
            row = conn.execute("SELECT value FROM meta WHERE key='data_version'").fetchone()
            version = int(row["value"]) if row else -1
            conn.close()
            ok = (settings.data_dir.exists() and settings.assets_dir.exists()
                  and version == DATA_VERSION + (10000 if private else 0))
            return JSONResponse(status_code=200 if ok else 503,
                                content={"data_version": version, "storage_ok": ok})
        except Exception:
            return JSONResponse(status_code=503, content={"storage_ok": False})

    def _dir_stats(p: Path) -> dict:
        if not p.exists():
            return {"files": 0, "bytes": 0}
        files = [f for f in p.rglob("*") if f.is_file()]
        return {"files": len(files), "bytes": sum(f.stat().st_size for f in files)}

    @app.get("/api/status")
    def api_status():
        conn = db()
        try:
            tables = ["cards", "card_revisions", "card_entries", "card_assets",
                      "seiyuu_snapshots", "modules", "conversations", "memories"]
            counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
            row = conn.execute("SELECT value FROM meta WHERE key='data_version'").fetchone()
            dver = int(row["value"]) if row else -1
        finally:
            conn.close()
        sg = {"ok": bool(settings.seiyuu_token), "detail": "配置状态，实时检查见对接页"}
        try:
            import psutil
            proc = psutil.Process(os.getpid())
            proc_info = {"pid": proc.pid, "rss_mb": round(proc.memory_info().rss / 1048576, 1)}
        except Exception:
            proc_info = {"pid": os.getpid(), "rss_mb": None}
        db_bytes = settings.db_path.stat().st_size if settings.db_path.exists() else 0
        wal = settings.db_path.with_suffix(".sqlite3-wal")
        wal_bytes = wal.stat().st_size if wal.exists() else 0
        return {
            "app": {"version": __version__, "data_version": dver,
                    "uptime_s": int(time.time() - app.state.started_at)},
            "process": proc_info,
            "storage": {"db_bytes": db_bytes, "wal_bytes": wal_bytes,
                        "assets": _dir_stats(settings.assets_dir),
                        "cache": _dir_stats(settings.cache_dir)},
            "counts": counts, "seiyuu": sg,
            "requests": list(app.state.request_log)[:30],
        }

    # ------------------------------------------------------------ 导航

    @app.get("/", response_class=HTMLResponse)
    def home():
        return RedirectResponse("/cards")

    prompts.register(app, db, render, settings.assets_dir)
    filaments.register(app, db, render, settings.assets_dir)

    @app.get("/memories", response_class=HTMLResponse)
    def memories():
        with closing(db()) as conn:
            return render("memories.html", active="memories",
                          records=conn.execute("SELECT * FROM memories ORDER BY created_at DESC").fetchall(),
                          conversations=conn.execute("SELECT * FROM conversations ORDER BY created_at DESC").fetchall(),
                          characters=conn.execute("SELECT card_id,name FROM cards WHERE deleted_at IS NULL ORDER BY name").fetchall(),
                          modules=conn.execute("SELECT module_id,name,current_revision FROM modules").fetchall())

    @app.post("/memories")
    def add_memory(body: str = Form(..., min_length=1, max_length=20000),
                   kind: Literal["manual", "generated"] = Form("manual"),
                   conversation_id: str = Form(""), card_id: str = Form("")):
        with closing(db()) as conn, conn:
            if conversation_id:
                row = conn.execute("SELECT card_id FROM conversations WHERE conversation_id=?",
                                   (conversation_id,)).fetchone()
                if row is None:
                    raise HTTPException(404, "会话不存在")
                card_id = row["card_id"]
            conn.execute("INSERT INTO memories VALUES (?,?,?,?,?,?,?)",
                         (cards.new_id("memory"), kind, None, conversation_id or None,
                          card_id or None, json.dumps({"body": body}, ensure_ascii=False), cards.utcnow()))
        return RedirectResponse("/memories", status_code=303)

    @app.post("/conversations")
    def add_conversation(title: str = Form(..., min_length=1, max_length=160),
                         card_id: str = Form(""), module_id: str = Form("")):
        conversation_id = cards.new_id("conversation")
        with closing(db()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            save_id = None
            if module_id:
                module = modules_mod.module_exists(conn, module_id)
                if module is None:
                    raise HTTPException(404, "模组不存在")
                save_id = cards.new_id("save")
                conn.execute("INSERT INTO saves VALUES (?,?,?,?)",
                             (save_id, module_id, module["current_revision"], cards.utcnow()))
            conn.execute("INSERT INTO conversations VALUES (?,?,?,?,?)",
                         (conversation_id, save_id, card_id or None, title, cards.utcnow()))
        return RedirectResponse(f"/conversations/{conversation_id}", status_code=303)

    @app.get("/conversations/{conversation_id}", response_class=HTMLResponse)
    def conversation_page(conversation_id: str):
        with closing(db()) as conn:
            conversation = conn.execute(
                "SELECT c.*,a.name AS character_name,s.module_id,s.module_revision,r.payload_json AS module_payload "
                "FROM conversations c LEFT JOIN cards a ON a.card_id=c.card_id "
                "LEFT JOIN saves s ON s.save_id=c.save_id LEFT JOIN module_revisions r "
                "ON r.module_id=s.module_id AND r.revision=s.module_revision WHERE c.conversation_id=?",
                (conversation_id,),
            ).fetchone()
            if conversation is None:
                raise HTTPException(404, "会话不存在")
            messages = conn.execute("SELECT * FROM messages WHERE conversation_id=? ORDER BY rowid",
                                    (conversation_id,)).fetchall()
            return render("conversation.html", active="memories", conversation=conversation, messages=messages)

    @app.post("/conversations/{conversation_id}")
    def add_message(conversation_id: str, role: Literal["user", "assistant"] = Form(...),
                    body: str = Form(..., min_length=1, max_length=50000)):
        with closing(db()) as conn, conn:
            if conn.execute("SELECT 1 FROM conversations WHERE conversation_id=?", (conversation_id,)).fetchone() is None:
                raise HTTPException(404, "会话不存在")
            conn.execute("INSERT INTO messages VALUES (?,?,?,?,?)",
                         (cards.new_id("message"), conversation_id, role, body, cards.utcnow()))
        return RedirectResponse(f"/conversations/{conversation_id}", status_code=303)

    def appearance_url(*, q="", tags=(), tag_match="any", category="", media_type="",
                       rating=None, include_private=False, page=1):
        params = [(key, value) for key, value in (
            ("q", q), ("category", category), ("media_type", media_type),
            ("include_private", "1" if include_private else ""),
            ("tag_match", "all" if tag_match == "all" else ""),
            ("page", page if page > 1 else ""),
        ) if value]
        if rating is not None:
            params.append(("rating", rating))
        params.extend(("tag", tag) for tag in tags)
        return "/appearance" + (f"?{urlencode(params)}" if params else "")

    @app.get("/appearance", response_class=HTMLResponse)
    def appearance_library(page: int = Query(1, ge=1), q: str = "",
                           tag: list[str] = Query(default=[]),
                           tag_match: Literal["any", "all"] = "any",
                           category: str = "", media_type: str = "",
                           rating: int | None = Query(None, ge=0, le=5),
                           include_private: bool = False, preview_asset: str = ""):
        if category and category not in (*library_mod.APPEARANCE_CATEGORIES, "uncategorized"):
            raise HTTPException(400, "未知的外观分类")
        if media_type and media_type not in library_mod.APPEARANCE_MEDIA_TYPES:
            raise HTTPException(400, "未知的素材类型")
        selected_tags = list(dict.fromkeys(value.strip() for value in tag if value.strip()))
        filters = dict(q=q, tags=selected_tags, tag_match=tag_match, category=category,
                       media_type=media_type, rating=rating, include_private=include_private)

        def browse_url(**changes):
            return appearance_url(**(filters | changes))

        conn = db()
        try:
            result = library_mod.list_items(
                conn, "appearance", page, q, selected_tags, category=category,
                media_type=media_type, rating=rating, hide_private=not include_private,
                match_all_tags=tag_match == "all",
            )
            preview_item = None
            if preview_asset and not any(item["asset_id"] == preview_asset for item in result["items"]):
                item = library_mod.get_appearance(conn, preview_asset)
                if item and (include_private or not item["is_private"]):
                    preview_item = item
            character_cards = [
                row for row in cards.list_cards(conn, include_versions=True)
                if row["card_id"] != cards.SAMPLE_CARD_ID
            ]
            tags = library_mod.list_tags(conn, "appearance", include_private=include_private)
            return render(
                "visual_library.html", active="appearance",
                collection="appearance", collection_name=library_mod.COLLECTIONS["appearance"],
                items=result["items"], preview_item=preview_item,
                page=result["page"], pages=result["pages"],
                total=result["total"], q=q, selected_tags=selected_tags, tag_match=tag_match,
                tags=tags, tag_options=sorted(set(tags) | set(selected_tags), key=str.casefold),
                browse_url=browse_url, categories=library_mod.APPEARANCE_CATEGORIES,
                media_types=library_mod.APPEARANCE_MEDIA_TYPES,
                category=category, media_type=media_type, rating=rating,
                character_cards=character_cards,
                basket_limit=library_mod.MAX_BASKET_ITEMS,
                include_private=include_private,
            )
        finally:
            conn.close()

    @app.post("/appearance/tags/merge")
    def appearance_tag_merge(request: Request, source_tags: list[str] = Form(default=[]),
                             target_tag: str = Form(""), tag: list[str] = Form(default=[]),
                             tag_match: Literal["any", "all"] = Form("any"), q: str = Form(""),
                             category: str = Form(""), media_type: str = Form(""),
                             rating: int | None = Form(None, ge=0, le=5),
                             include_private: bool = Form(False)):
        conn = db()
        try:
            target, count = library_mod.merge_appearance_tags(
                conn, source_tags, target_tag, include_private=include_private,
            )
        except ValueError as exc:
            return _back_with_toast(request, str(exc), fallback="/appearance")
        finally:
            conn.close()
        selected_tags = list(dict.fromkeys(target if value in source_tags else value for value in tag))
        url = appearance_url(q=q, tags=selected_tags, tag_match=tag_match, category=category,
                             media_type=media_type, rating=rating, include_private=include_private)
        toast = urlencode({"toast": f"已合并为「{target}」，更新了 {count} 项素材", "toast_kind": "ok"})
        return RedirectResponse(url + ("&" if "?" in url else "?") + toast, status_code=303)

    @app.get("/poses", response_class=HTMLResponse)
    def pose_library(request: Request, page: int = Query(1, ge=1), q: str = "",
                     tag: str = "", include_private: bool = False):
        conn = db()
        try:
            seed_path = EXAMPLES_DIR / "Hana_姿态库共用预览模型.glb"
            body = poses_mod.get_body(conn)
            sample = poses_mod.get_pose(conn, poses_mod.SAMPLE_POSE_ID)
            if not private and seed_path.is_file() and (body is None or sample is None):
                seed = seed_path.read_bytes()
                if body is None:
                    poses_mod.replace_body(conn, settings.assets_dir, seed_path.name, seed)
                if sample is None:
                    poses_mod.ensure_sample_pose(
                        conn, settings.assets_dir, seed_path.name, seed, seed,
                        poses_mod.rig_thumbnail(seed),
                    )
            result = poses_mod.list_poses(conn, page, q, hide_private=not include_private)
            body = poses_mod.get_body(conn)
            body_path = (settings.assets_dir / "poses" / "bodies" / f"{body['model_id']}.glb") if body else None
            return render(
                "poses.html", active="poses", poses=result["items"], page=result["page"],
                pages=result["pages"], total=result["total"], q=q,
                body=body, body_ready=bool(body_path and body_path.is_file()),
                selected=request.query_params.get("selected", ""),
                include_private=include_private,
            )
        finally:
            conn.close()

    @app.post("/poses/body/upload")
    async def pose_body_upload(request: Request):
        form = await request.form()
        upload = form.get("file")
        if not (isinstance(upload, StarletteUploadFile) and upload.filename):
            return _back_with_toast(request, "请选择蒙皮素体 GLB", fallback="/poses")
        data = await upload.read(poses_mod.MODEL_LIMIT + 1)
        conn = db()
        try:
            try:
                poses_mod.replace_body(conn, settings.assets_dir, upload.filename, data)
            except ValueError as exc:
                return _back_with_toast(request, str(exc), fallback="/poses")
        finally:
            conn.close()
        return RedirectResponse("/poses", status_code=303)

    @app.get("/poses/sample.json")
    def pose_sample():
        return Response(json.dumps(poses_mod.pose_sample(), ensure_ascii=False, indent=2),
                        media_type="application/json",
                        headers=_attachment_headers("soundsea_pose_sample.json", "pose.json"))

    @app.get("/poses/{pose_id}/export.json")
    def pose_export(pose_id: str):
        conn = db()
        try:
            pose = poses_mod.get_pose(conn, pose_id)
            if not pose:
                raise HTTPException(404, "姿态不存在")
            filename = "soundsea_pose-" + _filename_part(pose["title"], "姿态") + ".json"
            return Response(json.dumps(poses_mod.pose_export(pose), ensure_ascii=False, indent=2),
                            media_type="application/json",
                            headers=_attachment_headers(filename, "pose.json"))
        finally:
            conn.close()

    @app.post("/poses/preview")
    async def pose_preview(request: Request):
        form = await request.form()
        conn = db()
        try:
            pose_id = form.get("asset_id")
            fallback = poses_mod.get_pose(conn, pose_id) if pose_id else dict.fromkeys(poses_mod.POSE_TEXT_FIELDS, "")
            if fallback is None:
                raise HTTPException(404, "姿态不存在")
            fields, _ = poses_mod.pose_fields(str(form.get("metadata", "")), fallback)
            return fields
        except (ValueError, RecursionError) as exc:
            raise HTTPException(400, str(exc))
        finally:
            conn.close()

    @app.post("/poses/upload")
    async def pose_upload(request: Request):
        return await _save_pose(request, None)

    @app.post("/poses/{pose_id}/edit")
    async def pose_edit(pose_id: str, request: Request):
        return await _save_pose(request, pose_id)

    async def _save_pose(request: Request, pose_id: str | None):
        form = await request.form()
        json_response = request.headers.get("accept") == "application/json"
        uploads = {}
        for field, limit in (("model", poses_mod.MODEL_LIMIT),
                             ("thumbnail", poses_mod.THUMBNAIL_LIMIT),
                             ("reference", library_mod.MAX_BYTES)):
            upload = form.get(field)
            uploads[field] = await upload.read(limit + 1) if (
                isinstance(upload, StarletteUploadFile) and upload.filename
            ) else None
        conn = db()
        is_private = form.get("is_private") == "1"
        try:
            saved_id = poses_mod.save_pose(
                conn, settings.assets_dir, pose_id, str(form.get("title", "")),
                str(form.get("description", "")), str(form.get("suggested_use", "")),
                is_private, uploads["model"], uploads["thumbnail"], uploads["reference"],
                form.get("clear_reference") == "1", metadata=str(form.get("metadata", "")).strip(),
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc))
        except (ValueError, RecursionError) as exc:
            if json_response:
                return JSONResponse({"detail": str(exc)}, status_code=400)
            return _back_with_toast(request, str(exc), fallback="/poses")
        finally:
            conn.close()
        message = "姿态已更新" if pose_id else "姿态已加入姿态库"
        if json_response:
            return {"message": message, "selected": saved_id}
        return _back_with_toast(request, message, "ok", fallback="/poses")

    @app.post("/poses/{pose_id}/clone")
    def pose_clone(pose_id: str):
        conn = db()
        try:
            try:
                cloned = poses_mod.clone_pose(conn, settings.assets_dir, pose_id)
            except KeyError as exc:
                raise HTTPException(404, str(exc))
        finally:
            conn.close()
        return RedirectResponse(f"/poses?selected={quote(cloned)}", status_code=303)

    @app.post("/poses/{pose_id}/delete")
    def pose_delete(pose_id: str, request: Request):
        conn = db()
        try:
            try:
                deleted = poses_mod.delete_pose(conn, settings.assets_dir, pose_id)
            except ValueError as exc:
                return _back_with_toast(request, str(exc), fallback="/poses")
        finally:
            conn.close()
        if not deleted:
            raise HTTPException(404, "姿态不存在")
        return _back_with_toast(request, "姿态已删除", "ok", fallback="/poses")

    @app.get("/poses/body/model")
    def pose_body_model(download: bool = False):
        conn = db()
        try:
            body = poses_mod.get_body(conn)
        finally:
            conn.close()
        if not body:
            raise HTTPException(404, "尚未设置共用素体")
        path = settings.assets_dir / "poses" / "bodies" / f"{body['model_id']}.glb"
        if not path.is_file():
            raise HTTPException(404, "共用素体文件缺失")
        filename = _filename_part(Path(body["filename"]).stem, "Mixamo-body") + ".glb"
        return FileResponse(path, media_type=poses_mod.GLB_MIME, filename=filename if download else None)

    @app.get("/poses/{pose_id}/{kind}")
    def pose_asset(pose_id: str, kind: str, download: bool = False):
        fields = {"model": "model_path", "thumbnail": "thumbnail_path", "reference": "reference_path"}
        if kind not in fields:
            raise HTTPException(404, "姿态素材不存在")
        conn = db()
        try:
            pose = poses_mod.get_pose(conn, pose_id)
        finally:
            conn.close()
        relative = pose[fields[kind]] if pose else None
        if not relative:
            raise HTTPException(404, "姿态素材不存在")
        path = settings.assets_dir / relative
        if not path.is_file():
            raise HTTPException(404, "姿态素材文件缺失")
        media = poses_mod.GLB_MIME if kind == "model" else (
            "image/png" if kind == "thumbnail" else pose["reference_mime"]
        )
        filename = (_filename_part(pose["title"], "姿态") + ".glb") if download and kind == "model" else None
        return FileResponse(path, media_type=media, filename=filename)

    @app.get("/appearance/sample.json")
    def appearance_sample():
        return Response(json.dumps(library_mod.appearance_sample(), ensure_ascii=False, indent=2),
                        media_type="application/json",
                        headers=_attachment_headers("soundsea_appearance_sample.json", "appearance.json"))

    @app.get("/appearance/{asset_id}/export.json")
    def appearance_export(asset_id: str):
        conn = db()
        try:
            item = library_mod.get_appearance(conn, asset_id)
            if not item:
                raise HTTPException(404, "素材不存在")
            filename = "soundsea_appearance-" + _filename_part(item["title"], "素材") + ".json"
            return Response(json.dumps(library_mod.appearance_export(item), ensure_ascii=False, indent=2),
                            media_type="application/json",
                            headers=_attachment_headers(filename, "appearance.json"))
        finally:
            conn.close()

    def _appearance_fields(conn, form, asset_id):
        text = str(form.get("metadata", "")).strip()
        if text:
            existing = library_mod.get_appearance(conn, asset_id) if asset_id else None
            if asset_id and not existing:
                raise HTTPException(404, "素材不存在")
            return library_mod.appearance_fields(text, existing)
        return {key: str(form.get(key, "")) for key in ("title", "notes", "tags", "category", "media_type")}

    @app.post("/appearance/preview")
    async def appearance_preview(request: Request):
        form = await request.form()
        conn = db()
        try:
            fields = _appearance_fields(conn, form, form.get("asset_id"))
            return {"title": fields["title"], "tags": fields["tags"],
                    "category": library_mod.APPEARANCE_CATEGORIES.get(fields["category"], "暂未分类"),
                    "media_type": library_mod.APPEARANCE_MEDIA_TYPES.get(fields["media_type"], "未指定")}
        except (ValueError, RecursionError) as exc:
            raise HTTPException(400, str(exc))
        finally:
            conn.close()

    @app.post("/appearance/upload")
    async def appearance_upload(request: Request):
        return await _save_appearance(request, None)

    @app.post("/appearance/{asset_id}/edit")
    async def appearance_edit(asset_id: str, request: Request):
        return await _save_appearance(request, asset_id)

    async def _save_appearance(request: Request, asset_id: str | None):
        form = await request.form()
        upload = form.get("file")
        data = await upload.read(library_mod.MAX_BYTES + 1) if (
            isinstance(upload, StarletteUploadFile) and upload.filename
        ) else None
        sources = []
        for source in form.getlist("sources"):
            if isinstance(source, StarletteUploadFile) and source.filename:
                sources.append(await source.read(library_mod.MAX_BYTES + 1))
        conn = db()
        try:
            fields = _appearance_fields(conn, form, asset_id)
            raw_rating = form.get("rating")
            if raw_rating is not None and raw_rating not in ("0", "1", "2", "3", "4", "5"):
                raise ValueError("评级需要是 0 到 5 星")
            library_mod.save_appearance(
                conn, settings.assets_dir, **fields,
                is_private=str(form.get("is_private", "")) == "1",
                data=data, source_images=sources, asset_id=asset_id,
                rating=int(raw_rating) if raw_rating is not None else None,
                remove_sources=tuple(str(value) for value in form.getlist("remove_source")),
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc))
        except (ValueError, RecursionError) as exc:
            if request.headers.get("accept") == "application/json":
                return JSONResponse({"detail": str(exc)}, status_code=400)
            return _back_with_toast(request, str(exc), fallback="/appearance")
        finally:
            conn.close()
        message = "外观素材已更新" if asset_id else "外观素材已加入图库"
        if request.headers.get("accept") == "application/json":
            return {"message": message}
        return _back_with_toast(request, message, "ok", fallback="/appearance")

    @app.post("/appearance/basket/link")
    async def appearance_basket_link(request: Request):
        form = await request.form()
        asset_ids = list(dict.fromkeys(str(value) for value in form.getlist("asset_id")))
        if not asset_ids or len(asset_ids) > library_mod.MAX_BASKET_ITEMS:
            return _back_with_toast(request, "请选择 1 到 100 项素材")
        card_id = str(form.get("card_id", ""))
        conn = db()
        try:
            try:
                library_mod.link_appearance(conn, card_id, asset_ids)
            except LookupError as exc:
                return _back_with_toast(request, str(exc))
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    @app.post("/cards/{card_id}/appearance/{asset_id}/unlink")
    def appearance_unlink(card_id: str, asset_id: str):
        conn = db()
        try:
            conn.execute(
                "DELETE FROM card_appearance_refs WHERE card_id=? AND asset_id=?",
                (card_id, asset_id),
            )
            conn.commit()
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    @app.post("/poses/upload")
    async def pose_upload(request: Request):
        return await upload_library_item("poses", request)

    @app.post("/library-assets/{asset_id}/delete")
    def library_asset_delete(asset_id: str, request: Request):
        conn = db()
        try:
            collection = library_mod.delete_item(conn, settings.assets_dir, asset_id)
        finally:
            conn.close()
        if not collection:
            raise HTTPException(404, "图片不存在")
        return _back_with_toast(request, "图片已删除", "ok")

    @app.get("/library-assets/{asset_id}")
    def library_asset_download(asset_id: str):
        conn = db()
        try:
            asset = library_mod.get_item(conn, asset_id)
        finally:
            conn.close()
        if not asset:
            raise HTTPException(404, "图片不存在")
        path = settings.assets_dir / asset["rel_path"]
        if not path.exists():
            raise HTTPException(404, "图片文件缺失")
        return FileResponse(path, media_type=asset["mime"])

    @app.get("/appearance-sources/{source_id}")
    def appearance_source_download(source_id: str):
        conn = db()
        try:
            row = conn.execute(
                "SELECT mime, rel_path FROM appearance_source_images WHERE source_id=?",
                (source_id,),
            ).fetchone()
        finally:
            conn.close()
        if not row:
            raise HTTPException(404, "来源参考图不存在")
        path = settings.assets_dir / row["rel_path"]
        if not path.exists():
            raise HTTPException(404, "来源参考图文件缺失")
        return FileResponse(path, media_type=row["mime"])

    @app.get("/library-thumbnails/{asset_id}")
    def library_thumbnail(asset_id: str):
        conn = db()
        try:
            asset = library_mod.get_item(conn, asset_id)
        finally:
            conn.close()
        if not asset or asset["collection"] != "appearance":
            raise HTTPException(404, "缩略图不存在")
        path = library_mod.thumbnail_path(settings.assets_dir / asset["rel_path"])
        if not path.exists():
            return RedirectResponse(f"/library-assets/{asset_id}")
        return FileResponse(path, media_type="image/webp")

    @app.get("/settings", response_class=HTMLResponse)
    def settings_page():
        return render("settings.html", active="settings")

    @app.get("/monitor", response_class=HTMLResponse)
    def monitor_page():
        return render("monitor.html", active="settings")

    # ------------------------------------------------------------ 人设卡（主从布局）

    @app.get("/cards", response_class=HTMLResponse)
    def card_list(q: str = "", source: str = "", group: str = "", trash: bool = False):
        conn = db()
        try:
            ctx = sidebar(conn, q, group, source, trash)
            return render("cards.html", active="cards", card=None, **ctx)
        finally:
            conn.close()

    @app.get("/cards/framework.json")
    def framework_download():
        data = json.dumps(v3mod.scaffold(), ensure_ascii=False, indent=2)
        filename = _export_filename(
            "soundsea_card", "人设卡", "空白框架", v3mod.SPEC_VERSION,
            "framework", "json",
        )
        return Response(content=data, media_type="application/json",
                        headers=_attachment_headers(filename, "soundsea_card_framework.json"))

    @app.get("/cards/sample.json")
    def sample_download():
        love_example = json.loads(
            (EXAMPLES_DIR / "soundsea_card_sample_love_module.json").read_text(encoding="utf-8")
        )
        data = json.dumps(v3mod.sample_framework(love_example), ensure_ascii=False, indent=2)
        filename = _export_filename(
            "soundsea_card", "人设卡", "统一样例", v3mod.SPEC_VERSION,
            "sample", "json",
        )
        return Response(content=data, media_type="application/json",
                        headers=_attachment_headers(filename, "soundsea_card_sample.json"))

    @app.get("/cards/sample-love.json")
    def love_sample_download():
        return RedirectResponse(url="/cards/sample.json", status_code=307)

    @app.get("/cards/group-sample.json")
    def card_group_sample():
        return FileResponse(EXAMPLES_DIR / "soundsea_card_group_sample.json", media_type="application/json",
                            filename="soundsea_card_group_sample.json")

    @app.get("/cards/new", response_class=HTMLResponse)
    def card_new():
        return render("card_form.html", active="cards", card=None,
                      payload=v3mod.empty_payload(),
                      page_fields=PAGE_FIELDS, page_groups=PAGE_GROUPS,
                      wide_fields=WIDE_FIELDS)

    @app.post("/cards")
    async def card_create(request: Request):
        try:
            payload = await _payload_from_form(request)
        except HTTPException as exc:
            return _back_with_toast(request, f"保存失败：{exc.detail}")
        name = payload.get("name") or "未命名"
        conn = db()
        try:
            card_id = cards.create_card(conn, name, payload, "manual",
                                        payload.get("nickname") or "")
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    @app.get("/cards/{card_id}", response_class=HTMLResponse)
    def card_detail(card_id: str, q: str = "", source: str = "", group: str = "",
                    edit: bool = False):
        conn = db()
        try:
            card = cards.get_card_any(conn, card_id)
            if not card:
                raise HTTPException(404, "卡片不存在")
            card["payload"] = v3mod.empty_payload() | card["payload"]
            ctx = sidebar(conn, q, group, source, bool(card["deleted_at"]))
            snapshot = cards.get_snapshot_for_card(conn, card_id)
            origin = (card["payload"].get("extensions") or {}).get("garden_module") or {}
            appearance_refs = library_mod.card_appearance(conn, card_id)
            origin_module = None
            if origin.get("module_id"):
                origin_module = modules_mod.module_exists(conn, origin["module_id"])
            kv_pairs = {f: v3mod.parse_kv_lines(card["payload"].get(f))
                        for f in KV_FIELDS}
            return render("card_detail.html", active="cards", card=card,
                          card_versions=cards.list_card_versions(
                              conn, card_id, include_deleted=bool(card["deleted_at"])),
                          entries=cards.list_entries(conn, card_id),
                          revisions=cards.list_revisions(conn, card_id),
                          snapshot=snapshot, gallery=cards.list_gallery(conn, card_id),
                          gallery_slots=GALLERY_SLOTS, edit=edit,
                          kv_fields=KV_FIELDS,
                          kv_pairs=kv_pairs,
                          kv_groups={f: _group_kv_pairs(pairs)
                                     for f, pairs in kv_pairs.items()},
                          origin_module=origin_module,
                          appearance_refs=appearance_refs,
                          origin_garden_card_id=origin.get("garden_card_id", ""),
                          page_fields=PAGE_FIELDS, page_groups=PAGE_GROUPS,
                          wide_fields=WIDE_FIELDS, full_fields=FULL_FIELDS,
                          entry_types=cards.list_entry_types(conn), **ctx)
        finally:
            conn.close()

    async def _payload_from_form(request: Request, base: dict | None = None) -> dict:
        form = await request.form()
        if "payload_json" in form:
            try:
                payload = json.loads(str(form["payload_json"]))
            except json.JSONDecodeError:
                raise HTTPException(400, "payload_json 不是合法 JSON")
            if not isinstance(payload, dict):
                raise HTTPException(400, "payload_json 顶层必须是对象")
            # JSON 原格式保存同样走结构校验：类型不符/未知键直接拒绝，
            # 不允许对象被字符串化塞进文本栏（导入事故复盘）
            errors = v3mod.validate_card(payload, require_name=False)
            if errors:
                raise HTTPException(400, "；".join(errors))
            return payload
        # 页面模式：在原内容上按字段覆盖，页面上没有的字段
        # （character_book / life_form / extensions）保持原样，不会被保存冲掉
        payload = v3mod.empty_payload()
        if base:
            payload.update(base)
        for key, _ in PAGE_FIELDS:
            if key not in KV_FIELDS or key in form:
                payload[key] = str(form.get(key, "")).strip()
        for field in KV_FIELDS:
            ks = [str(s).strip() for s in form.getlist(f"{field}__k")]
            vs = [str(s).strip() for s in form.getlist(f"{field}__v")]
            if ks or vs:
                pairs = [(k, v) for k, v in zip(ks, vs) if k or v]
                previous = payload.get(field, "")
                original_pairs = v3mod.parse_kv_lines(previous) or ([("", previous.strip())] if previous.strip() else [])
                if pairs != original_pairs:
                    payload[field] = "\n".join(f"{k}｜{v}" if k else v for k, v in pairs)
        cf_raw = str(form.get("custom_fields_json", "")).strip()
        if cf_raw:
            try:
                cf = json.loads(cf_raw)
            except json.JSONDecodeError:
                raise HTTPException(400, "自定义字段不是合法 JSON 数组")
            if not isinstance(cf, list):
                raise HTTPException(400, "自定义字段必须是 JSON 数组")
            errors = v3mod.validate_card({"custom_fields": cf}, require_name=False)
            if errors:
                raise HTTPException(400, "；".join(errors))
            payload["custom_fields"] = cf
        alt = str(form.get("alternate_greetings", "")).strip().replace("\r\n", "\n").replace("\r", "\n")
        payload["alternate_greetings"] = [g for g in alt.split("\n---\n") if g.strip()] if alt else []
        payload["tags"] = [t.strip() for t in str(form.get("tags", "")).split(",") if t.strip()]
        return payload

    @app.get("/cards/{card_id}/edit", response_class=HTMLResponse)
    def card_edit(card_id: str):
        conn = db()
        try:
            card = cards.get_card(conn, card_id)
            if not card:
                raise HTTPException(404, "卡片不存在")
            return render("card_form.html", active="cards", card=card,
                          payload=v3mod.empty_payload() | card["payload"],
                          page_fields=PAGE_FIELDS, page_groups=PAGE_GROUPS,
                          wide_fields=WIDE_FIELDS)
        finally:
            conn.close()

    @app.post("/cards/{card_id}/edit")
    async def card_update(card_id: str, request: Request):
        if card_id == cards.SAMPLE_CARD_ID:
            raise HTTPException(400, "样例卡不能直接修改，请先克隆再编辑")
        conn = db()
        try:
            current = cards.get_card(conn, card_id)
            if not current:
                raise HTTPException(404, "卡片不存在")
            try:
                payload = await _payload_from_form(request, current["payload"])
            except HTTPException as exc:
                return _back_with_toast(request, f"保存失败：{exc.detail}")
            note = (await request.form()).get("change_note", "")
            cards.update_card(conn, card_id, payload,
                              payload.get("name") or "未命名",
                              payload.get("nickname") or "", str(note))
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    @app.post("/cards/{card_id}/versions")
    def card_version_create(card_id: str, request: Request,
                             version_name: str = Form(...)):
        if card_id == cards.SAMPLE_CARD_ID:
            raise HTTPException(400, "范例卡不能派生版本")
        conn = db()
        try:
            try:
                version_id = cards.clone_card(
                    conn, settings.assets_dir, card_id, version_name=version_name,
                )
            except (KeyError, ValueError, sqlite3.IntegrityError) as exc:
                return _back_with_toast(request, str(exc), "error")
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{version_id}?edit=1", status_code=303)

    @app.post("/cards/{card_id}/version-name")
    def card_version_rename(card_id: str, request: Request,
                            version_name: str = Form(...)):
        conn = db()
        try:
            try:
                cards.rename_card_version(conn, card_id, version_name)
            except KeyError:
                raise HTTPException(404, "版本不存在")
            except (ValueError, sqlite3.IntegrityError) as exc:
                return _back_with_toast(request, str(exc), "error")
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    # ------------------------------------------------------------ 卡片管理

    @app.post("/cards/{card_id}/pin")
    def card_pin(card_id: str, pinned: bool = Form(False)):
        if card_id == cards.SAMPLE_CARD_ID:
            raise HTTPException(400, "样例卡固定置顶")
        conn = db()
        try:
            cards.set_pinned(conn, card_id, pinned)
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    @app.post("/cards/{card_id}/privacy")
    def card_privacy(card_id: str, private: bool = Form(False)):
        if card_id == cards.SAMPLE_CARD_ID:
            raise HTTPException(400, "范例卡不能设置私密状态")
        conn = db()
        try:
            if not cards.get_card_any(conn, card_id):
                raise HTTPException(404, "卡片不存在")
            cards.set_private(conn, card_id, private)
        finally:
            conn.close()
        suffix = "?showcase_privacy=1" if private and showcase_enabled else ""
        return RedirectResponse(f"/cards/{card_id}{suffix}", status_code=303)

    @app.post("/cards/{card_id}/group")
    def card_group(card_id: str, group_name: str = Form("")):
        conn = db()
        try:
            cards.set_group(conn, card_id, group_name.strip() or None)
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    @app.post("/cards/bulk")
    def card_bulk(request: Request, action: str = Form(...), card_ids: list[str] = Form(default=[]),
                  group_name: str = Form("")):
        conn = db()
        try:
            count = cards.bulk_update(conn, card_ids, action, group_name)
        except ValueError as exc:
            return _back_with_toast(request, str(exc))
        finally:
            conn.close()
        message = {
            "group": f"已将 {count} 张人设卡移入「{group_name.strip()}」",
            "ungroup": f"已将 {count} 张人设卡移出分组",
            "trash": f"已将 {count} 张人设卡及其派生版本移入回收站",
        }[action]
        return _back_with_toast(request, message, "ok")

    @app.post("/cards/{card_id}/delete")
    def card_delete(card_id: str, version_only: bool = Form(False)):
        if card_id == cards.SAMPLE_CARD_ID:
            raise HTTPException(400, "样例卡不能删除")
        conn = db()
        try:
            root_id = cards.get_card_version_info(conn, card_id)["root_card_id"]
            if version_only and root_id == card_id:
                raise HTTPException(400, "此入口只用于回收分卡")
            cards.soft_delete(conn, card_id)
        finally:
            conn.close()
        if root_id != card_id:
            query = urlencode({"toast": "分卡已移入回收站", "toast_kind": "ok"})
            return RedirectResponse(f"/cards/{root_id}?{query}", status_code=303)
        return RedirectResponse("/cards", status_code=303)

    @app.post("/cards/{card_id}/sample/refresh")
    def sample_refresh(card_id: str):
        """按当前通用模型的全部字段重新生成样例卡内容。"""
        if card_id != cards.SAMPLE_CARD_ID:
            raise HTTPException(404, "只有样例卡支持更新字段")
        conn = db()
        try:
            cards.refresh_sample_card(conn, v3mod.sample_payload())
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    # ------------------------------------------------------------ 字段合并（样例卡入口）

    merge_labels = {k: v for k, v in PAGE_FIELDS if k != "name"}

    def _merge_page(conn, sources: list[str], target: str, error: str = "",
                    done: str = "", status: int = 200):
        preview, preview_error = None, ""
        if sources or target:
            try:
                preview = merge_mod.plan(conn, merge_labels, sources, target)
            except merge_mod.MergeError as exc:
                preview_error = str(exc)
        resp = render("field_merge.html", active="cards", card=None,
                      catalog=merge_mod.catalog(conn, merge_labels),
                      sources=sources, target=target, preview=preview,
                      error=error or preview_error, done=done,
                      target_label=(merge_mod.ref_label(target, merge_labels)
                                    if target in sources else ""),
                      sample_card_id=cards.SAMPLE_CARD_ID)
        resp.status_code = status
        return resp

    @app.get("/fields/merge", response_class=HTMLResponse)
    def field_merge_page(src: list[str] = Query(default=[]), target: str = "",
                         done: str = ""):
        conn = db()
        try:
            return _merge_page(conn, src, target, done=done)
        finally:
            conn.close()

    @app.post("/fields/merge/apply")
    def field_merge_apply(src: list[str] = Form(default=[]), target: str = Form(""),
                          mode: str = Form("simple"),
                          card_ids: list[str] = Form(default=[])):
        conn = db()
        try:
            try:
                result = merge_mod.apply(conn, merge_labels, src, target, mode, card_ids)
            except merge_mod.AIMergeNotConfigured as exc:
                return _merge_page(conn, src, target, error=str(exc), status=501)
            except merge_mod.MergeError as exc:
                return _merge_page(conn, src, target, error=str(exc), status=400)
        finally:
            conn.close()
        return RedirectResponse(f"/fields/merge?done={result['updated']}", status_code=303)

    @app.post("/cards/{card_id}/restore")
    def card_restore(card_id: str):
        conn = db()
        try:
            renamed = cards.restore_card(conn, card_id)
        except KeyError:
            raise HTTPException(404, "卡片不存在")
        finally:
            conn.close()
        target = f"/cards/{card_id}"
        if renamed:
            names = "、".join(f"「{new_name}」" for _, new_name in renamed)
            query = urlencode({"toast": f"原版本名已被占用，已恢复为 {names}", "toast_kind": "ok"})
            target += f"?{query}"
        return RedirectResponse(target, status_code=303)

    @app.post("/cards/{card_id}/purge")
    def card_purge(card_id: str, request: Request):
        conn = db()
        try:
            count, failures = cards.purge_card(conn, settings.assets_dir, card_id)
        except KeyError:
            raise HTTPException(404, "卡片不存在")
        except ValueError as exc:
            return _back_with_toast(request, str(exc), fallback="/cards?trash=1")
        finally:
            conn.close()
        toast = f"已彻底删除 {count} 张卡片"
        if failures:
            toast += f"，有 {failures} 个附件文件未能清理"
        query = urlencode({"trash": 1, "toast": toast, "toast_kind": "error" if failures else "ok"})
        return RedirectResponse(f"/cards?{query}", status_code=303)

    @app.post("/cards/{card_id}/clone")
    def card_clone(card_id: str):
        conn = db()
        try:
            new_id = cards.clone_card(conn, settings.assets_dir, card_id)
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{new_id}", status_code=303)

    # ------------------------------------------------------------ 词条

    @app.post("/cards/{card_id}/entries")
    async def entry_add(card_id: str, request: Request):
        form = await request.form()
        entry_type = str(form.get("entry_type", "text"))
        title = str(form.get("title", ""))
        keys = [k.strip() for k in str(form.get("keys", "")).split(",") if k.strip()]
        content = str(form.get("content_text", "")) or None
        conn = db()
        try:
            # 注意：form() 返回的是 starlette 的 UploadFile，用 fastapi.UploadFile
            # 做 isinstance 判定恒为 False（它是子类），这里必须用父类判断。
            upload = form.get("file")
            has_file = isinstance(upload, StarletteUploadFile) and bool(upload.filename)
            asset = None
            if entry_type in ("image", "file"):
                if not has_file:
                    return _back_with_toast(
                        request, f"「{entry_type}」词条需要选择文件后再上传")
                data = await upload.read()
                mime = upload.content_type or "application/octet-stream"
                try:
                    asset_id = cards.save_asset(conn, settings.assets_dir, card_id, data, mime,
                                                kind="image" if entry_type == "image" else "file")
                except ValueError as exc:
                    return _back_with_toast(request, str(exc))
                asset = cards.get_asset(conn, asset_id)
            try:
                cards.add_entry(conn, card_id, entry_type, title, keys, content, asset)
            except ValueError as exc:
                return _back_with_toast(request, str(exc))
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    @app.post("/entries/{entry_id}/delete")
    def entry_delete(entry_id: str):
        conn = db()
        try:
            row = conn.execute("SELECT card_id FROM card_entries WHERE entry_id=?",
                               (entry_id,)).fetchone()
            card_id = row["card_id"] if row else ""
            cards.delete_entry(conn, entry_id)
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    # ------------------------------------------------------------ 视觉栏（四槽位 + 自定义）

    @app.post("/cards/{card_id}/gallery")
    async def gallery_upload(card_id: str, request: Request):
        form = await request.form()
        slot = str(form.get("slot", "custom"))
        known = {k for k, _, _ in GALLERY_SLOTS} | {"custom"}
        if slot not in known:
            return _back_with_toast(request, f"未知的图片槽位：{slot}")
        label = next((l for k, l, _ in GALLERY_SLOTS if k == slot), "自定义图片")
        upload = form.get("file")
        if not (isinstance(upload, StarletteUploadFile) and upload.filename):
            return _back_with_toast(request, "请先选择或粘贴图片")
        data = await upload.read()
        mime = upload.content_type or "image/png"
        if slot == "avatar":
            try:
                data, mime = _square_avatar(data)
            except ValueError as exc:
                return _back_with_toast(request, str(exc))
        elif not mime.startswith("image/"):
            return _back_with_toast(request, "视觉栏只接受图片文件")
        conn = db()
        try:
            try:
                cards.save_asset(conn, settings.assets_dir, card_id, data, mime, kind=slot)
            except ValueError as exc:
                return _back_with_toast(request, str(exc))
        finally:
            conn.close()
        return _back_with_toast(request, f"{label}已更新", "ok")

    @app.post("/assets/{asset_id}/delete")
    def asset_delete(asset_id: str, request: Request):
        conn = db()
        try:
            cards.delete_asset(conn, settings.assets_dir, asset_id)
        finally:
            conn.close()
        return _back_with_toast(request, "图片已删除", "ok")

    @app.get("/assets/{asset_id}")
    def asset_download(asset_id: str):
        conn = db()
        try:
            asset = cards.get_asset(conn, asset_id)
        finally:
            conn.close()
        if not asset:
            raise HTTPException(404, "资源不存在")
        path = settings.assets_dir / asset["rel_path"]
        if not path.exists():
            raise HTTPException(404, "资源文件缺失")
        mime = asset["mime"]
        if mime == "image/*":
            try:
                mime, _ = library_mod.image_type(path.read_bytes())
            except (OSError, ValueError):
                mime = ""
        if mime in {value[0] for value in library_mod.IMAGE_FORMATS.values()}:
            return FileResponse(path, media_type=mime, headers={"X-Content-Type-Options": "nosniff"})
        return FileResponse(path, media_type="application/octet-stream", filename=f"{asset_id}.bin")

    # ------------------------------------------------------------ 导出与框架 JSON

    @app.get("/cards/{card_id}/export", response_class=HTMLResponse)
    def export_page(card_id: str):
        conn = db()
        try:
            card = cards.get_card(conn, card_id)
            if not card:
                raise HTTPException(404, "卡片不存在")
            other_formats = [f for f in exporters_mod.list_exporters() if f["format"] not in ("v3", "sillytavern")]
            return render("export.html", active="cards", card=card, other_formats=other_formats)
        finally:
            conn.close()

    def _export_data(card_id: str):
        conn = db()
        try:
            card = cards.get_card(conn, card_id)
            if not card:
                raise HTTPException(404, "卡片不存在")
            entries = cards.list_entries(conn, card_id)
            asset_files = []
            for e in entries:
                if e.get("rel_path"):
                    p = settings.assets_dir / e["rel_path"]
                    if p.exists():
                        asset_files.append((e["rel_path"], p.read_bytes()))
            for a in conn.execute(
                "SELECT rel_path FROM card_assets WHERE card_id=?", (card_id,)
            ).fetchall():
                p = settings.assets_dir / a["rel_path"]
                if p.exists() and all(rp != a["rel_path"] for rp, _ in asset_files):
                    asset_files.append((a["rel_path"], p.read_bytes()))
            original = conn.execute("SELECT rel_path FROM v3_originals WHERE card_id=?", (card_id,)).fetchone()
            if original:
                from .backup import safe_path
                p = safe_path(settings.assets_dir, original["rel_path"])
                if p.is_file():
                    asset_files.append((original["rel_path"], p.read_bytes()))
            extensions = dict(card["payload"].get("extensions") or {})
            soundsea_ext = dict(extensions.get("soundsea") or {})
            source = dict(soundsea_ext.get("source") or {})
            source["card_id"] = source.get("card_id") or card_id
            source["revision"] = str(card["current_revision"])
            soundsea_ext["source"] = source
            extensions["soundsea"] = soundsea_ext
            card["payload"]["extensions"] = extensions
            return card, entries, asset_files
        finally:
            conn.close()

    @app.get("/cards/{card_id}/export.json")
    def export_json(card_id: str):
        card, _, _ = _export_data(card_id)
        data = json.dumps(v3mod.build_v3(card["payload"]), ensure_ascii=False, indent=2)
        return Response(content=data, media_type="application/json",
                        headers=_attachment_headers(
                            _card_export_filename(card, card_id, "json"),
                            f"{card_id}.json",
                        ))

    @app.get("/cards/{card_id}/export-group.json")
    def export_card_group(card_id: str):
        with closing(db()) as conn:
            conn.execute("BEGIN")
            card = cards.get_card(conn, card_id)
            root = cards.get_card(conn, card["root_card_id"]) if card else None
            if not root:
                raise HTTPException(404, "主卡不存在")
            try:
                group = card_groups.export_group(conn, root)
                data = json.dumps(group, ensure_ascii=False, indent=2).encode()
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
        if len(data) > card_groups.MAX_BYTES:
            raise HTTPException(400, "此卡组超过单个 JSON 支持的 2 MiB")
        return Response(data, media_type="application/json",
                        headers=_attachment_headers(_card_export_filename(root, root["card_id"], "json", "卡组"),
                                                    "soundsea_card_group.json"))

    @app.get("/cards/{card_id}/export.md")
    def export_md(card_id: str):
        card, entries, _ = _export_data(card_id)
        return Response(
            content=v3mod.render_markdown(card["payload"], card_id, entries),
            media_type="text/markdown; charset=utf-8",
            headers=_attachment_headers(
                _card_export_filename(card, card_id, "md"), f"{card_id}.md",
            ))

    @app.get("/cards/{card_id}/export.zip")
    def export_zip(card_id: str):
        card, entries, asset_files = _export_data(card_id)
        data = v3mod.build_zip(card["payload"], card_id, entries, asset_files)
        return Response(content=data, media_type="application/zip",
                        headers=_attachment_headers(
                            _card_export_filename(card, card_id, "zip"), f"{card_id}.zip",
                        ))

    @app.get("/cards/{card_id}/export/{fmt}.json")
    def export_other_format(card_id: str, fmt: str):
        card, _, _ = _export_data(card_id)
        try:
            data = exporters_mod.export(fmt, card["payload"])
        except NotImplementedError as exc:
            raise HTTPException(501, str(exc))
        except ValueError as exc:
            raise HTTPException(404, str(exc))
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        filename = _card_export_filename(card, card_id, "json", fmt)
        return Response(content=payload, media_type="application/json",
                        headers=_attachment_headers(filename, f"{card_id}.{fmt}.json"))

    # ------------------------------------------------------------ 导入（入口在各自 tab 内）

    def _back_with_toast(request: Request, message: str, kind: str = "error",
                         fallback: str = "/cards") -> RedirectResponse:
        """回到来源页并在右侧弹出提示。只接受站内路径，防止开放跳转。"""
        ref = urlsplit(request.headers.get("referer") or "")
        if (not ref.path.startswith("/") or ref.path.startswith("//")
                or (ref.netloc and ref.netloc != request.url.netloc)):
            ref = urlsplit(fallback)
        path = ref.path
        query = [(k, v) for k, v in parse_qsl(ref.query) if k not in ("toast", "toast_kind")]
        query += [("toast", message[:600]), ("toast_kind", kind)]
        return RedirectResponse(f"{path}?{urlencode(query)}", status_code=303)

    def _detect_kind(raw, kind: str) -> str:
        """按文件里的 spec 自动判断格式，选错下拉框也能导入；
        没有 spec 的一律按自由 JSON（AI 车卡）映射。"""
        spec = raw.get("spec") if isinstance(raw, dict) else None
        if spec == v3mod.SPEC:
            return "framework"
        if spec == v3mod.V3_SPEC:
            return "v3"
        return "freeform" if isinstance(raw, dict) else kind

    def _import_preview_conn(raw_json_bytes: bytes, kind: str) -> dict:
        try:
            raw = json.loads(raw_json_bytes.decode("utf-8-sig"))
        except Exception:
            raise HTTPException(400, "文件不是合法的 JSON，可能被截断或编码不是 UTF-8")
        if isinstance(raw, dict) and raw.get("spec") == card_groups.SPEC:
            try:
                group = card_groups.parse(raw)
                digest = card_groups.signature(group)
            except (ValueError, RecursionError) as exc:
                raise HTTPException(400, str(exc) or "卡组格式不符") from None
            return {"kind": "group", "group": group, "digest": digest,
                    "summary": {"name": group["main"]["payload"]["name"], "kind": "角色卡组"}}
        kind = _detect_kind(raw, kind)
        try:
            if kind == "v3":
                payload = v3mod.parse_v3(raw, "", "")
                summary = {"name": payload.get("name", ""), "kind": "V3 角色卡"}
            elif kind == "framework":
                payload = v3mod.parse_framework(raw)
                summary = {"name": payload.get("name", ""), "kind": "框架 JSON"}
            elif kind == "freeform":
                payload = v3mod.parse_freeform(raw)
                summary = {"name": payload.get("name", ""), "kind": "自由 JSON"}
            else:
                raise HTTPException(400, f"未知导入类型: {kind}")
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise HTTPException(400, str(exc) or "文件结构不符合预期")
        return {"payload": payload, "summary": summary, "kind": kind}

    def card_import_status(conn, candidate):
        same = conn.execute("SELECT card_id FROM v3_originals WHERE sha256=? LIMIT 1",
                            (candidate["digest"],)).fetchone()
        if same:
            return "重复，打开已有卡片", same[0]
        source = (((candidate["payload"].get("extensions") or {}).get("soundsea") or {}).get("source") or {})
        source_id = source.get("card_id")
        if isinstance(source_id, str) and source_id:
            row = conn.execute(
                "SELECT c.card_id,c.current_revision FROM cards c JOIN card_revisions r ON c.card_id=r.card_id "
                "AND c.current_revision=r.revision WHERE c.card_id=? "
                "OR json_extract(r.payload_json,'$.extensions.soundsea.source.card_id')=? LIMIT 1",
                (source_id, source_id),
            ).fetchone()
            if row:
                incoming = source.get("revision") or "未注明"
                return f"同 ID，来稿修订 {incoming}，保留既有修订 {row[1]}", row[0]
        return "新增", ""

    def stage_original(token, content):
        digest = cards.sha256_bytes(content)
        path = settings.cache_dir / "import-previews" / token / digest
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return digest

    def install_original(token, digest):
        from .backup import SHA256
        if not SHA256.fullmatch(digest) or not re.fullmatch(r"[0-9a-f]{32}", token):
            raise HTTPException(400, "导入预览已失效")
        try:
            content = (settings.cache_dir / "import-previews" / token / digest).read_bytes()
        except OSError:
            raise HTTPException(409, "预览原件已清理，请重新预览")
        if cards.sha256_bytes(content) != digest:
            raise HTTPException(409, "预览原件已变化，请重新预览")
        rel = f"originals/{digest}.json"
        path = settings.assets_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file():
            temp = path.with_name(f".{secrets.token_hex(16)}.part")
            try:
                temp.write_bytes(content)
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        elif cards.sha256_bytes(path.read_bytes()) != digest:
            raise HTTPException(409, "原件校验失败")
        return rel, len(content)

    @app.post("/import/card", response_class=HTMLResponse)
    async def import_card_preview(request: Request, file: list[UploadFile], kind: str = Form("v3")):
        rows, valid = [], []
        available = None
        if len(file) > 100:
            return _back_with_toast(request, "每次最多导入 100 张卡")
        token = secrets.token_hex(16)
        with closing(db()) as conn:
            for upload in file:
                name = upload.filename or "文件"
                try:
                    content = await upload.read(card_groups.MAX_BYTES + 1)
                    if len(content) > card_groups.MAX_BYTES:
                        raise HTTPException(400, "单个 JSON 超过 2 MiB")
                    parsed = _import_preview_conn(content, kind)
                except HTTPException as exc:
                    if len(file) == 1:
                        return _back_with_toast(request, f"「{name}」导入失败：{exc.detail}")
                    rows.append({"filename": name, "error": exc.detail})
                    continue
                if parsed["kind"] == "group":
                    candidate = {"group": parsed["group"], "kind": "group", "digest": parsed["digest"]}
                    if available is None:
                        available = card_groups.roots(conn)
                    existing = check_idempotent(conn, f"card-group:{candidate['digest']}")
                    matches = card_groups.matching_roots(parsed["summary"]["name"], available)
                    outcome = "已导入，跳过" if existing else ""
                    group_fields = {"is_group": True, "matches": matches, "group": parsed["group"],
                                    "existing": existing, "index": len(valid)}
                else:
                    candidate = {"payload": parsed["payload"], "kind": parsed["kind"],
                                 "digest": stage_original(token, content)}
                    outcome, _ = card_import_status(conn, candidate)
                    group_fields = {}
                rows.append({"filename": name, "outcome": outcome, **parsed["summary"], **group_fields})
                valid.append(candidate)
            if valid:
                record_idempotent(conn, f"card-preview:{token}", {"batch": valid})
        if len(file) > 1 or available is not None:
            return render("import_batch.html", active="cards", rows=rows, count=len(valid), token=token,
                          group_targets=available or [])
        return render("import_card_preview.html", active="cards", payload=parsed["payload"],
                      summary=parsed["summary"], token=token, filename=name, outcome=outcome)

    @app.post("/import/card/confirm")
    async def import_card_confirm(request: Request, token: str = Form(...)):
        form = await request.form()
        return await run_in_threadpool(_confirm_card_import, token, form)

    def _confirm_card_import(token, form):
        key = f"card-import:{token}"
        with closing(db()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            result = check_idempotent(conn, key)
            if not result:
                preview = check_idempotent(conn, f"card-preview:{token}")
                if not preview or not all("digest" in e for e in preview.get("batch", [{}])):
                    raise HTTPException(400, "确认令牌无效，请重新预览")
                ids = []
                created = 0
                outcomes = []
                has_groups = False
                for index, entry in enumerate(preview["batch"]):
                    if entry["kind"] == "group":
                        has_groups = True
                        name = entry["group"]["main"]["payload"]["name"]
                        group_key = f"card-group:{entry['digest']}"
                        saved = check_idempotent(conn, group_key)
                        action = form.get(f"group_choice_{index}")
                        if saved:
                            ids.append(saved["card_id"])
                            outcomes.append({"name": name, "message": "已导入，跳过", "card_id": saved["card_id"]})
                            continue
                        if action == "skip":
                            outcomes.append({"name": name, "message": "已跳过"})
                            continue
                        if not (action == "new" or isinstance(action, str) and action.startswith("attach:") and action[7:]):
                            outcomes.append({"name": name, "error": "请重新预览并选择导入方式"})
                            continue
                        conn.execute("SAVEPOINT import_card_group")
                        try:
                            saved = card_groups.import_group(conn, entry["group"], action[7:] if action != "new" else None)
                            record_idempotent(conn, group_key, saved, commit=False)
                        except (ValueError, sqlite3.IntegrityError) as exc:
                            conn.execute("ROLLBACK TO import_card_group")
                            message = str(exc) if isinstance(exc, ValueError) else "卡组保存冲突，请重新预览"
                            outcomes.append({"name": name, "error": message})
                        else:
                            ids.append(saved["card_id"])
                            created += saved["count"]
                            message = f"新增 {saved['count']} 张，已保存为草稿" if saved["count"] else "已有相同内容，跳过"
                            outcomes.append({"name": name, "message": message, "card_id": saved["card_id"]})
                        finally:
                            conn.execute("RELEASE import_card_group")
                        continue
                    _, existing = card_import_status(conn, entry)
                    if existing:
                        ids.append(existing)
                        continue
                    digest = entry["digest"]
                    rel, _ = install_original(token, digest)
                    payload = entry["payload"]
                    card_id = cards.create_card(conn, payload.get("name") or "未命名", payload,
                                               "v3" if entry["kind"] == "v3" else "manual",
                                               payload.get("nickname") or "", "确认导入", commit=False)
                    conn.execute("INSERT INTO v3_originals VALUES (?,?,?,?)",
                                 (card_id, rel, digest, cards.utcnow()))
                    ids.append(card_id)
                    created += 1
                result = {"card_id": ids[0] if ids else "", "count": created, "total": len(ids)}
                if has_groups:
                    result["groups"] = outcomes
                record_idempotent(conn, key, result, commit=False)
        if "groups" in result and (result["total"] != 1 or any(row.get("error") for row in result["groups"])):
            page = render("import_group_result.html", active="cards", results=result["groups"], count=result["count"])
            if not result["total"] and any(row.get("error") for row in result["groups"]):
                page.status_code = 409
            return page
        if "groups" in result:
            outcome = next((row["message"] for row in result["groups"] if row.get("card_id")), "")
            suffix = "?" + urlencode({"toast": outcome, "toast_kind": "ok"}) if outcome else ""
            return RedirectResponse(f"/cards/{result['card_id']}{suffix}", status_code=303)
        if result.get("total", 1) > 1:
            query = urlencode({"toast": f"新增 {result['count']} 张，跳过 {result['total'] - result['count']} 张",
                               "toast_kind": "ok"})
            return RedirectResponse(f"/cards?{query}", status_code=303)
        return RedirectResponse(f"/cards/{result['card_id']}", status_code=303)

    # ------------------------------------------------------------ 模组

    @app.get("/modules", response_class=HTMLResponse)
    def module_list():
        conn = db()
        try:
            sample_path = EXAMPLES_DIR / "soundsea_module_sample.json"
            if not private and sample_path.is_file():
                modules_mod.ensure_sample_module(
                    conn, json.loads(sample_path.read_text(encoding="utf-8"))
                )
            return render("modules.html", active="modules",
                          modules=modules_mod.list_modules(conn))
        finally:
            conn.close()

    @app.post("/modules/import", response_class=HTMLResponse)
    async def module_import_preview(file: UploadFile):
        try:
            content = await file.read(8 * 1024**2 + 1)
            if len(content) > 8 * 1024**2:
                raise ValueError("模组文件超过 8 MiB")
            raw = json.loads(content.decode("utf-8-sig"))
            raw = modules_mod.parse_module(raw)
        except json.JSONDecodeError:
            raise HTTPException(400, "文件不是合法 JSON")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        token = secrets.token_hex(16)
        manifest = raw["module"]["manifest"]
        conn = db()
        try:
            digest = stage_original(token, content)
            existing = modules_mod.module_exists(conn, manifest["mod_id"])
            identical = conn.execute(
                "SELECT 1 FROM attachments WHERE owner_type='module' AND owner_id=? AND sha256=?",
                (manifest["mod_id"], digest),
            ).fetchone()
            outcome = ("重复，打开已有模组" if identical else "同 ID，保留既有版本") if existing else "新增"
            record_idempotent(conn, f"module-preview:{token}", {"raw": raw, "digest": digest})
        finally:
            conn.close()
        return render("module_import_preview.html", active="modules",
                      manifest=manifest, raw=raw, token=token, filename=file.filename, outcome=outcome)

    @app.post("/modules/import/confirm")
    def module_import_confirm(token: str = Form(...)):
        key = f"module-import:{token}"
        with closing(db()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            cached = check_idempotent(conn, key)
            if cached:
                return RedirectResponse(f"/modules/{cached['module_id']}", status_code=303)
            preview = check_idempotent(conn, f"module-preview:{token}")
            if not preview or "digest" not in preview:
                raise HTTPException(400, "确认令牌无效，请重新预览")
            mod_id = preview["raw"]["module"]["manifest"]["mod_id"]
            if not modules_mod.module_exists(conn, mod_id):
                digest = preview["digest"]
                rel, size = install_original(token, digest)
                modules_mod.import_module(conn, preview["raw"], commit=False)
                conn.execute("INSERT INTO attachments VALUES (?,?,?,?,?,?,?)",
                             (cards.new_id("original"), "module", mod_id, rel, digest, size, cards.utcnow()))
            record_idempotent(conn, key, {"module_id": mod_id}, commit=False)
        return RedirectResponse(f"/modules/{mod_id}", status_code=303)

    @app.get("/modules/{mod_id}", response_class=HTMLResponse)
    def module_detail(mod_id: str, edit: bool = False):
        conn = db()
        try:
            if not private and mod_id == modules_mod.SAMPLE_MODULE_ID:
                sample_path = EXAMPLES_DIR / "soundsea_module_sample.json"
                if sample_path.is_file():
                    modules_mod.ensure_sample_module(
                        conn, json.loads(sample_path.read_text(encoding="utf-8"))
                    )
            module = modules_mod.get_module(conn, mod_id)
            if not module:
                raise HTTPException(404, "模组不存在")
            if edit and module["is_sample"]:
                return RedirectResponse(f"/modules/{mod_id}", status_code=303)
            cast_cards = []
            raw = module["raw"]
            for slot in (raw.get("cast") or []):
                card = cards.get_card(conn, slot.get("card_id", ""))
                if card:
                    cast_cards.append(card)
            return render("module_detail.html", active="modules", module=module,
                          modules=modules_mod.list_modules(conn),
                          revisions=modules_mod.list_module_revisions(conn, mod_id),
                          cast_cards=[c for c in cast_cards if c], edit=edit)
        finally:
            conn.close()

    @app.post("/modules/{mod_id}/clone")
    def module_clone(mod_id: str):
        conn = db()
        try:
            try:
                cloned = modules_mod.clone_module(conn, settings.assets_dir, mod_id)
            except KeyError as exc:
                raise HTTPException(404, str(exc))
        finally:
            conn.close()
        return RedirectResponse(f"/modules/{cloned}?edit=1", status_code=303)

    @app.post("/modules/{mod_id}/assets/{kind}/upload")
    async def module_asset_upload(mod_id: str, kind: str, request: Request):
        form = await request.form()
        upload = form.get("file")
        if not (isinstance(upload, StarletteUploadFile) and upload.filename):
            return _back_with_toast(request, "请选择图片", fallback=f"/modules/{mod_id}?edit=1")
        data = await upload.read(library_mod.MAX_BYTES + 1)
        conn = db()
        try:
            try:
                creating = kind == "custom"
                if creating:
                    kind = "custom:" + str(form.get("title", "")).strip()
                modules_mod.save_module_asset(conn, settings.assets_dir, mod_id, kind, data,
                                              create_only=creating)
            except LookupError as exc:
                raise HTTPException(404, str(exc))
            except ValueError as exc:
                return _back_with_toast(request, str(exc), fallback=f"/modules/{mod_id}?edit=1")
        finally:
            conn.close()
        return _back_with_toast(request, "模组图片已更新", "ok", fallback=f"/modules/{mod_id}?edit=1")

    @app.post("/modules/{mod_id}/assets/{asset_id}/delete")
    def module_asset_delete(mod_id: str, asset_id: str, request: Request):
        conn = db()
        try:
            if mod_id == modules_mod.SAMPLE_MODULE_ID:
                raise HTTPException(403, "范例模组只读")
            removed = modules_mod.delete_module_asset(
                conn, settings.assets_dir, mod_id, asset_id
            )
        finally:
            conn.close()
        if not removed:
            raise HTTPException(404, "模组图片不存在")
        return _back_with_toast(request, "模组图片已移除", "ok", fallback=f"/modules/{mod_id}?edit=1")

    @app.get("/modules/{mod_id}/assets/{kind}")
    def module_asset_file(mod_id: str, kind: str):
        conn = db()
        try:
            asset = modules_mod.list_module_assets(conn, mod_id).get(kind)
        finally:
            conn.close()
        if not asset:
            raise HTTPException(404, "模组图片不存在")
        path = settings.assets_dir / asset["rel_path"]
        if not path.is_file():
            raise HTTPException(404, "模组图片文件缺失")
        return FileResponse(path, media_type=asset["mime"])

    @app.post("/modules/{mod_id}/edit")
    async def module_update(mod_id: str, request: Request):
        form = await request.form()
        conn = db()
        try:
            module = modules_mod.get_module(conn, mod_id)
            if not module:
                raise HTTPException(404, "模组不存在")
            raw = module["raw"]
            if "payload_json" in form:
                try:
                    raw = json.loads(str(form["payload_json"]))
                except json.JSONDecodeError:
                    raise HTTPException(400, "payload_json 不是合法 JSON")
            else:
                # 页面模式：manifest / 开场 / 世界字段最小集，其余保持原样
                manifest = raw["module"]["manifest"]
                manifest["name"] = str(form.get("name", manifest.get("name", ""))).strip()
                manifest["title_en"] = str(form.get("title_en", manifest.get("title_en", ""))).strip()
                manifest["description"] = str(form.get("description", manifest.get("description", ""))).strip()
                opening = raw["module"].setdefault("opening", {})
                opening["text"] = str(form.get("opening_text", opening.get("text", "")))
                world = raw["module"].setdefault("world", {})
                for key in ("premise", "era", "technology_and_magic", "atmosphere"):
                    if key in form:
                        world[key] = str(form[key])
                if "expansion_possibilities" in form:
                    world["expansion_possibilities"] = str(form["expansion_possibilities"])
                constraints = raw["module"].setdefault("constraints", {})
                for field, key in (("hard_constraints", "hard"), ("soft_constraints", "soft")):
                    if field in form:
                        constraints[key] = [line.strip() for line in str(form[field]).splitlines()
                                            if line.strip()]
                for field in ("creator_notes", "system_prompt", "research_instructions"):
                    if field in form:
                        raw["module"][field] = str(form[field]).strip()
            try:
                modules_mod.update_module(conn, mod_id, raw)
            except ValueError as exc:
                raise HTTPException(400, str(exc))
        finally:
            conn.close()
        return RedirectResponse(f"/modules/{mod_id}", status_code=303)

    @app.post("/modules/{mod_id}/privacy")
    def module_privacy(mod_id: str, private: bool = Form(False)):
        conn = db()
        try:
            if not modules_mod.get_module(conn, mod_id):
                raise HTTPException(404, "模组不存在")
            modules_mod.set_private(conn, mod_id, private)
        finally:
            conn.close()
        return RedirectResponse(f"/modules/{mod_id}", status_code=303)

    @app.get("/modules/{mod_id}/export.json")
    def module_export(mod_id: str):
        conn = db()
        try:
            module = modules_mod.get_module(conn, mod_id)
            if not module:
                raise HTTPException(404, "模组不存在")
            document = modules_mod.build_export(conn, module)
            manifest = (((module.get("raw") or {}).get("module") or {}).get("manifest") or {})
            module_name = manifest.get("name") or module.get("name", "")
            version = manifest.get("version") or f"修订{module['current_revision']}"
        finally:
            conn.close()
        data = json.dumps(document, ensure_ascii=False, indent=2)
        filename = _export_filename(
            "module", "模组", module_name, str(version), mod_id, "json",
        )
        return Response(content=data, media_type="application/json",
                        headers=_attachment_headers(filename, f"{mod_id}.json"))

    @app.post("/modules/{mod_id}/delete")
    def module_delete(mod_id: str):
        conn = db()
        try:
            modules_mod.delete_module(conn, mod_id)
        finally:
            conn.close()
        return RedirectResponse("/modules", status_code=303)

    # ------------------------------------------------------------ 声优图谱（次要入口，设置面板）

    @app.get("/settings/integration", response_class=HTMLResponse)
    def integration():
        client = seiyuu()
        health, error = None, None
        try:
            health = client.health()
        except SeiyuuError as exc:
            error = exc
        return render("integration.html", active="settings", health=health, error=error,
                      base_url=settings.seiyuu_base_url,
                      token_configured=bool(settings.seiyuu_token))

    @app.get("/import/seiyuu", response_class=HTMLResponse)
    def seiyuu_list(q: str = "", star: str = "", offset: int = Query(0, ge=0), online: bool = False):
        if star and star not in ("0", "1", "2", "3", "4", "5"):
            raise HTTPException(400, "星级必须为 0 至 5")
        star = int(star) if star else None
        client = seiyuu()
        try:
            lookup = None
            result = client.online_search(q=q, offset=offset) if online and q.strip() else (
                client.list_characters(q=q, star=star, offset=offset)
            )
            if online and q.strip():
                lookup = secrets.token_hex(16)
                with closing(db()) as conn:
                    record_idempotent(conn, f"online-preview:{lookup}", result)
            return render("seiyuu_list.html", active="settings", result=result, q=q,
                          star=star, offset=offset, error=None, online=online, lookup=lookup)
        except SeiyuuError as exc:
            conn = db()
            try:
                snaps = [dict(r) for r in conn.execute(
                    "SELECT s.*, c.name FROM seiyuu_snapshots s JOIN cards c ON c.card_id=s.card_id"
                ).fetchall()]
            finally:
                conn.close()
            return render("seiyuu_list.html", active="settings", result=None, q=q, star=star,
                          offset=offset, error=exc, local_snapshots=snaps)

    @app.get("/import/seiyuu/{source_id}", response_class=HTMLResponse)
    def seiyuu_preview(source_id: str, lookup: str = ""):
        client = seiyuu()
        try:
            detail = client.get_character(source_id)
        except SeiyuuError as exc:
            detail = None
            if exc.kind == "notfound" and lookup:
                with closing(db()) as conn:
                    online = check_idempotent(conn, f"online-preview:{lookup}") or {}
                item = next((item for item in online.get("items", []) if str(item.get("id")) == source_id), None)
                if item:
                    detail = {"name": item.get("name"), "id": source_id,
                              "summary": item.get("detail") if isinstance(item.get("detail"), str) else ""}
            if detail is None:
                return render("seiyuu_preview.html", active="settings", detail=None,
                              source_id=source_id, error=exc, token=None)
        token = secrets.token_hex(16)
        conn = db()
        try:
            existing = cards.snapshot_by_source(conn, source_id)
            previous = json.loads(existing["payload_json"]) if existing else {}
            changes = [(key, previous.get(key), detail.get(key)) for key in sorted(previous.keys() | detail.keys())
                       if previous.get(key) != detail.get(key)] if existing else []
            record_idempotent(conn, f"seiyuu-preview:{token}",
                              {"source_id": source_id, "detail": detail,
                               "previous": existing["payload_json"] if existing else None})
        finally:
            conn.close()
        return render("seiyuu_preview.html", active="settings", detail=detail,
                      source_id=source_id, error=None, token=token, existing=existing, changes=changes)

    @app.post("/import/seiyuu/{source_id}/confirm")
    def seiyuu_confirm(source_id: str, token: str = Form(...), refresh: bool = Form(False)):
        key = f"seiyuu-import:{token}"
        with closing(db()) as conn:
            cached = check_idempotent(conn, key)
            existing = cards.snapshot_by_source(conn, source_id)
            if cached or (existing and not refresh):
                card_id = (cached or existing)["card_id"]
                return RedirectResponse(f"/cards/{card_id}", status_code=303)
            preview = check_idempotent(conn, f"seiyuu-preview:{token}")
            if not preview or preview["source_id"] != source_id:
                raise HTTPException(400, "确认令牌无效")
            if refresh and (not existing or existing["payload_json"] != preview.get("previous")):
                raise HTTPException(409, "快照已变化，请重新预览")
        client = seiyuu()
        try:
            detail = preview["detail"] if refresh else client.import_character(source_id)
        except SeiyuuError as exc:
            raise HTTPException(exc.status, str(exc))
        if detail.get("id") and str(detail["id"]) != source_id:
            raise HTTPException(502, "图谱返回了不同角色")
        image = None
        status = "avatar_notfound"
        if detail.get("has_image"):
            try:
                image = client.get_image(source_id)
                mime, _ = library_mod.image_type(image)
            except (SeiyuuError, ValueError) as exc:
                image = None
                status = "avatar_" + (exc.kind if isinstance(exc, SeiyuuError) else "invalid")
                if isinstance(exc, SeiyuuError) and exc.retry_after is not None:
                    status += f"（{exc.retry_after} 秒后可重新预览）"
            else:
                status = "ok"
        stored_path = None
        try:
            with closing(db()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                cached = check_idempotent(conn, key)
                current = cards.snapshot_by_source(conn, source_id)
                if cached or (current and not refresh):
                    card_id = (cached or current)["card_id"]
                    return RedirectResponse(f"/cards/{card_id}", status_code=303)
                if refresh and (not current or current["payload_json"] != preview.get("previous")):
                    raise HTTPException(409, "快照已变化，请重新预览")
                if current:
                    card_id = current["card_id"]
                else:
                    payload = v3mod.empty_payload()
                    payload.update(name=detail.get("name") or "未命名",
                                   description=detail.get("summary") or detail.get("profile") or "")
                    card_id = cards.create_card(conn, payload["name"], payload, "seiyuu",
                                               change_note="声优图谱导入", commit=False)
                avatar_id = current["avatar_asset_id"] if current else None
                if image is not None:
                    kind = "source-avatar" if current else "avatar"
                    avatar_id = cards.save_asset(conn, settings.assets_dir, card_id, image, mime,
                                                 kind=kind, commit=False)
                    stored_path = settings.assets_dir / cards.get_asset(conn, avatar_id)["rel_path"]
                if current:
                    conn.execute(
                        "UPDATE seiyuu_snapshots SET imported_at=?,payload_json=?,avatar_asset_id=?,source_status=? "
                        "WHERE card_id=?", (cards.utcnow(), json.dumps(detail, ensure_ascii=False), avatar_id, status, card_id),
                    )
                else:
                    cards.save_snapshot(conn, card_id, source_id, detail, "v1", avatar_id, status, commit=False)
                record_idempotent(conn, key, {"card_id": card_id}, commit=False)
        except BaseException:
            if stored_path:
                stored_path.unlink(missing_ok=True)
            raise
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    if showcase_enabled:
        showcase.register(app, settings, db, render)
    return app


def build_app() -> FastAPI:
    """uvicorn 工厂入口（供 --reload 以导入字符串加载）。"""
    settings = load_settings(os.environ.get("SOUNDSEA_ENV_FILE", "app.env"))
    check_storage(settings)
    return create_app(settings)
