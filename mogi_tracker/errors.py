"""Keeps errors in the database, for the admin page's "Recent errors" list. They're in the server's log too."""
from __future__ import annotations

import logging
import traceback

from mogi_tracker.database import Database

MAX_MESSAGE_LENGTH = 300
# A long traceback's end says the most: where it failed, and why.
MAX_DETAILS_LENGTH = 8000


def save_error(db: Database, source: str, error: BaseException, user_id: int | None = None) -> None:
    """`source` is what failed, e.g. "/race" or "button: Join". Never put anything secret or typed by the
    user in it. Never raises, so it's safe inside error handlers."""
    try:
        # discord.py wraps a command's own error in a CommandInvokeError.
        cause = getattr(error, "original", error)
        message = f"{type(cause).__name__}: {cause}"[:MAX_MESSAGE_LENGTH]
        details = "".join(traceback.format_exception(type(cause), cause, cause.__traceback__))
        db.record_error(source, message, details[-MAX_DETAILS_LENGTH:], user_id)
    except Exception:
        logging.exception("Could not save an error from %s", source)
