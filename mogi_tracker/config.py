"""The bot's settings, read from environment variables. bot.py loads `.env` into those first."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class OverlaySettings:
    """Settings for the web server: the overlay, dashboard, admin page and auto mode."""

    host: str
    port: int
    public_url: str
    icons_dir: str
    # Discord OAuth app credentials for the web dashboard (/dashboard). Both empty turns it off.
    discord_client_id: str = ""
    discord_client_secret: str = ""
    # Discord users who can open the admin page (/dashboard/admin). Empty turns it off.
    admin_user_ids: frozenset[int] = frozenset()
    # Discord users trying out auto mode. They get its dashboard page and team scores, but nothing else of the admins'.
    auto_tester_ids: frozenset[int] = frozenset()
    # Opens auto mode to everyone, and tells people about it.
    auto_mode_public: bool = False

    def can_use_auto_mode(self, user_id: int) -> bool:
        return self.auto_mode_public or user_id in self.admin_user_ids or user_id in self.auto_tester_ids

    @property
    def auto_mode_enabled(self) -> bool:
        """Whether anyone can use auto mode."""
        return self.auto_mode_public or bool(self.admin_user_ids or self.auto_tester_ids)

    @property
    def dashboard_enabled(self) -> bool:
        return bool(self.discord_client_id and self.discord_client_secret)


@dataclass(frozen=True)
class Settings:
    """All the bot's settings. `overlay` is None when the web server is off."""

    token: str
    database_path: str
    command_guild_id: int | None
    log_level: str
    overlay: OverlaySettings | None = None



def load_settings() -> Settings:
    """Read every setting, with defaults for all but the token."""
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
        overlay=load_overlay_settings(),
    )


def load_overlay_settings() -> OverlaySettings | None:
    """The web server's settings, or None if it's turned off."""
    # OVERLAY_PORT=0 turns the stream overlay web server off.
    port = int(os.getenv("OVERLAY_PORT", "8080").strip() or "0")
    if port == 0:
        return None
    return OverlaySettings(
        host=os.getenv("OVERLAY_HOST", "0.0.0.0").strip(),
        port=port,
        public_url=os.getenv("OVERLAY_PUBLIC_URL", "").strip() or f"http://localhost:{port}",
        icons_dir=os.getenv("OVERLAY_ICONS_DIR", "overlay_icons").strip(),
        discord_client_id=os.getenv("DISCORD_CLIENT_ID", "").strip(),
        discord_client_secret=os.getenv("DISCORD_CLIENT_SECRET", "").strip(),
        admin_user_ids=parse_user_ids(os.getenv("ADMIN_USER_IDS", "")),
        auto_tester_ids=parse_user_ids(os.getenv("AUTO_TESTER_IDS", ""), "AUTO_TESTER_IDS"),
        auto_mode_public=os.getenv("AUTO_MODE_PUBLIC", "").strip().lower() == "true",
    )


def parse_user_ids(value: str, setting: str = "ADMIN_USER_IDS") -> frozenset[int]:
    """Comma-separated Discord user IDs. Skips anything else, so a typo can't stop the bot starting."""
    parts = [part.strip() for part in value.split(",") if part.strip()]
    ids = {int(part) for part in parts if part.isascii() and part.isdigit()}
    if len(ids) < len(set(parts)):
        # Not logging.warning(): that would set up logging before bot.py does, and hide its INFO messages.
        logging.getLogger(__name__).warning("%s has something that isn't a Discord user ID", setting)
    return frozenset(ids)
