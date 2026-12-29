"""Majsoul websocket protocol codec.

Majsoul frames are protobuf messages wrapped in a tiny framing layer:

* ``0x01`` notify  : ``0x01`` + protobuf ``(.lq.NotifyFoo)`` where field 1 is the method name
  and field 2 is the serialized message.
* ``0x02`` request : ``0x02`` + uint16 little endian message id + protobuf ``(.lq.Service.rpc)``.
* ``0x03`` response: ``0x03`` + uint16 little endian message id + protobuf ``(.lq.Service.rpc)``.

``.lq.ActionPrototype`` notifies embed their action message as base64(XOR(serialized action)).
The schema is described by the generated ``liqi_pb2`` module; service method request/response
types are resolved through the protobuf descriptors, so no ``liqi.json`` lookup table is needed.

Ref: https://github.com/747929791/majsoul_wrapper
"""

from __future__ import annotations

import base64
import struct
from enum import IntEnum
from functools import cache
from typing import Any

from google.protobuf.descriptor import MethodDescriptor
from google.protobuf.json_format import MessageToDict, ParseDict
from google.protobuf.message import Message

from . import liqi_pb2 as pb

__all__ = [
    "LiqiAction",
    "LiqiMethod",
    "LiqiProtocol",
    "MsgType",
    "decode",
    "encode",
    "from_protobuf",
    "to_protobuf",
]


class MsgType(IntEnum):
    """Majsoul websocket message type (first byte of a frame)."""

    NOTIFY = 1
    """Server to client notification: 0x01 + protobuf."""
    REQ = 2
    """Client to server request: 0x02 + msg_id (2 bytes LE) + protobuf."""
    RES = 3
    """Server to client response: 0x03 + msg_id (2 bytes LE) + protobuf."""

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return f"{self.name}({self.value})"


class LiqiMethod:
    """Method string constants."""

    heartbeat = ".lq.Lobby.heatbeat"
    loginBeat = ".lq.Lobby.loginBeat"
    fetchAccountActivityData = ".lq.Lobby.fetchAccountActivityData"
    fetchServerTime = ".lq.Lobby.fetchServerTime"
    oauth2Login = ".lq.Lobby.oauth2Login"
    checkNetworkDelay = ".lq.FastTest.checkNetworkDelay"
    syncGame = ".lq.FastTest.syncGame"
    finishSyncGame = ".lq.FastTest.finishSyncGame"
    enterGame = ".lq.FastTest.enterGame"
    fetchGamePlayerState = ".lq.FastTest.fetchGamePlayerState"
    authGame = ".lq.FastTest.authGame"
    terminateGame = ".lq.FastTest.terminateGame"
    ActionPrototype = ".lq.ActionPrototype"
    NotifyGameTerminate = ".lq.NotifyGameTerminate"
    NotifyGameEndResult = ".lq.NotifyGameEndResult"
    NotifyGameBroadcast = ".lq.NotifyGameBroadcast"


class LiqiAction:
    """``ActionPrototype.name`` constants (``method == LiqiMethod.ActionPrototype``)."""

    NewRound = "ActionNewRound"
    DealTile = "ActionDealTile"
    DiscardTile = "ActionDiscardTile"
    ChiPengGang = "ActionChiPengGang"
    AnGangAddGang = "ActionAnGangAddGang"
    BaBei = "ActionBaBei"
    Hule = "ActionHule"
    NoTile = "ActionNoTile"
    LiuJu = "ActionLiuJu"
    MJStart = "ActionMJStart"


_XOR_KEYS = (0x84, 0x5E, 0x4E, 0x42, 0x39, 0xA2, 0x1F, 0x60, 0x1C)
_MASK = 0xFF


def _xor(data: bytes | bytearray | memoryview) -> bytes:
    """Symmetric Majsoul payload obfuscation (applying it twice restores the input)."""
    buf = bytearray(data)
    length = len(buf)
    base = 23 ^ length
    keys = _XOR_KEYS
    for i in range(length):
        buf[i] ^= (base + 5 * i + keys[i % 9]) & _MASK
    return bytes(buf)


decode = _xor
encode = _xor


# ---------------------------------------------------------------------------
# Low level protobuf wire helpers (only length-delimited + varint fields needed)
# ---------------------------------------------------------------------------


def to_varint(value: int) -> bytes:
    """Encode a non-negative integer as protobuf varint."""
    if value < 0:
        raise ValueError("varint must be non-negative")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def parse_varint(buf: bytes | memoryview, pos: int) -> tuple[int, int]:
    """Parse a varint starting at ``pos``; returns ``(value, new_pos)``."""
    result = 0
    shift = 0
    length = len(buf)
    while pos < length:
        byte = buf[pos]
        result |= (byte & 0x7F) << shift
        shift += 7
        pos += 1
        if not byte & 0x80:
            break
    else:
        raise ValueError("truncated varint")
    return result, pos


