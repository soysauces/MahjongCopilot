"""Tests for the Majsoul (liqi) codec and MJAI helper functions."""

from __future__ import annotations

import base64

import pytest
from google.protobuf.json_format import ParseDict

from mahjong_copilot.protocol import liqi_pb2 as pb
from mahjong_copilot.protocol.liqi import (
    LiqiMethod,
    LiqiProtocol,
    MsgType,
    decode,
    encode,
    from_protobuf,
    to_protobuf,
)
from mahjong_copilot.protocol.mjai import (
    GameInfo,
    GameMode,
    MjaiType,
    MSType,
    cvt_mjai2ms,
    cvt_ms2mjai,
    mask_bits_to_bool_list,
    meta_to_options,
    reaction_convert_meta,
    softmax,
    sort_mjai_tiles,
)


def test_xor_codec_roundtrip() -> None:
    for length in (0, 1, 5, 9, 10, 127, 1000):
        data = bytes((i * 37) % 256 for i in range(length))
        encoded = encode(data)
        assert decode(encoded) == data
        if length:
            assert encoded != data


def test_protobuf_wire_helpers_roundtrip() -> None:
    fields = [
        {"id": 1, "type": "string", "data": b"hello"},
        {"id": 2, "type": "varint", "data": 300},
        {"id": 3, "type": "string", "data": b""},
    ]
    raw = to_protobuf(fields)
    parsed = from_protobuf(raw)
    assert [f["id"] for f in parsed] == [1, 2, 3]
    assert [f["type"] for f in parsed] == ["string", "varint", "string"]
    assert [f["data"] for f in parsed] == [b"hello", 300, b""]
    with pytest.raises(NotImplementedError):
        to_protobuf([{"id": 1, "type": "float", "data": 1.0}])


def test_notify_roundtrip() -> None:
    parser = LiqiProtocol()
    frame = LiqiProtocol.compose_notify(LiqiMethod.NotifyGameBroadcast, {"seat": 2, "content": "hi"})
    assert frame[0] == MsgType.NOTIFY
    msg = parser.parse(frame)
    assert msg is not None
    assert msg["type"] == MsgType.NOTIFY
    assert msg["method"] == LiqiMethod.NotifyGameBroadcast
    assert msg["id"] == -1
    assert msg["data"] == {"seat": 2, "content": "hi"}
    assert parser.total == 1


def test_request_response_roundtrip() -> None:
    parser = LiqiProtocol()

    req = LiqiProtocol.compose_request(LiqiMethod.fetchServerTime, {}, msg_id=7)
    parsed_req = parser.parse(req)
    assert parsed_req is not None
    assert parsed_req["type"] == MsgType.REQ
    assert parsed_req["method"] == LiqiMethod.fetchServerTime
    assert parsed_req["id"] == 7
    assert parsed_req["data"] == {}

    res = LiqiProtocol.compose_response(LiqiMethod.fetchServerTime, {"serverTime": 123}, msg_id=7)
    parsed_res = parser.parse(res)
    assert parsed_res is not None
    assert parsed_res["type"] == MsgType.RES
    assert parsed_res["method"] == LiqiMethod.fetchServerTime
    assert parsed_res["id"] == 7
    assert parsed_res["data"] == {"serverTime": 123}

    # The pending request was consumed
    with pytest.raises(ValueError, match="unknown message id"):
        parser.parse(res)


def test_parse_errors() -> None:
    parser = LiqiProtocol()
    assert parser.parse(b"") is None
    with pytest.raises(ValueError):
        parser.parse(b"\x01")
    with pytest.raises(ValueError):
        parser.parse(b"\x02\x01")


def test_action_prototype_notify_roundtrip() -> None:
    parser = LiqiProtocol()
    payload = {
        "step": 5,
        "name": "ActionNewRound",
        "data": {
            "chang": 0,
            "ju": 2,
            "ben": 1,
            "liqibang": 2,
            "doras": ["1m", "0p"],
            "scores": [25000, 24000, 26000, 25000],
            "tiles": ["1m", "2m", "1z"],
            "operation": {"seat": 1, "operationList": [{"type": 3, "combination": ["5m|5m"]}]},
        },
    }
    frame = LiqiProtocol.compose_notify(LiqiMethod.ActionPrototype, payload)
    msg = parser.parse(frame)
    assert msg is not None
    assert msg["method"] == LiqiMethod.ActionPrototype
    data = msg["data"]
    assert data["step"] == 5
    assert data["name"] == "ActionNewRound"
    inner = data["data"]
    assert inner["chang"] == 0
    assert inner["ju"] == 2
    assert inner["ben"] == 1
    assert inner["liqibang"] == 2
    assert inner["doras"] == ["1m", "0p"]
    assert inner["scores"] == [25000, 24000, 26000, 25000]
    assert inner["tiles"] == ["1m", "2m", "1z"]
    assert inner["operation"]["seat"] == 1
    assert inner["operation"]["operationList"][0]["type"] == 3
    assert inner["operation"]["operationList"][0]["combination"] == ["5m|5m"]


