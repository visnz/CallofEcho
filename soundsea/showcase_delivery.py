"""Site-to-site delivery of explicitly approved exhibition snapshots."""
from __future__ import annotations

import base64
import hashlib
import json
import re
from contextlib import closing

from .cards import utcnow
from .db import connect

MAX_WIRE_BYTES = 8 * 1024 * 1024
FIELDS = ("name", "nickname", "identity", "description")
VARIANTS = {"thumbnail": 240, "avatar": 512, "portrait": 1600}
CARD_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")


def initialize(conn):
    conn.executescript("""
        BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS showcase_outbox (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            card_id TEXT NOT NULL UNIQUE,
            snapshot TEXT,
            confirmed INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS showcase_public (
            card_id TEXT PRIMARY KEY,
            published_at TEXT NOT NULL,
            snapshot TEXT,
            sha256 TEXT NOT NULL,
            epoch INTEGER NOT NULL,
            seq INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS showcase_images (
            card_id TEXT NOT NULL REFERENCES showcase_public(card_id) ON DELETE CASCADE,
            variant TEXT NOT NULL,
            data BLOB NOT NULL,
            PRIMARY KEY(card_id,variant)
        );
        CREATE TRIGGER IF NOT EXISTS queue_showcase_privacy
        AFTER UPDATE OF is_private, deleted_at ON cards
        WHEN ((NEW.is_private=1 AND OLD.is_private=0) OR (NEW.deleted_at IS NOT NULL AND OLD.deleted_at IS NULL))
             AND EXISTS(SELECT 1 FROM sync_state WHERE owner=node AND replay=0)
        BEGIN
            INSERT OR REPLACE INTO showcase_outbox(card_id) VALUES (NEW.card_id);
        END;
        CREATE TRIGGER IF NOT EXISTS queue_showcase_delete
        AFTER DELETE ON cards
        WHEN EXISTS(SELECT 1 FROM sync_state WHERE owner=node AND replay=0)
        BEGIN
            INSERT OR REPLACE INTO showcase_outbox(card_id) VALUES (OLD.card_id);
        END;
        COMMIT;
    """)


def encode(items, images):
    return json.dumps({**{key: items[key] for key in FIELDS},
                       "images": {kind: base64.b64encode(data).decode("ascii") for kind, data in images.items()}},
                      ensure_ascii=False, separators=(",", ":"))


def decode(snapshot):
    item = json.loads(snapshot)
    if (not isinstance(item, dict) or item.keys() != {*FIELDS, "images"}
            or not all(isinstance(item[key], str) for key in FIELDS) or not isinstance(item["images"], dict)
            or item["images"].keys() - VARIANTS.keys()):
        raise ValueError("展品格式不符")
    images = {}
    for variant, encoded in item.pop("images").items():
        data = base64.b64decode(encoded, validate=True)
        if not (data.startswith(b"RIFF") and data[8:12] == b"WEBP"):
            raise ValueError("展品图片格式不符")
        images[variant] = data
    return item, images


def store_projection(conn, card_id, epoch, seq, checksum, snapshot, images, published_at):
    text = json.dumps(snapshot, ensure_ascii=False) if snapshot is not None else None
    conn.execute("""INSERT INTO showcase_public(card_id,published_at,snapshot,sha256,epoch,seq)
        VALUES (?,?,?,?,?,?) ON CONFLICT(card_id) DO UPDATE SET
        published_at=excluded.published_at, snapshot=excluded.snapshot, sha256=excluded.sha256,
        epoch=excluded.epoch, seq=excluded.seq""", (card_id, published_at, text, checksum, epoch, seq))
    conn.execute("DELETE FROM showcase_images WHERE card_id=?", (card_id,))
    conn.executemany("INSERT INTO showcase_images VALUES (?,?,?)",
                     [(card_id, variant, data) for variant, data in images.items()])


def enqueue(conn, card_id, snapshot=None):
    if snapshot and len(snapshot.encode("utf-8")) > MAX_WIRE_BYTES - 4096:
        raise ValueError("展品超过传输上限，请缩小图片或正文后重新预览")
    conn.execute("INSERT OR REPLACE INTO showcase_outbox(card_id,snapshot) VALUES (?,?)", (card_id, snapshot))


def pending(conn, limit=10):
    return conn.execute("""SELECT seq,card_id,snapshot FROM showcase_outbox
        WHERE confirmed=0 ORDER BY snapshot IS NOT NULL, seq LIMIT ?""", (limit,)).fetchall()


def accept(settings, packet, *, sender):
    """Apply the public projection independently of the business replica."""
    base, epoch, seq, card_id, snapshot = (packet[name] for name in ("baseline", "epoch", "seq", "card_id", "snapshot"))
    if (type(epoch) is not int or not 0 <= epoch < 2**63 or type(seq) is not int or not 0 < seq < 2**63
            or not isinstance(card_id, str) or not CARD_ID.fullmatch(card_id)):
        raise ValueError("展览同步请求格式不符")
    fields, images = None, {}
    if snapshot is not None:
        if not isinstance(snapshot, str) or len(snapshot.encode("utf-8")) > MAX_WIRE_BYTES - 4096:
            raise ValueError("展品超过传输上限")
        fields, images = decode(snapshot)
    ack = receipt(packet)
    with closing(connect(settings.db_path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        state = conn.execute("SELECT baseline, node, owner, epoch FROM sync_state").fetchone()
        if (state["node"] != "cloud" or state["owner"] != sender
                or (state["baseline"], state["epoch"]) != (base, epoch)):
            raise ValueError("展览同步基线或写入代号不符")
        latest = conn.execute("SELECT epoch, seq, sha256 FROM showcase_public WHERE card_id=?", (card_id,)).fetchone()
        if latest and (latest["epoch"], latest["seq"]) >= (epoch, seq):
            if tuple(latest) != (epoch, seq, ack["sha256"]):
                raise ValueError("展览操作已失效")
        else:
            store_projection(conn, card_id, epoch, seq, ack["sha256"], fields, images, utcnow())
    return ack


def receipt(packet):
    return {name: packet[name] for name in ("baseline", "epoch", "seq", "card_id")} | {
        "sha256": hashlib.sha256((packet["snapshot"] or "").encode("utf-8")).hexdigest(),
    }