def from_protobuf(buf: bytes | bytearray | memoryview) -> list[dict[str, Any]]:
    """Split a protobuf message into its top level fields.

    Returns a list of ``{'id', 'type', 'data', 'begin'}`` dicts, where ``type`` is
    ``'varint'`` or ``'string'`` (length-delimited).
    """
    buf = memoryview(buf)
    pos = 0
    length = len(buf)
    result: list[dict[str, Any]] = []
    while pos < length:
        block_begin = pos
        tag = buf[pos]
        block_type = tag & 7
        block_id = tag >> 3
        pos += 1
        data: Any
        if block_type == 0:
            data, pos = parse_varint(buf, pos)
            kind = "varint"
        elif block_type == 2:
            size, pos = parse_varint(buf, pos)
            data = bytes(buf[pos : pos + size])
            pos += size
            kind = "string"
        else:
            raise ValueError(f"Unknown protobuf wire type {block_type} at offset {block_begin}")
        result.append({"id": block_id, "type": kind, "data": data, "begin": block_begin})
    return result


def to_protobuf(fields: list[dict[str, Any]]) -> bytes:
    """Inverse of :func:`from_protobuf`."""
    out = bytearray()
    for field in fields:
        field_id = int(field["id"])
        if field["type"] == "varint":
            out += to_varint((field_id << 3) | 0)
            out += to_varint(int(field["data"]))
        elif field["type"] == "string":
            payload = field["data"]
            if isinstance(payload, str):
                payload = payload.encode()
            out += to_varint((field_id << 3) | 2)
            out += to_varint(len(payload))
            out += payload
        else:
            raise NotImplementedError(f"Unsupported field type: {field['type']!r}")
    return bytes(out)


# ---------------------------------------------------------------------------
# Descriptor helpers
# ---------------------------------------------------------------------------


@cache
def _resolve_method(method_name: str) -> tuple[str, type[Message], type[Message]]:
    """Resolve ``.lq.Service.rpc`` into ``(canonical_name, request_cls, response_cls)``."""
    parts = method_name.split(".")
    if len(parts) != 4 or parts[0] != "":
        raise ValueError(f"Invalid method name: {method_name!r}")
    _, pkg, service_name, rpc_name = parts
    if pkg != pb.DESCRIPTOR.package:
        raise ValueError(f"Unknown package in method {method_name!r}")
    service = pb.DESCRIPTOR.services_by_name.get(service_name)
    if service is None:
        raise ValueError(f"Unknown service in method {method_name!r}")
    method: MethodDescriptor | None = service.methods_by_name.get(rpc_name)
    if method is None:
        raise ValueError(f"Unknown rpc in method {method_name!r}")
    request_cls = getattr(pb, method.input_type.name)
    response_cls = getattr(pb, method.output_type.name)
    return method_name, request_cls, response_cls


def _to_dict(message: Message) -> dict[str, Any]:
    """Convert a protobuf message to a camelCase dict, including fields with default values."""
    return MessageToDict(message, always_print_fields_with_no_presence=True)


def _parse_action_prototype(name: str, payload_b64: str | bytes, *, encoded: bool) -> dict[str, Any]:
    """Decode the inner action message of an ``ActionPrototype``."""
    raw = base64.b64decode(payload_b64)
    action_cls = getattr(pb, name, None)
    if action_cls is None:
        raise ValueError(f"Unknown action name: {name!r}")
    if encoded:
        candidates = [_xor(raw)]
    else:
        # syncGame actions are usually stored un-obfuscated, but some servers/gateways
        # deliver them XOR-encoded like regular notifies. Pick the parse that yields
        # a populated message.
        raw_msg = action_cls()
        try:
            raw_msg.ParseFromString(raw)
            plain_fields = len(raw_msg.ListFields())
        except Exception:
            raw_msg = None
            plain_fields = -1
        xor_msg = action_cls()
        try:
            xor_msg.ParseFromString(_xor(raw))
            xor_fields = len(xor_msg.ListFields())
        except Exception:
            xor_msg = None
            xor_fields = -1
        candidates = [raw] if plain_fields >= xor_fields else [_xor(raw)]
    message = action_cls()
    message.ParseFromString(candidates[0])
    return _to_dict(message)


