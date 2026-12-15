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
from pathlib import Path
from uuid import uuid4

from fastapi import Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from PIL import Image, ImageOps

from . import cards, library
from .backup import safe_path

PAGE_SIZE = 18
MAX_SELECTION = 100
VARIANTS = {"thumbnail": 240, "avatar": 512, "portrait": 1600}
IMAGE_CACHE_CONTROL = "private, no-cache, max-age=0, must-revalidate"
PUBLIC_CARD_PATH = re.compile(r"/showcase/cards/[^/]+(?:/(?:thumbnail|avatar|portrait))?")
CARD_TABLES = """FROM cards c
    LEFT JOIN card_versions v ON v.card_id=c.card_id
    JOIN cards root ON root.card_id=COALESCE(v.root_card_id, c.card_id)"""
VISIBLE = """WHERE c.is_private=0 AND c.deleted_at IS NULL
      AND root.is_private=0 AND root.deleted_at IS NULL AND root.card_id<>?"""
PUBLISHED = CARD_TABLES + " JOIN showcase_cards s ON s.card_id=c.card_id"


def public_request(method: str, path: str) -> bool:
    return method in ("GET", "HEAD") and (path == "/showcase" or bool(PUBLIC_CARD_PATH.fullmatch(path)))


def initialize(conn: sqlite3.Connection) -> None:
    # Additive, site-local publication state. It is backed up with the DB.
    conn.executescript("""
        BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS showcase_cards (
            card_id TEXT PRIMARY KEY REFERENCES cards(card_id) ON DELETE CASCADE,
            published_at TEXT NOT NULL,
            name TEXT NOT NULL,
            nickname TEXT NOT NULL,
            identity TEXT NOT NULL,
            description TEXT NOT NULL,
            avatar_id TEXT,
            portrait_id TEXT
        );
        CREATE TRIGGER IF NOT EXISTS revoke_showcase_card
        AFTER UPDATE OF is_private, deleted_at ON cards
        WHEN NEW.is_private=1 OR NEW.deleted_at IS NOT NULL
        BEGIN
            DELETE FROM showcase_cards WHERE card_id=NEW.card_id OR card_id IN (
                SELECT card_id FROM card_versions WHERE root_card_id=NEW.card_id
            );
        END;
        COMMIT;
    """)


def _published(conn, card_id):
    return conn.execute(f"""SELECT s.card_id, s.name, s.nickname, s.identity, s.description,
        av.asset_id AS avatar_id, pt.asset_id AS portrait_id
        {PUBLISHED}
        LEFT JOIN card_assets av ON av.asset_id=s.avatar_id AND av.card_id=c.card_id AND av.kind='avatar'
        LEFT JOIN card_assets pt ON pt.asset_id=s.portrait_id AND pt.card_id=c.card_id AND pt.kind='portrait'
        {VISIBLE} AND s.card_id=?""", (cards.SAMPLE_CARD_ID, card_id)).fetchone()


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


def _image_record(conn, card_id, variant, preview=False):
    card = _approved_selection(conn, [card_id])[0] if preview else _published(conn, card_id)
    if not card:
        return None
    asset_id = ((card["avatar_id"] or card["portrait_id"]) if variant == "thumbnail" else card[f"{variant}_id"])
    if not asset_id:
        return None
    return conn.execute("""SELECT asset_id, rel_path, sha256, bytes FROM card_assets
        WHERE card_id=? AND asset_id=?""", (card_id, asset_id)).fetchone()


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


