"""Exercise the exhibition with the private deployment layer and synthetic cards."""
from contextlib import closing
from io import BytesIO
from pathlib import Path
import re
import shutil
import sys
from tempfile import gettempdir
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

from soundsea import cards, db, showcase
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
        batch = [featured] + [make_card(f"合成展品{i:02}") for i in range(showcase.PAGE_SIZE)]
        png = BytesIO()
        Image.new("RGB", (800, 1000), "skyblue").save(png, "PNG")
        for card in (featured, hidden, unpublished):
            for kind in ("avatar", "portrait", "custom"):
                aid = cards.save_asset(conn, settings.assets_dir, card, png.getvalue(), "image/png", kind)
                if card == featured and kind == "avatar":
                    original = aid

    initialize(settings, "init", "cloud")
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
        # The old copy stays closed while another replica can change privacy.
        with closing(db.connect(settings.db_path)) as conn, conn:
            conn.execute("UPDATE sync_state SET owner='local', epoch=1")
        assert visitor.get("/showcase").status_code == 404
        assert visitor.get(f"/showcase/cards/{batch[2]}").status_code == 404
        assert owner.get("/showcase/manage").status_code == 200
        assert owner.post("/showcase/manage", data={"action": "withdraw", "card_id": [batch[2]]},
                          headers={**headers, "X-SoundSea-Epoch": "1"}).status_code == 409


if __name__ == "__main__":
    temp_root = Path(gettempdir()).resolve()
    folder = temp_root / ("soundsea-showcase-test-" + uuid4().hex)
    folder.mkdir()
    try:
        check(folder)
        print("Showcase checks passed")
    finally:
        if folder.resolve().parent == temp_root:
            shutil.rmtree(folder)
