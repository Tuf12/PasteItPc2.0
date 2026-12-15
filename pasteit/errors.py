"""Errors the HTTP and MCP layers can turn into responses.

Raised by the store, the player, and the speech path. The API maps
status onto an HTTP code and copies extra into the JSON body so the
studio can show a specific message instead of a generic failure.
"""


class PasteItError(Exception):
    def __init__(self, message: str, status: int = 400, extra: dict | None = None):
        super().__init__(message)
        # 400 is the default because most of these are bad client input.
        self.status = status
        self.extra = extra or {}
