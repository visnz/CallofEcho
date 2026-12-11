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


# 样例卡的示例内容。键必须是 CORE_TEXT 里的字段；没写示例的新字段会自动补占位文本，
# 所以给通用模型加字段后，点样例卡的「更新字段」就能把它带进来。
SAMPLE_TEXT = {
    "name": "角色的正式名字，必填。示例：林小例",
    "nickname": "昵称或常用叫法，可留空。示例：小例",
    "species": "种族 / 物种。人类就写人类；非人类写清楚是什么，细节放进「life_form」。示例：人类",
    "gender": "性别，按角色自己的设定写，不必拘泥于男女。示例：女",
    "identity": "一句话说清这个人是谁、做什么。示例：海边小镇旧书店的店主，晚上兼职写雨天专栏",
    "age": "年龄或生命阶段。长寿种族、转生者可以写「外表二十出头，实际一百多岁」。示例：二十三岁",
    "appearance": (
        "外貌与穿着，写别人第一眼会注意到的东西：发型发色、身形、常穿的衣服、标志性的小特征。\n"
        "可以带一点气质描写，但性格不要写在这里。\n"
        "示例：齐肩黑发，常披一件洗旧的米色针织外套；左手腕有一道浅疤。"
    ),
    "background": (
        "背景写这个角色的经历：出身、成长环境、前世或过去的重要事件，以及她是怎么一步步变成今天这样的。\n"
        "可以回答：她为什么有现在这种性格？有哪些事改变了她？她现在为什么在这里？\n"
        "特殊道具、地点、组织的来历不要全塞在这里，建议写进「跟随词条」里对应条目的简介。\n"
        "示例：在海边小镇长大，十八岁离家，三年前外婆去世后回到镇上接手了书店。"
    ),
    "personality": (
        "性格写稳定的行为倾向：怎么待人、遇事怎么反应、在意什么、害怕什么，也可以写反差和小毛病。\n"
        "尽量写成可观察的行为，少用「温柔」「冷酷」这类单个形容词。\n"
        "示例：慢热、观察力强，嘴上不说，会把别人随口提过的事记很久。"
    ),
    "speech_style": (
        "说话方式写语气、语速、口癖、用词习惯，以及情绪变化时说话会怎么变。\n"
        "最好附两三句她会说的原话，比形容词管用。\n"
        "示例：语速慢，句子短；紧张时会先说「嗯……」再回答。"
    ),
    "description": (
        "人设正文是兜底的总述：外貌、背景、性格里放不下的整体印象、世界观里的位置，都可以写在这里。\n"
        "已经分栏写过的内容不用重复。导出为 V3 时，这一栏会作为 description。"
    ),
    "scenario": "情境写故事开始时的场景：时间、地点、周围有谁、刚发生了什么。示例：雨夜，书店快打烊，玩家推门进来避雨。",
    "first_mes": "开场是角色说的第一句话，可以带动作和神态，决定整段对话的基调。示例：（抬头看了你一眼）……还没打烊，进来吧。小心地上的水。",
    "mes_example": (
        "示例对话用来示范语气和互动节奏，建议两到三组，用 {{user}} 和 {{char}} 标出双方。\n"
        "{{user}}：这本书多少钱？\n{{char}}：嗯……送你吧，反正你看起来比我更需要它。"
    ),
    "player_relationship": "与玩家的初始关系：两人一开始是什么关系、了解多少、有没有共同经历。示例：第一次见面的陌生客人，彼此没有印象。",
    "player_address": "角色怎么称呼玩家，可以写关系变化后的叫法。示例：客人，熟了之后叫名字",
    "player_calls_character": "玩家一般怎么称呼角色。示例：老板 / 小例",
    "intimacy_response": "亲密行为反应：被靠近、被触碰、被夸奖时角色会怎么反应，写角色自己的反应方式和底线。示例：被突然靠近会僵住，耳朵先红；不会明说，但不会躲开。",
    "creator_notes": "创作者备注写给编辑者和使用者看的说明：设计思路、使用建议、版本改动。不会注入对话。",
    "creator": "作者名或署名。示例：你的名字",
    "character_version": "卡片自己的版本号，改动较大时手动递增。示例：1.0",
    "system_prompt": "系统提示词用来覆盖默认的系统提示，大多数角色不需要，留空即可。",
    "post_history_instructions": "历史后指令放在对话历史之后，每一轮都生效，适合写必须反复强调的规则，例如回复长度或不要替玩家说话。",
}


def sample_payload() -> dict:
    """样例卡内容：覆盖当前通用模型的每一个字段，供对照填写。"""
    payload = empty_payload()
    for key in CORE_TEXT:
        payload[key] = SAMPLE_TEXT.get(key, f"（示例）{key}")
    payload["tags"] = ["示例", "日常", "雨夜"]
    payload["alternate_greetings"] = [
        "（把门口的牌子翻成「营业中」）这么晚还有人来，真少见。",
        "（正在擦书架）啊，抱歉，我没听到铃声。需要找什么吗？",
    ]
    payload["custom_fields"] = [
        {"label": "口头禅", "value": "……嗯。"},
        {"label": "喜欢的天气", "value": "下小雨但不打雷的傍晚"},
    ]
    payload["character_book"] = {
        "name": "示例设定集",
        "entries": [{
            "keys": ["书店", "外婆"],
            "content": "触发词出现时才会注入的设定，例如外婆留下的那本旧账簿。",
            "enabled": True,
            "insertion_order": 0,
        }],
    }
    payload["life_form"] = {"kind": "示例生命形态", "note": "非人类角色在这里描述生命形态，普通角色留空即可。"}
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


def sample_framework() -> dict:
    """带写作引导的框架 JSON：交给别的 agent 填写，填完用「导入卡片 → 框架 JSON」导回。"""
    card = sample_payload()
    card.pop("extensions", None)
    return {
        "spec": SPEC,
        "spec_version": SPEC_VERSION,
        "_instructions": (
            "这是一份带写作引导的角色卡范例。card 下每个字段的当前内容是『这一栏该写什么』的说明和示例，"
            "不是真实资料。请根据用户提供的角色资料，把每个字段改写成该角色的真实内容；"
            "说明里提到的 {{user}} / {{char}} 占位符照常保留。"
            "资料里没有的字段留空字符串或空数组，不要保留说明文字。"
            "tags、alternate_greetings、custom_fields（最多 12 项，每项 label + value）、"
            "character_book、life_form 同理。不要修改 spec / spec_version。"
            "填完后原样返回完整 JSON。"
        ),
        "card": card,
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
