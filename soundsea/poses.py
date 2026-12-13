"""本地姿态资产、缩略图与共用蒙皮模型。"""
from __future__ import annotations

import json
import io
import sqlite3
import struct
from pathlib import Path

from PIL import Image, ImageDraw

from .cards import new_id, utcnow
from .library import PAGE_SIZE, image_type, parse_metadata

GLB_MIME = "model/gltf-binary"
MODEL_LIMIT = 32 * 1024 * 1024
THUMBNAIL_LIMIT = 512 * 1024
SAMPLE_POSE_ID = "pose-tpose-sample"


POSE_SPEC = "soundsea_pose"
POSE_TEXT_FIELDS = ("title", "description", "suggested_use")


def pose_sample() -> dict:
    return {
        "spec": POSE_SPEC, "schema_version": "1.0",
        "_instructions": [
            "你是姿态制作与整理助手。随这份范例提供的 GLB 是声海回廊当前的 Mixamo 共用素体，用它作比例和骨架参考。按用户指定的参考图或文字制作姿态或动作。",
            "保留 Mixamo 骨骼命名、层级和基准姿态。需交付可读取的 glTF 2.0 二进制 .glb，嵌入所需资源，勿使用 Draco、Meshopt 或 KTX2。静态姿态应当导出实际骨骼变换，动作应烘焙至骨骼动画通道。若只能分析素材，请说明能力范围，不要声称已导出 GLB。",
            "另附一份 UTF-8 JSON，保留 spec 和 schema_version，替换示例值并删除 _instructions。title 必填，最多 120 字；description 描述成品重心、躯干、手脚和左右关系；suggested_use 写适用场景。这两栏各最多 2000 字，建议简写。",
            "tags 可填少量检索词。根据实际交付内容写元数据，推测和限制请明确标出。请勿附整段生成提示词、站内 ID、私密开关、本机路径或文件编码。图片和 GLB 单独交付。",
        ],
        "title": "回头站姿",
        "description": "身体重心落在右腿，左腿微屈，右肩略低，头向左后方转。",
        "suggested_use": "适合角色听见身后有人呼唤时的回眸镜头。",
        "tags": ["站姿", "回眸", "单腿承重"],
    }


def pose_fields(text: str, fallback) -> tuple[dict, dict]:
    obj = parse_metadata(text)
    if obj.get("spec", POSE_SPEC) != POSE_SPEC or str(obj.get("schema_version", "1.0")) != "1.0":
        raise ValueError("需要 soundsea_pose 1.0 的姿态 JSON")
    if "_instructions" in obj and obj.get("title") == pose_sample()["title"]:
        raise ValueError("请先将范例中的姿态内容回填为实际素材")
    fields = {key: obj.get(key, fallback[key]) for key in POSE_TEXT_FIELDS}
    for key, limit in zip(POSE_TEXT_FIELDS, (120, 2000, 2000)):
        value = fields[key]
        if not isinstance(value, str) or len(value.strip()) > limit:
            raise ValueError(f"{key} 应为 {limit} 字以内的文本")
    if not fields["title"].strip():
        raise ValueError("请在 JSON 中提供姿态名 title")
    reserved = {*POSE_TEXT_FIELDS, "spec", "schema_version", "pose_id", "asset_id",
                "is_private", "private", "is_sample", "clip_count", "model_path",
                "thumbnail_path", "reference_path", "reference_mime"}
    extras = {key: value for key, value in obj.items()
              if key not in reserved and not key.startswith("_")}
    return fields, extras


def pose_export(pose: sqlite3.Row) -> dict:
    return {"spec": POSE_SPEC, "schema_version": "1.0",
            **{key: pose[key] for key in POSE_TEXT_FIELDS},
            **json.loads(pose["metadata_json"])}


