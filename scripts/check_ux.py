"""Run with python -m scripts.check_ux. Never connects to the live app."""
import io
import json
import re
from pathlib import Path
from tempfile import gettempdir
from uuid import uuid4
import shutil

from fastapi.testclient import TestClient
from PIL import Image

from soundsea import cards, db, modules, v3
from soundsea.app import create_app
from soundsea.config import Settings


def check(root: Path):
    migration_settings = Settings(root / "migration", root / "migration-assets", root / "migration-cache")
    migration_settings.data_dir.mkdir(parents=True)
    db.init_db(migration_settings.db_path)
    migration_conn = db.connect(migration_settings.db_path)
    try:
        migration_conn.execute("DROP TRIGGER sync_card_version_active")
        migration_conn.execute("DROP TABLE card_versions")
        migration_conn.execute("ALTER TABLE cards DROP COLUMN family_deleted")
        migration_conn.execute("ALTER TABLE appearance_details DROP COLUMN rating")
        migration_conn.execute("UPDATE meta SET value='9' WHERE key='data_version'")
        migration_conn.execute(
            "INSERT INTO cards(card_id,name,nickname,source_type,current_revision,created_at,updated_at)"
            " VALUES ('legacy-card','旧卡','旧卡','manual',1,'2026-01-01','2026-01-01')"
        )
        migration_conn.execute(
            "INSERT INTO card_revisions(card_id,revision,payload_json,created_at,change_note)"
            " VALUES ('legacy-card',1,'{}','2026-01-01','旧卡')"
        )
        migration_conn.commit()
        db.migrate(migration_conn)
        migrated = cards.get_card_version_info(migration_conn, "legacy-card")
        assert migrated["root_card_id"] == "legacy-card"
        assert migrated["version_name"] == "总卡"
        assert migration_conn.execute("SELECT rating FROM appearance_details").description
        assert not migration_conn.execute("PRAGMA foreign_key_check").fetchall()
    finally:
        migration_conn.close()

    settings = Settings(root, root / "assets", root / "cache")
    settings.assets_dir.mkdir()
    db.init_db(settings.db_path)
    stream = io.BytesIO()
    Image.new("RGB", (8, 8), "skyblue").save(stream, "PNG")
    image = ("test.png", stream.getvalue(), "image/png")
    with TestClient(create_app(settings)) as client:
        client.get("/modules").raise_for_status()
        conn = db.connect(settings.db_path)
        try:
            mid = modules.clone_module(conn, settings.assets_dir, modules.SAMPLE_MODULE_ID)
            count = conn.execute("SELECT count(*) FROM cards").fetchone()[0]
        finally:
            conn.close()
        base = f"/modules/{mid}/assets/"
        result = client.post(base + "custom/upload", data={"title": "背景图"}, files={"file": image})
        assert result.url.params["toast_kind"] == "ok"
        assert client.get(base + "custom:背景图").content == image[1]
        duplicate = client.post(base + "custom/upload", data={"title": "背景图"}, files={"file": image})
        assert duplicate.url.params["toast_kind"] == "error"

        sample = client.get("/appearance/sample.json").json()
        assert sample["spec"] == "soundsea_appearance" and sample["_instructions"]
        meta = {"title": "蓝裙", "tags": ["专属标签"], "asset_id": "external",
                "views": ["front", "left", "back", "top"], "observed": {"dress": ["blue"]},
                "generation_prompt": "opaque blue", "details": {"count": 2, "shoes": False}}
        headers = {"Accept": "application/json"}
        client.post("/appearance/upload", data={"metadata": json.dumps(meta), "is_private": "1"},
                    files=[("file", image), ("sources", image)], headers=headers).raise_for_status()
        assert "专属标签" not in client.get("/appearance").text
        listing = client.get("/appearance?include_private=1&q=opaque").text
        aid = re.search('data-appearance-item="([^"]+)"', listing)[1]
        assert aid != "external" and "专属标签" in listing
        url = f"/appearance/{aid}"
        exported = client.get(url + "/export.json").json()
        assert all(exported[k] == v for k, v in meta.items())
        assert exported["category"] == "clothing" and exported["media_type"] == "four_view"
        assert "is_private" not in exported
        assert client.post(url + "/edit", data={"metadata": '{"title":"oops'},
                           headers=headers).status_code == 400
        assert client.get(url + "/export.json").json() == exported
        client.post(url + "/edit", data={"metadata": '{"title":"新名称"}', "is_private": "1"},
                    headers=headers).raise_for_status()
        assert client.get(url + "/export.json").json() == dict(exported, title="新名称")
        client.post(url + "/edit", data={"title": "手工调整"}, headers=headers).raise_for_status()
        assert client.get(url + "/export.json").json()["details"] == meta["details"]
        assert "手工调整" in client.get("/appearance").text
        assert f'data-appearance-item="{aid}"' in client.get("/appearance?rating=0").text
        client.post(url + "/edit", data={"title": "手工调整", "rating": "5"}, headers=headers).raise_for_status()
        assert f'data-appearance-item="{aid}"' in client.get("/appearance?rating=5").text
        assert f'data-appearance-item="{aid}"' not in client.get("/appearance?rating=0").text
        response = client.post(url + "/edit", data={"title": "手工调整", "rating": "6"}, headers=headers)
        assert response.status_code == 400
        client.post(url + "/edit", data={"metadata": '{"title":"再次调整"}'}, headers=headers).raise_for_status()
        assert f'data-appearance-item="{aid}"' in client.get("/appearance?rating=5").text
        resume = client.get("/appearance", params={"rating": 0, "preview_asset": aid})
        assert f'class="appearance-item appearance-preview-only" data-appearance-item="{aid}"' in resume.text
        assert client.get("/appearance?rating=6").status_code == 422

        tag_test_ids = []
        for name, tags, private in (
            ("标签测试甲", ["缎带", "蝴蝶结"], "0"),
            ("标签测试乙", ["丝带", "蝴蝶结"], "0"),
            ("标签测试丙", ["丝带", "缎带"], "0"),
            ("标签测试私密", ["专属标签", "缎带"], "1"),
        ):
            result = client.post("/appearance/upload", headers=headers, files={"file": image},
                                 data={"metadata": json.dumps({"title": name, "tags": tags}),
                                       "is_private": private})
            result.raise_for_status()
            html = client.get("/appearance", params={"q": name, "include_private": 1}).text
            tag_test_ids.append(re.search('data-appearance-item="([^"]+)"', html)[1])
        first, second, third, private = tag_test_ids
        filters = [("q", "标签测试"), ("tag", "缎带"), ("tag", "丝带")]
        union_page = client.get("/appearance", params=filters)
        intersection_page = client.get("/appearance", params=filters + [("tag_match", "all")])
        assert all(f'data-appearance-item="{cid}"' in union_page.text for cid in (first, second, third))
        assert f'data-appearance-item="{third}"' in intersection_page.text
        assert all(f'data-appearance-item="{cid}"' not in intersection_page.text for cid in (first, second, private))
        assert '<details class="appearance-card-tags">' in union_page.text
        merged = client.post("/appearance/tags/merge", data={
            "source_tags": ["缎带", "丝带"], "target_tag": "缎带", "tag": ["缎带", "丝带"],
            "tag_match": "all", "q": "标签测试",
        })
        assert merged.url.params.get_list("tag") == ["缎带"]
        assert merged.url.params["q"] == "标签测试" and merged.url.params["toast_kind"] == "ok"
        assert "丝带" not in merged.text
        for item_id, expected in zip((first, second, third), ({"缎带", "蝴蝶结"}, {"缎带", "蝴蝶结"}, {"缎带"})):
            item_tags = client.get(f"/appearance/{item_id}/export.json").json()["tags"]
            assert len(item_tags) == len(expected) and set(item_tags) == expected
        private_url = f"/appearance/{private}/export.json"
        assert set(client.get(private_url).json()["tags"]) == {"专属标签", "缎带"}
        assert f'data-appearance-item="{private}"' not in client.get(
            "/appearance", params={"preview_asset": private},
        ).text
        merged_private = client.post("/appearance/tags/merge", data={
            "source_tags": ["缎带", "蝴蝶结"], "target_tag": "礼服装饰", "include_private": "1",
        })
        assert merged_private.url.params["toast_kind"] == "ok"
        assert set(client.get(private_url).json()["tags"]) == {"专属标签", "礼服装饰"}

        files = [("file", ("one.json", b'{"name":"one"}')), ("file", ("bad.json", b"!")),
                 ("file", ("two.json", b'{"name":"two"}'))]
        preview = client.post("/import/card", files=files)
        assert "2 / 3" in preview.text
        token = re.search('name="token" value="([^"]+)"', preview.text)[1]
        for _ in range(2):
            client.post("/import/card/confirm", data={"token": token}).raise_for_status()
        conn = db.connect(settings.db_path)
        try:
            assert conn.execute("SELECT count(*) FROM cards").fetchone()[0] == count + 2
        finally:
            conn.close()

        conn = db.connect(settings.db_path)
        try:
            root_card_id = cards.create_card(
                conn, "桃香", {"name": "桃香", "nickname": "桃香"},
            )
            avatar_id = cards.save_asset(
                conn, settings.assets_dir, root_card_id, image[1], image[2], kind="avatar",
            )
            cards.add_entry(
                conn, root_card_id, "text", "设定附件", content_text="总卡中的词条正文",
            )
        finally:
            conn.close()

        custom_fields = [{"label": f"附加设定 {i}", "value": f"内容 {i}"} for i in range(1, 21)]
        profile = {"inner_core": "把选择权留给对方", "highlight_moments": "深夜替朋友守住车站"}
        edit_page = client.get(f"/cards/{root_card_id}?edit=1").text
        assert all(f'name="{key}"' in edit_page for key in profile)
        framework = v3.scaffold()
        assert all(framework["card"][key] == "" for key in profile)
        sample = client.get("/cards/sample.json").json()["card"]
        assert all(sample[key] for key in profile)
        framework["card"].update(name="桃香", custom_fields=custom_fields, **profile)
        assert v3.parse_framework(framework)["custom_fields"] == custom_fields
        assert all(v3.parse_framework(framework)[key] == value for key, value in profile.items())
        freeform = v3.parse_freeform({
            "name": "桃香", "精神内核": profile["inner_core"], "高光时刻": profile["highlight_moments"],
        })
        assert all(freeform[key] == value for key, value in profile.items())
        preview = client.post("/import/card", files={
            "file": ("profile.json", json.dumps(framework).encode("utf-8"), "application/json"),
        })
        assert all(value in preview.text for value in profile.values())
        assert v3.parse_freeform({
            "name": "桃香", **{item["label"]: item["value"] for item in custom_fields},
        })["custom_fields"] == custom_fields
        result = client.post(f"/cards/{root_card_id}/edit", data={
            "name": "桃香", "nickname": "桃香", "custom_fields_json": json.dumps(custom_fields), **profile,
        })
        assert "附加设定 20" in result.text
        assert all(value in result.text for value in profile.values())
        v3_export = client.get(f"/cards/{root_card_id}/export.json").json()
        restored = v3.parse_v3(v3_export, "", "")
        assert all(restored[key] == value for key, value in profile.items())
        markdown = client.get(f"/cards/{root_card_id}/export.md").text
        assert "## 精神内核" in markdown and "## 高光时刻" in markdown
        conn = db.connect(settings.db_path)
        try:
            assert cards.get_card(conn, root_card_id)["payload"]["custom_fields"] == custom_fields
        finally:
            conn.close()

        root_page = client.get(f"/cards/{root_card_id}")
        assert "总卡" in root_page.text
        version_response = client.post(
            f"/cards/{root_card_id}/versions", data={"version_name": "剧情脱敏卡"},
        )
        version_id = version_response.url.path.split("/")[2]
        assert "/cards/" in version_response.url.path and "edit=1" in str(version_response.url)
        duplicate = client.post(
            f"/cards/{root_card_id}/versions", data={"version_name": "剧情脱敏卡"},
        )
        assert duplicate.url.params.get("toast_kind") == "error"

        conn = db.connect(settings.db_path)
        try:
            version = cards.get_card_any(conn, version_id)
            assert version["root_card_id"] == root_card_id
            assert version["version_name"] == "剧情脱敏卡"
            assert version["parent_card_id"] == root_card_id
            assert version["name"] == "桃香"
            assert cards.list_gallery(conn, version_id)["avatar"]["asset_id"] != avatar_id
            copied_entries = cards.list_entries(conn, version_id)
            assert len(copied_entries) == 1
            assert copied_entries[0]["content_text"] == "总卡中的词条正文"
            first_revision = conn.execute(
                "SELECT entry_ids FROM card_revisions WHERE card_id=? AND revision=1",
                (version_id,),
            ).fetchone()
            assert json.loads(first_revision["entry_ids"]) == [copied_entries[0]["entry_id"]]
            assert cards.list_card_versions(conn, version_id)[-1]["card_id"] == version_id
            assert [row["card_id"] for row in cards.list_cards(conn, q="剧情脱敏卡")] == [root_card_id]
            assert len([c for c in cards.list_cards(conn) if c["root_card_id"] == root_card_id]) == 1
            assert len([c for c in cards.list_cards(conn, include_versions=True)
                        if c["root_card_id"] == root_card_id]) == 2
            cards.update_card(
                conn, version_id,
                {"name": "桃香·脱敏", "nickname": "桃香"},
                "桃香·脱敏", "桃香",
            )
            assert cards.get_card_any(conn, root_card_id)["name"] == "桃香"
            fork_id = cards.clone_card(
                conn, settings.assets_dir, version_id, version_name="失恋后一周",
            )
            fork = cards.get_card_any(conn, fork_id)
            assert fork["parent_card_id"] == version_id
            assert fork["payload"]["name"] == "桃香·脱敏"
        finally:
            conn.close()

        family_tabs = client.get(f"/cards/{version_id}").text
        assert "剧情脱敏卡" in family_tabs and "失恋后一周" in family_tabs
        root_page = client.get(f"/cards/{root_card_id}").text
        for page in (root_page, family_tabs):
            assert 'aria-label="回收分卡：失恋后一周"' in page
            assert 'aria-label="回收分卡：总卡"' not in page
        assert client.post(f"/cards/{root_card_id}/delete",
                           data={"version_only": "true"}).status_code == 400
        trash_version = client.post(f"/cards/{fork_id}/delete",
                                    data={"version_only": "true"}, follow_redirects=False)
        assert trash_version.status_code == 303
        assert trash_version.headers["location"].startswith(f"/cards/{root_card_id}?")
        assert 'aria-label="回收分卡：失恋后一周"' not in client.get(f"/cards/{root_card_id}").text
        conn = db.connect(settings.db_path)
        try:
            assert cards.get_card_any(conn, fork_id)["deleted_at"]
            assert cards.get_card_any(conn, root_card_id)["deleted_at"] is None
            assert cards.get_card_any(conn, version_id)["deleted_at"] is None
            cards.soft_delete(conn, root_card_id)
            assert cards.get_card_any(conn, root_card_id)["deleted_at"]
            cards.restore_card(conn, root_card_id)
            assert cards.get_card_any(conn, root_card_id)["deleted_at"] is None
            assert cards.get_card_any(conn, version_id)["deleted_at"] is None
            assert cards.get_card_any(conn, fork_id)["deleted_at"] is not None
            cards.soft_delete(conn, root_card_id)
            cards.restore_card(conn, version_id)
            assert cards.get_card_any(conn, root_card_id)["deleted_at"] is None
            assert cards.get_card_any(conn, version_id)["deleted_at"] is None
            assert cards.get_card_any(conn, fork_id)["deleted_at"] is not None
        finally:
            conn.close()

        with db.connect(settings.db_path) as conn:
            other_id = cards.clone_card(conn, settings.assets_dir, root_card_id)
        conn.close()
        referer = {"Referer": "http://testserver/cards?group=original"}
        ids = [root_card_id, other_id]
        result = client.post("/cards/bulk", data={"card_ids": ids, "action": "group",
                                                "group_name": "批量分组"}, headers=referer)
        assert result.url.params.get("toast_kind") == "ok" and result.url.params["group"] == "original"
        assert client.post("/cards/bulk", data={"card_ids": [root_card_id, cards.SAMPLE_CARD_ID],
                                               "action": "trash"}).url.params.get("toast_kind") == "error"
        conn = db.connect(settings.db_path)
        try:
            for cid in [*ids, version_id]:
                row = cards.get_card_any(conn, cid)
                assert row["group_name"] == "批量分组" and row["deleted_at"] is None
            assert client.post("/cards/bulk", data={"card_ids": ids, "action": "ungroup"}).url.params.get("toast_kind") == "ok"
            assert all(cards.get_card_any(conn, cid)["group_name"] is None for cid in [*ids, version_id])
            assert client.post("/cards/bulk", data={"card_ids": ids, "action": "trash"}).url.params.get("toast_kind") == "ok"
            assert all(cards.get_card_any(conn, cid)["deleted_at"] for cid in [*ids, version_id])
            cards.restore_card(conn, root_card_id)
            assert cards.get_card_any(conn, version_id)["deleted_at"] is None
            assert cards.get_card_any(conn, fork_id)["deleted_at"] is not None
        finally:
            conn.close()

        reused = client.post(
            f"/cards/{root_card_id}/versions", data={"version_name": "失恋后一周"},
        )
        replacement_id = reused.url.path.split("/")[2]
        assert replacement_id not in (root_card_id, fork_id, version_id)
        assert 'action="/cards/' + fork_id + '/purge"' in client.get(f"/cards/{fork_id}").text
        restored = client.post(f"/cards/{fork_id}/restore")
        assert "失恋后一周（已恢复）" in restored.url.params["toast"]
        conn = db.connect(settings.db_path)
        try:
            assert cards.get_card(conn, replacement_id)["version_name"] == "失恋后一周"
            assert cards.get_card(conn, fork_id)["version_name"] == "失恋后一周（已恢复）"
            fork_asset_id = cards.list_gallery(conn, fork_id)["avatar"]["asset_id"]
            fork_path = settings.assets_dir / cards.get_asset(conn, fork_asset_id)["rel_path"]
        finally:
            conn.close()
        assert fork_path.is_file()
        assert client.post(f"/cards/{fork_id}/purge").url.params["toast_kind"] == "error"
        client.post(f"/cards/{fork_id}/delete", data={"version_only": "true"}).raise_for_status()
        purged = client.post(f"/cards/{fork_id}/purge")
        assert purged.url.params["trash"] == "1" and purged.url.params["toast_kind"] == "ok"
        assert not fork_path.exists()
        assert client.get(f"/cards/{fork_id}").status_code == 404
        assert client.get(f"/cards/{version_id}").status_code == 200
        assert client.get(f"/assets/{avatar_id}").content == image[1]

        conn = db.connect(settings.db_path)
        try:
            family_root = cards.create_card(conn, "回收测试", {"name": "回收测试"})
            family_version = cards.clone_card(
                conn, settings.assets_dir, family_root, version_name="单独回收",
            )
            cards.soft_delete(conn, family_version)
            cards.soft_delete(conn, family_root)
        finally:
            conn.close()
        assert client.post(f"/cards/{family_root}/purge").url.params["toast_kind"] == "ok"
        assert client.get(f"/cards/{family_root}").status_code == 404
        assert client.get(f"/cards/{family_version}").status_code == 404
        conn = db.connect(settings.db_path)
        try:
            assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        finally:
            conn.close()

        pose_page = client.get("/poses")
        assert pose_page.status_code == 200 and "下载共用素体 GLB" in pose_page.text
        sample = client.get("/poses/sample.json").json()
        assert sample["spec"] == "soundsea_pose" and "generation_prompt" not in sample
        body = client.get("/poses/body/model?download=1")
        assert body.content[:4] == b"glTF" and "attachment" in body.headers["content-disposition"]
        pose_data = {"spec": "soundsea_pose", "title": "回头", "description": "左肩略抬",
                     "suggested_use": "近景", "tags": ["姿态回归"], "clip_count": 120}
        result = client.post("/poses/upload", headers=headers,
                             data={"metadata": json.dumps(pose_data), "is_private": "1"},
                             files={"model": ("body.glb", body.content)})
        result.raise_for_status()
        pose_id = result.json()["selected"]
        pose_url = f"/poses/{pose_id}"
        exported = client.get(pose_url + "/export.json").json()
        assert "clip_count" not in exported and "is_private" not in exported
        assert exported["tags"] == pose_data["tags"]
        assert pose_id not in client.get("/poses?q=姿态回归").text
        assert pose_id in client.get("/poses?q=姿态回归&include_private=1").text
        bad_pose = client.post(pose_url + "/edit", data={"metadata": '{"title":'}, headers=headers)
        assert bad_pose.status_code == 400
        assert client.get(pose_url + "/export.json").json() == exported
        client.post(pose_url + "/edit", headers=headers,
                    data={"metadata": '{"title":"更新站姿"}', "is_private": "1"}).raise_for_status()
        assert client.get(pose_url + "/export.json").json() == dict(exported, title="更新站姿")
        assert client.get(pose_url + "/model?download=1").content == body.content
        cloned = client.post(pose_url + "/clone")
        clone_id = cloned.url.params["selected"]
        assert client.get(f"/poses/{clone_id}/export.json").json()["tags"] == pose_data["tags"]

        data = {"title": "测试", "body": "正文", "summary": "摘要"}
        page = client.post("/prompts/new/save", data=data, files=[
            ("images", image), ("attachments", ("素体.glb", body.content, "model/gltf-binary")),
            ("attachments", ("说明.txt", b"note", "text/plain")),
        ])
        page.raise_for_status()
        file_links = re.findall('href="(/prompt-files/[^"]+)"', page.text)
        assert len(file_links) == 2 and page.text.count('<img src="/prompt-images/') == 1
        file_response = client.get(file_links[0])
        assert file_response.content == body.content
        assert file_response.headers["content-disposition"].startswith("attachment;")
        assert "%E7%B4%A0%E4%BD%93.glb" in file_response.headers["content-disposition"]
        assert client.get(file_links[1]).content == b"note"
        pid = page.url.params["id"]
        src = re.search('src="(/prompt-images/[^"]+)"', page.text)[1]
        assert client.get(src).content == image[1]
        assert pid in client.get("/prompts", params={"q": "摘要"}).text
        data["version"] = re.search('name="version" value="([^"]+)"', page.text)[1]
        data["body"] = "修改后"
        path = f"/prompts/{pid}"
        assert "修改后" in client.post(path + "/save", data=data).text
        assert client.post(path + "/save", data=data).status_code == 409
        client.post(path + "/trash").raise_for_status()
        assert pid in client.get("/prompts?trash=1").text
        assert "修改后" in client.post(path + "/trash?restore=1").text


if __name__ == "__main__":
    folder = Path(gettempdir()) / ("soundsea-ux-" + uuid4().hex)
    folder.mkdir()
    try:
        check(folder)
    finally:
        shutil.rmtree(folder)
    print("UX checks passed")
