"""A provider that speaks the OpenAI chat format over HTTP: llama.cpp, Ollama, vLLM, or a hosted service."""

import json

import aiohttp

from .errors import InvalidRequest, ProviderError
from .request import Chunk

CALLERS_MISTAKE = (400, 413, 422)


class OpenAIProvider:
    def __init__(self, name, base_url, model, api_key=None):
        self.name = name
        self.url = f"{base_url.rstrip('/')}/chat/completions"
        self.model = model
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._session = None

    def _open_session(self):
        if self._session is None:
            # No limit and no timeout here: the gateway decides both.
            self._session = aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(limit=0), timeout=aiohttp.ClientTimeout(total=None, sock_connect=2))
        return self._session

    async def stream(self, body):
        payload = {**body, "model": self.model, "stream": True}
        try:
            response = await self._open_session().post(self.url, json=payload, headers=self.headers)
            try:
                await self._check(response)
                async for line in response.content:
                    if chunk := self._parse(line):
                        yield chunk
            finally:
                response.close()  # closes the connection, which is what stops the model
        except (aiohttp.ClientError, OSError) as problem:
            raise ProviderError(f"connection failed ({type(problem).__name__})") from None

    async def _check(self, response):
        if response.status in CALLERS_MISTAKE:
            raise InvalidRequest(f"{self.name} refused the request with status {response.status}.")
        if response.status != 200:
            raise ProviderError(f"status {response.status}")

    @staticmethod
    def _parse(line):
        """A chunk, or None for lines without text: blanks, comments, the role announcement and [DONE]."""
        if not line.startswith(b"data:"):
            return None
        data = line[5:].strip()
        if data == b"[DONE]":
            return None
        try:
            choice = json.loads(data)["choices"][0]
            text, finish = choice["delta"].get("content") or "", choice.get("finish_reason")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise ProviderError("sent something unreadable") from None
        return Chunk(text, finish) if text or finish else None

    async def close(self):
        if self._session:
            await self._session.close()
