"""独立外观图片与姿态预览图库。"""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from . import cards

PAGE_SIZE = 20
MAX_BYTES = 8 * 1024 * 1024
COLLECTIONS = {"appearance": "外观", "poses": "姿态"}
APPEARANCE_CATEGORIES = {
    "overall": "整体造型",
    "head": "头部",
    "body": "身体特征",
    "clothing": "服装与配饰",
    "legs": "腿足",
    "props": "道具与载具",
    "palette": "配色与材质",
}
APPEARANCE_MEDIA_TYPES = {
    "turnaround": "三视图",
    "four_view": "四视图",
    "multi_view": "其他多视图",
    "illustration": "插画",
    "detail": "局部特写",
    "board": "参考拼图",
    "swatch": "配色板／材质样本",
    "photo": "实物照片",
}
MAX_SOURCE_IMAGES = 6
MAX_BASKET_ITEMS = 100
IMAGE_FORMATS = {
    "PNG": ("image/png", "png"),
    "JPEG": ("image/jpeg", "jpg"),
    "WEBP": ("image/webp", "webp"),
    "GIF": ("image/gif", "gif"),
    "BMP": ("image/bmp", "bmp"),
}


APPEARANCE_SPEC = "soundsea_appearance"


def appearance_sample() -> dict:
    """范例只含虚构素材。导出时不携带本地库信息。"""
    return {
        "spec": APPEARANCE_SPEC, "schema_version": "1.0",
        "_instructions": [
            "你是外观设计与资料整理助手。先根据用户需求生成或编辑主图，再检查实际成图，另附一份填好的 UTF-8 JSON 文件。每张主图独立一份。仅整理现有图片时不要重新生图。",
            "先确认参考图各自的作用。以用户指定的内容、模板视角、姿态、比例和保留范围为准，不要照搬本例的服饰和构图。多视图保持同一设计、左右方位与配件数量一致。",
            "返回一个完整 JSON 对象。保留 spec 和 schema_version，替换全部示例值，删除下划线开头的说明。输出前检查 JSON 能否解析。不要放 Markdown、注释、尾逗号、图片编码、本机路径、私密开关或站内编号，也不要回填生图提示词。",
            "title 必填，中文短名，最多 120 字。category 和 media_type 使用下方字典的英文键，无法判断留空。tags 是最多 20 个检索词，每项不超过 40 字，不含逗号。notes 为 2000 字内的简短描述，说明造型特征和用途。",
            "sources 按作用填参考文件名，不知道文件名留空。pose 和 views 描述实际姿态、视角与版面。没有素体时姿态留空。使用穿着者自身左右，画面方位需注明。",
            "observed 只填参考图确实可见的细节。reconstructed 单列推测、遮挡补全和主动改动。render_details 记录最终成图可核查的结果。未知用 null，只有确定不存在才填 false。",
            "suggested_materials 每行依次是部位、建议材质、近似 sRGB 色号。不要把建议当作实测。按需增加专用字段，不适用的对象或数组留空。",
        ],
        "_categories": APPEARANCE_CATEGORIES, "_media_types": APPEARANCE_MEDIA_TYPES,
        "title": "雾蓝短斗篷与月牙扣", "category": "clothing", "media_type": "four_view",
        "tags": ["斗篷", "月牙扣", "滚边"],
        "notes": "雾蓝短斗篷，白色窄滚边，领口用一枚月牙扣固定。用于建模时核对前后长度。",
        "sources": {"outfit": "cape.png", "template": "mannequin.png"},
        "pose": "灰模自然站姿 A Pose", "views": ["正面", "左侧面", "背面", "斜俯视"],
        "observed": {"cape": ["圆领", "雾蓝面料", "白色滚边"]},
        "reconstructed": {"back": "原图未展示背面，补为无接缝的弧形下摆。"},
        "render_details": {"front_clasps": 1},
        "suggested_materials": [["斗篷", "哑光毛呢", "#A6C7DB"]],
    }


def appearance_export(item: dict) -> dict:
    return {
        "spec": APPEARANCE_SPEC, "schema_version": "1.0",
        "title": item["title"], "category": item["category"], "media_type": item["media_type"],
        "tags": item["tags"], "notes": item["notes"], **json.loads(item["metadata_json"]),
    }


