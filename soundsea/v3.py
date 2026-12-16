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
    "birthday",
    "appearance", "background", "personality", "inner_core", "highlight_moments", "speech_style",
    "description", "scenario", "first_mes", "mes_example",
    "player_relationship", "player_address", "player_calls_character",
    "friendship_response", "intimacy_response", "behavior_response",
    "creator_notes", "creator", "character_version",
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
    "birthday", "inner_core", "highlight_moments",
    "speech_style", "player_relationship", "player_address",
    "player_calls_character", "friendship_response", "intimacy_response", "behavior_response",
    "custom_fields", "life_form",
]
# V3 标准的可选顶层键：不在通用模型里，但属于规范，导入时原样保留而非判为未知键
V3_OPTIONAL = {"assets", "group_only_greetings", "creation_date", "modification_date"}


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
    "birthday": "生日，只有可靠来源确认后填写；未知时留空。示例：4 月 1 日",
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
    "inner_core": (
        "写角色最看重的信念、驱动她做选择的欲望，以及这些信念彼此冲突时她如何取舍。\n"
        "比如，她相信陪伴意味着给彼此留下选择的余地。越害怕失去对方，越坚持让对方自己决定去留。"
    ),
    "highlight_moments": (
        "选能体现人物特质或变化的代表性场景。分段记录发生了什么、角色做了什么决定，以及为什么这个瞬间重要。"
        "原作角色可注明出处、集数或章节。\n"
        "比如，风暴夜的书店里，她把唯一的手电筒交给要离开的人，自己摸黑守到天亮。"
        "这是她第一次用行动接受对方的选择。"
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
    "friendship_response": (
        "儿童·朋友约她放学后一起画画｜愿意，先问家人几点来接，约好时间就带上两支笔\n"
        "儿童·闺蜜想交换最珍爱的贴纸｜想一起玩，但舍不得那张，说今天先换别的\n"
        "儿童·家人问她和好友为什么吵架｜等有人肯听完整经过，才说出自己的委屈，准备明天先道歉\n"
        "青少年·好友约她一起放学、分享耳机｜同意，把右耳递过去，说这首歌要听到最后\n"
        "青少年·好友请她保守秘密｜愿意保守，先问哪些话能转述，遇到危险会提议一起找可信的大人\n"
        "青少年·好友追问她今天为什么沉默｜先说现在还不想讲，约对方给她一点时间\n"
        "青少年·好友擅自替她答应邀约｜明确拒绝，说明希望下次由她自己决定\n"
        "青少年·两人闹别扭后再碰面｜先为自己的气话道歉，问对方愿不愿一起走一段"
    ),
    "intimacy_response": (
        "双方已明确表达好感·对方约她一起放学、分享耳机｜愿意，把音量调小，问下次能不能听对方选的歌\n"
        "双方已明确表达好感·对方问是否可以牵手｜有些迟疑，说今天想先并肩走，等自己准备好会开口\n"
        "双方已明确表达好感·对方想在同学面前公开关系｜拒绝，说明自己希望先在两人之间商量\n"
        "双方已明确表达好感·误以为对方故意爽约｜冷静后为自己的推断道歉，听完解释，再一起约下次"
    ),
    "behavior_response": (
        "一般行为反应：与好感度无关的、角色在普通情境下的习惯性反应，"
        "例如疲惫、犹豫、被打断、遇到突发状况时的表现。\n"
        "逐行写「情境｜反应」，保存后显示成键值对照表。示例：\n"
        "疲惫时｜话变得更短，会找地方先坐下\n"
        "被打断说话｜停下来听完，再接着自己刚才的句子\n"
        "下雨｜先把怕湿的东西收进怀里，再自己找屋檐"
    ),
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


def parse_kv_lines(text: str) -> list[tuple[str, str]] | None:
    """「键｜值」逐行格式 → 键值对列表。每个非空行都含分隔符才算可解析，
    否则返回 None（按普通长文本呈现）。分隔符接受全角｜和半角 |。"""
    lines = [line for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return None
    pairs = []
    for line in lines:
        for sep in ("｜", "|"):
            if sep in line:
                k, _, v = line.partition(sep)
                pairs.append((k.strip(), v.strip()))
                break
        else:
            return None
    return pairs


# ---------------------------------------------------------------- 结构校验

_TYPE_NAMES = {str: "字符串", list: "数组", dict: "对象",
               int: "数字", float: "数字", bool: "布尔", type(None): "null"}


def _type_name(v) -> str:
    return _TYPE_NAMES.get(type(v), type(v).__name__)


def validate_card(card: dict, *, require_name: bool = True,
                  extra_known: set[str] | None = None) -> list[str]:
    """校验 soundsea_card 结构，返回错误列表（空 = 通过）。

    规则（对应导入事故复盘）：
    - 未知键必须点名，不允许静默丢弃或塞进别处；
    - name 缺失视为必填键缺失（导入时），编辑器保存可放宽；
    - 文本字段必须是字符串，对象/数组写进文本字段要报类型不匹配；
    - custom_fields 缺 label/value 要明确报错；
    - character_book.entries 缺 keys/content 要明确报错。
    """
    errors: list[str] = []
    known = set(CORE_TEXT) | set(CORE_LIST) | {"character_book", "life_form", "extensions"}
    known |= extra_known or set()
    unknown = [k for k in card if k not in known]
    if unknown:
        errors.append("未知键：" + "、".join(sorted(unknown))
                      + "（这些键不会被保存，请改放 extensions 或删除）")
    if require_name and not (isinstance(card.get("name"), str) and card["name"].strip()):
        errors.append("缺失必填键：name（角色名不能为空）")
    for key in CORE_TEXT:
        if key in card and card[key] is not None and not isinstance(card[key], str):
            errors.append(f"字段类型不匹配：{key} 期望字符串，实际是{_type_name(card[key])}")
    for key in CORE_LIST:
        if key in card and card[key] is not None and not isinstance(card[key], list):
            errors.append(f"字段类型不匹配：{key} 期望数组，实际是{_type_name(card[key])}")
    cf = card.get("custom_fields")
    if isinstance(cf, list):
        for i, f in enumerate(cf):
            if not isinstance(f, dict) or not isinstance(f.get("label"), str) \
                    or not isinstance(f.get("value"), str):
                errors.append(f'custom_fields[{i}] 结构错误，需要 {{"label": 字符串, "value": 字符串}}')
                break
    cb = card.get("character_book")
    if cb is not None:
        if not isinstance(cb, dict):
            errors.append(f"字段类型不匹配：character_book 期望对象，实际是{_type_name(cb)}")
        else:
            for i, e in enumerate(cb.get("entries") or []):
                if not isinstance(e, dict) or not isinstance(e.get("keys"), list) \
                        or not isinstance(e.get("content"), str):
                    errors.append(f"character_book.entries[{i}] 缺少 keys（数组）或 content（字符串）")
                    break
    return errors


def _raise_if_errors(errors: list[str]) -> None:
    if errors:
        raise ValueError("；".join(errors))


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
    """V3 JSON → 通用 payload。结构不符直接拒绝，不做尽力填充。"""
    if raw.get("spec") != V3_SPEC:
        raise ValueError(f"缺少或不匹配的 spec：{raw.get('spec')!r}，需要 {V3_SPEC!r}")
    if raw.get("spec_version") != V3_SPEC_VERSION:
        raise ValueError(f"spec_version 不匹配：{raw.get('spec_version')!r}，需要 {V3_SPEC_VERSION!r}")
    data = raw.get("data")
    if not isinstance(data, dict):
        raise ValueError("缺少 data 字段（期望对象）")
    # 顶层键类型校验：映射前先查 data，再查映射后的 payload（覆盖 garden 扩展来源）
    errors = validate_card(data, extra_known=V3_OPTIONAL)
    payload = empty_payload()
    for field in V3_FIELDS:
        if field in data:
            payload[field] = data[field]
    ext = data.get("extensions") or {}
    garden = ext.get("garden") or {}
    for key in GARDEN_KEYS:
        if key in garden:
            payload[key] = garden[key]
        elif key in data:
            payload[key] = data[key]
    errors += validate_card(payload, extra_known=set())
    _raise_if_errors(errors)
    extra_garden = {k: v for k, v in garden.items() if k not in GARDEN_KEYS and k != "version"}
    soundsea = ext.get("soundsea") or {"version": "1.0"}
    if isinstance(soundsea, dict):
        soundsea.setdefault("version", "1.0")
        src = soundsea.setdefault("source", {})
        src.setdefault("card_id", source_card_id)
        src.setdefault("revision", source_revision)
    payload["extensions"] = {"garden": extra_garden or {"version": "1.0"}, "soundsea": soundsea}
    v3_extra = {k: data[k] for k in V3_OPTIONAL if k in data}
    if v3_extra:
        # V3 标准可选键（group_only_greetings / assets / 日期等）原样保留，导出时还原
        payload["extensions"]["v3_extra"] = v3_extra
    return payload


def build_v3(payload: dict) -> dict:
    """通用 payload → 完整 V3 JSON。appearance/background 合入 description，
    同时通过 extensions.garden 保留可还原分栏。"""
    data = {k: payload[k] for k in V3_FIELDS if payload.get(k) not in (None, "", [])}
    v3_extra = (payload.get("extensions") or {}).get("v3_extra") or {}
    for k in V3_OPTIONAL:
        if k in v3_extra:
            data[k] = v3_extra[k]
    if "description" not in data:
        parts = [payload.get("appearance", ""), payload.get("background", "")]
        merged = "\n\n".join(p for p in parts if p)
        if merged:
            data["description"] = merged
    garden = {"version": "1.0"}
    extra = (payload.get("extensions") or {}).get("garden") or {}
    for key in GARDEN_KEYS:
        value = payload.get(key, extra.get(key))
        if value not in (None, "", []):
            garden[key] = value
    garden.update({k: v for k, v in extra.items() if k != "version" and k not in GARDEN_KEYS})
    data["extensions"] = {
        "garden": garden,
        "soundsea": (payload.get("extensions") or {}).get("soundsea") or {"version": "1.0"},
    }
    return {"spec": V3_SPEC, "spec_version": V3_SPEC_VERSION, "data": data}


# ---------------------------------------------------------------- 框架 JSON

RELATION_RULE = (
    "【关系写法】friendship_response 写亲密好友行为反应。儿童角色写友情、闺蜜、家人与成长互动，"
    "恋爱栏留空。青少年可单独写好友线，涵盖一起放学、分享耳机、守密、闹别扭与修复。"
    "intimacy_response 写恋爱行为反应，仅当双方都明确表达好感时进入恋爱线。"
    "同一行为可分别写进两栏，按性格与当下关系给出不同回应。"
    "逐行用「行为｜角色反应」，涵盖愿意、迟疑、拒绝和事后修复。"
)

_FRAME_FORMAT_RULE = (
    "【格式硬要求】card 下每个文本字段必须是【一个字符串】："
    "不允许嵌套对象、不允许数组（tags / alternate_greetings / custom_fields 三个数组字段除外）。"
    "某个字段内容较多时，用换行和「小标题：内容」的形式组织在同一个字符串里，"
    "例如 appearance 里可以写「发型：白色长发\\n眼睛：淡红」。"
    "填完后原样返回完整 JSON，不要修改 spec / spec_version。"
)

SAMPLE_RESEARCH_INSTRUCTIONS = """请为角色「{{角色名}}」（出自《{{作品名}}》）搜集资料，并整理成一份可直接写角色卡的资料包。

百科页面只够定位角色，不足以支撑有立体度的角色卡。资料需覆盖四层来源，缺少任何一层时说明原因：
A. 百科与数据库：萌娘百科、百度百科、维基百科（中日英）、Bangumi、AniList、AniDB、AniBase、ANIHK、作品官方角色页。核对姓名与别名、CV、年龄/年级、身高、血型、生日、外貌、身份和官方性格关键词。
B. 评论与解读：Bangumi 长评、豆瓣影评/剧评、知乎、B站专栏、贴吧精品贴、微博/小红书角色分析、日文个人博客与讨论、Reddit、MyAnimeList 讨论。整理喜恶评价、标签、误解、人物对照、高光和转折。
C. 原作与官方资料：漫画/小说原文、公式书、设定集、官方账号、动画分集剧情。查找具体场景、台词与心理独白、行为习惯和关系变化节点。
D. 二手创作：AI 角色站、角色扮演站和同人创作只用于了解常见写法及偏差，其中设定不得作为事实。

交叉核验关键事实，尽可能用两个独立来源印证。数据库与原作/官方冲突时以原作和官方为准，并记录冲突。找不到可靠来源的资料留空或标记「未确认」，不要补看似合理的值。生日等资料要注明来源和不确定性。

每条关键事实和代表性评价都记录来源标题、作者或发布方、平台、链接、日期及其支持的结论。评论用于呈现观众评价，不得写成原作设定；区分较广泛共识与少数观点。不得编造台词、引用、链接、统计或共识。非原作原文的台词须标注「风格示意，非原作原文」。受限内容标注无法访问，不据此下确定结论。

输出资料包，包含基本资料及确认状态、外貌、由具体行为支撑的性格与动机、关键经历、人物关系、经典场景、评价光谱、冲突和未确认项、来源清单。避免只写剧情摘要或形容词。

【字段边界】判断标准是「这一栏里每句话是不是只属于这一栏」。identity 只写身份标签；age 只写年龄或生命阶段；birthday 写生日；appearance 只写看得见的外貌和穿着；background 写经历和成长环境；personality 写有行为依据的稳定倾向；inner_core 写核心信念、驱动力和内在矛盾；highlight_moments 写有出处的代表性场景、角色选择及其意义；speech_style 写语气、语速、口癖和说话示例；description 是整体印象与世界观位置的兜底总述；scenario 只写故事开始时的时间、地点、在场者和刚发生的事；player_relationship 只写角色与 {{user}} 的关系及共同经历；creator_notes 写资料来源、时间线、口径冲突、使用建议和资料空白；custom_fields 只放没有专门字段承载且不与其他栏重复的资料项，例如星座或血型。每项信息只写一次。

最容易越界的四种写法：身份栏写成人物小传；外貌栏混入人气评价或性格；情境栏塞入时间线与自由度说明；关系栏写角色尚未表达的内心变化。写完自查：身份栏删掉所有形容词后还剩什么？外貌栏有没有看不见的东西？说明性文字是不是都进了创作者备注？

将已核实资料填入 card 对应字段，并在 card.creator_notes 中简要列出主要来源、其支持的结论、分歧及资料空白。未知内容留空，不要保留范例说明。"""


def scaffold() -> dict:
    """发给 AI 的空框架。AI 填写 card 下字段后原样返回，导入回来。"""
    return {
        "spec": SPEC,
        "spec_version": SPEC_VERSION,
        "_instructions": (
            "把本文件连同角色资料发给 AI，请它把信息提炼填写到 card 下对应字段；"
            "填不出的字段留空字符串或空数组；自定义字段（custom_fields）按需添加，每项包含 label 和 value。"
            + RELATION_RULE + _FRAME_FORMAT_RULE
        ),
        "card": {k: ("" if k in CORE_TEXT else []) for k in CORE_TEXT + CORE_LIST}
                | {"character_book": None, "life_form": None},
    }


def sample_framework(love_example: dict | None = None) -> dict:
    """带写作引导的框架 JSON：交给别的 agent 填写，填完用「导入卡片 → 框架 JSON」导回。"""
    card = sample_payload()
    card.pop("extensions", None)
    love_card = (love_example or {}).get("card") or {}
    for key in ("friendship_response", "intimacy_response", "custom_fields"):
        if key in love_card:
            card[key] = love_card[key]
    return {
        "spec": SPEC,
        "spec_version": SPEC_VERSION,
        "_instructions": (
            "这是一份带写作引导的角色卡范例。card 下每个字段的当前内容是『这一栏该写什么』的说明和示例，"
            "不是真实资料。请根据用户提供的角色资料，把每个字段改写成该角色的真实内容；"
            "说明里提到的 {{user}} / {{char}} 占位符照常保留。"
            "资料里没有的字段留空字符串或空数组，不要保留说明文字。"
            "顶层 research_instructions 是资料搜集提示，请先执行并保留该字段原文；把来源和依据整理进 card.creator_notes。"
            + RELATION_RULE +
            "tags、alternate_greetings、custom_fields（按需添加，每项 label + value）、"
            "character_book、life_form 同理。"
            + _FRAME_FORMAT_RULE
        ),
        "research_instructions": SAMPLE_RESEARCH_INSTRUCTIONS,
        "card": card,
    }


def parse_framework(raw: dict) -> dict:
    """AI 回填的框架 JSON → 通用 payload。结构不符直接拒绝，不做尽力填充。"""
    if raw.get("spec") != SPEC:
        raise ValueError(f"缺少或不匹配的 spec：{raw.get('spec')!r}，需要 {SPEC!r}")
    if raw.get("spec_version") != SPEC_VERSION:
        raise ValueError(f"spec_version 不匹配：{raw.get('spec_version')!r}，需要 {SPEC_VERSION!r}")
    card = raw.get("card")
    if not isinstance(card, dict):
        raise ValueError("缺少 card 字段（期望对象）")
    _raise_if_errors(validate_card(card))
    payload = empty_payload()
    for key in CORE_TEXT + CORE_LIST + CORE_OBJ[:2]:
        if key in card:
            payload[key] = card[key]
    ext = card.get("extensions") or {}
    payload["extensions"] = {
        **ext,
        "garden": ext.get("garden") or {"version": "1.0"},
        "soundsea": ext.get("soundsea") or {"version": "1.0", "source": {"card_id": "", "revision": ""}},
    }
    return payload


# ---------------------------------------------------------------- 自由 JSON（AI 车卡）

# 顶层键 → 通用字段。AI 自由车卡时键名漂移很常见，这里把常见别名都认下来。
FREEFORM_FIELD_MAP = {
    "name": "name", "名字": "name", "姓名": "name",
    "nickname": "nickname", "昵称": "nickname", "alias": "nickname",
    "species": "species", "种族": "species",
    "gender": "gender", "性别": "gender",
    "age": "age", "年龄": "age",
    "identity": "identity", "身份": "identity",
    "appearance": "appearance", "外貌": "appearance", "外观": "appearance",
    "background": "background", "背景": "background",
    "personality": "personality", "性格": "personality",
    "inner_core": "inner_core", "精神内核": "inner_core",
    "highlight_moments": "highlight_moments", "高光时刻": "highlight_moments",
    "speech": "speech_style", "speech_style": "speech_style",
    "说话方式": "speech_style", "口吻": "speech_style",
    "description": "description", "人设": "description", "简介": "description",
    "scenario": "scenario", "canvas": "scenario", "情境": "scenario", "世界观": "scenario",
    "first_mes": "first_mes", "开场": "first_mes", "开场白": "first_mes",
    "friendship_response": "friendship_response", "亲密好友行为反应": "friendship_response",
    "intimacy_response": "intimacy_response", "恋爱行为反应": "intimacy_response",
    "亲密行为反应": "intimacy_response",
    "behavior": "behavior_response", "behavior_response": "behavior_response",
    "一般行为反应": "behavior_response", "行为习惯": "behavior_response",
    "examples": "mes_example", "mes_example": "mes_example",
    "示例": "mes_example", "示例对话": "mes_example",
    "creator_notes": "creator_notes", "notes": "creator_notes", "备注": "creator_notes",
}
FREEFORM_LIST_MAP = {"tags": "tags", "标签": "tags",
                     "alternate_greetings": "alternate_greetings", "备选开场": "alternate_greetings"}
# 认不得的顶层节 → 自定义字段时的中文标题（没有就用原键名）
FREEFORM_LABELS = {
    "behavior": "行为反应", "refusals": "拒绝与底线", "relations": "关系",
    "secrets": "秘密", "tone": "语气基调", "assets": "素材备注",
    "open_questions": "待定事项", "quirks": "小怪癖", "likes": "喜好",
    "dislikes": "厌恶", "skills": "能力", "items": "随身物品",
}
# 纯粹的文件元信息：不进字段，记到 extensions.soundsea.freeform_meta 留痕
FREEFORM_META_KEYS = {"card_version", "updated", "created", "version", "author"}


def _flatten(value, _depth: int = 0) -> str:
    """嵌套结构 → 可读文本。标量直出；列表逐条；对象逐行「键：值」。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        parts = [p for p in (_flatten(v, _depth + 1) for v in value) if p]
        if all("\n" not in p for p in parts):
            return "\n".join("· " + p for p in parts)
        return "\n\n".join(parts)
    if isinstance(value, dict):
        lines = []
        for k, v in value.items():
            flat = _flatten(v, _depth + 1).strip()
            if not flat:
                continue
            lines.append(f"{k}：\n{flat}" if "\n" in flat else f"{k}：{flat}")
        return "\n".join(lines)
    return str(value)


def parse_freeform(raw: dict) -> dict:
    """自由格式 JSON（AI 车卡）→ 通用 payload。

    认得的键进对应字段（嵌套结构展平成可读文本），认不得的整节进自定义字段，
    元信息进 extensions 留痕——信息不丢，也不需要人工逐张映射。
    """
    if not isinstance(raw, dict):
        raise ValueError("顶层必须是 JSON 对象")
    src = raw.get("card") if isinstance(raw.get("card"), dict) else raw
    payload = empty_payload()
    customs: list[dict] = []
    meta: dict = {}
    # identity 对象里的 name / nickname 先提出来（AI 车卡最常见的结构）
    ident = src.get("identity")
    if isinstance(ident, dict):
        for alias in ("name", "名字", "姓名"):
            if isinstance(ident.get(alias), str) and ident[alias].strip():
                payload["name"] = ident[alias].strip()
                break
        for alias in ("nickname", "昵称", "alias"):
            if isinstance(ident.get(alias), str) and ident[alias].strip():
                payload["nickname"] = ident[alias].strip()
                break
    for key, value in src.items():
        if key in ("spec", "spec_version", "_instructions", "card"):
            continue
        if key in FREEFORM_META_KEYS:
            meta[key] = value
            continue
        if key in FREEFORM_LIST_MAP:
            field = FREEFORM_LIST_MAP[key]
            if isinstance(value, list):
                payload[field] = [str(v) for v in value if str(v).strip()]
            continue
        field = FREEFORM_FIELD_MAP.get(key)
        if field == "identity" and isinstance(value, dict):
            # 名字/昵称已单独提取，展平时不再重复出现
            value = {k: v for k, v in value.items()
                     if k not in ("name", "名字", "姓名", "nickname", "昵称", "alias")}
        if field in ("name", "nickname"):
            if isinstance(value, str) and value.strip():
                payload[field] = value.strip()
            continue
        text = _flatten(value).strip()
        if not text:
            continue
        if field:
            payload[field] = f"{payload[field]}\n{text}" if payload[field] else text
        else:
            customs.append({"label": FREEFORM_LABELS.get(key, key), "value": text})
    payload["custom_fields"] = customs
    if meta:
        payload["extensions"]["soundsea"] = {"version": "1.0", "freeform_meta": meta}
    _raise_if_errors(validate_card(
        payload, extra_known=None,
        require_name=True))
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
        ("精神内核", payload.get("inner_core")),
        ("高光时刻", payload.get("highlight_moments")),
        ("说话方式", payload.get("speech_style")),
        ("情境", payload.get("scenario")),
        ("开场", payload.get("first_mes")),
        ("示例对话", payload.get("mes_example")),
        ("与玩家初始关系", payload.get("player_relationship")),
        ("亲密好友行为反应", payload.get("friendship_response")),
        ("恋爱行为反应", payload.get("intimacy_response")),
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
