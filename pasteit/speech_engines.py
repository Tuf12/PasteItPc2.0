"""Built-in local speech backends and their port configurations.

Ports are fixed so the runner can tell which process owns which engine
without asking it. "custom" is a user-supplied OpenAI-compatible URL
and does not get a port here.
"""

from __future__ import annotations

ENGINE_VOXXCPM2 = "voxcpm2"
ENGINE_KOKORO = "kokoro"
ENGINE_CHATTERBOX = "chatterbox"
ENGINE_CUSTOM = "custom"

VOX_PORT = 8091
KOKORO_PORT = 8092
CHATTERBOX_PORT = 8093