def register(app, settings, db, render):
    preview_key = secrets.token_bytes(32)

    def signature(items):
        data = json.dumps(items, ensure_ascii=False, sort_keys=True).encode()
        return hmac.digest(preview_key, data, "sha256").hex()

    def image_response(card_id, variant, request, *, preview_asset=""):
        with closing(db()) as conn:
            asset = _image_record(conn, card_id, variant, bool(preview_asset))
            if not asset or (preview_asset and preview_asset != asset["asset_id"]):
                raise HTTPException(404, "图片不存在")
            try:
                data = _image_bytes(settings, asset, variant)
            except (OSError, ValueError, Image.DecompressionBombError):
                raise HTTPException(404, "图片不存在") from None
            if _image_record(conn, card_id, variant, bool(preview_asset)) != asset:
                raise HTTPException(404, "图片不存在")
        if preview_asset:
            return Response(data, media_type="image/webp")
        etag = '"' + hashlib.sha256(data).hexdigest() + '"'
        headers = {"ETag": etag, "Cache-Control": IMAGE_CACHE_CONTROL}
        tags = (part.strip().removeprefix("W/") for part in request.headers.get("if-none-match", "").split(","))
        if any(tag in ("*", etag) for tag in tags):
            return Response(status_code=304, headers=headers)
        return Response(data, media_type="image/webp", headers=headers)

    @app.api_route("/showcase", methods=["GET", "HEAD"], response_class=HTMLResponse)
    def index(q: str = Query("", max_length=100), page: int = Query(1, ge=1, le=1_000_000)):
        pattern = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        search = " AND (s.name LIKE ? ESCAPE '\\' OR s.nickname LIKE ? ESCAPE '\\')"
        with closing(db()) as conn:
            params = (cards.SAMPLE_CARD_ID, f"%{pattern}%", f"%{pattern}%")
            rows = conn.execute("""SELECT s.card_id, s.name, s.nickname,
                EXISTS(SELECT 1 FROM card_assets a WHERE a.card_id=c.card_id AND
                    ((a.asset_id=s.avatar_id AND a.kind='avatar') OR (a.asset_id=s.portrait_id AND a.kind='portrait'))
                ) AS has_image """ + PUBLISHED + " " + VISIBLE + search +
                " ORDER BY s.published_at DESC, s.card_id DESC LIMIT ? OFFSET ?",
                (*params, PAGE_SIZE + 1, (page - 1) * PAGE_SIZE)).fetchall()
        return render("showcase.html", items=rows[:PAGE_SIZE], q=q, page=page, has_next=len(rows) > PAGE_SIZE)

    @app.api_route("/showcase/cards/{card_id}", methods=["GET", "HEAD"], response_class=HTMLResponse)
    def detail(card_id: str):
        with closing(db()) as conn:
            item = _published(conn, card_id)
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
        return image_response(card_id, variant, request, preview_asset=asset_id)

    @app.get("/showcase/manage", response_class=HTMLResponse)
    def manage(published: int | None = None, withdrawn: int | None = None):
        with closing(db()) as conn:
            available = conn.execute(f"""SELECT c.card_id, c.name, c.nickname, v.version_name,
                EXISTS(SELECT 1 FROM showcase_cards s WHERE s.card_id=c.card_id) AS published
                {CARD_TABLES} {VISIBLE} ORDER BY published DESC, c.updated_at DESC, c.card_id""",
                (cards.SAMPLE_CARD_ID,)).fetchall()
        return render("showcase_manage.html", active="showcase", available=available, published=published, withdrawn=withdrawn)

    @app.post("/showcase/manage")
    def update(action: str = Form(...), card_id: list[str] = Form(default=[]), approval: str = Form("")):
        selected = sorted(set(card_id))
        if not 1 <= len(selected) <= MAX_SELECTION:
            raise HTTPException(400, f"请选择 1 到 {MAX_SELECTION} 张人设卡。")
        with closing(db()) as conn:
            if action == "preview":
                items = _approved_selection(conn, selected)
                return render("showcase_manage.html", active="showcase", preview_items=items, approval=signature(items))
            if action == "withdraw":
                with conn:
                    conn.executemany("DELETE FROM showcase_cards WHERE card_id=?", [(cid,) for cid in selected])
                return RedirectResponse(f"/showcase/manage?withdrawn={len(selected)}", 303)
            if action != "publish":
                raise HTTPException(400, "未知操作")
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                items = _approved_selection(conn, selected)
                if not approval.isascii() or not hmac.compare_digest(signature(items), approval):
                    raise HTTPException(409, "预览已失效或内容有改动，请重新预览后发布。")
                conn.executemany("""INSERT INTO showcase_cards
                    (card_id,published_at,name,nickname,identity,description,avatar_id,portrait_id)
                    VALUES (:card_id,:published_at,:name,:nickname,:identity,:description,:avatar_id,:portrait_id)
                    ON CONFLICT(card_id) DO UPDATE SET published_at=excluded.published_at, name=excluded.name,
                    nickname=excluded.nickname,identity=excluded.identity,description=excluded.description,
                    avatar_id=excluded.avatar_id,portrait_id=excluded.portrait_id""",
                    [dict(item, published_at=cards.utcnow()) for item in items])
        return RedirectResponse(f"/showcase/manage?published={len(selected)}", 303)
