"""Card group imports, relationship fields, and redacted publication."""
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
import sys
from tempfile import gettempdir
from uuid import uuid4

from fastapi.testclient import TestClient

from soundsea import cards, db, modules, v3
from soundsea.app import create_app
from soundsea.config import Settings

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://127.0.0.1:7190"


def preview(client, group):
    return client.post("/import/card", files={"file": ("group.json", json.dumps(group, ensure_ascii=False).encode())})


def confirm(client, page, choice):
    token = re.search(r'name="token" value="([0-9a-f]+)"', page.text)[1]
    return client.post("/import/card/confirm", data={"token": token, "group_choice_0": choice})


def check(root):
    settings = Settings(root / "local", root / "assets", root / "cache")
    db.init_db(settings.db_path)
    with TestClient(create_app(settings), follow_redirects=False) as client:
        group = client.get("/cards/group-sample.json").json()
        group["main"]["card"]["description"] = "完整稿独有的秘密"
        group["main"]["card"]["intimacy_response"] = "旧卡的整段原文\n第二行"
        group["versions"][0]["card"]["card"]["description"] = "仅供公开的脱敏正文"
        group["versions"].append({"name": "精简版", "parent": "脱敏版", "card": {"name": "林小例"}})
        group["main"]["card"]["extensions"] = {"garden_module": {"template_extra": {"values": ["诚实"]}}}
        page = preview(client, group)
        assert "新建主卡" in page.text and "脱敏版" in page.text
        saved = confirm(client, page, "new")
        assert saved.status_code == 303
        main_id = saved.headers["location"].split("?")[0].rsplit("/", 1)[-1]
        with closing(db.connect(settings.db_path)) as conn:
            assert [x["card_id"] for x in cards.list_cards(conn, q="林小例")] == [main_id]
            family = cards.list_card_versions(conn, main_id)
            assert [row["version_name"] for row in family] == ["总卡", "脱敏版", "精简版"]
            redacted_id = family[1]["card_id"]
            assert family[2]["parent_card_id"] == redacted_id
        assert "脱敏版" in client.get(f"/cards/{main_id}").text
        assert "完整稿独有的秘密" not in client.get(f"/cards/{redacted_id}").text

        repeat = preview(client, group)
        assert "已导入，跳过" in repeat.text
        assert confirm(client, repeat, "new").status_code == 303
        with closing(db.connect(settings.db_path)) as conn:
            assert cards.list_card_versions(conn, main_id) == family
        exported = client.get(f"/cards/{redacted_id}/export-group.json").json()
        assert exported["versions"][1]["parent"] == "脱敏版"
        assert exported["main"]["card"]["extensions"]["garden_module"]["template_extra"]["values"] == ["诚实"]
        assert "已导入，跳过" in preview(client, exported).text

        invalid = deepcopy(group)
        invalid["versions"][1]["card"] = {"spec": v3.SPEC, "spec_version": v3.SPEC_VERSION,
                                          "card": {"name": "林小例", "friendship_response": []}}
        assert preview(client, invalid).status_code == 303
        with closing(db.connect(settings.db_path)) as conn:
            untouched = cards.create_card(conn, "同名角色", {"name": "同名角色", "description": "另一张主卡"})
            target = cards.create_card(conn, "同名角色", {"name": "同名角色", "description": "原主卡", "age": 17})
        attach = deepcopy(group)
        attach["main"]["card"]["name"] = "同名角色"
        attach_page = preview(client, attach)
        assert "同名候选" in attach_page.text and "挂到现有主卡" in attach_page.text
        assert f'value="attach:{untouched}"' in attach_page.text and f'value="attach:{target}"' in attach_page.text
        assert '<option value="skip" selected>' in attach_page.text
        assert confirm(client, attach_page, f"attach:{target}").status_code == 303
        with closing(db.connect(settings.db_path)) as conn:
            assert len(cards.list_card_versions(conn, untouched)) == 1
            attached = cards.list_card_versions(conn, target)
            assert [row["version_name"] for row in attached] == ["总卡", "完整卡", "脱敏版", "精简版"]
            assert cards.get_card(conn, target)["payload"]["description"] == "原主卡"
        old_age = client.get(f"/cards/{target}/export-group.json").json()
        assert old_age["main"]["card"]["age"] == "17"
        assert preview(client, old_age).status_code == 200

        conflict = deepcopy(attach)
        conflict["versions"].insert(0, {"name": "待回滚的版本", "card": {"name": "同名角色"}})
        conflict["versions"][1]["card"]["card"]["description"] = "冲突内容"
        failed = confirm(client, preview(client, conflict), f"attach:{target}")
        assert failed.status_code == 409 and "目标已有不同内容" in failed.text
        with closing(db.connect(settings.db_path)) as conn:
            assert cards.list_card_versions(conn, target) == attached

        friendship = "分享耳机｜递出一边"
        unchanged = group["main"]["card"]["intimacy_response"]
        updated = client.post(f"/cards/{main_id}/edit", data={"name": "林小例", "description": "完整稿独有的秘密",
                              "friendship_response__k": "分享耳机", "friendship_response__v": "递出一边",
                              "intimacy_response__k": "", "intimacy_response__v": unchanged})
        assert updated.status_code == 303
        detail = client.get(f"/cards/{main_id}").text
        assert "亲密好友行为反应" in detail and "恋爱行为反应" in detail
        v3_export = client.get(f"/cards/{main_id}/export.json").json()
        parsed = v3.parse_v3(v3_export, "", "")
        assert parsed["friendship_response"] == friendship and parsed["intimacy_response"] == unchanged
        garden = modules.payload_to_garden_template(parsed, main_id)
        assert modules.garden_card_to_payload(garden)["friendship_response"] == friendship
        assert modules.garden_card_to_payload(garden)["intimacy_response"] == unchanged
        assert v3.parse_freeform({"name": "林小例", "亲密好友行为反应": friendship})["friendship_response"] == friendship

    fresh = Settings(root / "fresh", root / "fresh-assets", root / "fresh-cache")
    db.init_db(fresh.db_path)
    with TestClient(create_app(fresh), follow_redirects=False) as client:
        imported = confirm(client, preview(client, exported), "new")
        assert imported.status_code == 303
        reroot = imported.headers["location"].split("?")[0]
        assert client.get(f"{reroot}/export-group.json").json() == exported

    sys.path.insert(0, str(ROOT / "private-edition"))
    from serve import initialize, make_app, password_hash

    initialize(settings, "init", "cloud")
    salt, password = uuid4().bytes, "synthetic-card-group-password"
    config = {"SOUNDSEA_ORIGIN": ORIGIN, "SOUNDSEA_SHOWCASE": "1", "SOUNDSEA_SESSION_KEY": "k" * 40,
              "SOUNDSEA_PASSWORD_HASH": salt.hex() + "$" + password_hash(password, salt)}
    app = make_app(settings, config)
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as visitor, \
            closing(TestClient(app, base_url=ORIGIN, follow_redirects=False)) as owner:
        assert visitor.get(f"/cards/{main_id}/export-group.json").status_code == 401
        for card_id in (main_id, redacted_id):
            assert visitor.get(f"/showcase/cards/{card_id}").status_code == 404
        assert owner.post("/login", data={"user": "owner", "password": password},
                          headers={"Origin": ORIGIN}).status_code == 303
        headers = {"Origin": ORIGIN, "X-SoundSea-Epoch": "0"}
        data = {"action": "preview", "card_id": redacted_id}
        approved = owner.post("/showcase/manage", data=data, headers=headers)
        assert "仅供公开的脱敏正文" in approved.text and "完整稿独有的秘密" not in approved.text
        approval = re.search(r'name="approval" value="([0-9a-f]+)"', approved.text)[1]
        assert owner.post("/showcase/manage", data=dict(data, action="publish", approval=approval),
                          headers=headers).status_code == 303
        public = visitor.get(f"/showcase/cards/{redacted_id}")
        assert public.status_code == 200 and "仅供公开的脱敏正文" in public.text
        assert "完整稿独有的秘密" not in public.text
        assert visitor.get(f"/showcase/cards/{main_id}").status_code == 404


if __name__ == "__main__":
    parent = Path(gettempdir()).resolve()
    temporary = parent / ("soundsea-card-groups-" + uuid4().hex)
    temporary.mkdir()
    try:
        check(temporary)
        print("Card group checks passed: preview, round-trip, rollback, relationships, and redacted publication")
    finally:
        if temporary.resolve().parent == parent:
            shutil.rmtree(temporary)