def inspect_glb(data: bytes, *, body: bool = False) -> int:
    if len(data) > MODEL_LIMIT:
        raise ValueError("GLB 文件不能超过 32 MiB")
    try:
        magic, version, length, json_length, chunk = struct.unpack_from("<4sIII4s", data)
        if (magic, version, length, chunk) != (b"glTF", 2, len(data), b"JSON"):
            raise ValueError
        if json_length > len(data) - 20 or json_length > 4 * 1024 * 1024:
            raise ValueError
        gltf = json.loads(data[20:20 + json_length])
        if gltf["asset"]["version"] != "2.0":
            raise ValueError
        nodes = gltf["nodes"]
        roots = gltf["scenes"][gltf.get("scene", 0)].get("nodes", [])
        if not isinstance(nodes, list) or not roots or not all(isinstance(node, dict) for node in nodes):
            raise ValueError
        skins = gltf.get("skins", [])
        joints = {joint for skin in skins for joint in skin.get("joints", [])}
        rig_nodes = joints or {
            index for index, node in enumerate(nodes) if node.get("children")
        }
        joint_names = {
            "".join(character for character in nodes[index].get("name", "").lower()
                    if character.isalnum()) for index in rig_nodes
        }
        animations = gltf.get("animations", [])
        resources = [*gltf.get("buffers", []), *gltf.get("images", [])]
        required = set(gltf.get("extensionsRequired", []))
        if not isinstance(animations, list):
            raise ValueError
        embedded = all("uri" not in spec or spec["uri"].startswith("data:") for spec in resources)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError, struct.error):
        raise ValueError("请选择可读取的 glTF 2.0 二进制文件（.glb）") from None
    if not embedded:
        raise ValueError("GLB 必须自带模型、缓冲区和贴图")
    if required & {"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_texture_basisu"}:
        raise ValueError("请导出未使用 Draco、Meshopt 或 KTX2 压缩的 GLB")
    if body and (len(joints) < 2 or not any("skin" in node and "mesh" in node for node in nodes)):
        raise ValueError("共用模型需要包含骨架和已蒙皮网格")
    if not body and len(joints) < 2 and not any("children" in node for node in nodes):
        raise ValueError("姿态 GLB 需要包含有层级的骨架")
    required_mixamo = {
        "mixamorighips", "mixamorigspine", "mixamorighead", "mixamorigleftarm",
        "mixamorigrightarm", "mixamorigleftupleg", "mixamorigrightupleg",
    }
    if joints and not required_mixamo.issubset(joint_names):
        raise ValueError("共用素体和姿态模型需使用 Mixamo 标准骨架")
    return len(animations)