def parse_metadata(text: str) -> dict:
    if len(text.encode("utf-8", errors="surrogatepass")) > 1024 * 1024:
        raise ValueError("元数据 JSON 不能超过 1 MiB")
    text = text.lstrip("\ufeff").strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.partition("\n")[2][:-3].strip()
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 第 {exc.lineno} 行第 {exc.colno} 列无法解析，请检查引号、逗号或内容是否截断") from exc
    if not isinstance(obj, dict) or not obj:
        raise ValueError("请提供一个非空 JSON 对象")
    json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return obj


def appearance_fields(text: str, existing: dict | None = None) -> dict:
    """站内主键与私密状态只由本站判断，外部 asset_id 仅作为原始元数据。"""
    obj = parse_metadata(text)
    if obj.get("spec", APPEARANCE_SPEC) != APPEARANCE_SPEC or str(obj.get("schema_version", "1.0")) != "1.0":
        raise ValueError("需要 soundsea_appearance 1.0 或不含 spec 的外观 JSON")
    if "_instructions" in obj and obj.get("title") == appearance_sample()["title"]:
        raise ValueError("这是未回填的范例，请先让 AI 替换示例内容")
    old = existing or {}
    title = obj.get("title", old.get("title", ""))
    notes = obj.get("notes", old.get("notes", ""))
    tags = obj.get("tags", old.get("tags", []))
    if not isinstance(title, str) or not title.strip() or not isinstance(notes, str):
        raise ValueError("请填写 title 名称，notes 应为文本")
    if not isinstance(tags, list) or not all(isinstance(tag, str) and "," not in tag and "，" not in tag for tag in tags):
        raise ValueError("tags 应为字符串数组，每个词单独一项")

    def choice(key, options, fallback):
        value = obj.get(key, fallback)
        if not isinstance(value, str):
            raise ValueError(f"{key} 应为文本")
        value = next((k for k, label in options.items() if label == value), value)
        if value and value not in options:
            raise ValueError(f"{key} 不支持「{value}」，请使用范例中的选项")
        return value

    views = obj.get("views")
    medium = old.get("media_type", "")
    if isinstance(views, list) and len(views) >= 3:
        medium = {3: "turnaround", 4: "four_view"}.get(len(views), "multi_view")
    category = old.get("category", "")
    if isinstance(obj.get("observed"), dict) and any(
        key in obj["observed"] for key in ("dress", "outfit", "clothing", "skirt", "socks")
    ):
        category = "clothing"
    reserved = {"spec", "schema_version", "title", "category", "media_type", "tags", "notes",
                "is_private", "private", "_instructions", "_categories", "_media_types"}
    extra = {k: v for k, v in obj.items() if k not in reserved}
    _title(title)
    parse_tags(",".join(tags))
    if len(notes.strip()) > 2000:
        raise ValueError("notes 不能超过 2000 字")
    return dict(title=title, notes=notes, tags=",".join(tags), metadata=extra,
                category=choice("category", APPEARANCE_CATEGORIES, category),
                media_type=choice("media_type", APPEARANCE_MEDIA_TYPES, medium))


def parse_tags(raw: str) -> list[str]:
    tags = []
    for value in raw.replace("，", ",").split(","):
        tag = value.strip().lstrip("#").strip()
        if not tag or tag in tags:
            continue
        if len(tag) > 40:
            raise ValueError("单个标签不能超过 40 个字符")
        tags.append(tag)
        if len(tags) > 20:
            raise ValueError("每张图片最多添加 20 个标签")
    return tags


def image_type(data: bytes) -> tuple[str, str]:
    if len(data) > MAX_BYTES:
        raise ValueError("图片超过 8 MiB 上限")
    try:
        image = Image.open(io.BytesIO(data))
        image_format = image.format
        oversized = image.width * image.height > 40_000_000
        image.verify()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise ValueError("文件不是可识别的图片")
    if oversized:
        raise ValueError("图片尺寸不能超过 4000 万像素")
    if image_format not in IMAGE_FORMATS:
        raise ValueError("目前支持 PNG、JPEG、WEBP、GIF 和 BMP 图片")
    return IMAGE_FORMATS[image_format]


