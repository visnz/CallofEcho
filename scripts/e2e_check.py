"""端到端验证脚本：V3 导入 → 幂等确认 → 导出三种格式。"""
import json
import re
import sys
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:7100"
c = httpx.Client(follow_redirects=False)

# 1. 上传示例 V3 卡，拿预览页和确认令牌
sample_path = Path(__file__).resolve().parents[1] / "examples" / "character_card_v3.json"
with sample_path.open("rb") as f:
    r = c.post(f"{BASE}/import/card", data={"kind": "v3"},
               files={"file": ("character_card_v3.json", f, "application/json")})
assert r.status_code == 200, r.text[:300]
m = re.search(r'name="token" value="([0-9a-f]+)"', r.text)
assert m, "预览页未找到 token"
token = m.group(1)
print("1. V3 预览 OK, token =", token)

# 2. 确认导入
r = c.post(f"{BASE}/import/card/confirm", data={"token": token})
assert r.status_code == 303, r.status_code
card_url = r.headers["location"]
card_id = card_url.split("/")[-1]
print("2. 确认导入 OK ->", card_id)

# 3. 重复确认（模拟网络重试）应返回同一卡片
r2 = c.post(f"{BASE}/import/card/confirm", data={"token": token})
assert r2.status_code == 303 and r2.headers["location"] == card_url, "幂等失败"
print("3. 重复确认幂等 OK（未重复建卡）")

# 4. 详情页包含关键字段
r = c.get(f"{BASE}{card_url}")
# 注：卡内容本身含「親密行為反應」（繁体），不再断言其不存在
assert r.status_code == 200 and "鎧塚霙" in r.text
assert "intimacy" in r.text or "亲密行为反应" in r.text
print("4. 卡片详情 OK")

# 5. 三种导出
j = c.get(f"{BASE}/cards/{card_id}/export.json")
v3 = j.json()
assert v3["spec"] == "chara_card_v3" and v3["data"]["name"] == "鎧塚霙"
assert v3["data"]["extensions"]["soundsea"]["source"]["card_id"]
print("5a. JSON 导出 OK，soundsea.source =", v3["data"]["extensions"]["soundsea"]["source"])

md = c.get(f"{BASE}/cards/{card_id}/export.md")
text = md.text
assert "spec: chara_card_v3" in text and "```json" in text
block = text.split("```json")[1].split("```")[0]
assert json.loads(block) == v3, "md 内嵌 JSON 与 character.json 不一致"
print("5b. Markdown 导出 OK，内嵌 JSON 与 V3 导出逐字段一致")

zp = c.get(f"{BASE}/cards/{card_id}/export.zip")
assert zp.status_code == 200 and len(zp.content) > 200
import io, zipfile
zf = zipfile.ZipFile(io.BytesIO(zp.content))
names = zf.namelist()
assert "character.json" in names and "character.md" in names and "manifest.json" in names
assert json.loads(zf.read("character.json")) == v3
print("5c. ZIP 导出 OK ->", names)

# 6. 图谱未配置口令时页面正常降级渲染（不打横幅、不报错）
r = c.get(f"{BASE}/cards")
assert r.status_code == 200 and "人设卡" in r.text
print("6. 图谱未启用页面降级 OK")

print("ALL PASS", file=sys.stderr)
