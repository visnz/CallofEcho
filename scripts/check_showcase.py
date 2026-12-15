"""Exercise the exhibition with the private deployment layer and synthetic cards."""
from contextlib import closing
from io import BytesIO
from pathlib import Path
import re
import shutil
import sys
import time
from tempfile import gettempdir
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from soundsea import cards, db, showcase, showcase_delivery
from soundsea.config import Settings

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://127.0.0.1:7190"


def check(root):
    sys.path.insert(0, str(ROOT / "private-edition"))
    from serve import initialize, make_app, password_hash

    settings = Settings(root / "data", root / "assets", root / "cache")
    db.init_db(settings.db_path)
    with closing(db.connect(settings.db_path)) as conn:
        def make_card(name, **content):
            return cards.create_card(conn, name, {"name": name, **content})

        featured = make_card("合成展品甲", description="公开正文<script>example</script>",
                             system_prompt="隐秘系统提示", creator_notes="隐秘创作者备注")
        hidden = make_card("私密角色")
        cards.set_private(conn, hidden, True)
        unpublished = make_card("未公开角色")
        legacy = make_card("旧展品", description="升级前未发布的草稿")
        batch = [featured] + [make_card(f"合成展品{i:02}") for i in range(showcase.PAGE_SIZE)]
        png = BytesIO()
        Image.new("RGB", (800, 1000), "skyblue").save(png, "PNG")
        for card in (featured, hidden, unpublished):
            for kind in ("avatar", "portrait", "custom"):
                aid = cards.save_asset(conn, settings.assets_dir, card, png.getvalue(), "image/png", kind)
                if card == featured and kind == "avatar":
                    original = aid

    initialize(settings, "init", "cloud")
    with closing(db.connect(settings.db_path)) as conn, conn:
        conn.execute("""CREATE TABLE showcase_cards (card_id TEXT PRIMARY KEY, published_at TEXT NOT NULL,
            name TEXT NOT NULL, nickname TEXT NOT NULL, identity TEXT NOT NULL, description TEXT NOT NULL,
            avatar_id TEXT, portrait_id TEXT)""")
        conn.execute("INSERT INTO showcase_cards VALUES (?,?,?,?,?,?,NULL,NULL)",
                     (legacy, cards.utcnow(), "旧展品", "", "", "上版审核内容"))
    salt = uuid4().bytes
    password = "synthetic showroom password"
    config = {"SOUNDSEA_ORIGIN": ORIGIN, "SOUNDSEA_SESSION_KEY": "k" * 40,
              "SOUNDSEA_PASSWORD_HASH": salt.hex() + "$" + password_hash(password, salt)}
    with TestClient(make_app(settings, config), base_url=ORIGIN, follow_redirects=False) as off:
        assert off.get("/showcase").status_code == 401
    app = make_app(settings, dict(config, SOUNDSEA_SHOWCASE="1"))
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as visitor, \
            closing(TestClient(app, base_url=ORIGIN, follow_redirects=False)) as owner:
        endpoint = f"/showcase/cards/{featured}"
        assert visitor.get("/showcase").status_code == 200
        assert visitor.get(endpoint).status_code == 404
        assert visitor.get("/").headers["location"] == "/login"
        for path in ("/cards", f"/cards/{featured}/export", f"/assets/{original}", "/sync/status",
                     "/showcase/manage", f"/showcase/manage/preview/{featured}/avatar/{original}"):
            assert visitor.get(path).status_code == 401, path
        assert visitor.post("/showcase/manage", data={"action": "publish"}).status_code == 401
        credentials = {"user": "owner", "password": password}
        assert owner.post("/login", data=dict(credentials, password="wrong"),
                          headers={"Origin": ORIGIN}).status_code == 401
        assert owner.post("/login", data=credentials, headers={"Origin": ORIGIN}).status_code == 303
        assert owner.get(f"/cards/{featured}/export").status_code == 200
        manage = owner.get("/showcase/manage").text
        assert "私密角色" not in manage and "未公开角色" in manage
        headers = {"Origin": ORIGIN, "X-SoundSea-Epoch": "0"}

        def update(action, ids, **fields):
            return owner.post("/showcase/manage", data=dict(action=action, card_id=ids, **fields), headers=headers)

        migrated = visitor.get(f"/showcase/cards/{legacy}")
        assert "上版审核内容" in migrated.text and "升级前未发布的草稿" not in migrated.text
        assert update("withdraw", [legacy]).status_code == 303
        assert visitor.get(f"/showcase/cards/{legacy}").status_code == 404
        assert update("preview", [featured, hidden]).status_code == 409
        assert update("publish", batch).status_code == 409
        preview = update("preview", batch)
        assert preview.status_code == 200
        assert "公开正文&lt;script&gt;example&lt;/script&gt;" in preview.text
        assert "隐秘系统提示" not in preview.text and "隐秘创作者备注" not in preview.text
        assert re.search(r'/showcase/manage/preview/[^/]+/thumbnail/', preview.text)
        approval = re.search(r'name="approval" value="([0-9a-f]+)"', preview.text)[1]
        assert visitor.get(endpoint).status_code == 404
        # A newer portrait changes the preview and must be reviewed again.
        with closing(db.connect(settings.db_path)) as conn:
            cards.save_asset(conn, settings.assets_dir, featured, png.getvalue(), "image/png", "portrait")
        assert update("publish", batch, approval=approval).status_code == 409
        approval = re.search(r'name="approval" value="([0-9a-f]+)"', update("preview", batch).text)[1]
        assert update("publish", batch, approval=approval).status_code == 303
        first = visitor.get("/showcase")
        second = visitor.get("/showcase?page=2")
        assert first.text.count('href="/showcase/cards/') == showcase.PAGE_SIZE
        assert second.text.count('href="/showcase/cards/') == 1
        result = visitor.get("/showcase", params={"q": "展品甲"}).text
        assert "展品甲" in result and endpoint in result
        assert f'src="{endpoint}/thumbnail"' in result and 'loading="lazy"' in result
        assert f'{endpoint}/portrait' not in result and f'{endpoint}/avatar' not in result
        assert "公开正文" not in result and unpublished not in result
        detail = visitor.get(endpoint)
        assert detail.status_code == 200 and f'src="{endpoint}/portrait"' in detail.text
        assert "公开正文&lt;script&gt;example&lt;/script&gt;" in detail.text
        assert "隐秘系统提示" not in detail.text and "隐秘创作者备注" not in detail.text
        assert "/cards/" not in detail.text.replace("/showcase/cards/", "")
        tags = {}
        for variant in ("thumbnail", "avatar", "portrait"):
            path = f"{endpoint}/{variant}"
            response = visitor.get(path)
            assert response.status_code == 200 and response.headers["content-type"] == "image/webp"
            assert response.headers["cache-control"] == showcase.IMAGE_CACHE_CONTROL
            tags[path] = response.headers["etag"]
            assert visitor.get(path, headers={"If-None-Match": "W/" + tags[path]}).status_code == 304
            if variant == "thumbnail":
                assert Image.open(BytesIO(response.content)).size == (240, 240)

        for id in (hidden, unpublished):
            for suffix in ("", "/avatar", "/thumbnail", "/portrait"):
                assert visitor.get(f"/showcase/cards/{id}{suffix}", headers={"If-None-Match": "*"}).status_code == 404
        assert visitor.get("/showcase", params={"q": "私密角色"}).text.count('href="/showcase/cards/') == 0
        assert visitor.get(endpoint + "/custom").status_code == 401

        assert owner.post(f"/cards/{featured}/privacy", data={"private": "1"}, headers=headers).status_code == 303
        for path, etag in tags.items():
            response = visitor.get(path, headers={"If-None-Match": etag})
            assert response.status_code == 404 and response.headers["cache-control"] == "no-store"
        assert visitor.get(endpoint).status_code == 404
        assert endpoint not in visitor.get("/showcase", params={"q": "展品甲"}).text
        assert owner.post(f"/cards/{featured}/privacy", data={"private": "0"}, headers=headers).status_code == 303
        assert visitor.get(endpoint).status_code == 404
        other = batch[1]
        assert visitor.get(f"/showcase/cards/{other}").status_code == 200
        assert update("withdraw", [other]).status_code == 303
        assert visitor.get(f"/showcase/cards/{other}").status_code == 404
        # A confirmed cloud snapshot remains visible while another replica edits.
        with closing(db.connect(settings.db_path)) as conn, conn:
            conn.execute("UPDATE sync_state SET owner='local', epoch=1")
        assert visitor.get("/showcase").status_code == 200
        assert visitor.get(f"/showcase/cards/{batch[2]}").status_code == 200
        assert owner.get("/showcase/manage").status_code == 200
        assert owner.post("/showcase/manage", data={"action": "withdraw", "card_id": [batch[2]]},
                          headers={**headers, "X-SoundSea-Epoch": "1"}).status_code == 409


