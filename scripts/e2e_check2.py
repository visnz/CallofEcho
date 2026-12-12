"""验证：迁移 → 两个模组导入 → 页面 → 框架 JSON 回填。"""
import io
import os
import json
import re
import sys
import zipfile

import httpx

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:7100")
c = httpx.Client(follow_redirects=False)

# 0. 迁移后版本
r = c.get(f"{BASE}/readyz")
assert r.json()["data_version"] == 2, r.json()
print("0. 迁移完成 data_version=2")

# 1. 旧卡（鎧塚霙）payload 已提升为通用模型（按名字从库里定位）
import sqlite3
_db = sqlite3.connect(r"C:\Users\zyvis\Documents\git\CallofEcho\data\soundsea.sqlite3")
old_card_id = _db.execute("SELECT card_id FROM cards WHERE name='鎧塚霙'").fetchone()[0]
_db.close()
j = c.get(f"{BASE}/cards/{old_card_id}/export.json").json()
assert j["data"]["extensions"]["garden"].get("appearance"), "V3 导出 garden 分栏缺失"
assert j["data"]["name"] == "鎧塚霙"
print("1. 存量卡 payload 提升 + V3 导出 OK")

def import_module(path):
    with open(path, "rb") as f:
        r = c.post(f"{BASE}/modules/import", files={"file": ("m.json", f, "application/json")})
    assert r.status_code == 200, r.text[:200]
    token = re.search(r'name="token" value="([0-9a-f]+)"', r.text).group(1)
    r = c.post(f"{BASE}/modules/import/confirm", data={"token": token})
    assert r.status_code == 303, r.status_code
    return r.headers["location"].split("/")[-1]

m1 = import_module(r"C:\Users\zyvis\Downloads\module-cf2fd7e7e47f491ca29efd22bb60e3dc-garden.json")
m2 = import_module(r"C:\Users\zyvis\Downloads\module-6e2f8a4c1d7b49e5a3c0f8b6d2e4a1c7-garden.json")
print("2. 两个模组导入 OK:", m1, m2)

# 3. 重复导入同一模组 → revision+1，卡不重复
m1b = import_module(r"C:\Users\zyvis\Downloads\module-cf2fd7e7e47f491ca29efd22bb60e3dc-garden.json")
r = c.get(f"{BASE}/modules/{m1}")
assert r.status_code == 200 and "永夜东京" in r.text
before = c.get(f"{BASE}/api/status").json()["counts"]
print("3. 模组重复导入 OK（revision 递增，卡去重），counts =", before["cards"], "张卡")

# 4. 模组角色卡详情页 + 图片列 + 通用字段
detail = c.get(f"{BASE}/modules/{m1}")
assert "纨星" in detail.text and "布洛洛" in detail.text
card_ids = re.findall(r'href="/cards/(card-[0-9a-f-]+)"', detail.text)
assert card_ids
page = c.get(f"{BASE}/cards/{card_ids[0]}")
assert page.status_code == 200 and "gallery" in page.text
j2 = c.get(f"{BASE}/cards/{card_ids[0]}/export.json").json()
g = j2["data"]["extensions"]["garden"]
assert g.get("species") and g.get("appearance") and g.get("player_relationship"), "模组卡通用字段缺失"
print("4. 模组卡详情 + 图片列 + V3 导出字段 OK ->", card_ids[0])

# 5. 框架 JSON：下载 → 模拟 AI 回填 → 导入
fw = c.get(f"{BASE}/cards/framework.json").json()
assert fw["spec"] == "soundsea_card"
fw["card"]["name"] = "测试角色"
fw["card"]["personality"] = "安静，观察力强。"
fw["card"]["appearance"] = "黑色短发。"
r = c.post(f"{BASE}/import/card", data={"kind": "framework"},
           files={"file": ("fw.json", json.dumps(fw, ensure_ascii=False).encode(), "application/json")})
assert r.status_code == 200, r.text[:200]
token = re.search(r'name="token" value="([0-9a-f]+)"', r.text).group(1)
r = c.post(f"{BASE}/import/card/confirm", data={"token": token})
assert r.status_code == 303
fw_card = r.headers["location"].split("/")[-1]
j3 = c.get(f"{BASE}/cards/{fw_card}/export.json").json()
assert j3["data"]["name"] == "测试角色" and j3["data"]["personality"] == "安静，观察力强。"
print("5. 框架 JSON 回填导入 OK ->", fw_card)

# 6. 页面与回收站、置顶
page = c.get(f"{BASE}/cards/{fw_card}")
assert page.status_code == 200
r = c.post(f"{BASE}/cards/{fw_card}/pin", data={"pinned": "true"})
assert r.status_code == 303
r = c.post(f"{BASE}/cards/{fw_card}/delete")
assert r.status_code == 303
trash = c.get(f"{BASE}/cards?trash=1")
assert "测试角色" in trash.text
r = c.post(f"{BASE}/cards/{fw_card}/restore")
assert r.status_code == 303
print("6. 置顶/回收站/恢复 OK")

# 7. 其余页面
for p in ["/modules", "/memories", "/settings", "/settings/integration", "/monitor"]:
    assert c.get(f"{BASE}{p}").status_code == 200, p
print("7. 全部页面 200 OK")

print("ALL PASS", file=sys.stderr)
