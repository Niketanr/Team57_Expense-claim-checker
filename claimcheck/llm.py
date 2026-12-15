"""One small client for any OpenAI-compatible LLM API (Ollama, Groq, Gemini and others)."""

import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import TypeVar

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
RETRY_STATUS = {408, 429, 500, 502, 503, 504}
MAX_WAIT_SECONDS = 65  # enough for a per-minute limit to reset


class LLMError(Exception):
    """The model could not give a usable answer. Callers fall back to plain code."""


def wait_seconds(response: httpx.Response | None, attempt: int) -> float:
    """How long to wait before retrying: what the server asks for, or else a growing delay."""
    if response is not None:
        asked = response.headers.get("retry-after", "")
        in_body = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', response.text)  # Gemini
        if re.fullmatch(r"\d+(\.\d+)?", asked):
            return float(asked) + 1
        if in_body:
            return float(in_body.group(1)) + 1
        if response.status_code == 429:
            return 15 * 2**attempt
    return 2**attempt


class LLMClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        embed_model: str = "",
        timeout: float = 120,
        retries: int = 3,
        cache_dir: str | None = ".cache/llm",
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.embed_model = embed_model
        self.retries = retries
        self.cache_dir = Path(cache_dir) if cache_dir else None
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.http = httpx.Client(timeout=timeout, headers=headers, transport=transport)

    @classmethod
    def from_env(cls) -> "LLMClient | None":
        """Build from environment variables, or return None if no LLM is configured."""
        load_dotenv()
        url, model = os.getenv("LLM_BASE_URL"), os.getenv("LLM_MODEL")
        if not url or not model:
            return None
        return cls(
            base_url=url,
            model=model,
            api_key=os.getenv("LLM_API_KEY", ""),
            embed_model=os.getenv("LLM_EMBED_MODEL", ""),
            timeout=float(os.getenv("LLM_TIMEOUT_SECONDS", "120")),
        )

    def ask(self, system: str, user: str, shape: type[T]) -> T:
        """Ask a question and get back a validated object of the given shape."""
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": shape.__name__, "schema": shape.model_json_schema()},
            },
        }
        data = self._post("/chat/completions", body)
        try:
            return shape.model_validate_json(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError, ValidationError) as err:
            raise LLMError(f"Unusable answer from {self.model}: {err}") from err

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not self.embed_model:
            raise LLMError("No embedding model configured")
        data = self._post("/embeddings", {"model": self.embed_model, "input": texts})
        try:
            vectors = [row["embedding"] for row in data["data"]]
        except (KeyError, TypeError) as err:
            raise LLMError("Unusable embedding response") from err
        if len(vectors) != len(texts):
            raise LLMError("Wrong number of embeddings returned")
        return vectors

    def _post(self, path: str, body: dict) -> dict:
        key = hashlib.sha256(json.dumps([self.base_url, path, body]).encode()).hexdigest()
        cache_file = self.cache_dir / f"{key}.json" if self.cache_dir else None
        if cache_file and cache_file.exists():
            return json.loads(cache_file.read_text())

        error = ""
        for attempt in range(self.retries + 1):
            response = None
            try:
                response = self.http.post(self.base_url + path, json=body)
            except httpx.HTTPError as err:
                error = type(err).__name__
            if response is None or response.status_code in RETRY_STATUS:
                if response is not None:
                    error = f"HTTP {response.status_code}"
                wait = wait_seconds(response, attempt)
                if attempt == self.retries or wait > MAX_WAIT_SECONDS:
                    break  # a longer wait usually means the daily quota is used up
                log.info("%s from the LLM, retrying in %.0f s", error, wait)
                time.sleep(wait)
                continue
            if response.status_code >= 400:
                raise LLMError(f"HTTP {response.status_code}: {response.text[:200]}")
            try:
                data = response.json()
            except ValueError as err:
                raise LLMError("Response was not JSON") from err
            if cache_file:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(data))
            return data
        raise LLMError(f"No answer after {attempt + 1} attempts: {error}")
