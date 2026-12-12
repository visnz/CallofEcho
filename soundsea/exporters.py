"""单卡导出格式注册表：同一份 payload 适配到站外各种人设卡格式。

目前只有 v3（= SillyTavern，字段同构，复用同一份输出）和 garden_module
（模组打包，走 modules.build_export，不在这里）是真正实现的。
simple_chat 和 coc7 还没遇到真实场景，先占位占住接口形状。
"""
from __future__ import annotations

from . import v3 as v3_mod


def export_v3(payload: dict) -> dict:
    """标准 V3 角色卡（SillyTavern 等支持 V3 的前端可直接导入）。"""
    return v3_mod.build_v3(payload)


def export_sillytavern(payload: dict) -> dict:
    """SillyTavern：字段与 V3 同构，直接复用 export_v3。"""
    return export_v3(payload)


def export_simple_chat(payload: dict) -> dict:
    """简单 AI 聊天人设卡：还没遇到真实场景，先留接口。"""
    raise NotImplementedError("simple_chat 导出尚未实现")


def export_coc7(payload: dict) -> dict:
    """COC7 版人设卡：还没遇到真实场景，先留接口。"""
    raise NotImplementedError("coc7 导出尚未实现")


EXPORTERS = {
    "v3": {"label": "V3 JSON", "fn": export_v3, "implemented": True,
           "desc": "标准 V3 角色卡，可直接导入 SillyTavern 等支持 V3 的前端。"},
    "sillytavern": {"label": "SillyTavern", "fn": export_sillytavern, "implemented": True,
                     "desc": "与 V3 同构，SillyTavern 可直接导入。"},
    "simple_chat": {"label": "简单聊天人设卡", "fn": export_simple_chat, "implemented": False,
                     "desc": "面向轻量 AI 聊天应用的人设卡，接口占位，待真实场景再实现。"},
    "coc7": {"label": "COC7 人设卡", "fn": export_coc7, "implemented": False,
             "desc": "克苏鲁的呼唤 7 版人设卡，接口占位，待真实场景再实现。"},
}


def list_exporters() -> list[dict]:
    return [{"format": key, **meta} for key, meta in EXPORTERS.items()]


def export(format: str, payload: dict) -> dict:
    if format not in EXPORTERS:
        raise ValueError(f"未知导出格式: {format!r}")
    return EXPORTERS[format]["fn"](payload)
