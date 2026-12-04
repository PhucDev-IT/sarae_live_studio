"""Studio Link server (sarae_agent.phone.gateway) end to end on 127.0.0.1 with TLS and a pinned self-signed
certificate: invite, pairing, the WSS link, requests, events, assets, status and revocation, with a mock phone."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import ssl
import threading

import httpx
import pytest
from websockets.exceptions import InvalidStatus

from phone_gateway_helpers import Phones, PhoneLoop, Running, start_server, wait_for
from sarae_agent.phone.api import PhoneError, phone_link, set_phone_link
from sarae_agent.phone.gateway import StudioLinkServer
from sarae_agent.phone.gateway import models as m
from sarae_agent.phone.gateway.tls import cert_pin


@pytest.fixture()
def running(home):
    server, config, clock, port = start_server()
    assert server.status()["running"], server.status()["error"]
    loop = PhoneLoop()
    try:
        yield Running(server, config, clock, Phones(server, f"https://127.0.0.1:{port}", loop), port)
    finally:
        server.stop()
        loop.close()


def text_source_op(source_id: str = "title", text: str = "Xin chào") -> dict:
    return {"op": "source.upsert", "source": {"kind": "text", "id": source_id, "text": text}}


# ---------------------------------------------------------------------- lifecycle and invite


def test_disabled_server_does_not_start(home):
    server, _config, _clock, _port = start_server(enabled=False)
    try:
        status = server.status()
        assert status["enabled"] is False and status["running"] is False and status["devices"] == []
        with pytest.raises(PhoneError) as e:
            server.create_invite()
        assert e.value.code == "not_running"
        assert server.connected_devices() == []
        with pytest.raises(PhoneError) as e:
            server.request("dev_x", "status.get")
        assert e.value.code == "not_running"
    finally:
        server.stop()


def test_phone_link_factory_builds_the_server(home):
    from sarae_agent.config import ConfigStore

    set_phone_link(None)
    try:
        link = phone_link(ConfigStore())
        assert isinstance(link, StudioLinkServer) and phone_link(None) is link
        assert link.status()["running"] is False
    finally:
        set_phone_link(None)


def test_invite_qr_matches_the_app(running):
    invite = running.server.create_invite()
    qr = json.loads(invite["qr"])
    # exactly the app's PairingInvite (protocol/fixtures/pairing-invite.json)
    assert set(qr) == {"name", "link_url", "pair_url", "code", "tls_pin_sha256"}
    assert qr["name"] == "Test studio" and qr["code"] == invite["code"]
    assert qr["link_url"] == f"wss://127.0.0.1:{running.port}/studio-link/v1"
    assert qr["pair_url"] == f"https://127.0.0.1:{running.port}/studio-link/v1/pair"
    assert re.fullmatch(r"[0-9a-f]{64}", qr["tls_pin_sha256"])
    from sarae_agent.config import paths
    assert qr["tls_pin_sha256"] == cert_pin(paths.phone / "tls-cert.pem")
    assert re.fullmatch(r"[0-9A-Z]{4}-[0-9A-Z]{5}-[0-9A-Z]{5}", invite["code"])
    assert invite["expires_at"].endswith("Z")
    status = running.server.status()
    assert status["tls_pin"] == qr["tls_pin_sha256"] and status["link_url"] == qr["link_url"]
    assert status["pair_url"] == qr["pair_url"] and status["error"] is None
    assert invite["code"] not in json.dumps(status)


def test_restart_keeps_certificate_and_pairings(running):
    dev = running.phones.paired()
    pin = running.server.status()["tls_pin"]
    running.server.stop()
    assert running.server.status()["running"] is False
    assert running.server.connected_devices() == []
    running.loop.run(dev.wait_closed())
    running.server.start()
    assert running.server.status()["tls_pin"] == pin
    running.loop.run(dev.connect())
    wait_for(lambda: running.server.connected_devices() == [dev.device_id])
    assert running.server.request(dev.device_id, "status.get")["snapshot"]["revision"] == 0


def test_port_in_use_is_reported(home):
    first, _c, _k, port = start_server()
    try:
        second, _c2, _k2, _ = start_server(port=port)
        status = second.status()
        assert status["running"] is False and str(port) in status["error"]
        second.stop()
    finally:
        first.stop()


# ---------------------------------------------------------------------- the whole path


def test_end_to_end(running, tmp_path):
    server, loop = running.server, running.loop
    connected: list[tuple[str, str]] = []
    events: list[tuple[str, str, dict, str]] = []
    server.on_device_connected(lambda d: connected.append((d, threading.current_thread().name)))
    server.on_event(lambda d, t, data: events.append((d, t, data, threading.current_thread().name)))

    dev = running.phones.paired(name="Xiaomi phòng live")
    assert dev.device_id.startswith("dev_")
    wait_for(lambda: connected)
    assert connected[0][0] == dev.device_id and connected[0][1].startswith("phone-listener")
    assert server.connected_devices() == [dev.device_id]

    # request / patch round trip
    snapshot = server.request(dev.device_id, "status.get")["snapshot"]
    assert snapshot["revision"] == 0 and snapshot["health"] == "healthy"
    result = server.patch(dev.device_id, [text_source_op()])
    assert result == {"revision": 1}
    assert loop.call(lambda: [s.id for s in dev.document.sources]) == ["title"]
    doc = server.request(dev.device_id, "document.get")["document"]
    assert doc["revision"] == 1 and doc["sources"][0]["text"] == "Xin chào"
    with pytest.raises(PhoneError) as e:
        server.request(dev.device_id, "program.set_scene", {"scene_id": "nope"})
    assert e.value.code == "not_found" and not e.value.retryable

    # events reach the listener on its worker thread, in order
    loop.run(dev.emit("source.state", {"source_id": "title", "state": "active"}))
    loop.run(dev.emit_status())
    wait_for(lambda: any(t == "status" for _, t, _, _ in events))
    types = [t for _, t, _, _ in events]
    assert types.index("document.changed") < types.index("source.state") < types.index("status")
    assert all(name.startswith("phone-listener") for *_, name in events)
    state = next(data for _, t, data, _ in events if t == "source.state")
    assert state == {"source_id": "title", "state": "active"}

    # the desktop page
    status = server.status()
    (device,) = status["devices"]
    assert set(device) == {"device_id", "name", "app_version", "online", "last_seen_at", "health", "control_locked",
                           "lock_reason", "revision", "program_scene", "sources"}
    assert device["device_id"] == dev.device_id and device["name"] == "Xiaomi phòng live"
    assert device["online"] is True and device["health"] == "healthy" and device["revision"] == 1
    assert device["app_version"] == "3.0.0" and device["last_seen_at"].endswith("Z")
    assert device["program_scene"] == "main" and device["control_locked"] is False
    assert device["sources"] == [{"id": "title", "state": "active", "kind": "text"}]

    # assets: publish, sync with Range + If-Range, verified by SHA-256
    video = tmp_path / "clip.mp4"
    video.write_bytes(os.urandom(3 * 1024 * 1024 + 17))
    voice = tmp_path / "voice.wav"
    voice.write_bytes(b"RIFF" + os.urandom(20_000))
    vid, aid = server.publish_file(video, "video"), server.publish_file(voice, "audio")
    sha = hashlib.sha256(video.read_bytes()).hexdigest()
    assert vid == "video_" + sha[:32] and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", vid)
    assert aid.startswith("audio_")
    assert server.ensure_assets(dev.device_id, [vid, aid]) is True
    assert loop.call(lambda: dict(dev.assets)) == {vid: sha, aid: hashlib.sha256(voice.read_bytes()).hexdigest()}
    assert loop.call(lambda: dev.asset_bytes[vid]) == video.read_bytes()
    ranges = loop.call(lambda: [r for r in dev.range_requests if r[0] == vid])
    half = video.stat().st_size // 2
    assert ranges == [(vid, 206, f"bytes 0-{half - 1}/{video.stat().st_size}"),
                      (vid, 206, f"bytes {half}-{video.stat().st_size - 1}/{video.stat().st_size}")]
    syncs = loop.call(lambda: sum(1 for _, t in dev.received if t == "assets.sync"))
    assert syncs == 1
    # already on the phone in this link session: nothing is sent again
    assert server.ensure_assets(dev.device_id, [aid, vid]) is True
    assert loop.call(lambda: sum(1 for _, t in dev.received if t == "assets.sync")) == 1
    sync = loop.call(lambda: next(t for t in dev.received if t[1] == "assets.sync"))
    assert sync[0].startswith("s-")

    # revoke closes the link with 4403 and the token stops working
    server.revoke(dev.device_id)
    assert loop.run(dev.wait_closed()) == 4403
    wait_for(lambda: server.connected_devices() == [])
    with pytest.raises(InvalidStatus) as e:
        loop.run(dev.open_socket())
    assert e.value.response.status_code == 401
    assert server.status()["devices"] == []
    with pytest.raises(PhoneError) as e:
        server.revoke("dev_unknown")
    assert e.value.code == "not_found"


def test_reconnect_fires_connected_again(running):
    connected: list[str] = []
    running.server.on_device_connected(connected.append)
    dev = running.phones.paired()
    wait_for(lambda: len(connected) == 1)
    running.loop.run(dev.drop())
    wait_for(lambda: running.server.connected_devices() == [])
    running.loop.run(dev.connect())
    wait_for(lambda: len(connected) == 2)
    assert connected == [dev.device_id, dev.device_id]


# ---------------------------------------------------------------------- errors


def test_offline_unsupported_and_locked(running):
    server, loop = running.server, running.loop
    dev = running.phones.paired()
    with pytest.raises(PhoneError) as e:
        server.request(dev.device_id, "output.start", {"output_id": "camera"})  # not in the phone's capabilities
    assert e.value.code == "unsupported"
    assert loop.call(lambda: all(t != "output.start" for _, t in dev.received))

    loop.run(dev.set_lock(True, "Panic"))
    wait_for(lambda: server.status()["devices"][0]["control_locked"])
    with pytest.raises(PhoneError) as e:
        server.patch(dev.device_id, [text_source_op()])
    assert e.value.code == "control_locked" and e.value.retryable
    device = server.status()["devices"][0]
    assert device["control_locked"] is True and device["lock_reason"] == "Panic"
    loop.run(dev.set_lock(False))
    wait_for(lambda: not server.status()["devices"][0]["control_locked"])
    assert server.patch(dev.device_id, [text_source_op()])["revision"] == 1

    loop.run(dev.close())
    wait_for(lambda: server.connected_devices() == [])
    with pytest.raises(PhoneError) as e:
        server.patch(dev.device_id, [text_source_op()])
    assert e.value.code == "offline" and e.value.retryable
    assert server.status()["devices"][0]["online"] is False
    with pytest.raises(PhoneError) as e:
        server.request("dev_nobody", "status.get")
    assert e.value.code == "offline"


def test_request_timeout(running):
    dev = running.phones.paired()
    running.loop.call(lambda: setattr(dev, "hold_responses", True))
    with pytest.raises(PhoneError) as e:
        running.server.request(dev.device_id, "status.get", timeout=0.3)
    assert e.value.code == "timeout" and e.value.retryable
    running.loop.call(lambda: setattr(dev, "hold_responses", False))


def test_request_resent_after_drop_runs_once(running):
    """A request whose answer was lost is re-sent with the same id after the reconnect; the phone runs it once."""
    server, loop = running.server, running.loop
    dev = running.phones.paired()
    loop.call(lambda: dev.drop_before_response.add("document.patch"))
    result: dict = {}

    def call() -> None:
        result["res"] = server.patch(dev.device_id, [text_source_op()], timeout=10)

    t = threading.Thread(target=call)
    t.start()
    loop.run(dev.wait_closed())
    wait_for(lambda: server.connected_devices() == [])
    loop.run(dev.connect())
    t.join(10)
    assert result["res"] == {"revision": 1}
    ids = loop.call(lambda: [rid for rid, typ in dev.received if typ == "document.patch"])
    assert len(ids) == 2 and ids[0] == ids[1]
    assert loop.call(lambda: dev.executed[ids[0]]) == 1


def test_secrets_are_sent_beside_the_ops(running):
    dev = running.phones.paired()
    op = {"op": "source.upsert", "source": {"kind": "stream", "id": "avatar", "url": "srt://192.0.2.1:9000",
                                            "secret_ref": "s1"}}
    running.server.patch(dev.device_id, [op], secrets={"s1": {"passphrase": "passphrase-0123456789"}})
    assert running.loop.call(lambda: dev.secrets["s1"].passphrase) == "passphrase-0123456789"


# ---------------------------------------------------------------------- assets


def test_failed_job_returns_false_and_is_resent(running, tmp_path):
    server, loop = running.server, running.loop
    dev = running.phones.paired()
    path = tmp_path / "a.png"
    path.write_bytes(b"\x89PNG" + os.urandom(5000))
    aid = server.publish_file(path, "image")
    original = dev._fetch

    async def broken(entry):
        return None, "checksum_mismatch"

    loop.call(lambda: setattr(dev, "_fetch", broken))
    assert server.ensure_assets(dev.device_id, [aid], timeout=10) is False
    loop.call(lambda: setattr(dev, "_fetch", original))
    assert server.ensure_assets(dev.device_id, [aid], timeout=10) is True
    assert loop.call(lambda: sum(1 for _, t in dev.received if t == "assets.sync")) == 2


def test_assets_sent_again_in_a_new_link_session_or_when_missing(running, tmp_path):
    server, loop = running.server, running.loop
    dev = running.phones.paired()
    path = tmp_path / "a.mp4"
    path.write_bytes(os.urandom(4096))
    vid = server.publish_file(path, "video")
    assert server.ensure_assets(dev.device_id, [vid])
    assert server.ensure_assets(dev.device_id, [vid])
    count = lambda: loop.call(lambda: sum(1 for _, t in dev.received if t == "assets.sync"))  # noqa: E731
    assert count() == 1
    # resumed session: still known
    loop.run(dev.drop())
    wait_for(lambda: server.connected_devices() == [])
    loop.run(dev.connect(resume=True))
    wait_for(lambda: server.connected_devices() == [dev.device_id])
    assert server.ensure_assets(dev.device_id, [vid]) and count() == 1
    # the phone reports it missing: sent again
    loop.run(dev.emit("asset.missing", {"asset_id": vid}))
    wait_for(lambda: not server._bridge(_sent_check(dev.device_id, vid), 2))
    assert server.ensure_assets(dev.device_id, [vid]) and count() == 2
    # a new link session (app restarted): sent again
    loop.run(dev.close())
    wait_for(lambda: server.connected_devices() == [])
    loop.run(dev.connect(resume=False))
    wait_for(lambda: server.connected_devices() == [dev.device_id])
    assert server.ensure_assets(dev.device_id, [vid]) and count() == 3


def _sent_check(device_id: str, asset_id: str):
    async def check(gw) -> bool:
        return asset_id in gw.controller.control(device_id).assets_sent

    return check


def test_publish_file_ids(running, tmp_path):
    server = running.server
    a, b = tmp_path / "a.mp4", tmp_path / "copy.mp4"
    data = os.urandom(10_000)
    a.write_bytes(data)
    b.write_bytes(data)
    first = server.publish_file(a, "video")
    cache = server._assets().cache
    computed = cache.computed
    assert server.publish_file(a, "video") == first and cache.computed == computed  # same path+size+mtime
    assert server.publish_file(b, "video") == first  # same bytes, same id
    assert server.publish_file(a, "image") != first  # the kind is part of the id
    with pytest.raises(PhoneError) as e:
        server.publish_file(tmp_path / "missing.mp4", "video")
    assert e.value.code == "not_found"
    with pytest.raises(PhoneError) as e:
        server.publish_file(a, "document")  # type: ignore[arg-type]
    assert e.value.code == "bad_request"
    with pytest.raises(PhoneError) as e:
        server.ensure_assets("dev_x", ["video_" + "0" * 32])
    assert e.value.code == "not_found"


def test_asset_http_serving(running, tmp_path):
    server, loop = running.server, running.loop
    dev = running.phones.paired(connect=False)
    path = tmp_path / "clip.mp4"
    data = os.urandom(2 * 1024 * 1024 + 5)
    path.write_bytes(data)
    vid = server.publish_file(path, "video")
    sha = hashlib.sha256(data).hexdigest()
    url = f"https://127.0.0.1:{running.port}/studio-link/v1/assets/{vid}/content"
    auth = {"Authorization": f"Bearer {dev.token}"}
    etag = f'"{sha}"'
    with httpx.Client(verify=False, timeout=10) as c:
        r = c.get(url, headers=auth, params={"rev": sha[:16]})
        assert r.status_code == 200 and r.content == data and r.headers["etag"] == etag
        assert r.headers["content-length"] == str(len(data)) and r.headers["accept-ranges"] == "bytes"
        assert r.headers["content-type"].startswith("video/mp4")
        r = c.get(url, headers={**auth, "Range": "bytes=1048576-"})
        assert r.status_code == 206 and r.content == data[1048576:]
        assert r.headers["content-range"] == f"bytes 1048576-{len(data) - 1}/{len(data)}"
        r = c.get(url, headers={**auth, "Range": "bytes=10-19", "If-Range": '"another"'})
        assert r.status_code == 200 and r.content == data  # stale partial copy: the whole file
        r = c.get(url, headers={**auth, "Range": f"bytes={len(data)}-"})
        assert r.status_code == 416 and r.headers["content-range"] == f"bytes */{len(data)}"
        r = c.head(url, headers=auth)
        assert r.status_code == 200 and r.content == b""
        r = c.get(url, headers=auth, params={"rev": "0" * 16})
        assert r.status_code == 409
        # no token, a bad token, a token in the URL
        assert c.get(url).status_code == 401
        assert c.get(url, headers={"Authorization": "Bearer nope"}).status_code == 401
        r = c.get(url, params={"token": dev.token})
        assert r.status_code == 400 and r.json()["error"]["code"] == "token_in_url"
        for bad in ["video_" + "0" * 32, "..%2F..%2Fconfig.json", "clip"]:
            r = c.get(f"https://127.0.0.1:{running.port}/studio-link/v1/assets/{bad}/content", headers=auth)
            assert r.status_code == 404 and str(tmp_path) not in r.text
        # the file changed after it was published: the id no longer serves it
        path.write_bytes(os.urandom(100))
        assert c.get(url, headers=auth).status_code == 404


# ---------------------------------------------------------------------- link security


def test_link_refuses_bad_tokens_and_tokens_in_url(running):
    loop = running.loop
    dev = running.phones.paired(connect=False)

    def refused(**kwargs) -> int:
        with pytest.raises(InvalidStatus) as e:
            loop.run(dev.open_socket(**kwargs))
        return e.value.response.status_code

    assert refused(headers={}) == 401
    assert refused(headers={"Authorization": "Bearer not-a-token"}) == 401
    assert refused(headers={"Authorization": f"Basic {dev.token}"}) == 401
    assert refused(url=dev._ws_url() + f"?token={dev.token}") == 400


def test_pairing_rules(running):
    loop = running.loop
    invite = running.server.create_invite()
    pin = json.loads(invite["qr"])["tls_pin_sha256"]
    first = running.phones.device(pin)
    assert loop.run(first.pair(invite["code"])).status_code == 200
    again = running.phones.device(pin)
    r = loop.run(again.pair(invite["code"]))
    assert r.status_code == 410 and r.json()["error"]["code"] == "code_used"
    # loosely typed codes work
    code = running.server.create_invite()["code"]
    assert loop.run(running.phones.device(pin).pair(" " + code.replace("-", " ").lower() + " ")).status_code == 200
    # an expired code
    code = running.server.create_invite()["code"]
    running.clock.advance(5 * 60 + 1)
    r = loop.run(running.phones.device(pin).pair(code))
    assert r.status_code == 410 and r.json()["error"]["code"] == "code_expired"
    # a server whose certificate does not match the pin
    bad = running.phones.device("0" * 64)
    with pytest.raises(ssl.SSLError):
        loop.run(bad.pair(running.server.create_invite()["code"]))


def test_pairing_rate_limit(running):
    loop = running.loop
    pin = running.server.status()["tls_pin"]
    for _ in range(10):
        assert loop.run(running.phones.device(pin).pair("ZZZZ-ZZZZZ-ZZZZZ")).status_code == 400
    r = loop.run(running.phones.device(pin).pair(running.server.create_invite()["code"]))
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


def test_refresh_rotation_and_reuse(running):
    loop = running.loop
    dev = running.phones.paired()
    old_refresh = dev.refresh_token
    assert loop.run(dev.refresh()).status_code == 200
    dev.refresh_token, new_refresh = old_refresh, dev.refresh_token
    r = loop.run(dev.refresh())
    assert r.status_code == 401 and r.json()["error"]["code"] == "token_reused"
    assert loop.run(dev.wait_closed()) == 4403
    dev.refresh_token = new_refresh
    assert loop.run(dev.refresh()).status_code == 401


def test_frame_over_one_mib_closes(running):
    dev = running.phones.paired()
    running.loop.run(dev.ws.send('{"op":"ping","t":1,"pad":"' + "a" * (1 << 20) + '"}'))
    assert running.loop.run(dev.wait_closed()) == 1009
    wait_for(lambda: running.server.connected_devices() == [])


def test_hello_must_match_the_token(running):
    loop = running.loop
    dev = running.phones.paired(connect=False)

    async def wrong_hello() -> int | None:
        import asyncio

        from sarae_agent.phone.gateway import codec

        ws = await dev.open_socket()
        hello = dev.hello()
        hello.device_id = "dev_someone_else"
        await ws.send(codec.encode_frame(hello))
        try:
            await asyncio.wait_for(ws.recv(), 5)
        except Exception:
            pass
        return ws.close_code

    assert loop.run(wrong_hello()) == 4400


def test_presence_goes_stale_without_status(running):
    server, loop = running.server, running.loop
    dev = running.phones.paired()
    loop.run(dev.emit_status(health="degraded"))
    wait_for(lambda: server.status()["devices"][0]["health"] == "degraded")
    running.clock.advance(11)  # two 5 s status intervals missed
    device = server.status()["devices"][0]
    assert device["online"] is True and device["health"] == "unknown"


def test_no_token_code_or_secret_in_logs(running, caplog):
    caplog.set_level(logging.DEBUG)
    server, loop = running.server, running.loop
    invite = server.create_invite()
    pin = json.loads(invite["qr"])["tls_pin_sha256"]
    dev = running.phones.device(pin)
    wrong = invite["code"][:-1] + ("0" if invite["code"][-1] != "0" else "1")
    assert loop.run(dev.pair(wrong)).status_code == 400
    assert loop.run(dev.pair(invite["code"])).status_code == 200
    first_token, first_refresh = dev.token, dev.refresh_token
    assert loop.run(dev.refresh()).status_code == 200
    loop.run(dev.connect())
    wait_for(lambda: server.connected_devices() == [dev.device_id])
    with pytest.raises(InvalidStatus):
        loop.run(dev.open_socket(url=dev._ws_url() + f"?token={dev.token}"))
    with pytest.raises(InvalidStatus):
        loop.run(dev.open_socket(headers={"Authorization": "Bearer wrong-secret-token-value"}))
    op = {"op": "source.upsert", "source": {"kind": "stream", "id": "avatar", "url": "srt://x:1", "secret_ref": "s1"}}
    server.patch(dev.device_id, [op], secrets={"s1": {"passphrase": "srt-passphrase-do-not-log"}})
    loop.run(dev.emit_status())
    server.revoke(dev.device_id)
    loop.run(dev.wait_closed())
    client_side = ("websockets.client", "httpx", "httpcore")
    text = "\n".join(f"{r.name} {r.getMessage()}" for r in caplog.records if not r.name.startswith(client_side))
    assert dev.device_id in text  # logging did happen
    for value in (invite["code"], wrong, first_token, first_refresh, dev.token, dev.refresh_token,
                  "wrong-secret-token-value", "srt-passphrase-do-not-log"):
        assert value not in text
    for part in invite["code"].split("-")[1:]:
        assert part not in text
    assert m.Secret(passphrase="x").__repr__() == "Secret(***)"
