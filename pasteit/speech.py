"""HTTP client for a speech server. This module does not import torch.

The API process talks to Kokoro, VoxCPM2, or Chatterbox over HTTP.
Keeping torch out of this import graph is what lets the studio start
without loading a model. The 180 second default matches a catalog
line. A cloned voice passes a longer timeout, because encoding a new
reference clip outlasts that.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class SpeechError(RuntimeError):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def post_speech(url: str, payload: dict, timeout: float = 180) -> bytes:
    """POST an OpenAI-style speech body and return the raw audio bytes."""
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise SpeechError(detail or str(exc), exc.code) from exc
    except urllib.error.URLError as exc:
        raise SpeechError(f"Speech server is not answering: {exc.reason}") from exc


def get_json(url: str, timeout: float = 2) -> dict:
    """Short health/model probe. Two seconds is enough to notice a dead server."""
    request = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))