def check_dual(root):
    from check_acceptance import cli, make_socket, post, run, settings_at
    from serve import initialize, make_app, password_hash

    local = settings_at(root, "showcase-local")
    initialize(local, "init", "local")
    baseline = root / "showcase-baseline"
    cli("export", "--data", local.data_dir, "--assets", local.assets_dir, "--out", baseline)
    cloud = settings_at(root, "showcase-cloud", restored=True)
    cli("restore", "--archive", baseline, "--to", cloud.data_dir)
    initialize(cloud, "attach", "cloud")
    local_socket, local_url = make_socket()
    cloud_socket, cloud_url = make_socket()
    salt = uuid4().bytes
    password = "synthetic dual showcase password"
    token = "synthetic-showcase-wire-" + "x" * 40
    config = {"SOUNDSEA_SHOWCASE": "1", "SOUNDSEA_SESSION_KEY": "k" * 40, "SOUNDSEA_SYNC_TOKEN": token,
              "SOUNDSEA_PASSWORD_HASH": salt.hex() + "$" + password_hash(password, salt)}
    local_app = make_app(local, dict(config, SOUNDSEA_ORIGIN=local_url, SOUNDSEA_PEER_ORIGIN=cloud_url))
    cloud_app = make_app(cloud, dict(config, SOUNDSEA_ORIGIN=cloud_url, SOUNDSEA_PEER_ORIGIN=local_url))

    with run(local_app, local_socket), run(cloud_app, cloud_socket), \
            httpx.Client(base_url=local_url, timeout=12) as owner, \
            httpx.Client(base_url=cloud_url, timeout=12) as visitor:
        assert owner.post("/login", data={"user": "owner", "password": password},
                          headers={"Origin": local_url}).status_code == 303
        assert visitor.get("/showcase").status_code == 200
        created = post(owner, "/cards", {"name": "双端合成展品", "description": "已审核的公开版本"})
        assert created.status_code == 303
        card_url = urlsplit(created.headers["location"]).path
        card_id = card_url.rsplit("/", 1)[-1]
        endpoint = f"/showcase/cards/{card_id}"
        picture = BytesIO()
        Image.new("RGB", (64, 64), "steelblue").save(picture, "PNG")
        for slot in ("avatar", "portrait"):
            assert post(owner, card_url + "/gallery", {"slot": slot},
                        files={"file": ("test.png", picture.getvalue(), "image/png")}).status_code == 303
        with closing(db.connect(cloud.db_path)) as conn:
            assert not cards.get_card(conn, card_id)
        assert visitor.get(endpoint).status_code == 404

        def approved():
            preview = post(owner, "/showcase/manage", {"action": "preview", "card_id": card_id})
            assert preview.status_code == 200
            return re.search(r'name="approval" value="([0-9a-f]+)"', preview.text)[1]

        def expect(condition):
            deadline = time.monotonic() + 9
            while time.monotonic() < deadline:
                if condition():
                    return
                time.sleep(.10)
            assert condition()

        def confirmed():
            with closing(db.connect(local.db_path)) as conn:
                pending = showcase_delivery.pending(conn, 1)
            return not pending

        approval = approved()
        accept = showcase_delivery.accept

        def unavailable(*args, **kwargs):
            raise ValueError("synthetic unavailable receiver")

        with patch.object(showcase_delivery, "accept", unavailable):
            assert post(owner, "/showcase/manage", {"action": "publish", "card_id": card_id,
                                                   "approval": approval}).status_code == 303
            assert "待同步" in owner.get("/showcase/manage").text
            assert visitor.get(endpoint).status_code == 404
        expect(confirmed)
        assert "已公开" in owner.get("/showcase/manage").text
        assert "已审核的公开版本" in visitor.get(endpoint).text
        assert owner.get("/sync/status").json()["owner"] == "local"
        assert post(owner, card_url + "/edit", {"name": "双端合成展品", "description": "本地草稿"}).status_code == 303
        assert "本地草稿" in owner.get(card_url).text
        assert "已审核的公开版本" in visitor.get(endpoint).text
        assert "本地草稿" not in visitor.get(endpoint).text

        with closing(db.connect(local.db_path)) as conn:
            published = dict(conn.execute("SELECT card_id, seq, snapshot FROM showcase_outbox WHERE card_id=?",
                                          (card_id,)).fetchone())
            baseline_id = conn.execute("SELECT baseline FROM sync_state").fetchone()[0]
        stale = dict(published, baseline=baseline_id, epoch=0)
        old_tags = {}
        for variant in ("avatar", "thumbnail", "portrait"):
            path = f"{endpoint}/{variant}"
            image = visitor.get(path)
            assert image.status_code == 200
            old_tags[path] = image.headers["etag"]

        with patch.object(showcase_delivery, "accept", unavailable):
            redirect = post(owner, card_url + "/privacy", {"private": "1"})
            assert "待同步" in parse_qs(urlsplit(redirect.headers["location"]).query)["toast"][0]
            assert "待同步" in owner.get("/showcase/manage").text
            assert visitor.get(endpoint).status_code == 200
            assert not confirmed()

        # The peer can commit the withdrawal before its acknowledgement arrives.
        def lose_ack(*args, **kwargs):
            accept(*args, **kwargs)
            raise ValueError("synthetic lost acknowledgement")

        with patch.object(showcase_delivery, "accept", lose_ack):
            assert post(owner, "/showcase/manage", {"action": "retry"}).status_code == 303
            expect(lambda: visitor.get(endpoint).status_code == 404)
            assert not confirmed() and "待同步" in owner.get("/showcase/manage").text
        expect(confirmed)
        assert visitor.get(endpoint).status_code == 404
        for path, etag in old_tags.items():
            denied = visitor.get(path, headers={"If-None-Match": etag})
            assert denied.status_code == 404 and denied.headers["cache-control"] == "no-store"
        assert visitor.post("/sync/wire/showcase", json=stale).status_code == 401
        assert visitor.post("/sync/wire/showcase", json=stale,
                            headers={"Authorization": "Bearer " + token}).status_code == 409
        assert post(owner, card_url + "/privacy", {"private": "0"}).status_code == 303
        assert visitor.get(endpoint).status_code == 404
        assert owner.get("/sync/status").json()["owner"] == "local"
        print("Dual showcase passed: local editing, anonymous cloud snapshot, pending and acknowledged withdrawal")


if __name__ == "__main__":
    temp_root = Path(gettempdir()).resolve()
    folder = temp_root / ("soundsea-showcase-test-" + uuid4().hex)
    folder.mkdir()
    try:
        check(folder)
        check_dual(folder)
        print("Showcase checks passed")
    finally:
        if folder.resolve().parent == temp_root:
            shutil.rmtree(folder)
