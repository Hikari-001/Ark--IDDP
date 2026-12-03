from __future__ import annotations

import shutil
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
TOOLS_DIR = BACKEND_ROOT / "tools"
DATA_DIR = BACKEND_ROOT / "data"
JOBS_DIR = DATA_DIR / "jobs"
DATABASE_PATH = DATA_DIR / "ark.sqlite3"


def _resolve_tool(env_value: str | None, *candidates: str | Path) -> str | None:
    if env_value:
        path = Path(env_value)
        return str(path if path.exists() else Path(env_value))
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if path.exists():
            return str(path)
        command = shutil.which(str(candidate))
        if command:
            return command
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Ark Drug Discovery API"
    app_env: str = "development"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    deepseek_api_key: str | None = None
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"

    vina_bin: str | None = None
    fpocket_bin: str | None = None
    p2rank_bin: str | None = None
    obabel_bin: str | None = None
    java_bin: str | None = None

    max_docking_candidates: int = 5
    activity_limit: int = 100
    docking_exhaustiveness: int = 8
    docking_cpu: int = 4
    max_concurrent_jobs: int = 1
    job_retention_days: int = 30
    command_timeout_seconds: int = 900

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    def resolved_vina_bin(self) -> str | None:
        return _resolve_tool(self.vina_bin, TOOLS_DIR / "vina.exe", "vina")

    def resolved_fpocket_bin(self) -> str | None:
        return _resolve_tool(self.fpocket_bin, "fpocket")

    def resolved_p2rank_bin(self) -> str | None:
        return _resolve_tool(
            self.p2rank_bin,
            TOOLS_DIR / "p2rank_2.5.1" / "prank.bat",
            TOOLS_DIR / "p2rank_2.5.1" / "prank",
            "prank",
        )

    def resolved_obabel_bin(self) -> str | None:
        return _resolve_tool(
            self.obabel_bin,
            r"D:\OpenBabel-3.1.1\obabel.exe",
            "obabel",
        )

    def resolved_java_bin(self) -> str | None:
        # P2Rank's bundled Groovy does not support Java 26 yet. Prefer Java 17-21.
        return _resolve_tool(
            self.java_bin,
            r"C:\Program Files\Weka-3-9-6\jre\zulu17.32.13-ca-fx-jre17.0.2-win_x64\bin\java.exe",
            "java",
        )


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    return settings