def _title(title: str) -> str:
    title = title.strip()
    if not title:
        raise ValueError("请填写标题")
    if len(title) > 120:
        raise ValueError("标题不能超过 120 个字符")
    return title


def _insert_item(conn, asset_id, collection, title, notes, mime, data, rel_path):
    now = cards.utcnow()
    conn.execute(
        "INSERT INTO library_assets(asset_id, collection, title, notes, mime, bytes, "
        "sha256, rel_path, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (asset_id, collection, title, notes, mime, len(data),
         hashlib.sha256(data).hexdigest(), rel_path, now, now),
    )


def _insert_tags(conn, asset_id, tags):
    conn.executemany(
        "INSERT INTO library_asset_tags(asset_id, tag) VALUES (?,?)",
        [(asset_id, tag) for tag in tags],
    )


def create_item(conn, assets_dir: Path, collection: str, title: str, notes: str,
                tags: str, data: bytes) -> str:
    if collection not in COLLECTIONS:
        raise ValueError("未知的图库")
    title = _title(title)
    mime, extension = image_type(data)
    parsed_tags = parse_tags(tags)
    asset_id = cards.new_id("visual")
    rel_path = f"library/{collection}/{asset_id}.{extension}"
    dest = assets_dir / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        dest.write_bytes(data)
        _insert_item(conn, asset_id, collection, title, notes.strip(), mime, data, rel_path)
        _insert_tags(conn, asset_id, parsed_tags)
        conn.commit()
    except Exception:
        conn.rollback()
        dest.unlink(missing_ok=True)
        raise
    return asset_id


def thumbnail_path(image_path: Path) -> Path:
    return image_path.with_suffix(".thumb.webp")


def _save_thumbnail(data: bytes, path: Path) -> None:
    with Image.open(io.BytesIO(data)) as original:
        image = ImageOps.exif_transpose(original)
        image.thumbnail((560, 560))
        mode = "RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB"
        image.convert(mode).save(path, "WEBP", quality=83)


