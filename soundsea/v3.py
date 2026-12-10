"""声海回廊通用角色卡模型（soundsea_card v1）与适配器。

定位：声海回廊是通用主库。外貌、性格、背景、说话方式等是通用顶层字段，
不是任何下游生态的专属扩展。下游（Garden/箱庭）通过适配器提取子集。

- v3 适配器：chara_card_v3 ↔ 通用模型（extensions.garden 由通用字段重建）
- garden_module 适配器：模组内嵌模板 ↔ 通用模型
- 框架 JSON：soundsea_card 空模板，导出给 AI 填写后导入回来
"""
from __future__ import annotations

import json

SPEC = "soundsea_card"
SPEC_VERSION = "1.0"
V3_SPEC = "chara_card_v3"
V3_SPEC_VERSION = "3.0"

# 通用顶层字段（主库规范）
CORE_TEXT = [
    "name", "nickname", "species", "gender", "identity", "age",
    "appearance", "background", "personality", "speech_style",
    "description", "scenario", "first_mes", "mes_example",
    "player_relationship", "player_address", "player_calls_character",
    "intimacy_response", "creator_notes", "creator", "character_version",
    "system_prompt", "post_history_instructions",
]
CORE_LIST = ["alternate_greetings", "tags", "custom_fields"]
CORE_OBJ = ["character_book", "life_form", "extensions"]

# V3 data 标准字段（导出时组装）
V3_FIELDS = [
    "name", "nickname", "description", "personality", "scenario",
    "first_mes", "alternate_greetings", "mes_example", "creator_notes",
    "system_prompt", "post_history_instructions", "tags", "creator",
    "character_version", "character_book",
]
# 通用字段 → extensions.garden 的映射（V3 导出时重建）
GARDEN_KEYS = [
    "identity", "species", "gender", "appearance", "background",
    "speech_style", "player_relationship", "player_address",
    "player_calls_character", "intimacy_response", "custom_fields", "life_form",
]


def empty_payload() -> dict:
    payload = {k: "" for k in CORE_TEXT}
    payload.update({k: [] for k in CORE_LIST})
    payload["character_book"] = None
    payload["life_form"] = None
    payload["extensions"] = {
        "garden": {"version": "1.0"},
        "soundsea": {"version": "1.0", "source": {"card_id": "", "revision": ""}},
    }
    return payload


def lift_payload(payload: dict) -> dict:
    """旧结构（garden 扩展内嵌通用字段）→ 通用顶层。幂等。"""
    ext = payload.get("extensions") or {}
    garden = dict(ext.get("garden") or {})
    out = empty_payload()
    for key in CORE_TEXT + CORE_LIST + CORE_OBJ[:2]:
        if key in payload:
            out[key] = payload[key]
    for key in GARDEN_KEYS:
        if key in garden and key not in payload:
            out[key] = garden[key]
        garden.pop(key, None)
    out["extensions"] = {
        "garden": garden or {"version": "1.0"},
        "soundsea": ext.get("soundsea") or {"version": "1.0", "source": {"card_id": "", "revision": ""}},
    }
    return out


# ---------------------------------------------------------------- V3 适配器

def parse_v3(raw: dict, source_card_id: str, source_revision: str) -> dict:
    """V3 JSON → 通用 payload。缺省/空值/数组顺序原样保留。"""
    if raw.get("spec") != V3_SPEC:
        raise ValueError(f"不支持的 spec: {raw.get('spec')!r}，需要 {V3_SPEC}")
    data = raw.get("data")
    if not isinstance(data, dict):
        raise ValueError("缺少 data 字段")
    payload = empty_payload()
    for field in V3_FIELDS:
        if field in data:
            payload[field] = data[field]
    ext = data.get("extensions") or {}
    garden = ext.get("garden") or {}
    for key in GARDEN_KEYS:
        if key in garden:
            payload[key] = garden[key]
    extra_garden = {k: v for k, v in garden.items() if k not in GARDEN_KEYS and k != "version"}
    soundsea = ext.get("soundsea") or {"version": "1.0"}
    if isinstance(soundsea, dict):
        soundsea.setdefault("version", "1.0")
        src = soundsea.setdefault("source", {})
        src.setdefault("card_id", source_card_id)
        src.setdefault("revision", source_revision)
    payload["extensions"] = {"garden": extra_garden or {"version": "1.0"}, "soundsea": soundsea}
    return payload


def build_v3(payload: dict) -> dict:
    """通用 payload → 完整 V3 JSON。appearance/background 合入 description，
    同时通过 extensions.garden 保留可还原分栏。"""
    data = {k: payload[k] for k in V3_FIELDS if payload.get(k) not in (None, "", [])}
    if "description" not in data:
        parts = [payload.get("appearance", ""), payload.get("background", "")]
        merged = "\n\n".join(p for p in parts if p)
        if merged:
            data["description"] = merged
    garden = {"version": "1.0"}
    for key in GARDEN_KEYS:
        if payload.get(key) not in (None, "", []):
            garden[key] = payload[key]
    extra = (payload.get("extensions") or {}).get("garden") or {}
    garden.update({k: v for k, v in extra.items() if k != "version"})
    data["extensions"] = {
        "garden": garden,
        "soundsea": (payload.get("extensions") or {}).get("soundsea") or {"version": "1.0"},
    }
    return {"spec": V3_SPEC, "spec_version": V3_SPEC_VERSION, "data": data}