class LiqiProtocol:
    """Stateful parser/composer of Majsoul websocket frames.

    A single instance must be fed the frames in order, because responses (``RES``) only carry
    a message id and are resolved against the preceding request (``REQ``).
    """

    def __init__(self) -> None:
        self.msg_id: int = 1
        self.total: int = 0
        self._pending: dict[int, tuple[str, type[Message]]] = {}

    def reset(self) -> None:
        """Forget pending requests (e.g. after the websocket flow reconnects)."""
        self.msg_id = 1
        self._pending.clear()

    # -- parsing -----------------------------------------------------------

    def parse(self, raw: bytes | bytearray | memoryview) -> dict[str, Any] | None:
        """Parse one websocket frame. Returns ``{'id', 'type', 'method', 'data'}`` or ``None``."""
        buf = bytes(raw)
        if not buf:
            return None
        msg_type = MsgType(buf[0])

        if msg_type == MsgType.NOTIFY:
            method, dict_obj = self._parse_notify_payload(buf[1:])
            msg_id = -1
        else:
            if len(buf) < 3:
                raise ValueError("frame too short")
            msg_id = struct.unpack("<H", buf[1:3])[0]
            blocks = from_protobuf(buf[3:])
            if msg_type == MsgType.REQ:
                if len(blocks) < 2:
                    raise ValueError("malformed request frame")
                method = blocks[0]["data"].decode()
                _, req_cls, res_cls = _resolve_method(method)
                proto_obj = req_cls()
                proto_obj.ParseFromString(blocks[1]["data"])
                dict_obj = _to_dict(proto_obj)
                self._pending[msg_id] = (method, res_cls)
                self.msg_id = msg_id
            elif msg_type == MsgType.RES:
                if len(blocks) < 2:
                    raise ValueError("malformed response frame")
                pending = self._pending.pop(msg_id, None)
                if pending is None:
                    raise ValueError(f"Response for unknown message id {msg_id}")
                method, res_cls = pending
                proto_obj = res_cls()
                proto_obj.ParseFromString(blocks[1]["data"])
                dict_obj = _to_dict(proto_obj)
            else:  # pragma: no cover - IntEnum conversion already raised
                return None

        self.total += 1
        return {"id": msg_id, "type": msg_type, "method": method, "data": dict_obj}

    def _parse_notify_payload(self, payload: bytes) -> tuple[str, dict[str, Any]]:
        blocks = from_protobuf(payload)
        if len(blocks) < 2:
            raise ValueError("malformed notify frame")
        method = blocks[0]["data"].decode()
        message_name = method.rsplit(".", 1)[-1]
        notify_cls = getattr(pb, message_name, None)
        if notify_cls is None:
            raise ValueError(f"Unknown notify message: {message_name!r}")
        proto_obj = notify_cls()
        proto_obj.ParseFromString(blocks[1]["data"])
        dict_obj = _to_dict(proto_obj)
        if method == LiqiMethod.ActionPrototype and "data" in dict_obj:
            dict_obj["data"] = _parse_action_prototype(dict_obj["name"], dict_obj["data"], encoded=True)
        return method, dict_obj

    def parse_sync_game(self, liqi_data: dict[str, Any]) -> list[dict[str, Any]]:
        """Unpack the ``actions`` embedded in a ``syncGame`` / ``enterGame`` response."""
        restore = liqi_data.get("gameRestore") or {}
        return [self.parse_sync_action(action) for action in restore.get("actions") or []]

    def parse_sync_action(self, action: dict[str, Any]) -> dict[str, Any]:
        """Convert one ``gameRestore.actions`` entry to a notify-shaped message."""
        data = dict(action)
        parsed = _parse_action_prototype(data["name"], data["data"], encoded=False)
        data["data"] = parsed
        return {
            "id": -1,
            "type": MsgType.NOTIFY,
            "method": LiqiMethod.ActionPrototype,
            "data": data,
        }

    # -- composing ---------------------------------------------------------

    @staticmethod
    def compose_notify(method: str, data: dict[str, Any]) -> bytes:
        """Compose a notify frame. For ``ActionPrototype``, ``data`` is ``{'name','step','data'}``
        where the inner ``data`` is the plain (un-encoded) action dict."""
        if method == LiqiMethod.ActionPrototype:
            inner = dict(data)
            action_name = inner["name"]
            action_cls = getattr(pb, action_name)
            action_msg = ParseDict(inner.get("data") or {}, action_cls())
            inner["data"] = base64.b64encode(_xor(action_msg.SerializeToString()))
            message: Message = getattr(pb, "ActionPrototype")()  # noqa: B009 - dynamic protobuf module
            ParseDict(inner, message)
        else:
            cls = getattr(pb, method.rsplit(".", 1)[-1])
            message = ParseDict(data, cls())
        payload = to_protobuf(
            [
                {"id": 1, "type": "string", "data": method.encode()},
                {"id": 2, "type": "string", "data": message.SerializeToString()},
            ]
        )
        return b"\x01" + payload

    @staticmethod
    def compose_request(method: str, data: dict[str, Any], msg_id: int) -> bytes:
        """Compose a request frame."""
        _, req_cls, _ = _resolve_method(method)
        message = ParseDict(data, req_cls())
        payload = to_protobuf(
            [
                {"id": 1, "type": "string", "data": method.encode()},
                {"id": 2, "type": "string", "data": message.SerializeToString()},
            ]
        )
        return b"\x02" + struct.pack("<H", msg_id) + payload

    @staticmethod
    def compose_response(method: str, data: dict[str, Any], msg_id: int) -> bytes:
        """Compose a response frame."""
        _, _, res_cls = _resolve_method(method)
        message = ParseDict(data, res_cls())
        payload = to_protobuf(
            [
                {"id": 1, "type": "string", "data": method.encode()},
                {"id": 2, "type": "string", "data": message.SerializeToString()},
            ]
        )
        return b"\x03" + struct.pack("<H", msg_id) + payload
