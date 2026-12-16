"""Exercise filament uploads, legacy upgrades, replica handoff, and backup restore."""
from contextlib import closing
from pathlib import Path
import shutil
import sys
from tempfile import gettempdir
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from soundsea import db
from soundsea.app import create_app

ROOT = Path(__file__).resolve().parents[1]


def check(root):
    sys.path.insert(0, str(ROOT / "private-edition"))
    from check_acceptance import cli, image, make_socket, post, run, settings_at
    from serve import initialize, make_app, password_hash

    local = settings_at(root, "filaments-local")
    with closing(db.connect(local.db_path)) as conn, conn:
        conn.execute("DROP TABLE filament_captures")
        conn.execute("DROP TABLE filaments")
    with TestClient(create_app(local)) as client:
        assert client.get("/filaments").status_code == 200

    initialize(local, "init", "local")
    baseline = root / "filaments-baseline"
    cli("export", "--data", local.data_dir, "--assets", local.assets_dir, "--out", baseline)
    cloud = settings_at(root, "filaments-cloud", restored=True)
    cli("restore", "--archive", baseline, "--to", cloud.data_dir)
    initialize(cloud, "attach", "cloud")
    # Model an already registered private replica from before this feature.
    for settings in (local, cloud):
        with closing(db.connect(settings.db_path)) as conn, conn:
            conn.execute("DROP TABLE filament_captures")
            conn.execute("DROP TABLE filaments")

    a_sock, a_url = make_socket()
    b_sock, b_url = make_socket()
    password = "synthetic-filament-test"
    salt = uuid4().bytes
    config = {"SOUNDSEA_SESSION_KEY": "k" * 40, "SOUNDSEA_SYNC_TOKEN": "t" * 40,
              "SOUNDSEA_PASSWORD_HASH": salt.hex() + "$" + password_hash(password, salt)}
    a_app = make_app(local, dict(config, SOUNDSEA_ORIGIN=a_url, SOUNDSEA_PEER_ORIGIN=b_url))
    b_app = make_app(cloud, dict(config, SOUNDSEA_ORIGIN=b_url, SOUNDSEA_PEER_ORIGIN=a_url))
    png = image("plum")
    raw = b"II*\x00synthetic-raw-attachment"
    with run(a_app, a_sock), run(b_app, b_sock), \
            httpx.Client(base_url=a_url, timeout=15) as a, httpx.Client(base_url=b_url, timeout=15) as b:
        for client, url in ((a, a_url), (b, b_url)):
            assert client.get("/filaments").status_code == 401
            assert client.post("/login", headers={"Origin": url},
                               data={"user": "owner", "password": password}).status_code == 303
        data = {"name": "烟紫试样", "brand": "合成品牌", "material": "PLA", "platform": "合成平台"}
        assert post(b, "/filaments/new/save", data).status_code == 409
        created = post(a, "/filaments/new/save", data)
        assert created.status_code == 303
        filament_id = parse_qs(urlsplit(created.headers["location"]).query)["id"][0]
        page = f"/filaments?id={filament_id}"
        assert "烟紫试样" in a.get("/filaments?q=合成品牌").text
        assert "烟紫试样" not in a.get("/filaments?q=无匹配").text
        assert b.get(page).status_code == 404
        capture = post(a, f"/filaments/{filament_id}/captures",
                       {"kind": "reference", "lighting": "合成参考光", "chart": "24色色卡",
                        "color_hex": "#cabbde", "color_basis": "estimate"},
                       files={"image": ("reference.png", png, "image/png"),
                              "raw": ("reference.nef", raw, "application/octet-stream")})
        assert capture.status_code == 303
        assert parse_qs(urlsplit(capture.headers["location"]).query)["toast_kind"] == ["ok"]
        assert "合成参考光" in a.get(page).text and "#cabbde" in a.get(page).text
        with closing(db.connect(local.db_path)) as conn:
            ref = conn.execute("SELECT capture_id,image_path,raw_path FROM filament_captures").fetchone()
        image_url = f"/filaments/captures/{ref['capture_id']}/image"
        raw_url = f"/filaments/captures/{ref['capture_id']}/raw"
        assert a.get(image_url).content == png and a.get(raw_url).content == raw
        handoff = post(b, "/sync/take", {"node": "cloud"})
        assert handoff.status_code == 200 and "交接已确认" in handoff.text, handoff.text
        assert "烟紫试样" in b.get(page).text
        assert b.get(image_url).content == png and b.get(raw_url).content == raw
        assert post(b, f"/filaments/{filament_id}/archive", {"archived": "1"}).status_code == 303
        assert "烟紫试样" in b.get("/filaments?archived=1").text
        assert post(b, f"/filaments/{filament_id}/archive", {"archived": "0"}).status_code == 303

    archive = root / "filament-archive"
    cli("export", "--data", cloud.data_dir, "--assets", cloud.assets_dir, "--out", archive)
    cli("verify", "--archive", archive)
    restored = root / "filaments-restored"
    cli("restore", "--archive", archive, "--to", restored)
    assert (restored / "assets" / ref["image_path"]).read_bytes() == png
    assert (restored / "assets" / ref["raw_path"]).read_bytes() == raw


if __name__ == "__main__":
    parent = Path(gettempdir()).resolve()
    folder = parent / ("soundsea-filaments-" + uuid4().hex)
    folder.mkdir()
    try:
        check(folder)
        print("Filament checks passed: legacy upgrades, uploads, handoff, and backup restore")
    finally:
        if folder.resolve().parent == parent:
            shutil.rmtree(folder)
