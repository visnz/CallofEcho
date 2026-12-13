"""配置：显式 env 文件 + 环境变量。找不到旧库时启动失败，绝不悄悄创建空库。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Settings:
    data_dir: Path
    assets_dir: Path
    cache_dir: Path
    host: str = "127.0.0.1"
    port: int = 8100
    seiyuu_base_url: str = "http://127.0.0.1:8765/api/integration/v1"
    seiyuu_token: str = ""
    model_base_url: str = ""
    model_api_key: str = ""
    env_file: Path | None = None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "soundsea.sqlite3"


def load_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip()
    return out


def load_settings(env_file: str | Path | None = None) -> Settings:
    values: dict[str, str] = {}
    env_path: Path | None = None
    if env_file:
        env_path = Path(env_file)
        if env_path.exists():
            values = load_env_file(env_path)
    # 环境变量优先于文件
    merged = {**values, **{k: v for k, v in os.environ.items() if k.startswith(("SOUNDSEA_", "SEIYUU_", "MODEL_"))}}

    def get(key: str, default: str = "") -> str:
        return merged.get(key, default)

    return Settings(
        data_dir=Path(get("SOUNDSEA_DATA_DIR", "./data")),
        assets_dir=Path(get("SOUNDSEA_ASSETS_DIR", "./assets")),
        cache_dir=Path(get("SOUNDSEA_CACHE_DIR", "./cache")),
        host=get("SOUNDSEA_HOST", "127.0.0.1"),
        port=int(get("SOUNDSEA_PORT", "8100")),
        seiyuu_base_url=get("SEIYUU_BASE_URL", "http://127.0.0.1:8765/api/integration/v1"),
        seiyuu_token=get("SEIYUU_TOKEN"),
        model_base_url=get("MODEL_BASE_URL"),
        model_api_key=get("MODEL_API_KEY"),
        env_file=env_path,
    )


def check_storage(settings: Settings, init: bool = False) -> None:
    """启动前校验数据路径。找不到旧库即报错，不静默建库（--init 除外）。"""
    if init:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.assets_dir.mkdir(parents=True, exist_ok=True)
        settings.cache_dir.mkdir(parents=True, exist_ok=True)
        return
    if not settings.db_path.is_file():
        raise SystemExit(
            f"数据库不存在: {settings.db_path}\n"
            "如为首次部署请先执行: python -m soundsea db init --data <目录>\n"
            "如为迁移部署请检查 SOUNDSEA_DATA_DIR 是否指向既有数据目录。"
        )
    # assets/cache 是空的存储目录，缺失时补齐即可，不涉及数据丢失风险
    settings.assets_dir.mkdir(parents=True, exist_ok=True)
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    if not os.access(settings.db_path, os.R_OK | os.W_OK) or any(
        not os.access(path, os.R_OK | os.W_OK | os.X_OK)
        for path in (settings.data_dir, settings.assets_dir, settings.cache_dir)
    ):
        raise SystemExit("运行账号缺少数据、附件或缓存目录访问权限")