def rig_thumbnail(data: bytes) -> bytes:
    """从 GLB 骨骼层级绘制轻量静态卡片缩略图。"""
    inspect_glb(data)
    json_length = struct.unpack_from("<I", data, 12)[0]
    gltf = json.loads(data[20:20 + json_length])
    nodes = gltf["nodes"]
    joints = {joint for skin in gltf.get("skins", []) for joint in skin.get("joints", [])}
    parents = {
        child: parent
        for parent, node in enumerate(nodes)
        for child in node.get("children", [])
    }
    positions = {}

    def rotate(vector, quaternion):
        x, y, z = vector
        qx, qy, qz, qw = quaternion
        uv = (qy * z - qz * y, qz * x - qx * z, qx * y - qy * x)
        uuv = (qy * uv[2] - qz * uv[1], qz * uv[0] - qx * uv[2], qx * uv[1] - qy * uv[0])
        return tuple(vector[i] + 2 * (qw * uv[i] + uuv[i]) for i in range(3))

    def transform(index):
        if index in positions:
            return positions[index]
        node = nodes[index]
        translation = node.get("translation", (0, 0, 0))
        rotation = node.get("rotation", (0, 0, 0, 1))
        scale = node.get("scale", (1, 1, 1))
        parent = parents.get(index)
        if parent is None:
            point, orientation, parent_scale = translation, rotation, (1, 1, 1)
        else:
            parent_point, parent_orientation, parent_scale = transform(parent)
            local = rotate(tuple(translation[i] * parent_scale[i] for i in range(3)), parent_orientation)
            point = tuple(parent_point[i] + local[i] for i in range(3))
            x1, y1, z1, w1 = parent_orientation
            x2, y2, z2, w2 = rotation
            orientation = (
                w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
                w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
                w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
            )
            scale = tuple(scale[i] * parent_scale[i] for i in range(3))
        positions[index] = (point, orientation, scale)
        return positions[index]

    rig_nodes = joints or {index for index, node in enumerate(nodes) if node.get("children")}
    for joint in rig_nodes:
        transform(joint)
    xs = [positions[index][0][0] for index in rig_nodes]
    ys = [positions[index][0][1] for index in rig_nodes]
    width, height, margin = 320, 400, 34
    span_x = max(max(xs) - min(xs), 0.1)
    span_y = max(max(ys) - min(ys), 0.1)
    factor = min((width - margin * 2) / span_x, (height - margin * 2) / span_y)
    offset_x = (width - span_x * factor) / 2 - min(xs) * factor
    offset_y = (height + span_y * factor) / 2 + min(ys) * factor

    def point(index):
        x, y, _ = positions[index][0]
        return round(offset_x + x * factor), round(offset_y - y * factor)

    image = Image.new("RGB", (width, height), "#f0f5f4")
    draw = ImageDraw.Draw(image)
    for joint in rig_nodes:
        parent = parents.get(joint)
        if parent in rig_nodes:
            draw.line((point(parent), point(joint)), fill="#44535a", width=6)
    for joint in rig_nodes:
        x, y = point(joint)
        radius = 4 if nodes[joint].get("children") else 2
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill="#d27f4d")
    draw.ellipse((width // 2 - 11, round(offset_y - max(ys) * factor) - 6,
                  width // 2 + 11, round(offset_y - max(ys) * factor) + 16),
                 fill="#d8c6bc", outline="#44535a", width=2)
    output = io.BytesIO()
    image.save(output, "PNG", optimize=True)
    return output.getvalue()


def get_pose(conn: sqlite3.Connection, pose_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM poses WHERE pose_id=?", (pose_id,)).fetchone()


def list_poses(conn: sqlite3.Connection, page: int, q: str, hide_private: bool) -> dict:
    page = max(1, page)
    needle = f"%{q.strip()}%"
    where = ("WHERE (? = 0 OR is_private = 0) "
             "AND (title LIKE ? OR description LIKE ? OR suggested_use LIKE ? OR metadata_json LIKE ?)")
    filters = (hide_private, needle, needle, needle, needle)
    total = conn.execute(f"SELECT COUNT(*) FROM poses {where}", filters).fetchone()[0]
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    items = conn.execute(
        f"SELECT * FROM poses {where} ORDER BY is_sample DESC, created_at DESC, pose_id DESC LIMIT ? OFFSET ?",
        (*filters, PAGE_SIZE, (page - 1) * PAGE_SIZE),
    ).fetchall()
    return dict(items=items, page=page, pages=pages, total=total)


def get_body(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM pose_body WHERE singleton=1").fetchone()


def replace_body(conn: sqlite3.Connection, assets: Path, filename: str, data: bytes) -> None:
    inspect_glb(data, body=True)
    model_id = new_id("body")
    path = assets / "poses" / "bodies" / f"{model_id}.glb"
    conn.execute("BEGIN IMMEDIATE")
    old = get_body(conn)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        conn.execute(
            "INSERT INTO pose_body(singleton,model_id,filename) VALUES (1,?,?) "
            "ON CONFLICT(singleton) DO UPDATE SET model_id=excluded.model_id, filename=excluded.filename",
            (model_id, filename[:240]),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        path.unlink(missing_ok=True)
        raise
    if old:
        (path.parent / f"{old['model_id']}.glb").unlink(missing_ok=True)


def ensure_sample_pose(
    conn: sqlite3.Connection, assets: Path, body_filename: str, body_data: bytes,
    sample_model: bytes, thumbnail: bytes,
) -> None:
    """首次准备共用素体和只读 T-pose 范例；不覆盖用户已设置的素体。"""
    if get_body(conn) is None:
        replace_body(conn, assets, body_filename, body_data)
    existing = get_pose(conn, SAMPLE_POSE_ID)
    if existing:
        if not existing["is_sample"]:
            raise ValueError("保留的 T-pose 范例 ID 已被普通姿态占用")
        return
    inspect_glb(sample_model)
    if len(thumbnail) > THUMBNAIL_LIMIT or image_type(thumbnail)[0] != "image/png":
        raise ValueError("T-pose 范例预览图必须是 512 KiB 以内的 PNG")

    folder = assets / "poses" / SAMPLE_POSE_ID
    model_rel = f"poses/{SAMPLE_POSE_ID}/model.glb"
    thumbnail_rel = f"poses/{SAMPLE_POSE_ID}/thumbnail.png"
    model_path, thumbnail_path = assets / model_rel, assets / thumbnail_rel
    folder.mkdir(parents=True, exist_ok=True)
    model_path.write_bytes(sample_model)
    thumbnail_path.write_bytes(thumbnail)
    now = utcnow()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """INSERT INTO poses(
                pose_id,title,description,suggested_use,is_private,is_sample,
                model_path,thumbnail_path,reference_path,reference_mime,clip_count,
                created_at,updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (SAMPLE_POSE_ID, "T-pose / T 字站姿",
             "双臂水平展开的标准 T 字站姿，使用 Hana 共用蒙皮模型。",
             "适合作为 Mixamo 骨架对齐、动作预览与服装比例检查的基准姿态。",
             0, 1, model_rel, thumbnail_rel, None, None, 0, now, now),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        model_path.unlink(missing_ok=True)
        thumbnail_path.unlink(missing_ok=True)
        raise


def save_pose(
    conn: sqlite3.Connection, assets: Path, pose_id: str | None,
    title: str, description: str, suggested_use: str, is_private: bool,
    model: bytes | None, thumbnail: bytes | None, reference: bytes | None, clear_reference: bool,
    *, metadata: str = "",
) -> str:
    if pose_id == SAMPLE_POSE_ID:
        raise ValueError("T-pose 范例卡为只读，请先克隆")
    if pose_id is None and model is None:
        raise ValueError("请选择骨架或骨架动画 GLB")
    clip_count = inspect_glb(model) if model is not None else None
    if model is not None and thumbnail is None:
        thumbnail = rig_thumbnail(model)
    if thumbnail is not None and (
        len(thumbnail) > THUMBNAIL_LIMIT or image_type(thumbnail)[0] != "image/png"
    ):
        raise ValueError("骨架缩略图必须为 512 KiB 以内的 PNG")
    reference_type = image_type(reference) if reference is not None else None
    conn.execute("BEGIN IMMEDIATE")
    old = get_pose(conn, pose_id) if pose_id else None
    new_files = []
    replaced_files = []
    upload_id = new_id("asset")

    def store(field: str, data: bytes | None, suffix: str) -> str | None:
        before = old[field] if old else None
        if data is None:
            return before
        rel = f"poses/{pose_id}/{upload_id}-{field}.{suffix}"
        dest = assets / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        new_files.append(dest)
        dest.write_bytes(data)
        if before:
            replaced_files.append(before)
        return rel

    try:
        if pose_id and old is None:
            raise LookupError("姿态不存在")
        extras = json.loads(old["metadata_json"]) if old else {}
        if metadata:
            fallback = old if old is not None else dict.fromkeys(POSE_TEXT_FIELDS, "")
            fields, incoming = pose_fields(metadata, fallback)
            title, description, suggested_use = (fields[key] for key in POSE_TEXT_FIELDS)
            extras.update(incoming)
        title, description, suggested_use = title.strip(), description.strip(), suggested_use.strip()
        if not title or len(title) > 120:
            raise ValueError("请填写姿态名（最多 120 个字符）")
        if max(len(description), len(suggested_use)) > 2000:
            raise ValueError("姿态描述和用途推荐各最多 2000 个字符")
        now = utcnow()
        pose_id = pose_id or new_id("pose")
        model_path = store("model_path", model, "glb")
        if not model_path:
            raise ValueError("姿态不存在或缺少 GLB")
        thumbnail_path = store("thumbnail_path", thumbnail, "png")
        if model is not None and thumbnail is None and thumbnail_path:
            replaced_files.append(thumbnail_path)
            thumbnail_path = None
        reference_mime = old["reference_mime"] if old else None
        reference_path = old["reference_path"] if old else None
        if reference_type:
            reference_mime, extension = reference_type
            reference_path = store("reference_path", reference, extension)
        elif clear_reference and reference_path:
            replaced_files.append(reference_path)
            reference_path = reference_mime = None
        conn.execute(
            """INSERT INTO poses(
                   pose_id,title,description,suggested_use,is_private,is_sample,
                   model_path,thumbnail_path,reference_path,reference_mime,
                   clip_count,created_at,updated_at,metadata_json
               ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(pose_id) DO UPDATE SET
               title=excluded.title, description=excluded.description, suggested_use=excluded.suggested_use,
               is_private=excluded.is_private, model_path=excluded.model_path,
               thumbnail_path=excluded.thumbnail_path, reference_path=excluded.reference_path,
               reference_mime=excluded.reference_mime, clip_count=excluded.clip_count,
               updated_at=excluded.updated_at, metadata_json=excluded.metadata_json""",
            (pose_id, title, description, suggested_use, is_private, 0, model_path, thumbnail_path,
             reference_path, reference_mime, clip_count if clip_count is not None else old["clip_count"],
             old["created_at"] if old else now, now, json.dumps(extras, ensure_ascii=False)),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        for path in new_files:
            path.unlink(missing_ok=True)
        raise
    for path in replaced_files:
        (assets / path).unlink(missing_ok=True)
    return pose_id


def clone_pose(conn: sqlite3.Connection, assets: Path, pose_id: str) -> str:
    source = get_pose(conn, pose_id)
    if source is None:
        raise KeyError("姿态不存在")
    new_pose_id = new_id("pose")
    written = []
    now = utcnow()
    try:
        conn.execute("BEGIN IMMEDIATE")
        paths = {}
        for field in ("model_path", "thumbnail_path", "reference_path"):
            relative = source[field]
            if not relative:
                paths[field] = None
                continue
            original = assets / relative
            if not original.is_file():
                if field == "model_path":
                    raise ValueError("姿态模型文件缺失，无法克隆")
                paths[field] = None
                continue
            suffix = original.suffix
            new_relative = f"poses/{new_pose_id}/{field.removesuffix('_path')}{suffix}"
            destination = assets / new_relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(original.read_bytes())
            written.append(destination)
            paths[field] = new_relative
        conn.execute(
            """INSERT INTO poses(
                   pose_id,title,description,suggested_use,is_private,is_sample,
                   model_path,thumbnail_path,reference_path,reference_mime,
                   clip_count,created_at,updated_at,metadata_json
               ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (new_pose_id, f"{source['title']}（副本）", source["description"],
             source["suggested_use"], 0, 0, paths["model_path"],
             paths["thumbnail_path"], paths["reference_path"],
             source["reference_mime"] if paths["reference_path"] else None,
             source["clip_count"], now, now, source["metadata_json"]),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        for path in written:
            path.unlink(missing_ok=True)
        raise
    return new_pose_id


def delete_pose(conn: sqlite3.Connection, assets: Path, pose_id: str) -> bool:
    if pose_id == SAMPLE_POSE_ID:
        raise ValueError("T-pose 范例卡不能删除")
    pose = get_pose(conn, pose_id)
    if pose is None:
        return False
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM poses WHERE pose_id=?", (pose_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    for field in ("model_path", "thumbnail_path", "reference_path"):
        if pose[field]:
            (assets / pose[field]).unlink(missing_ok=True)
    return True