# ---------------------------------------------------------------- 框架 JSON

def scaffold() -> dict:
    """发给 AI 的空框架。AI 填写 card 下字段后原样返回，导入回来。"""
    return {
        "spec": SPEC,
        "spec_version": SPEC_VERSION,
        "_instructions": (
            "把本文件连同角色资料发给 AI，请它把信息提炼填写到 card 下对应字段；"
            "不要修改 spec / spec_version / extensions；填不出的字段留空字符串或空数组；"
            "自定义字段（custom_fields）最多 12 项；填完原样返回完整 JSON。"
        ),
        "card": {k: ("" if k in CORE_TEXT else []) for k in CORE_TEXT + CORE_LIST}
                | {"character_book": None, "life_form": None},
    }


def parse_framework(raw: dict) -> dict:
    """AI 回填的框架 JSON → 通用 payload。"""
    if raw.get("spec") != SPEC:
        raise ValueError(f"不支持的 spec: {raw.get('spec')!r}，需要 {SPEC}")
    card = raw.get("card")
    if not isinstance(card, dict):
        raise ValueError("缺少 card 字段")
    payload = empty_payload()
    for key in CORE_TEXT + CORE_LIST + CORE_OBJ[:2]:
        if key in card:
            payload[key] = card[key]
    ext = card.get("extensions") or {}
    payload["extensions"] = {
        "garden": ext.get("garden") or {"version": "1.0"},
        "soundsea": ext.get("soundsea") or {"version": "1.0", "source": {"card_id": "", "revision": ""}},
    }
    return payload


# ---------------------------------------------------------------- Markdown / ZIP

def render_markdown(payload: dict, card_id: str, entries: list[dict]) -> str:
    """md = frontmatter + V3 JSON 原文块 + 分栏正文（正文仅为阅读便利）。"""
    v3 = build_v3(payload)
    lines = [
        "---",
        f"spec: {V3_SPEC}",
        f'spec_version: "{V3_SPEC_VERSION}"',
        f"card_id: {card_id}",
        "---",
        "",
        "```json",
        json.dumps(v3, ensure_ascii=False, indent=2),
        "```",
        "",
        f"# {payload.get('name', '')}",
    ]
    if payload.get("nickname"):
        lines.append(f"**昵称**：{payload['nickname']}")
    for label, key in (("身份", "identity"), ("种族", "species"), ("性别", "gender")):
        if payload.get(key):
            lines.append(f"**{label}**：{payload[key]}")
    sections = [
        ("人设", payload.get("description")),
        ("外貌", payload.get("appearance")),
        ("背景", payload.get("background")),
        ("性格", payload.get("personality")),
        ("说话方式", payload.get("speech_style")),
        ("情境", payload.get("scenario")),
        ("开场", payload.get("first_mes")),
        ("示例对话", payload.get("mes_example")),
        ("与玩家初始关系", payload.get("player_relationship")),
        ("亲密行为反应", payload.get("intimacy_response")),
    ]
    for title, body in sections:
        if body:
            lines += ["", f"## {title}", "", str(body)]
    for i, g in enumerate(payload.get("alternate_greetings") or [], 1):
        lines += ["", f"## 备选开场 {i}", "", str(g)]
    cf = payload.get("custom_fields") or []
    if cf:
        lines += ["", "## 自定义字段", ""]
        lines += [f"- **{f.get('label', '')}**：{f.get('value', '')}" for f in cf]
    if entries:
        lines += ["", "## 跟随词条", ""]
        for e in entries:
            desc = e.get("title") or e["entry_type"]
            if e["entry_type"] in ("image", "file"):
                desc += f"（{e['entry_type']}：`{e.get('rel_path', '')}`）"
            lines.append(f"- {desc}")
    return "\n".join(lines) + "\n"


def build_zip(payload: dict, card_id: str, entries: list[dict],
              asset_files: list[tuple[str, bytes]]) -> bytes:
    import io
    import time
    import zipfile

    from .cards import sha256_bytes

    v3_bytes = json.dumps(build_v3(payload), ensure_ascii=False, indent=2).encode("utf-8")
    md_bytes = render_markdown(payload, card_id, entries).encode("utf-8")
    buf = io.BytesIO()
    manifest = {
        "card_id": card_id,
        "exported_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "files": [],
    }

    def entry(name: str, data: bytes) -> None:
        manifest["files"].append({"path": name, "bytes": len(data), "sha256": sha256_bytes(data)})

    entry("character.json", v3_bytes)
    entry("character.md", md_bytes)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("character.json", v3_bytes)
        zf.writestr("character.md", md_bytes)
        for rel_path, data in asset_files:
            safe = rel_path.replace("..", "_").lstrip("/")
            zf.writestr(f"entries/{safe}", data)
            entry(f"entries/{safe}", data)
        manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
        zf.writestr("manifest.json", manifest_bytes)
    return buf.getvalue()
