"""Filament inventory and paired photographic references."""
from __future__ import annotations

from contextlib import closing
from pathlib import Path
import re
from urllib.parse import urlencode, urlsplit

from fastapi import Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse
from starlette.datastructures import UploadFile

from .backup import safe_path
from .cards import new_id, utcnow
from .library import MAX_BYTES, image_type

VIEWS = {"reference": "参考色", "lookdev": "标准 Lookdev", "desk": "桌面实拍"}
COLOR_BASES = {"estimate": "手工录入 · 估算值", "calibrated": "手工录入 · 已校准"}
CARD_FIELDS = {
    "name": ("线材名称", 120), "brand": ("品牌", 80), "material": ("材料", 60),
    "finish": ("表面", 60), "color_code": ("色号", 80), "batch": ("批次", 80),
    "platform": ("购买平台", 80), "purchase_url": ("购买链接", 1000), "notes": ("备注", 2000),
}
MAX_RAW_BYTES = 64 * 1024 * 1024
HEX = re.compile(r"#[0-9a-fA-F]{6}")


def _card(conn, filament_id):
    card = conn.execute("SELECT * FROM filaments WHERE filament_id=?", (filament_id,)).fetchone()
    if not card:
        raise HTTPException(404, "线材不存在")
    return card


def _redirect(filament_id, **query):
    return RedirectResponse("/filaments?" + urlencode({"id": filament_id, **query}), 303)


def _fields(form, limits):
    values = {key: str(form.get(key, "")).strip() for key in limits}
    for key, (label, limit) in limits.items():
        if len(values[key]) > limit:
            raise ValueError(f"{label}最多 {limit} 字")
    return values


async def _read_upload(form, key, limit):
    upload = form.get(key)
    if not isinstance(upload, UploadFile) or not upload.filename:
        return None
    data = await upload.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError(f"附件需非空，单个上限为 {limit // (1024 * 1024)} MiB")
    return upload.filename, data


