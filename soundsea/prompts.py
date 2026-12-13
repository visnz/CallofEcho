"""本地提示词与附件。一次保存提交正文、摘要和附件变更。"""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

from PIL import Image, UnidentifiedImageError
from starlette.datastructures import UploadFile

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from .cards import new_id, utcnow
from .library import IMAGE_FORMATS, image_type, MAX_BYTES

FILE_LIMIT = 64 * 1024 * 1024


async def attachment_type(file: UploadFile) -> tuple[str, str]:
    """按实际内容识别支持预览的图片，其余内容以下载附件提供。"""
    try:
        with Image.open(file.file) as image:
            raster = image.format in IMAGE_FORMATS
    except (UnidentifiedImageError, OSError, ValueError):
        raster = False
    except Image.DecompressionBombError as exc:
        raise ValueError("图片尺寸过大") from exc
    await file.seek(0)
    if raster:
        result = image_type(await file.read(MAX_BYTES + 1))
        await file.seek(0)
        return result
    return "application/octet-stream", "bin"


def register(app: FastAPI, db, render, assets: Path):
    @app.get("/prompts")
    def prompt_page(id: str = "", q: str = "", group: str = "", trash: bool = False):
        where = "deleted_at IS NOT NULL" if trash else "deleted_at IS NULL"
        with closing(db()) as conn:
            groups = [row[0] for row in conn.execute(
                "SELECT DISTINCT group_name FROM prompts WHERE group_name<>'' AND deleted_at IS NULL ORDER BY 1"
            )]
            rows = conn.execute(
                f"SELECT prompt_id,title,group_name,pinned FROM prompts WHERE {where} "
                "AND (?='' OR group_name=?) AND (instr(lower(title),lower(?)) OR "
                "instr(lower(body),lower(?)) OR instr(lower(summary),lower(?))) "
                "ORDER BY pinned DESC,updated_at DESC", (group, group, q, q, q),
            ).fetchall()
            selected = id or (rows[0]["prompt_id"] if rows else "")
            entry = conn.execute(
                f"SELECT * FROM prompts WHERE prompt_id=? AND {where}", (selected,)
            ).fetchone()
            if id and id != "new" and not entry:
                raise HTTPException(404, "提示词不存在或已移入回收站")
            attachments = conn.execute(
                "SELECT image_id, filename, mime FROM prompt_images WHERE prompt_id=? ORDER BY rowid", (selected,)
            ).fetchall()
            revisions = conn.execute(
                "SELECT revision,title,body,summary FROM prompt_revisions WHERE prompt_id=? ORDER BY revision DESC",
                (selected,),
            ).fetchall()
        return render("prompts.html", active="prompts", rows=rows, entry=entry,
                      revisions=revisions, attachments=attachments, groups=groups, q=q, group=group, trash=trash)

    @app.get("/prompts/{pid}/history")
    def prompt_history(pid: str):
        with closing(db()) as conn:
            if not conn.execute("SELECT 1 FROM prompts WHERE prompt_id=?", (pid,)).fetchone():
                raise HTTPException(404, "提示词不存在")
            revisions = [dict(row) for row in conn.execute(
                "SELECT * FROM prompt_revisions WHERE prompt_id=? ORDER BY revision DESC", (pid,),
            )]
            for revision in revisions:
                revision["attachments"] = [dict(row) for row in conn.execute(
                    "SELECT image_id,filename FROM prompt_revision_files WHERE prompt_id=? AND revision=?",
                    (pid, revision["revision"]),
                )]
            return revisions

    @app.get("/prompts/{pid}/history/{revision}/{image_id}")
    def history_file(pid: str, revision: str, image_id: str):
        from .backup import safe_path
        with closing(db()) as conn:
            row = conn.execute(
                "SELECT * FROM prompt_revision_files WHERE prompt_id=? AND revision=? AND image_id=?",
                (pid, revision, image_id),
            ).fetchone()
        if not row:
            raise HTTPException(404, "历史附件不存在")
        path = safe_path(assets, row["rel_path"])
        if not path.is_file():
            raise HTTPException(404, "历史附件不存在")
        return FileResponse(path, media_type="application/octet-stream", filename=row["filename"] or "attachment")

    @app.get("/prompt-files/{image_id}")
    @app.get("/prompt-images/{image_id}")
    def prompt_image(image_id: str):
        with closing(db()) as conn:
            row = conn.execute("SELECT * FROM prompt_images WHERE image_id=?", (image_id,)).fetchone()
        if not row or not (assets / row["rel_path"]).is_file():
            raise HTTPException(404, "附件不存在")
        inline = row["mime"] in {mime for mime, _ in IMAGE_FORMATS.values()}
        return FileResponse(
            assets / row["rel_path"], media_type=row["mime"],
            filename=None if inline else (row["filename"] or "attachment"),
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @app.post("/prompts/{pid}/save")
    async def save_prompt(pid: str, request: Request):
        form = await request.form()
        title = str(form.get("title", "")).strip()
        body = str(form.get("body", ""))
        if not title or not body.strip():
            raise HTTPException(400, "请填写名称和提示词")
        fields = (title, body, str(form.get("summary", "")), str(form.get("group_name", "")).strip(),
                  int("pinned" in form), datetime.now(timezone.utc).isoformat())
        creating = pid == "new"
        if creating:
            pid = new_id("prompt")
        additions = []
        try:
            for file in [*form.getlist("attachments"), *form.getlist("images")]:
                if not isinstance(file, UploadFile) or not file.filename:
                    continue
                original = PureWindowsPath(file.filename).name
                filename = "".join(c for c in original if c.isprintable()).strip() or "attachment"
                if file.size is not None and file.size > FILE_LIMIT:
                    raise ValueError(f"「{filename}」超过 64 MiB")
                mime, ext = await attachment_type(file)
                image_id = new_id("prompt-file")
                path = assets / "prompts" / f"{image_id}.{ext}"
                path.parent.mkdir(parents=True, exist_ok=True)
                additions.append((image_id, path, mime, filename))
                total = 0
                with path.open("wb") as output:
                    while chunk := await file.read(1024 * 1024):
                        total += len(chunk)
                        if total > FILE_LIMIT:
                            raise ValueError(f"「{filename}」超过 64 MiB")
                        output.write(chunk)
            with closing(db()) as conn, conn:
                if creating:
                    conn.execute("INSERT INTO prompts(title,body,summary,group_name,pinned,updated_at,prompt_id) "
                                 "VALUES(?,?,?,?,?,?,?)", (*fields, pid))
                elif not conn.execute(
                    "UPDATE prompts SET title=?,body=?,summary=?,group_name=?,pinned=?,updated_at=? "
                    "WHERE prompt_id=? AND deleted_at IS NULL AND updated_at=?",
                    (*fields, pid, form.get("version")),
                ).rowcount:
                    raise HTTPException(409, "另一页面已修改或移除此条。请先复制当前内容，再刷新核对。")
                for image_id in form.getlist("remove"):
                    conn.execute("DELETE FROM prompt_images WHERE prompt_id=? AND image_id=?", (pid, image_id))
                for image_id, path, mime, filename in additions:
                    conn.execute("INSERT INTO prompt_images(image_id,prompt_id,rel_path,mime,filename) VALUES(?,?,?,?,?)",
                                 (image_id, pid, path.relative_to(assets).as_posix(), mime, filename))
                conn.execute(
                    "INSERT INTO prompt_revisions SELECT prompt_id,updated_at,title,body,summary,group_name "
                    "FROM prompts WHERE prompt_id=?", (pid,),
                )
                conn.execute(
                    "INSERT INTO prompt_revision_files SELECT f.prompt_id,p.updated_at,image_id,rel_path,mime,filename "
                    "FROM prompt_images f JOIN prompts p ON p.prompt_id=f.prompt_id WHERE f.prompt_id=?", (pid,),
                )
        except Exception as exc:
            for _, path, _, _ in additions:
                path.unlink(missing_ok=True)
            if isinstance(exc, ValueError):
                raise HTTPException(400, str(exc)) from exc
            raise
        return RedirectResponse(f"/prompts?id={pid}&toast=已保存&toast_kind=ok", status_code=303)

    @app.post("/prompts/{pid}/trash")
    def trash_prompt(pid: str, restore: bool = False):
        with closing(db()) as conn, conn:
            conn.execute("UPDATE prompts SET deleted_at=?,updated_at=? WHERE prompt_id=?",
                         (None if restore else utcnow(), utcnow(), pid))
        return RedirectResponse(f"/prompts?id={pid}" if restore else "/prompts", status_code=303)