def save_appearance(
    conn: sqlite3.Connection, assets_dir: Path, *, title: str, notes: str, tags: str,
    category: str, media_type: str, is_private: bool, data: bytes | None,
    source_images: list[bytes], asset_id: str | None = None,
    remove_sources: tuple[str, ...] = (),
    metadata: dict | None = None,
    rating: int | None = None,
) -> str:
    title = _title(title)
    if rating is not None and not 0 <= rating <= 5:
        raise ValueError("评级需要是 0 到 5 星")
    notes = notes.strip()
    if len(notes) > 2000:
        raise ValueError("描述不能超过 2000 个字符")
    if category and category not in APPEARANCE_CATEGORIES:
        raise ValueError("未知的分类")
    if media_type and media_type not in APPEARANCE_MEDIA_TYPES:
        raise ValueError("未知的素材类型")
    if not asset_id and data is None:
        raise ValueError("请选择主图")
    parsed_tags = parse_tags(tags)
    main_type = image_type(data) if data is not None else None
    if len(source_images) > MAX_SOURCE_IMAGES:
        raise ValueError(f"最多添加 {MAX_SOURCE_IMAGES} 张来源参考图")
    sources = [(*image_type(source), source) for source in source_images]

    written: list[Path] = []
    replaced: list[Path] = []
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = get_appearance(conn, asset_id) if asset_id else None
        if asset_id and not existing:
            raise LookupError("素材不存在")
        asset_id = asset_id or cards.new_id("visual")
        current_sources = existing["sources"] if existing else []
        kept = [source for source in current_sources if source["source_id"] not in remove_sources]
        if len(kept) + len(sources) > MAX_SOURCE_IMAGES:
            raise ValueError(f"最多保留 {MAX_SOURCE_IMAGES} 张来源参考图")

        if main_type:
            mime, extension = main_type
            image_id = cards.new_id("image")
            rel_path = f"library/appearance/{image_id}.{extension}"
            dest = assets_dir / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            written.extend((dest, thumbnail_path(dest)))
            dest.write_bytes(data)
            try:
                _save_thumbnail(data, thumbnail_path(dest))
            except (OSError, ValueError) as exc:
                raise ValueError("无法读取主图，请重新导出图片后上传") from exc
            if existing:
                old_path = assets_dir / existing["rel_path"]
                replaced.extend((old_path, thumbnail_path(old_path)))
                conn.execute(
                    "UPDATE library_assets SET rel_path=?, mime=?, bytes=?, sha256=? WHERE asset_id=?",
                    (rel_path, mime, len(data), hashlib.sha256(data).hexdigest(), asset_id),
                )
            else:
                _insert_item(conn, asset_id, "appearance", title, notes, mime, data, rel_path)

        if existing:
            conn.execute("UPDATE library_assets SET title=?, notes=?, updated_at=? WHERE asset_id=?",
                         (title, notes, cards.utcnow(), asset_id))
            conn.execute("DELETE FROM library_asset_tags WHERE asset_id=?", (asset_id,))
        _insert_tags(conn, asset_id, parsed_tags)
        conn.execute(
            "INSERT INTO appearance_details(asset_id, category, media_type, is_private) VALUES (?,?,?,?) "
            "ON CONFLICT(asset_id) DO UPDATE SET category=excluded.category, "
            "media_type=excluded.media_type, is_private=excluded.is_private",
            (asset_id, category, media_type, is_private),
        )
        if rating is not None:
            conn.execute("UPDATE appearance_details SET rating=? WHERE asset_id=?", (rating, asset_id))
        if metadata is not None:
            extras = json.loads(existing["metadata_json"]) if existing else {}
            extras.update(metadata)
            conn.execute("UPDATE appearance_details SET metadata_json=? WHERE asset_id=?",
                         (json.dumps(extras, ensure_ascii=False, allow_nan=False), asset_id))
        for source in current_sources:
            if source["source_id"] in remove_sources:
                conn.execute("DELETE FROM appearance_source_images WHERE source_id=?", (source["source_id"],))
                replaced.append(assets_dir / source["rel_path"])
        start = max((source["position"] for source in kept), default=-1) + 1
        for position, (mime, extension, source) in enumerate(sources, start=start):
            source_id = cards.new_id("source")
            rel_path = f"library/appearance/sources/{source_id}.{extension}"
            dest = assets_dir / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            written.append(dest)
            dest.write_bytes(source)
            conn.execute(
                "INSERT INTO appearance_source_images(source_id, asset_id, mime, rel_path, position) "
                "VALUES (?,?,?,?,?)", (source_id, asset_id, mime, rel_path, position),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        for path in written:
            path.unlink(missing_ok=True)
        raise
    for path in replaced:
        path.unlink(missing_ok=True)
    return asset_id


_DETAIL_FIELDS = (
    "COALESCE(d.category, '') AS category, COALESCE(d.media_type, '') AS media_type, "
    "COALESCE(d.is_private, 0) AS is_private, COALESCE(d.rating, 0) AS rating"
)


def list_items(
    conn: sqlite3.Connection,
    collection: str,
    page: int = 1,
    q: str = "",
    tags: Sequence[str] = (),
    *,
    category: str = "",
    media_type: str = "",
    rating: int | None = None,
    hide_private: bool = False,
    match_all_tags: bool = False,
) -> dict:
    page = max(1, page)
    where = ["a.collection=?"]
    params: list[object] = [collection]
    if q.strip():
        needle = f"%{q.strip()}%"
        where.append(
            "(a.title LIKE ? OR a.notes LIKE ? OR d.metadata_json LIKE ? OR EXISTS ("
            "SELECT 1 FROM library_asset_tags t WHERE t.asset_id=a.asset_id AND t.tag LIKE ?))"
        )
        params.extend((needle, needle, needle, needle))
    if tags:
        marks = ",".join("?" for _ in tags)
        matching = f"FROM library_asset_tags t WHERE t.asset_id=a.asset_id AND t.tag IN ({marks})"
        params.extend(tags)
        if match_all_tags:
            where.append(f"(SELECT COUNT(*) {matching})=?")
            params.append(len(tags))
        else:
            where.append(f"EXISTS (SELECT 1 {matching})")
    if category:
        where.append("COALESCE(d.category, '')=?")
        params.append("" if category == "uncategorized" else category)
    if media_type:
        where.append("d.media_type=?")
        params.append(media_type)
    if rating is not None:
        where.append("COALESCE(d.rating, 0)=?")
        params.append(rating)
    if hide_private:
        where.append("COALESCE(d.is_private, 0)=0")
    clause = " AND ".join(where)
    source = "FROM library_assets a LEFT JOIN appearance_details d ON d.asset_id=a.asset_id WHERE "
    total = conn.execute(
        f"SELECT COUNT(*) {source}{clause}", params
    ).fetchone()[0]
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    rows = conn.execute(
        f"SELECT a.*, {_DETAIL_FIELDS} {source}{clause}" +
        " ORDER BY a.created_at DESC, a.asset_id DESC LIMIT ? OFFSET ?",
        [*params, PAGE_SIZE, (page - 1) * PAGE_SIZE],
    ).fetchall()
    items = [dict(row) for row in rows]
    if items:
        marks = ",".join("?" for _ in items)
        tags_by_id: dict[str, list[str]] = {item["asset_id"]: [] for item in items}
        sources_by_id: dict[str, list[dict]] = {item["asset_id"]: [] for item in items}
        for row in conn.execute(
            f"SELECT asset_id, tag FROM library_asset_tags WHERE asset_id IN ({marks}) "
            "ORDER BY tag COLLATE NOCASE",
            [item["asset_id"] for item in items],
        ).fetchall():
            tags_by_id[row["asset_id"]].append(row["tag"])
        if collection == "appearance":
            for row in conn.execute(
                f"SELECT asset_id, source_id, position FROM appearance_source_images "
                f"WHERE asset_id IN ({marks}) ORDER BY position",
                [item["asset_id"] for item in items],
            ).fetchall():
                sources_by_id[row["asset_id"]].append(dict(row))
        for item in items:
            item["tags"] = tags_by_id[item["asset_id"]]
            item["sources"] = sources_by_id[item["asset_id"]]
    return {"items": items, "page": page, "pages": pages, "total": total}


def get_item(conn: sqlite3.Connection, asset_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM library_assets WHERE asset_id=?", (asset_id,)
    ).fetchone()
    return dict(row) if row else None


def get_appearance(conn: sqlite3.Connection, asset_id: str) -> dict | None:
    row = conn.execute(
        f"SELECT a.*, {_DETAIL_FIELDS}, COALESCE(d.metadata_json, '{{}}') AS metadata_json FROM library_assets a "
        "LEFT JOIN appearance_details d ON d.asset_id=a.asset_id "
        "WHERE a.asset_id=? AND a.collection='appearance'", (asset_id,),
    ).fetchone()
    if row is None:
        return None
    item = dict(row)
    item["tags"] = [row["tag"] for row in conn.execute(
        "SELECT tag FROM library_asset_tags WHERE asset_id=? ORDER BY rowid", (asset_id,),
    )]
    item["sources"] = [dict(row) for row in conn.execute(
        "SELECT * FROM appearance_source_images WHERE asset_id=? ORDER BY position", (asset_id,),
    )]
    return item


def basket_items(conn: sqlite3.Connection, asset_ids: list[str]) -> list[dict]:
    if not asset_ids:
        return []
    marks = ",".join("?" for _ in asset_ids)
    return [dict(row) for row in conn.execute(
        f"SELECT a.asset_id, a.title, COALESCE(d.is_private, 0) AS is_private "
        "FROM library_assets a LEFT JOIN appearance_details d ON d.asset_id=a.asset_id "
        f"WHERE a.collection='appearance' AND a.asset_id IN ({marks})", asset_ids,
    )]


def link_appearance(conn: sqlite3.Connection, card_id: str, asset_ids: list[str]) -> int:
    if card_id == cards.SAMPLE_CARD_ID or not conn.execute(
        "SELECT 1 FROM cards WHERE card_id=? AND deleted_at IS NULL", (card_id,),
    ).fetchone():
        raise LookupError("请选择可用的人设卡")
    conn.executemany(
        "INSERT OR IGNORE INTO card_appearance_refs(card_id, asset_id) "
        "SELECT ?, asset_id FROM library_assets WHERE asset_id=? AND collection='appearance'",
        [(card_id, asset_id) for asset_id in asset_ids],
    )
    linked = len(basket_items(conn, asset_ids))
    conn.commit()
    return linked


def card_appearance(conn: sqlite3.Connection, card_id: str, *, hide_private: bool = False) -> list[dict]:
    return [dict(row) for row in conn.execute(
        f"SELECT a.asset_id, a.title, {_DETAIL_FIELDS} FROM card_appearance_refs r "
        "JOIN library_assets a ON a.asset_id=r.asset_id "
        "LEFT JOIN appearance_details d ON d.asset_id=a.asset_id "
        "WHERE r.card_id=? AND (?=0 OR COALESCE(d.is_private, 0)=0) "
        "ORDER BY a.title, a.asset_id", (card_id, hide_private),
    )]


def list_tags(conn: sqlite3.Connection, collection: str, *, include_private: bool = True) -> list[str]:
    return [
        row["tag"]
        for row in conn.execute(
            "SELECT DISTINCT t.tag FROM library_asset_tags t "
            "JOIN library_assets a ON a.asset_id=t.asset_id "
            "LEFT JOIN appearance_details d ON d.asset_id=a.asset_id "
            "WHERE a.collection=? AND (? OR COALESCE(d.is_private,0)=0) ORDER BY t.tag COLLATE NOCASE",
            (collection, include_private),
        ).fetchall()
    ]


def merge_appearance_tags(conn: sqlite3.Connection, source_tags: list[str], target_tag: str,
                          *, include_private: bool) -> tuple[str, int]:
    sources = set(source_tags)
    if len(sources) < 2:
        raise ValueError("请至少选择两个要合并的标签")
    targets = parse_tags(target_tag)
    if len(targets) != 1 or "," in target_tag or "，" in target_tag:
        raise ValueError("请填写一个合并后的标签")
    target = targets[0]
    marks = ",".join("?" for _ in sources)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            "SELECT t.asset_id, t.tag FROM library_asset_tags t"
            " JOIN library_assets a ON a.asset_id=t.asset_id"
            " LEFT JOIN appearance_details d ON d.asset_id=a.asset_id"
            f" WHERE a.collection='appearance' AND t.tag IN ({marks})"
            " AND (? OR COALESCE(d.is_private,0)=0)",
            [*sources, include_private],
        ).fetchall()
        if sources != {row["tag"] for row in rows}:
            raise ValueError("所选标签已变化，请刷新后重选")
        replaced = [(row["asset_id"], row["tag"]) for row in rows if row["tag"] != target]
        affected = {asset_id for asset_id, _ in replaced}
        conn.executemany("DELETE FROM library_asset_tags WHERE asset_id=? AND tag=?", replaced)
        conn.executemany(
            "INSERT INTO library_asset_tags(asset_id, tag) VALUES (?,?) ON CONFLICT DO NOTHING",
            [(asset_id, target) for asset_id in affected],
        )
        now = cards.utcnow()
        conn.executemany("UPDATE library_assets SET updated_at=? WHERE asset_id=?",
                         [(now, asset_id) for asset_id in affected])
    return target, len(affected)


def delete_item(conn: sqlite3.Connection, assets_dir: Path, asset_id: str) -> str | None:
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        item = get_item(conn, asset_id)
        if item is None:
            return None
        source_paths = [assets_dir / row["rel_path"] for row in conn.execute(
            "SELECT rel_path FROM appearance_source_images WHERE asset_id=?", (asset_id,),
        )]
        conn.execute("DELETE FROM library_assets WHERE asset_id=?", (asset_id,))
    main = assets_dir / item["rel_path"]
    for path in (main, thumbnail_path(main), *source_paths):
        path.unlink(missing_ok=True)
    return item["collection"]
