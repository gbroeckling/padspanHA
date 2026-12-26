# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Home Assistant's websocket connection (ActiveConnection) in the two forms PadSpan meets, for the phone-key tests.

Home Assistant 2024.8 to 2026.10 keep send_message as an attribute holding the socket's writer; 2026.11 and later
are slotted, with send_message a method that nothing can replace on the instance (each one's connection.py read).
The guard replaced it until 2026-12-25, and every member's answer failed on the owner's 2026.12.2.

FakeConnection(admin=...) makes one in the form the running test was given by _connection_form. That fixture runs
every test of a file that imports it once with each form, and a connection made in a test without it is an error:
a file that names FakeConnection when it loads still runs both forms, and one that forgets the fixture fails
instead of running only the old form.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
import voluptuous as vol


class _Unauthorized(Exception):
    pass


def _json(value) -> bytes:
    return json.dumps(value, default=repr).encode()


class _Logged:
    """The connection's logger (Home Assistant's WebSocketAdapter): what it was told, kept."""

    def __init__(self) -> None:
        self.lines: list[tuple[str, str]] = []

    def error(self, text, *args) -> None:
        self.lines.append(("error", text % args))

    def exception(self, text, *args) -> None:
        self.lines.append(("exception", text % args))


class _ConnectionBody:
    """What Home Assistant's ActiveConnection does with a message, in both its forms below: every message, made by
    send_result, send_event, send_error or async_handle_exception, goes out through self.send_message, and
    async_handle_exception logs through self.logger with self.get_description, as Home Assistant's own does."""

    __slots__ = ()

    def _start(self, admin: bool) -> None:
        self.user = SimpleNamespace(is_admin=admin, id="u-member", name="member")
        self.sent: list[bytes] = []
        self.subscriptions: dict = {}
        self.logger = _Logged()

    def _send(self, message) -> None:
        self.sent.append(message if isinstance(message, bytes) else
                         message.encode() if isinstance(message, str) else _json(message))

    def context(self, msg):
        return SimpleNamespace(user_id=self.user.id)

    def get_description(self, request) -> str:
        return self.user.name or ""

    def send_result(self, msg_id, result=None) -> None:
        self.send_message(_json({"id": msg_id, "type": "result", "success": True, "result": result}))

    def send_event(self, msg_id, event=None) -> None:
        self.send_message(_json({"id": msg_id, "type": "event", "event": event}))

    def send_error(self, msg_id, code, message, translation_key=None, translation_domain=None,
                   translation_placeholders=None) -> None:
        self.send_message(_json({"id": msg_id, "type": "result", "success": False, "error": {
            "code": code, "message": message, "translation_placeholders": translation_placeholders}}))

    def async_handle_exception(self, msg, err) -> None:
        from homeassistant.exceptions import HomeAssistantError
        log_handler = self.logger.error
        if isinstance(err, _Unauthorized):
            code, text = "unauthorized", "Unauthorized"
        elif isinstance(err, vol.Invalid):
            from voluptuous.humanize import humanize_error
            code, text = "invalid_format", humanize_error(msg, err)
        elif isinstance(err, TimeoutError):
            code, text = "timeout", "Timeout"
        elif isinstance(err, HomeAssistantError):
            code, text = "home_assistant_error", str(err)
        else:
            code, text = "unknown_error", ""
        if not text:
            text, log_handler = "Unknown error", self.logger.exception
        self.send_message({"id": msg["id"], "type": "result", "success": False,
                           "error": {"code": code, "message": text}})
        log_handler("Error handling message: %s", f"{text} ({code}) " + self.get_description(None))


class AttributeFakeConnection(_ConnectionBody):
    """Home Assistant's ActiveConnection as 2024.8 to 2026.10 have it: send_message is an attribute (a slot there)
    holding the socket's writer, so anything could replace it."""

    def __init__(self, admin: bool) -> None:
        self._start(admin)
        self.send_message = self._send


class SlottedFakeConnection(_ConnectionBody):
    """Home Assistant's ActiveConnection as 2026.11 and later have it (the owner's 2026.12.2): slotted, its
    send_message a METHOD that hands the message to the _send_message slot, so nothing can replace send_message on the
    instance. The guard did, and every member's answer failed there (2026-12-25)."""

    __slots__ = ("_send_message", "user", "sent", "subscriptions", "logger")

    def __init__(self, admin: bool) -> None:
        self._start(admin)
        self._send_message = self._send

    def send_message(self, message) -> None:
        self._send_message(message)


CONNECTION_FORMS = {"ha-2024.8-to-2026.10": AttributeFakeConnection, "ha-2026.11-and-later": SlottedFakeConnection}
_FORM: list[type[_ConnectionBody]] = []


def FakeConnection(admin: bool) -> _ConnectionBody:  # noqa: N802 — made where a class used to be named
    """A connection in the form this test runs with (_connection_form), looked up when it is made."""
    if not _FORM:
        raise RuntimeError("a fake connection outside _connection_form: import it from tests.ha_connections into "
                           "this test file, so the test runs with both of Home Assistant's connection forms")
    return _FORM[-1](admin)


@pytest.fixture(autouse=True, params=sorted(CONNECTION_FORMS))
def _connection_form(request):
    """Every test of a file that imports this runs with Home Assistant's connection in both its forms: the 2026.11 and
    later one fails the moment anything replaces a method on the connection."""
    _FORM.append(CONNECTION_FORMS[request.param])
    yield request.param
    _FORM.pop()
