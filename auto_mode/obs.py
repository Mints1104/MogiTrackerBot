"""Asks OBS for pictures of one source, over the WebSocket server built into OBS."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
from typing import Any

import aiohttp
import numpy as np
from PIL import Image

from auto_mode.recognise import FRAME_SIZE

WRONG_PASSWORD = 4009
REPLY_SECONDS = 5


class ObsError(Exception):
    """Something the user can fix, worded for them."""


def auth_answer(password: str, salt: str, challenge: str) -> str:
    def digest(text: str) -> str:
        return base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()

    return digest(digest(password + salt) + challenge)


class ObsSource:
    """`async with ObsSource(...) as source`, then `await source.picture()`."""

    def __init__(self, name: str, password: str, port: int = 4455) -> None:
        self.name = name
        self._password = password
        self._url = f"ws://127.0.0.1:{port}"
        self._requests = 0

    async def __aenter__(self) -> ObsSource:
        self._session = aiohttp.ClientSession()
        try:
            # A picture is bigger than some messages allow, hence no size limit.
            self._socket = await self._session.ws_connect(self._url, max_msg_size=0)
            await self._log_in()
        except (aiohttp.ClientError, OSError) as error:
            await self._session.close()
            raise ObsError(
                "Can't reach OBS. Is it open, with Tools > WebSocket Server Settings > Enable WebSocket server ticked?"
            ) from error
        except BaseException:
            await self._session.close()
            raise
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._socket.close()
        await self._session.close()

    async def _log_in(self) -> None:
        hello = await self._receive()
        login: dict[str, Any] = {"rpcVersion": 1, "eventSubscriptions": 0}
        auth = hello["d"].get("authentication")
        if auth:
            login["authentication"] = auth_answer(self._password, auth["salt"], auth["challenge"])
        await self._socket.send_json({"op": 1, "d": login})
        await self._receive()

    async def _receive(self) -> dict[str, Any]:
        message = await asyncio.wait_for(self._socket.receive(), REPLY_SECONDS)
        if message.type is aiohttp.WSMsgType.TEXT:
            return message.json()
        if self._socket.close_code == WRONG_PASSWORD:
            raise ObsError("OBS didn't accept the password. Check OBS_PASSWORD in auto_mode/settings.env.")
        raise ConnectionError("OBS closed the connection")

    async def picture(self) -> np.ndarray | None:
        """What the source shows now, or None if OBS can't give one at the moment."""
        self._requests += 1
        request_id = str(self._requests)
        width, height = FRAME_SIZE
        await self._socket.send_json(
            {
                "op": 6,
                "d": {
                    "requestType": "GetSourceScreenshot",
                    "requestId": request_id,
                    "requestData": {
                        "sourceName": self.name,
                        "imageFormat": "jpg",
                        "imageWidth": width,
                        "imageHeight": height,
                        "imageCompressionQuality": 90,
                    },
                },
            }
        )
        while True:
            reply = (await self._receive())["d"]
            if reply.get("requestId") == request_id:
                break
        status = reply["requestStatus"]
        if status["code"] == 600:
            raise ObsError(f'OBS has no source called "{self.name}". Check OBS_SOURCE in auto_mode/settings.env.')
        if not status["result"]:
            return None
        data = base64.b64decode(reply["responseData"]["imageData"].split(",", 1)[1])
        return np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))
