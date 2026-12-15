"""Public exhibition for cards explicitly approved on this site."""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import re
import secrets
import sqlite3
from contextlib import closing
from uuid import uuid4

from fastapi import Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from PIL import Image, ImageOps

from . import cards, library
from . import showcase_delivery as delivery
from .backup import safe_path

PAGE_SIZE = 18
MAX_SELECTION = 100
VARIANTS = delivery.VARIANTS
IMAGE_CACHE_CONTROL = "private, no-cache, max-age=0, must-revalidate"
PUBLIC_CARD_PATH = re.compile(r"/showcase/cards/[^/]+(?:/(?:thumbnail|avatar|portrait))?")
CARD_TABLES = """FROM cards c
    LEFT JOIN card_versions v ON v.card_id=c.card_id
    JOIN cards root ON root.card_id=COALESCE(v.root_card_id, c.card_id)"""
VISIBLE = """WHERE c.is_private=0 AND c.deleted_at IS NULL
      AND root.is_private=0 AND root.deleted_at IS NULL AND root.card_id<>?"""


def public_request(method: str, path: str) -> bool:
    return method in ("GET", "HEAD") and (path == "/showcase" or bool(PUBLIC_CARD_PATH.fullmatch(path)))


def initialize(conn: sqlite3.Connection, settings) -> None:
    delivery.initialize(conn)
    if conn.execute("SELECT node FROM sync_state").fetchone()[0] != "cloud":
        return
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='showcase_cards' AND type='table'").fetchone():
        return
    # Carry over only versions that were already published on this cloud instance.
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(f"""SELECT s.* {CARD_TABLES} JOIN showcase_cards s ON s.card_id=c.card_id
            {VISIBLE} AND NOT EXISTS(SELECT 1 FROM showcase_public p WHERE p.card_id=s.card_id)""",
            (cards.SAMPLE_CARD_ID,)).fetchall()
        for row in rows:
            snapshot = _snapshot(conn, settings, row, skip_unavailable=True)
            fields, images = delivery.decode(snapshot)
            delivery.store_projection(conn, row["card_id"], -1, 0, hashlib.sha256(snapshot.encode()).hexdigest(),
                                      fields, images, row["published_at"])


def _approved_selection(conn, selected):
    result = []
    for card_id in selected:
        row = conn.execute(f"""SELECT c.name, c.nickname, c.current_revision
            {CARD_TABLES} {VISIBLE} AND c.card_id=?""", (cards.SAMPLE_CARD_ID, card_id)).fetchone()
        if not row:
            raise HTTPException(409, "所选卡片已设为私密、删除或不存在，请重新选择。")
        payload = conn.execute("SELECT payload_json FROM card_revisions WHERE card_id=? AND revision=?",
                               (card_id, row["current_revision"])).fetchone()
        content = json.loads(payload[0]) if payload else {}
        images = conn.execute("""SELECT asset_id, kind, sha256 FROM card_assets
            WHERE card_id=? AND kind IN ('avatar', 'portrait') ORDER BY created_at DESC, asset_id DESC""",
            (card_id,)).fetchall()
        slots = {}
        for asset in images:
            slots.setdefault(asset["kind"], (asset["asset_id"], asset["sha256"]))
        result.append({
            "card_id": card_id, "name": row["name"], "nickname": row["nickname"] or "",
            **{key: content[key] if isinstance(content.get(key), str) else "" for key in ("identity", "description")},
            **{f"{kind}_id": slots.get(kind, (None, ""))[0] for kind in ("avatar", "portrait")},
            "image_hashes": slots,
        })
    return result


def _image_record(conn, card, variant):
    asset_id = ((card["avatar_id"] or card["portrait_id"]) if variant == "thumbnail" else card[f"{variant}_id"])
    if not asset_id:
        return None
    return conn.execute("""SELECT asset_id, rel_path, sha256, bytes FROM card_assets
        WHERE card_id=? AND asset_id=?""", (card["card_id"], asset_id)).fetchone()


