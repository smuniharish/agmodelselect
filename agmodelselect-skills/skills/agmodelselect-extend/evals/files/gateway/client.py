"""In-house LLM gateway client used by several services."""

from __future__ import annotations

import asyncio
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


class GatewayHTTPError(Exception):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"{status}: {body}")
        self.status = status
        self.body = body


@dataclass(frozen=True)
class Completion:
    content: str
    tokens_in: int
    tokens_out: int


class Gateway:
    """Wraps POST /v1/complete and GET /healthz. Auth comes from GATEWAY_TOKEN."""

    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        if not base_url.startswith("https://"):
            raise ValueError("the gateway requires an https:// base URL")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _request(self, path: str, payload: dict[str, object] | None = None) -> bytes:
        # The scheme is restricted to https in __init__.
        request = urllib.request.Request(  # noqa: S310
            self.base_url + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={
                "Authorization": f"Bearer {os.environ['GATEWAY_TOKEN']}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310
                return response.read()
        except urllib.error.HTTPError as error:
            raise GatewayHTTPError(error.code, error.read().decode(errors="replace")) from None

    def complete(self, *, deployment: str, messages: list[dict[str, str]]) -> Completion:
        body = json.loads(
            self._request("/v1/complete", {"deployment": deployment, "messages": messages})
        )
        return Completion(body["content"], body["usage"]["in"], body["usage"]["out"])

    async def acomplete(self, *, deployment: str, messages: list[dict[str, str]]) -> Completion:
        return await asyncio.to_thread(self.complete, deployment=deployment, messages=messages)

    async def stream(
        self, *, deployment: str, messages: list[dict[str, str]]
    ) -> AsyncIterator[str]:
        payload: dict[str, object] = {
            "deployment": deployment,
            "messages": messages,
            "stream": True,
        }
        raw = await asyncio.to_thread(self._request, "/v1/complete", payload)
        for line in raw.decode().splitlines():
            if line.startswith("data: "):
                yield json.loads(line[6:])["delta"]

    def healthz(self) -> bool:
        try:
            return json.loads(self._request("/healthz")).get("status") == "ok"
        except (GatewayHTTPError, OSError):
            return False
