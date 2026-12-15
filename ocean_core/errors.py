"""Typed errors shared by REST and MCP: a stable code, a message and a hint."""
from __future__ import annotations


class OceanError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, message: str, hint: str = "", code: str | None = None, status: int | None = None):
        super().__init__(message)
        self.message = message
        self.hint = hint
        if code:
            self.code = code
        if status:
            self.status = status

    def to_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "hint": self.hint}}


class NotFound(OceanError):
    status = 404
    code = "not_found"


class InvalidParameter(OceanError):
    status = 400
    code = "invalid_parameter"


class ReleaseUnavailable(OceanError):
    status = 503
    code = "release_unavailable"