def _image_bytes(settings, asset, variant):
    source = safe_path(settings.assets_dir, asset["rel_path"])
    if source.stat().st_size != asset["bytes"] or asset["bytes"] > library.MAX_BYTES:
        raise ValueError("图片尺寸异常")
    path = settings.cache_dir / "showcase-v1" / (asset["sha256"] + "-" + variant + ".webp")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        pass
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != asset["sha256"]:
        raise ValueError("图片内容已变化")
    with Image.open(io.BytesIO(data)) as image:
        if image.format not in library.IMAGE_FORMATS or image.width * image.height > 40_000_000:
            raise ValueError("不支持的图片")
        frame = ImageOps.exif_transpose(image).convert("RGBA")
        if variant == "thumbnail":
            frame = ImageOps.fit(frame, (VARIANTS[variant],) * 2)
        else:
            frame.thumbnail((VARIANTS[variant],) * 2, Image.Resampling.LANCZOS)
        stream = io.BytesIO()
        frame.save(stream, "WEBP", quality=82)
    result = stream.getvalue()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(uuid4().hex + ".tmp")
    try:
        temp.write_bytes(result)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return result


def _snapshot(conn, settings, card, *, skip_unavailable=False):
    images = {}
    for variant in VARIANTS:
        asset = _image_record(conn, card, variant)
        if asset:
            try:
                images[variant] = _image_bytes(settings, asset, variant)
            except (OSError, ValueError, Image.DecompressionBombError):
                if not skip_unavailable:
                    raise ValueError("预览图片不可用，请检查头像或立绘后重试") from None
    return delivery.encode(card, images)


