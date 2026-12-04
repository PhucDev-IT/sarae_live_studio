"""Studio Link v1 wire format (shared fixtures of the Android repo), Range parsing, settings URLs, TLS and the file
hash cache of the phone gateway."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest

from sarae_agent.phone.gateway import codec
from sarae_agent.phone.gateway import models as m
from sarae_agent.phone.gateway.assets import ASSET_ID, AssetRegistry, HashCache, parse_range
from sarae_agent.phone.gateway.codec import ProtocolError
from sarae_agent.phone.gateway.settings import Settings
from sarae_agent.phone.gateway.tls import cert_pin, ensure_certificate

FIXTURES = Path(os.environ.get("SARAE_STUDIO_LINK_FIXTURES", r"F:\Coder\android-live-studio\protocol\fixtures"))
FIXTURE_FILES = sorted(FIXTURES.glob("*.json")) if FIXTURES.is_dir() else []
NON_FRAMES = {"pair-request.json": m.PairRequest, "pair-response.json": m.PairResponse,
              "pairing-invite.json": m.PairingInvite}


def without_nulls(value):
    """Kotlin encodes with explicitNulls=false: a null and a missing field are the same thing."""
    if isinstance(value, dict):
        return {k: without_nulls(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [without_nulls(v) for v in value]
    return value


@pytest.mark.parametrize("path", FIXTURE_FILES, ids=lambda p: p.name)
def test_fixture_round_trip(path: Path):
    raw = json.loads(path.read_text(encoding="utf-8"))
    if path.name in NON_FRAMES:
        model = NON_FRAMES[path.name].model_validate(raw)
        assert codec.encode(model) == without_nulls(raw)
        return
    frame = codec.decode_frame(path.read_text(encoding="utf-8"))
    encoded = json.loads(codec.encode_frame(frame))
    assert encoded == without_nulls(raw)
    if isinstance(frame, m.Req):
        typed, secrets = codec.decode_request(frame)
        again = codec.request_frame(frame.id, typed, secrets, frame.expires_at)
        assert codec.encode(again) == without_nulls(raw)
    if isinstance(frame, m.Evt):
        typed = codec.decode_event(frame)
        assert codec.encode(codec.event_frame(frame.seq, frame.at, typed)) == without_nulls(raw)


@pytest.mark.skipif(not FIXTURE_FILES, reason="Studio Link fixtures not found")
def test_invite_fixture_has_the_qr_fields():
    raw = json.loads((FIXTURES / "pairing-invite.json").read_text(encoding="utf-8"))
    assert set(raw) == {"name", "link_url", "pair_url", "code", "tls_pin_sha256"}


@pytest.mark.parametrize("text, code", [
    ("not json", "bad_request"),
    ('{"t":1}', "bad_request"),
    ('{"op":"teleport"}', "unsupported"),
    ('{"op":"req","id":"' + "x" * 65 + '","type":"status.get"}', "bad_request"),
    ('{"op":"res","id":"a","ok":false}', "bad_request"),
    ('{"op":"evt","seq":0,"type":"status","at":"x"}', "bad_request"),
])
def test_invalid_frames(text: str, code: str):
    with pytest.raises(ProtocolError) as e:
        codec.decode_frame(text)
    assert e.value.code == code


def test_frame_size_limit():
    with pytest.raises(ProtocolError):
        codec.decode_frame('{"op":"ping","t":1,"pad":"' + "a" * codec.MAX_FRAME_BYTES + '"}')


def test_secrets_never_print():
    assert "hunter2" not in repr(m.Secret(passphrase="hunter2"))
    assert "K7P" not in repr(m.PairingInvite(name="n", link_url="l", pair_url="p", code="K7P-29Q"))
    assert "tok-secret" not in repr(m.PairResponse(device_id="d", token="tok-secret"))


def test_parse_range():
    assert parse_range(None, 100) is None
    assert parse_range("bytes=0-9", 100) == (0, 9)
    assert parse_range("bytes=90-", 100) == (90, 99)
    assert parse_range("bytes=-10", 100) == (90, 99)
    assert parse_range("bytes=50-500", 100) == (50, 99)
    assert parse_range("bytes=100-", 100) == "unsatisfiable"
    assert parse_range("bytes=-0", 100) == "unsatisfiable"
    assert parse_range("bytes=0-1,5-6", 100) is None
    assert parse_range("items=0-1", 100) is None
    assert parse_range("bytes=9-3", 100) is None


def test_settings_urls(tmp_path, monkeypatch):
    s = Settings(state_dir=tmp_path, host="192.168.1.20", port=8453)
    assert s.link_url() == "wss://192.168.1.20:8453/studio-link/v1"
    assert s.pair_url() == "https://192.168.1.20:8453/studio-link/v1/pair"
    assert s.refresh_url() == "https://192.168.1.20:8453/studio-link/v1/refresh"
    from sarae_agent.phone.gateway import settings as settings_module
    monkeypatch.setattr(settings_module, "lan_address", lambda: "10.0.0.7")
    assert Settings(state_dir=tmp_path).link_url() == "wss://10.0.0.7:8453/studio-link/v1"
    assert Settings(state_dir=tmp_path, host="fe80::1").base_url() == "https://[fe80::1]:8453"


def test_certificate_made_once_and_kept(tmp_path):
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    pin = ensure_certificate(cert, key, ["192.168.1.20", "127.0.0.1", "localhost"])
    assert len(pin) == 64 and pin == cert_pin(cert)
    assert ensure_certificate(cert, key, ["10.0.0.1"]) == pin  # a new LAN address keeps the pin
    key.write_text("broken", encoding="utf-8")
    assert ensure_certificate(cert, key, ["127.0.0.1"]) != pin  # unreadable: a new one


def test_hash_cache_shared_and_persistent(tmp_path):
    calls: list[Path] = []
    gate = threading.Event()

    def slow_hash(path: Path) -> str:
        calls.append(path)
        gate.wait(5)
        import hashlib
        return hashlib.sha256(path.read_bytes()).hexdigest()

    f = tmp_path / "a.bin"
    f.write_bytes(b"x" * 1000)
    cache = HashCache(tmp_path / "db.sqlite3", hasher=slow_hash)
    results: list = []
    threads = [threading.Thread(target=lambda: results.append(cache.sha256(f))) for _ in range(4)]
    for t in threads:
        t.start()
    gate.set()
    for t in threads:
        t.join(5)
    assert len(calls) == 1 and len({r[0] for r in results}) == 1
    again = HashCache(tmp_path / "db.sqlite3", hasher=slow_hash)  # a restart reads the stored hash
    assert again.sha256(f)[0] == results[0][0] and len(calls) == 1


def test_asset_ids(tmp_path):
    registry = AssetRegistry(HashCache(tmp_path / "db.sqlite3"))
    f = tmp_path / "Clip Tên.MP4"
    f.write_bytes(b"video bytes")
    published = registry.publish(f, "video")
    assert ASSET_ID.match(published.id) and published.mime == "video/mp4"
    entry = codec.encode(published.entry())
    assert entry["url"] == f"/studio-link/v1/assets/{published.id}/content?rev={published.sha256[:16]}"
    assert "headers" not in entry and str(tmp_path) not in json.dumps(entry)
    assert str(tmp_path) not in repr(published)
    assert registry.get("../" + published.id) is None
