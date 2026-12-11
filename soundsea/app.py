"""FastAPI 应用：导航（人设卡/模组卡/记忆库+设置）、主从布局、双模式编辑、
模组导入、框架 JSON、健康检查与监控（design-v1 §1/§2/§5）。"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

import jinja2
from fastapi import FastAPI, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import DATA_VERSION, __version__, cards, merge as merge_mod, modules as modules_mod, v3 as v3mod
from .config import Settings, check_storage, load_settings
from .db import connect, migrate
from .seiyuu import SeiyuuClient, SeiyuuError

TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"
SOURCE_LABELS = {"manual": "自建", "v3": "V3", "seiyuu": "图谱", "module": "模组"}

# 页面模式编辑器字段（通用模型顶层），按语义分组以承载分组表单
PAGE_GROUPS = [
    ("身份", [
        ("name", "名字"), ("nickname", "昵称"), ("species", "种族"),
        ("gender", "性别"), ("identity", "身份"), ("age", "年龄/生命阶段"),
    ]),
    ("人设", [
        ("appearance", "外貌"), ("background", "背景"), ("personality", "性格"),
        ("speech_style", "说话方式"), ("description", "人设正文"),
    ]),
    ("情境", [
        ("scenario", "情境"), ("first_mes", "开场"), ("mes_example", "示例对话"),
    ]),
    ("关系", [
        ("player_relationship", "与玩家初始关系"), ("player_address", "称呼玩家"),
        ("player_calls_character", "玩家称呼角色"), ("intimacy_response", "亲密行为反应"),
    ]),
    ("创作与系统", [
        ("creator_notes", "创作者备注"), ("creator", "作者"),
        ("character_version", "卡版本"), ("system_prompt", "系统提示词"),
        ("post_history_instructions", "历史后指令"),
    ]),
]
PAGE_FIELDS = [pair for _, group in PAGE_GROUPS for pair in group]
WIDE_FIELDS = {"appearance", "background", "personality", "speech_style",
               "description", "scenario", "first_mes", "mes_example",
               "player_relationship", "intimacy_response",
               "creator_notes", "system_prompt", "post_history_instructions"}
# 单行输入但占满一行的字段
FULL_FIELDS = {"identity"}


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


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="声海回廊", version=__version__)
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
        migrate(conn)
        cards.ensure_sample_card(conn, v3mod.sample_payload)
        return conn

    def seiyuu() -> SeiyuuClient:
        return SeiyuuClient(settings.seiyuu_base_url, settings.seiyuu_token)

    def render(name: str, active: str = "", **ctx):
        banner = None
        try:
            seiyuu().health()
        except SeiyuuError as e:
            banner = (f"图谱离线（{e.kind}），展示本地快照"
                      if e.kind != "disabled" else None)
        except Exception:
            banner = "图谱状态未知"
        return HTMLResponse(env.get_template(name).render(
            banner=banner, active=active, version=__version__, **ctx))

    def check_idempotent(conn: sqlite3.Connection, key: str) -> dict | None:
        row = conn.execute(
            "SELECT result_json FROM idempotency_keys WHERE key=?", (key,)
        ).fetchone()
        return json.loads(row["result_json"]) if row else None

    def record_idempotent(conn: sqlite3.Connection, key: str, result: dict) -> None:
        conn.execute(
            "INSERT OR IGNORE INTO idempotency_keys(key, result_json, created_at)"
            " VALUES (?,?,?)",
            (key, json.dumps(result, ensure_ascii=False), cards.utcnow()),
        )
        conn.commit()

    def sidebar(conn: sqlite3.Connection, q: str = "", group: str = "",
                source: str = "", trash: bool = False) -> dict:
        return {
            "sidebar_cards": cards.list_cards(conn, q, source, group, trash),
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
                  and version == DATA_VERSION)
            return JSONResponse(status_code=200 if ok else 503,
                                content={"data_version": version, "storage_ok": ok})
        except Exception as exc:
            return JSONResponse(status_code=503, content={"error": str(exc)})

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
        try:
            sg = {"ok": True, "detail": seiyuu().health()}
        except SeiyuuError as exc:
            sg = {"ok": False, "kind": exc.kind, "detail": str(exc)}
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

    @app.get("/memories", response_class=HTMLResponse)
    def memories():
        return render("memories.html", active="memories")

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
        return Response(content=data, media_type="application/json",
                        headers={"Content-Disposition": 'attachment; filename="soundsea_card_framework.json"'})

    @app.get("/cards/sample.json")
    def sample_download():
        data = json.dumps(v3mod.sample_framework(), ensure_ascii=False, indent=2)
        return Response(content=data, media_type="application/json",
                        headers={"Content-Disposition": 'attachment; filename="soundsea_card_sample.json"'})

    @app.get("/cards/new", response_class=HTMLResponse)
    def card_new():
        return render("card_form.html", active="cards", card=None,
                      payload=v3mod.empty_payload(),
                      page_fields=PAGE_FIELDS, page_groups=PAGE_GROUPS,
                      wide_fields=WIDE_FIELDS)

    @app.post("/cards")
    async def card_create(request: Request):
        payload = await _payload_from_form(request)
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
            ctx = sidebar(conn, q, group, source, bool(card["deleted_at"]))
            snapshot = cards.get_snapshot_for_card(conn, card_id)
            origin = (card["payload"].get("extensions") or {}).get("garden_module") or {}
            origin_module = None
            if origin.get("module_id"):
                origin_module = modules_mod.module_exists(conn, origin["module_id"])
            avatars = [dict(r) for r in conn.execute(
                "SELECT asset_id, kind, mime FROM card_assets WHERE card_id=? AND kind IN ('avatar','image')",
                (card_id,)).fetchall()]
            return render("card_detail.html", active="cards", card=card,
                          entries=cards.list_entries(conn, card_id),
                          revisions=cards.list_revisions(conn, card_id),
                          snapshot=snapshot, avatars=avatars, edit=edit,
                          origin_module=origin_module,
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
                return json.loads(str(form["payload_json"]))
            except json.JSONDecodeError:
                raise HTTPException(400, "payload_json 不是合法 JSON")
        # 页面模式：在原内容上按字段覆盖，页面上没有的字段
        # （character_book / life_form / extensions）保持原样，不会被保存冲掉
        payload = v3mod.empty_payload()
        if base:
            payload.update(base)
        for key, _ in PAGE_FIELDS:
            payload[key] = str(form.get(key, "")).strip()
        cf_raw = str(form.get("custom_fields_json", "")).strip()
        if cf_raw:
            try:
                cf = json.loads(cf_raw)
                if isinstance(cf, list):
                    payload["custom_fields"] = cf[:12]
            except json.JSONDecodeError:
                raise HTTPException(400, "自定义字段不是合法 JSON 数组")
        alt = str(form.get("alternate_greetings", "")).strip()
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
                          payload=card["payload"],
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
            payload = await _payload_from_form(request, current["payload"])
            note = (await request.form()).get("change_note", "")
            cards.update_card(conn, card_id, payload,
                              payload.get("name") or "未命名",
                              payload.get("nickname") or "", str(note))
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

    @app.post("/cards/{card_id}/group")
    def card_group(card_id: str, group_name: str = Form("")):
        conn = db()
        try:
            cards.set_group(conn, card_id, group_name.strip() or None)
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    @app.post("/cards/{card_id}/delete")
    def card_delete(card_id: str):
        if card_id == cards.SAMPLE_CARD_ID:
            raise HTTPException(400, "样例卡不能删除")
        conn = db()
        try:
            cards.soft_delete(conn, card_id)
        finally:
            conn.close()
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
            cards.restore_card(conn, card_id)
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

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
            upload = form.get("file")
            asset = None
            if entry_type in ("image", "file"):
                if not isinstance(upload, UploadFile):
                    raise HTTPException(400, "需要上传文件")
                data = await upload.read()
                mime = upload.content_type or "application/octet-stream"
                asset_id = cards.save_asset(conn, settings.assets_dir, card_id, data, mime,
                                            kind="image" if entry_type == "image" else "file")
                asset = cards.get_asset(conn, asset_id)
            cards.add_entry(conn, card_id, entry_type, title, keys, content, asset)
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
        return FileResponse(path, media_type=asset["mime"])

    # ------------------------------------------------------------ 导出与框架 JSON

    @app.get("/cards/{card_id}/export", response_class=HTMLResponse)
    def export_page(card_id: str):
        conn = db()
        try:
            card = cards.get_card(conn, card_id)
            if not card:
                raise HTTPException(404, "卡片不存在")
            return render("export.html", active="cards", card=card)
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
            return card, entries, asset_files
        finally:
            conn.close()

    @app.get("/cards/{card_id}/export.json")
    def export_json(card_id: str):
        card, _, _ = _export_data(card_id)
        data = json.dumps(v3mod.build_v3(card["payload"]), ensure_ascii=False, indent=2)
        return Response(content=data, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{card_id}.json"'})

    @app.get("/cards/{card_id}/export.md")
    def export_md(card_id: str):
        card, entries, _ = _export_data(card_id)
        return Response(
            content=v3mod.render_markdown(card["payload"], card_id, entries),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{card_id}.md"'})

    @app.get("/cards/{card_id}/export.zip")
    def export_zip(card_id: str):
        card, entries, asset_files = _export_data(card_id)
        data = v3mod.build_zip(card["payload"], card_id, entries, asset_files)
        return Response(content=data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{card_id}.zip"'})

    # ------------------------------------------------------------ 导入（入口在各自 tab 内）

    def _back_with_toast(request: Request, message: str, kind: str = "error",
                         fallback: str = "/cards") -> RedirectResponse:
        """回到来源页并在右侧弹出提示。只接受站内路径，防止开放跳转。"""
        ref = urlsplit(request.headers.get("referer") or "")
        path = ref.path if ref.path.startswith("/") and not ref.path.startswith("//") else fallback
        if ref.netloc and ref.netloc != request.url.netloc:
            path = fallback
        query = [(k, v) for k, v in parse_qsl(ref.query) if k not in ("toast", "toast_kind")]
        query += [("toast", message[:300]), ("toast_kind", kind)]
        return RedirectResponse(f"{path}?{urlencode(query)}", status_code=303)

    def _detect_kind(raw, kind: str) -> str:
        """按文件里的 spec 自动判断格式，选错下拉框也能导入。"""
        spec = raw.get("spec") if isinstance(raw, dict) else None
        if spec == v3mod.SPEC:
            return "framework"
        if spec == v3mod.V3_SPEC:
            return "v3"
        return kind

    def _import_preview_conn(raw_json_bytes: bytes, kind: str) -> dict:
        try:
            raw = json.loads(raw_json_bytes.decode("utf-8-sig"))
        except Exception:
            raise HTTPException(400, "文件不是合法的 JSON，可能被截断或编码不是 UTF-8")
        kind = _detect_kind(raw, kind)
        try:
            if kind == "v3":
                payload = v3mod.parse_v3(raw, "", "")
                summary = {"name": payload.get("name", ""), "kind": "V3 角色卡"}
            elif kind == "framework":
                payload = v3mod.parse_framework(raw)
                summary = {"name": payload.get("name", ""), "kind": "框架 JSON"}
            else:
                raise HTTPException(400, f"未知导入类型: {kind}")
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise HTTPException(400, str(exc) or "文件结构不符合预期")
        return {"payload": payload, "summary": summary, "kind": kind}

    @app.post("/import/card", response_class=HTMLResponse)
    async def import_card_preview(request: Request, file: UploadFile, kind: str = Form("v3")):
        try:
            parsed = _import_preview_conn(await file.read(), kind)
        except HTTPException as exc:
            name = file.filename or "文件"
            return _back_with_toast(request, f"「{name}」导入失败：{exc.detail}")
        kind = parsed["kind"]
        token = secrets.token_hex(16)
        conn = db()
        try:
            record_idempotent(conn, f"card-preview:{token}",
                              {"payload": parsed["payload"], "kind": kind,
                               "filename": file.filename})
        finally:
            conn.close()
        return render("import_card_preview.html", active="cards",
                      payload=parsed["payload"], summary=parsed["summary"],
                      token=token, filename=file.filename)

    @app.post("/import/card/confirm")
    def import_card_confirm(token: str = Form(...)):
        key = f"card-import:{token}"
        conn = db()
        try:
            cached = check_idempotent(conn, key)
            if cached:
                return RedirectResponse(f"/cards/{cached['card_id']}", status_code=303)
            preview = check_idempotent(conn, f"card-preview:{token}")
            if not preview:
                raise HTTPException(400, "确认令牌无效或已过期")
            payload = preview["payload"]
            kind = preview.get("kind", "v3")
            source_type = "v3" if kind == "v3" else "manual"
            card_id = cards.create_card(
                conn, payload.get("name") or "未命名", payload, source_type,
                payload.get("nickname") or "",
                f"{'V3' if kind == 'v3' else '框架 JSON'} 导入（{preview.get('filename', '')}）",
            )
            record_idempotent(conn, key, {"card_id": card_id})
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    # ------------------------------------------------------------ 模组

    @app.get("/modules", response_class=HTMLResponse)
    def module_list():
        conn = db()
        try:
            return render("modules.html", active="modules",
                          modules=modules_mod.list_modules(conn))
        finally:
            conn.close()

    @app.post("/modules/import", response_class=HTMLResponse)
    async def module_import_preview(file: UploadFile):
        try:
            raw = json.loads((await file.read()).decode("utf-8"))
            raw = modules_mod.parse_module(raw)
        except json.JSONDecodeError:
            raise HTTPException(400, "文件不是合法 JSON")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        token = secrets.token_hex(16)
        manifest = raw["module"]["manifest"]
        conn = db()
        try:
            record_idempotent(conn, f"module-preview:{token}", {"raw": raw,
                              "filename": file.filename})
        finally:
            conn.close()
        return render("module_import_preview.html", active="modules",
                      manifest=manifest, raw=raw, token=token, filename=file.filename)

    @app.post("/modules/import/confirm")
    def module_import_confirm(token: str = Form(...)):
        key = f"module-import:{token}"
        conn = db()
        try:
            cached = check_idempotent(conn, key)
            if cached:
                return RedirectResponse(f"/modules/{cached['module_id']}", status_code=303)
            preview = check_idempotent(conn, f"module-preview:{token}")
            if not preview:
                raise HTTPException(400, "确认令牌无效或已过期")
            result = modules_mod.import_module(conn, preview["raw"])
            record_idempotent(conn, key, {"module_id": result["module_id"]})
        finally:
            conn.close()
        return RedirectResponse(f"/modules/{result['module_id']}", status_code=303)

    @app.get("/modules/{mod_id}", response_class=HTMLResponse)
    def module_detail(mod_id: str, edit: bool = False):
        conn = db()
        try:
            module = modules_mod.get_module(conn, mod_id)
            if not module:
                raise HTTPException(404, "模组不存在")
            cast_cards = []
            raw = module["raw"]
            for gid in (raw.get("cards") or {}).keys():
                cid = cards_mod_find(conn, gid)
                if cid:
                    cast_cards.append(cards.get_card(conn, cid))
            return render("module_detail.html", active="modules", module=module,
                          modules=modules_mod.list_modules(conn),
                          revisions=modules_mod.list_module_revisions(conn, mod_id),
                          cast_cards=[c for c in cast_cards if c], edit=edit)
        finally:
            conn.close()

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
            try:
                modules_mod.update_module(conn, mod_id, raw)
            except ValueError as exc:
                raise HTTPException(400, str(exc))
        finally:
            conn.close()
        return RedirectResponse(f"/modules/{mod_id}", status_code=303)

    @app.get("/modules/{mod_id}/export.json")
    def module_export(mod_id: str):
        conn = db()
        try:
            module = modules_mod.get_module(conn, mod_id)
        finally:
            conn.close()
        if not module:
            raise HTTPException(404, "模组不存在")
        data = json.dumps(module["raw"], ensure_ascii=False, indent=2)
        return Response(content=data, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{mod_id}.json"'})

    @app.post("/modules/{mod_id}/delete")
    def module_delete(mod_id: str):
        conn = db()
        try:
            modules_mod.delete_module(conn, mod_id)
        finally:
            conn.close()
        return RedirectResponse("/modules", status_code=303)

    def cards_mod_find(conn: sqlite3.Connection, garden_card_id: str) -> str | None:
        return modules_mod.find_card_by_marker(conn, garden_card_id)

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
    def seiyuu_list(q: str = "", star: int | None = None, offset: int = 0):
        client = seiyuu()
        try:
            result = client.list_characters(q=q, star=star, offset=offset)
            return render("seiyuu_list.html", active="settings", result=result, q=q,
                          star=star, offset=offset, error=None)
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
    def seiyuu_preview(source_id: str):
        client = seiyuu()
        try:
            detail = client.get_character(source_id)
        except SeiyuuError as exc:
            return render("seiyuu_preview.html", active="settings", detail=None,
                          source_id=source_id, error=exc, token=None)
        token = secrets.token_hex(16)
        conn = db()
        try:
            existing = cards.snapshot_by_source(conn, source_id)
            record_idempotent(conn, f"seiyuu-preview:{token}",
                              {"source_id": source_id, "detail": detail})
        finally:
            conn.close()
        return render("seiyuu_preview.html", active="settings", detail=detail,
                      source_id=source_id, error=None, token=token, existing=existing)

    @app.post("/import/seiyuu/{source_id}/confirm")
    def seiyuu_confirm(source_id: str, token: str = Form(...)):
        key = f"seiyuu-import:{token}"
        conn = db()
        try:
            cached = check_idempotent(conn, key)
            if cached:
                return RedirectResponse(f"/cards/{cached['card_id']}", status_code=303)
            existing = cards.snapshot_by_source(conn, source_id)
            if existing:
                record_idempotent(conn, key, {"card_id": existing["card_id"], "existing": True})
                return RedirectResponse(f"/cards/{existing['card_id']}", status_code=303)
            preview = check_idempotent(conn, f"seiyuu-preview:{token}")
            if not preview or preview["source_id"] != source_id:
                raise HTTPException(400, "确认令牌无效")
            client = seiyuu()
            try:
                client.import_character(source_id)
                detail = client.get_character(source_id)
            except SeiyuuError as exc:
                raise HTTPException(502, str(exc))
            payload = v3mod.empty_payload()
            payload["name"] = detail.get("name", "")
            payload["description"] = detail.get("profile", "") or detail.get("description", "")
            card_id = cards.create_card(
                conn, payload.get("name") or "未命名", payload, "seiyuu",
                payload.get("nickname") or "", f"声优图谱导入（{source_id}）",
            )
            avatar_id, status = None, "ok"
            try:
                image = client.get_image(source_id)
                avatar_id = cards.save_asset(conn, settings.assets_dir, card_id,
                                             image, "image/*", kind="avatar")
            except SeiyuuError as exc:
                status = "avatar_wait" if exc.kind == "wait" else f"avatar_{exc.kind}"
            cards.save_snapshot(conn, card_id, source_id, detail, "v1", avatar_id, status)
            record_idempotent(conn, key, {"card_id": card_id})
        finally:
            conn.close()
        return RedirectResponse(f"/cards/{card_id}", status_code=303)

    return app


def build_app() -> FastAPI:
    """uvicorn 工厂入口（供 --reload 以导入字符串加载）。"""
    settings = load_settings(os.environ.get("SOUNDSEA_ENV_FILE", "app.env"))
    check_storage(settings)
    return create_app(settings)