def test_parse_sync_action_accepts_plain_and_xor_payloads() -> None:
    parser = LiqiProtocol()
    inner = {"chang": 1, "ju": 3, "ben": 0, "tiles": ["3s"], "scores": [1000, 2000, 3000, 4000]}
    raw = ParseDict(inner, pb.ActionNewRound()).SerializeToString()
    plain = parser.parse_sync_action(
        {"step": 9, "name": "ActionNewRound", "data": base64.b64encode(raw).decode()}
    )
    assert plain["data"]["step"] == 9
    assert plain["data"]["name"] == "ActionNewRound"
    assert plain["data"]["data"]["chang"] == 1
    assert plain["data"]["data"]["ju"] == 3
    assert plain["data"]["data"]["tiles"] == ["3s"]
    assert plain["type"] == MsgType.NOTIFY

    # Some gateways deliver XOR-obfuscated sync actions; both variants must parse.
    encoded = parser.parse_sync_action(
        {"step": 10, "name": "ActionNewRound", "data": base64.b64encode(encode(raw)).decode()}
    )
    assert encoded["data"]["data"]["ju"] == 3
    assert encoded["data"]["data"]["scores"] == [1000, 2000, 3000, 4000]


def test_parse_sync_game_unpacks_actions() -> None:
    parser = LiqiProtocol()
    inner = ParseDict({"chang": 0, "ju": 1}, pb.ActionNewRound()).SerializeToString()
    sync = {
        "gameRestore": {
            "actions": [{"step": 1, "name": "ActionNewRound", "data": base64.b64encode(inner).decode()}]
        }
    }
    actions = parser.parse_sync_game(sync)
    assert len(actions) == 1
    assert actions[0]["method"] == LiqiMethod.ActionPrototype
    assert actions[0]["data"]["data"]["ju"] == 1
    assert parser.parse_sync_game({}) == []


def test_parse_unknown_methods() -> None:
    with pytest.raises(ValueError):
        LiqiProtocol.compose_request(".lq.Lobby.doesNotExist", {}, msg_id=1)
    with pytest.raises(ValueError):
        LiqiProtocol.compose_request("bad.method", {}, msg_id=1)
    # Any notify message class can be composed and parsed back
    frame = LiqiProtocol.compose_notify(LiqiMethod.NotifyGameTerminate, {"reason": "test"})
    parsed = LiqiProtocol().parse(frame)
    assert parsed is not None and parsed["method"] == LiqiMethod.NotifyGameTerminate
    assert parsed["data"] == {"reason": "test"}
    # RPC methods are not notify messages
    with pytest.raises(AttributeError):
        LiqiProtocol.compose_notify(LiqiMethod.heartbeat, {})


def test_tile_conversions_and_sort() -> None:
    assert cvt_ms2mjai("0m") == "5mr"
    assert cvt_ms2mjai("0p") == "5pr"
    assert cvt_ms2mjai("0s") == "5sr"
    assert cvt_ms2mjai("1z") == "E"
    assert cvt_ms2mjai("7z") == "C"
    assert cvt_ms2mjai("3m") == "3m"
    assert cvt_mjai2ms("5mr") == "0m"
    assert cvt_mjai2ms("E") == "1z"
    assert cvt_mjai2ms("3m") == "3m"
    assert sort_mjai_tiles(["9s", "5m", "5mr", "1m", "E"]) == ["1m", "5mr", "5m", "9s", "E"]


def test_mask_and_softmax() -> None:
    assert mask_bits_to_bool_list(0b101, 4) == [True, False, True, False]
    probs = softmax([0.0, 0.0])
    assert probs == pytest.approx([0.5, 0.5])
    probs = softmax([1000.0, 0.0])  # numerically stable
    assert probs == pytest.approx([1.0, 0.0])


def test_meta_to_options_and_convert() -> None:
    reaction = {"type": "dahai", "actor": 0, "pai": "1m", "meta": {"q_values": [2.0, 0.0], "mask_bits": 0b11}}
    reaction_convert_meta(reaction)
    options = reaction["meta_options"]
    assert [name for name, _prob in options] == ["1m", "2m"]
    assert options[0][1] == pytest.approx(0.880797, abs=1e-5)
    assert options[1][1] == pytest.approx(0.119203, abs=1e-5)

    plain = {"type": "none"}
    assert reaction_convert_meta(plain) is plain
    assert "meta_options" not in plain

    # 3P action space has no chi_low/mid/high
    opts_3p = meta_to_options({"q_values": [0.5, 0.5], "mask_bits": 0b11}, is_3p=True)
    assert [name for name, _ in opts_3p] == ["1m", "2m"]


def test_game_info_other_reach_count() -> None:
    gi = GameInfo(player_reached=[True, False, True, False], self_seat=0)
    assert gi.n_other_reach() == 1
    gi2 = GameInfo(player_reached=[True, False, False, False], self_seat=0)
    assert gi2.n_other_reach() == 0
    assert GameMode.MJ3P.value == "3P"
    assert MjaiType.DAHALI if False else MjaiType.DAHAI == "dahai"  # type: ignore[comparison-overlap]
    assert int(MSType.PON) == 3
