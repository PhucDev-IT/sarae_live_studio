"""studio.phone.* (desktop "Điện thoại" page) and choosing the phone as the LIVE output, against a fake PhoneLink."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from sarae_agent.config import ConfigStore
from sarae_agent.phone.api import PhoneError, set_phone_link
from sarae_agent.studio.models import StudioError
from sarae_agent.studio.phone import StudioPhone
from sarae_agent.studio.replies import ReplyDesk
from sarae_agent.studio.transport import METHODS, StudioTransport


class FakeLink:
    def __init__(self, config):
        self.config = config
        self.running = False
        self.calls: list[str] = []
        self.devices = [{"device_id": "dev-1", "name": "Xiaomi phòng live", "app_version": "3.0.0", "online": True,
                         "last_seen_at": "2026-12-04T08:00:00Z", "health": "healthy", "control_locked": False,
                         "lock_reason": None, "revision": 4, "program_scene": "live", "sources": []}]

    def start(self):
        self.calls.append("start")
        if self.config.get().phone.enabled:
            self.running = True

    def stop(self):
        self.calls.append("stop")
        self.running = False

    def status(self):
        port = self.config.get().phone.port
        return {"enabled": self.config.get().phone.enabled, "running": self.running, "error": None,
                "link_url": f"wss://192.168.1.5:{port}/studio-link/v1" if self.running else None,
                "pair_url": f"https://192.168.1.5:{port}/studio-link/v1/pair" if self.running else None,
                "tls_pin": "ab" * 32 if self.running else None, "devices": [dict(d) for d in self.devices]}

    def create_invite(self):
        if not self.running:
            raise PhoneError("not_running")
        return {"code": "K7P-29Q", "expires_at": "2026-12-04T08:10:00Z", "qr": '{"name":"Sarae","code":"K7P-29Q"}'}

    def revoke(self, device_id):
        if not any(d["device_id"] == device_id for d in self.devices):
            raise PhoneError("not_found")
        self.devices = [d for d in self.devices if d["device_id"] != device_id]


@pytest.fixture()
def links():
    made: list[FakeLink] = []

    def factory(config):
        made.append(FakeLink(config))
        return made[-1]

    set_phone_link(None, factory)
    yield made
    set_phone_link(None)


@pytest.fixture()
def phone(home, links):
    return StudioPhone(ConfigStore())


def transport_with(phone, *, licensed=True, live=False):
    transport = StudioTransport(SimpleNamespace())
    transport.phone = phone
    transport.live = SimpleNamespace(engine=SimpleNamespace(active=live))
    transport.account = SimpleNamespace(licensed=lambda: licensed, status=lambda: {"reason": "expired"})
    return transport


def test_methods_are_listed_and_licensed_like_their_neighbours(phone):
    assert {"studio.phone.status", "studio.phone.configure", "studio.phone.invite", "studio.phone.revoke"} <= set(METHODS)
    with pytest.raises(StudioError) as caught:
        transport_with(phone, licensed=False).dispatch("studio.phone.status", {})
    assert caught.value.code == "LICENSE_REQUIRED"
    # a running LIVE never loses what it uses
    assert transport_with(phone, licensed=False, live=True).dispatch("studio.phone.status", {})["running"] is False
    bare = StudioTransport(SimpleNamespace())
    with pytest.raises(StudioError) as caught:
        bare.dispatch("studio.phone.status", {})
    assert caught.value.code == "PHONE_UNAVAILABLE"


def test_status_shows_saved_settings_and_devices_without_secrets(phone, links):
    status = transport_with(phone).dispatch("studio.phone.status", {})
    assert status["enabled"] is False and status["running"] is False and status["port"] == 8453
    assert status["name"] == "Sarae Live Studio" and status["voice_output"] == "obs"
    assert status["devices"][0]["device_id"] == "dev-1" and "token" not in str(status)
    with pytest.raises(StudioError):
        transport_with(phone).dispatch("studio.phone.status", {"x": 1})


def test_configure_saves_and_starts_or_stops_the_link(phone, links):
    t = transport_with(phone)
    status = t.dispatch("studio.phone.configure", {"enabled": True, "name": "  Máy phòng live  "})
    link = links[0]
    assert status["running"] is True and status["link_url"].startswith("wss://") and link.calls == ["start"]
    assert phone.config.get().phone.enabled and phone.config.get().phone.name == "Máy phòng live"
    assert ConfigStore().get().phone.enabled, "persisted"
    t.dispatch("studio.phone.configure", {"name": "Đổi tên"})  # same port: no restart
    assert link.calls == ["start", "start"]
    t.dispatch("studio.phone.configure", {"port": 9000})
    assert link.calls[-2:] == ["stop", "start"] and t.dispatch("studio.phone.status", {})["port"] == 9000
    status = t.dispatch("studio.phone.configure", {"enabled": False})
    assert status["running"] is False and link.calls[-1] == "stop" and not phone.config.get().phone.enabled


@pytest.mark.parametrize("params, field", [({"enabled": "yes"}, "enabled"), ({"port": 80}, "port"),
                                           ({"port": "8453"}, "port"), ({"port": True}, "port"),
                                           ({"name": "  "}, "name"), ({"name": "x" * 81}, "name")])
def test_configure_rejects_bad_values(phone, params, field):
    with pytest.raises(StudioError) as caught:
        transport_with(phone).dispatch("studio.phone.configure", params)
    assert caught.value.code == "VALIDATION_ERROR" and caught.value.details["field"] == field
    with pytest.raises(StudioError) as caught:
        transport_with(phone).dispatch("studio.phone.configure", {"host": "1.2.3.4"})
    assert caught.value.code == "VALIDATION_ERROR"
    assert phone.config.get().phone.port == 8453


def test_live_on_the_phone_keeps_the_server_on(home, links):
    config = ConfigStore()
    config.update({"phone": {"enabled": True}, "audio": {"voice_output": "phone"}})
    live = {"on": True}
    phone = StudioPhone(config, live_running=lambda: live["on"])
    for params in ({"enabled": False}, {"port": 9001}):
        with pytest.raises(StudioError) as caught:
            phone.configure(params)
        assert caught.value.code == "SESSION_LIVE"
    phone.configure({"name": "Đổi tên khi đang LIVE"})  # harmless
    assert config.get().phone.enabled and config.get().phone.port == 8453
    live["on"] = False
    assert phone.configure({"enabled": False})["enabled"] is False


def test_invite_needs_the_server_on_and_returns_the_qr_text(phone, links):
    t = transport_with(phone)
    with pytest.raises(StudioError) as caught:
        t.dispatch("studio.phone.invite", {})
    assert caught.value.code == "PHONE_DISABLED"
    t.dispatch("studio.phone.configure", {"enabled": True})
    assert t.dispatch("studio.phone.invite", {}) == {"code": "K7P-29Q", "expires_at": "2026-12-04T08:10:00Z",
                                                    "qr": '{"name":"Sarae","code":"K7P-29Q"}'}
    links[0].running = False  # listener failed (port taken, ...)
    with pytest.raises(StudioError) as caught:
        t.dispatch("studio.phone.invite", {})
    assert caught.value.code == "PHONE_NOT_RUNNING" and caught.value.details == {"reason": "not_running"}


def test_revoke_removes_the_device(phone, links):
    t = transport_with(phone)
    assert t.dispatch("studio.phone.revoke", {"device_id": "dev-1"})["devices"] == []
    with pytest.raises(StudioError) as caught:
        t.dispatch("studio.phone.revoke", {"device_id": "dev-1"})
    assert caught.value.code == "PHONE_NOT_FOUND"
    for bad in ({}, {"device_id": ""}, {"device_id": 3}, {"device_id": "a", "x": 1}):
        with pytest.raises(StudioError) as caught:
            t.dispatch("studio.phone.revoke", bad)
        assert caught.value.code == "VALIDATION_ERROR"


def test_core_starts_the_link_only_when_turned_on_and_stops_it_on_close(home, links):
    config = ConfigStore()
    off = StudioPhone(config)
    off.start()
    off.close()
    assert links == [], "turned off: the server is never made"
    config.update({"phone": {"enabled": True}})
    on = StudioPhone(config)
    on.start()
    assert links[0].running and links[0].calls == ["start"]
    on.close()
    assert not links[0].running and links[0].calls == ["start", "stop"]
    on.start()  # a late startup thread after shutdown
    assert links[0].calls == ["start", "stop"]


def test_status_without_the_server_module_still_answers(home, monkeypatch):
    import sarae_agent.studio.phone as phone_module

    def missing(_config):
        raise ImportError("no gateway")

    monkeypatch.setattr(phone_module, "phone_link", missing)
    status = StudioPhone(ConfigStore()).status()
    assert status["running"] is False and status["devices"] == [] and "chưa có" in status["error"]


# --- the LIVE output: config.audio.voice_output == "phone" ------------------------------------------
def desk_for(config, *, active=False):
    calls = []
    engine = SimpleNamespace(active=active, store=SimpleNamespace(load=lambda: SimpleNamespace(dual_mode=False)),
                             config=None, dual_mode=None)
    live = SimpleNamespace(config=config, engine=engine,
                           obs=SimpleNamespace(reconnect_later=lambda: calls.append("reconnect")),
                           obs_status=lambda: calls.append("obs_status"))
    return SimpleNamespace(live=live, audio=lambda: {"voice_output": config.get().audio.voice_output}), calls


def test_choosing_the_phone_needs_the_server_turned_on(home):
    config = ConfigStore()
    desk, calls = desk_for(config)
    with pytest.raises(StudioError) as caught:
        ReplyDesk.audio_configure(desk, {"voice_output": "phone"})
    assert caught.value.code == "PHONE_DISABLED" and "Điện thoại" in caught.value.message
    assert config.get().audio.voice_output == "obs" and calls == []
    with pytest.raises(StudioError) as caught:
        ReplyDesk.audio_configure(desk, {"voice_output": "tv"})
    assert caught.value.code == "VALIDATION_ERROR"


def test_switching_to_and_from_the_phone_reconnects_like_the_virtual_camera(home):
    config = ConfigStore()
    config.update({"phone": {"enabled": True}})
    desk, calls = desk_for(config)
    assert ReplyDesk.audio_configure(desk, {"voice_output": "phone"}) == {"voice_output": "phone"}
    assert calls == ["reconnect", "obs_status"] and desk.live.engine.dual_mode is False
    ReplyDesk.audio_configure(desk, {"voice_output": "phone"})  # unchanged: nothing reconnects
    assert calls == ["reconnect", "obs_status"]
    ReplyDesk.audio_configure(desk, {"voice_output": "device"})
    ReplyDesk.audio_configure(desk, {"voice_output": "obs"})
    assert calls.count("reconnect") == 3 and config.get().audio.voice_output == "obs"
    config.update({"phone": {"enabled": False}, "audio": {"voice_output": "phone"}})
    ReplyDesk.audio_configure(desk, {"voice_output": "obs"})  # leaving the phone never needs the server


def test_no_switch_to_or_from_the_phone_during_a_live(home):
    config = ConfigStore()
    config.update({"phone": {"enabled": True}})
    desk, calls = desk_for(config, active=True)
    with pytest.raises(StudioError) as caught:
        ReplyDesk.audio_configure(desk, {"voice_output": "phone"})
    assert caught.value.code == "SESSION_LIVE" and config.get().audio.voice_output == "obs" and calls == []