def register(app, db, render, assets_dir: Path):
    @app.get("/filaments")
    def page(id: str = Query("", max_length=80), q: str = Query("", max_length=120),
             archived: bool = False):
        with closing(db()) as conn:
            entries = conn.execute("""SELECT f.*,
                (SELECT color_hex FROM filament_captures c
                 WHERE c.filament_id=f.filament_id AND c.kind='reference' AND c.color_hex<>''
                 ORDER BY c.created_at DESC,c.rowid DESC LIMIT 1) AS swatch
                FROM filaments f WHERE archived=? AND instr(lower(
                     name||' '||brand||' '||material||' '||finish||' '||color_code||' '||batch),lower(?))>0
                ORDER BY updated_at DESC,filament_id""", (int(archived), q.strip())).fetchall()
            selected = id or (entries[0]["filament_id"] if entries else "new")
            entry = _card(conn, selected) if selected != "new" else None
            captures = conn.execute("""SELECT * FROM filament_captures WHERE filament_id=?
                ORDER BY created_at DESC,rowid DESC""", (selected,)).fetchall()
        return render("filaments.html", active="filaments", entries=entries, entry=entry, captures=captures,
                      views=VIEWS, color_bases=COLOR_BASES, card_fields=CARD_FIELDS, q=q, archived=archived)

    @app.post("/filaments/{filament_id}/save")
    async def save(filament_id: str, request: Request):
        try:
            async with request.form() as form:
                values = _fields(form, CARD_FIELDS)
            if not values["name"]:
                raise ValueError("请填写线材名称")
            if values["purchase_url"]:
                url = urlsplit(values["purchase_url"])
                if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
                    raise ValueError("购买链接需使用普通 HTTP 或 HTTPS 地址")
        except ValueError as exc:
            return _redirect(filament_id, toast=str(exc), toast_kind="error")

        with closing(db()) as conn, conn:
            if filament_id == "new":
                filament_id = new_id("filament")
                names = ",".join(CARD_FIELDS)
                placeholders = ",".join(f":{key}" for key in CARD_FIELDS)
                conn.execute(f"INSERT INTO filaments(filament_id,updated_at,{names}) VALUES (:id,:now,{placeholders})",
                             dict(values, id=filament_id, now=utcnow()))
            else:
                assignments = ",".join(f"{key}=:{key}" for key in CARD_FIELDS)
                result = conn.execute(f"UPDATE filaments SET {assignments},updated_at=:now WHERE filament_id=:id",
                                      dict(values, id=filament_id, now=utcnow()))
                if not result.rowcount:
                    raise HTTPException(404, "线材不存在")
        return _redirect(filament_id, toast="已保存线材", toast_kind="ok")

    @app.post("/filaments/{filament_id}/archive")
    def archive(filament_id: str, archived: bool = Form(...)):
        with closing(db()) as conn, conn:
            if not conn.execute("UPDATE filaments SET archived=?,updated_at=? WHERE filament_id=?",
                                (int(archived), utcnow(), filament_id)).rowcount:
                raise HTTPException(404, "线材不存在")
        return _redirect(filament_id, archived=int(archived))

    @app.post("/filaments/{filament_id}/captures")
    async def add_capture(filament_id: str, request: Request):
        try:
            async with request.form(max_files=2) as form:
                values = _fields(form, {
                    "lighting": ("光线与拍摄位置", 240), "camera": ("相机与曝光", 240),
                    "chart": ("色卡型号", 120), "print_settings": ("打印参数与样件", 500),
                    "notes": ("备注", 1000), "color_hex": ("参考色", 7),
                })
                kind, basis = str(form.get("kind", "")), str(form.get("color_basis", ""))
                image = await _read_upload(form, "image", MAX_BYTES)
                raw = await _read_upload(form, "raw", MAX_RAW_BYTES)
            if kind not in VIEWS or not values["lighting"]:
                raise ValueError("请选择记录类型并填写光线或场景名称")
            if values["color_hex"]:
                if kind != "reference" or not HEX.fullmatch(values["color_hex"]) or basis not in COLOR_BASES:
                    raise ValueError("参考色需录入在「参考色」记录中，填写 #RRGGBB 并选择来源")
                values["color_hex"] = values["color_hex"].lower()
            elif not image and not raw:
                raise ValueError("请添加预览图、NEF 原片或手工参考色")
            if raw and (Path(raw[0]).suffix.lower() != ".nef" or raw[1][:4] not in (b"II*\x00", b"MM\x00*")):
                raise ValueError("RAW 附件需要是尼康 NEF")
            mime, ext = image_type(image[1]) if image else (None, None)
        except ValueError as exc:
            return _redirect(filament_id, toast=str(exc), toast_kind="error")

        capture_id = new_id("capture")
        base = f"filaments/{filament_id}/{capture_id}"
        image_path = f"{base}.{ext}" if image else None
        raw_path = f"{base}.nef" if raw else None
        written = []
        try:
            with closing(db()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                if _card(conn, filament_id)["archived"]:
                    raise HTTPException(409, "请先恢复归档的线材")
                for path, upload in ((image_path, image), (raw_path, raw)):
                    if path:
                        dest = safe_path(assets_dir, path)
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        written.append(dest)
                        dest.write_bytes(upload[1])
                conn.execute("""INSERT INTO filament_captures
                    (capture_id,filament_id,kind,lighting,camera,chart,print_settings,notes,color_hex,color_basis,
                     image_path,image_mime,raw_path,created_at)
                    VALUES (:capture_id,:filament_id,:kind,:lighting,:camera,:chart,:print_settings,:notes,
                            :color_hex,:basis,:image_path,:mime,:raw_path,:now)""",
                    dict(values, capture_id=capture_id, filament_id=filament_id, kind=kind,
                         basis=basis if values["color_hex"] else "", image_path=image_path, mime=mime,
                         raw_path=raw_path, now=utcnow()))
                conn.execute("UPDATE filaments SET updated_at=? WHERE filament_id=?", (utcnow(), filament_id))
        except BaseException:
            for path in written:
                path.unlink(missing_ok=True)
            raise
        return _redirect(filament_id, toast="已保存拍摄记录", toast_kind="ok")

    @app.get("/filaments/captures/{capture_id}/{kind}")
    def attachment(capture_id: str, kind: str):
        with closing(db()) as conn:
            row = conn.execute("SELECT image_path,image_mime,raw_path FROM filament_captures WHERE capture_id=?",
                               (capture_id,)).fetchone()
        if not row or kind not in ("image", "raw") or not row[f"{kind}_path"]:
            raise HTTPException(404, "附件不存在")
        path = safe_path(assets_dir, row[f"{kind}_path"])
        if not path.is_file():
            raise HTTPException(404, "附件不存在")
        headers = {"X-Content-Type-Options": "nosniff"}
        if kind == "image":
            return FileResponse(path, media_type=row["image_mime"], headers=headers)
        return FileResponse(path, media_type="application/octet-stream", filename=path.name, headers=headers)