def register(app, settings, db, render):
    preview_key = secrets.token_bytes(32)

    def signature(items):
        data = json.dumps(items, ensure_ascii=False, sort_keys=True).encode()
        return hmac.digest(preview_key, data, "sha256").hex()

    def image_response(card_id, variant, request):
        with closing(db()) as conn:
            row = conn.execute("""SELECT i.data FROM showcase_images i JOIN showcase_public s USING(card_id)
                WHERE i.card_id=? AND i.variant=? AND s.snapshot IS NOT NULL""", (card_id, variant)).fetchone()
        if not row:
            raise HTTPException(404, "图片不存在")
        data = row[0]
        etag = '"' + hashlib.sha256(data).hexdigest() + '"'
        headers = {"ETag": etag, "Cache-Control": IMAGE_CACHE_CONTROL}
        tags = (part.strip().removeprefix("W/") for part in request.headers.get("if-none-match", "").split(","))
        if any(tag in ("*", etag) for tag in tags):
            return Response(status_code=304, headers=headers)
        return Response(data, media_type="image/webp", headers=headers)

    @app.api_route("/showcase", methods=["GET", "HEAD"], response_class=HTMLResponse)
    def index(q: str = Query("", max_length=100), page: int = Query(1, ge=1, le=1_000_000)):
        pattern = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        with closing(db()) as conn:
            rows = conn.execute("""SELECT card_id, json_extract(snapshot,'$.name') AS name,
                json_extract(snapshot,'$.nickname') AS nickname,
                EXISTS(SELECT 1 FROM showcase_images i WHERE i.card_id=s.card_id AND variant='thumbnail') AS has_image
                FROM showcase_public s WHERE snapshot IS NOT NULL
                AND (name LIKE ? ESCAPE '\\' OR nickname LIKE ? ESCAPE '\\')
                ORDER BY published_at DESC, card_id DESC LIMIT ? OFFSET ?""",
                (f"%{pattern}%", f"%{pattern}%", PAGE_SIZE + 1, (page - 1) * PAGE_SIZE)).fetchall()
        return render("showcase.html", items=rows[:PAGE_SIZE], q=q, page=page, has_next=len(rows) > PAGE_SIZE)

    @app.api_route("/showcase/cards/{card_id}", methods=["GET", "HEAD"], response_class=HTMLResponse)
    def detail(card_id: str):
        with closing(db()) as conn:
            item = conn.execute("""SELECT card_id, json_extract(snapshot,'$.name') AS name,
                json_extract(snapshot,'$.nickname') AS nickname, json_extract(snapshot,'$.identity') AS identity,
                json_extract(snapshot,'$.description') AS description,
                EXISTS(SELECT 1 FROM showcase_images i WHERE i.card_id=s.card_id AND variant='avatar') AS avatar_id,
                EXISTS(SELECT 1 FROM showcase_images i WHERE i.card_id=s.card_id AND variant='portrait') AS portrait_id
                FROM showcase_public s WHERE card_id=? AND snapshot IS NOT NULL""", (card_id,)).fetchone()
        if not item:
            raise HTTPException(404, "人设卡不存在")
        return render("showcase.html", card=item)

    @app.api_route("/showcase/cards/{card_id}/{variant}", methods=["GET", "HEAD"])
    def image(card_id: str, variant: str, request: Request):
        if variant not in VARIANTS:
            raise HTTPException(404, "图片不存在")
        return image_response(card_id, variant, request)

    @app.get("/showcase/manage/preview/{card_id}/{variant}/{asset_id}")
    def preview_image(card_id: str, variant: str, asset_id: str, request: Request):
        if variant not in VARIANTS:
            raise HTTPException(404, "图片不存在")
        with closing(db()) as conn:
            asset = _image_record(conn, _approved_selection(conn, [card_id])[0], variant)
            if not asset or asset_id != asset["asset_id"]:
                raise HTTPException(404, "图片不存在")
            try:
                return Response(_image_bytes(settings, asset, variant), media_type="image/webp")
            except (OSError, ValueError, Image.DecompressionBombError):
                raise HTTPException(404, "图片不存在") from None

    @app.get("/showcase/manage", response_class=HTMLResponse)
    def manage():
        with closing(db()) as conn:
            available = conn.execute(f"""SELECT c.card_id, c.name, c.nickname, v.version_name,
                COALESCE(o.confirmed=0, 0) AS pending, o.confirmed,
                COALESCE(CASE WHEN o.confirmed=1 THEN o.snapshot IS NOT NULL END,
                    (SELECT s.snapshot IS NOT NULL FROM showcase_public s WHERE s.card_id=c.card_id), 0) AS published
                {CARD_TABLES} LEFT JOIN showcase_outbox o ON o.card_id=c.card_id
                {VISIBLE} ORDER BY pending DESC, published DESC, c.updated_at DESC, c.card_id""",
                (cards.SAMPLE_CARD_ID,)).fetchall()
            count = conn.execute("SELECT count(*) FROM showcase_outbox WHERE confirmed=0").fetchone()[0]
        return render("showcase_manage.html", active="showcase", available=available, pending_count=count)

    @app.post("/showcase/manage")
    def update(action: str = Form(...), card_id: list[str] = Form(default=[]), approval: str = Form("")):
        selected = sorted(set(card_id))
        if action == "retry":
            return RedirectResponse("/showcase/manage", 303)
        if not 1 <= len(selected) <= MAX_SELECTION:
            raise HTTPException(400, f"请选择 1 到 {MAX_SELECTION} 张人设卡。")
        if not all(delivery.CARD_ID.fullmatch(cid) for cid in selected):
            raise HTTPException(400, "所选卡片编号无效")
        with closing(db()) as conn:
            if action == "preview":
                items = _approved_selection(conn, selected)
                return render("showcase_manage.html", active="showcase", preview_items=items, approval=signature(items))
            if action == "withdraw":
                with conn:
                    for cid in selected:
                        delivery.enqueue(conn, cid)
                return RedirectResponse("/showcase/manage", 303)
            if action != "publish":
                raise HTTPException(400, "未知操作")
            try:
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    items = _approved_selection(conn, selected)
                    if not approval.isascii() or not hmac.compare_digest(signature(items), approval):
                        raise HTTPException(409, "预览已失效或内容有改动，请重新预览后发布。")
                    for item in items:
                        delivery.enqueue(conn, item["card_id"], _snapshot(conn, settings, item))
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
        return RedirectResponse("/showcase/manage", 303)
