from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    token: str
    database_path: str
    command_guild_id: int | None
    log_level: str



def load_settings() -> Settings:
    token = os.getenv("DISCORD_TOKEN", "").strip()
    database_path = os.getenv("DATABASE_PATH", "data/mogi.db").strip()
    guild_value = os.getenv("COMMAND_GUILD_ID", "").strip()
    log_level = os.getenv("LOG_LEVEL", "INFO").strip().upper()

    command_guild_id = int(guild_value) if guild_value else None

    return Settings(
        token=token,
        database_path=database_path,
        command_guild_id=command_guild_id,
        log_level=log_level,
    )
