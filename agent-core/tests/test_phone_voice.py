"""Phone output: the AI voice plays on the phone as the audio_file source sarae.voice (fake PhoneLink)."""
from __future__ import annotations

import logging
import threading
import time

import pytest

from sarae_agent.config import ConfigStore
from sarae_agent.errors import AgentError
from sarae_agent.obs.controller import ObsController
from sarae_agent.phone.api import PhoneError, set_phone_link
from sarae_agent.phone.voice import ENDED, PLAYING, STOPPED, PhoneVoicePlayer
from sarae_agent.voice.tts import VoiceService
from test_phone_feed import DEV, Clock, FakePhone

VOICE = "sarae.voice"
SOURCE = "Sarae Voice"


@pytest.fixture()
def phone(home):
    fake = FakePhone()
    set_phone_link(fake)
    yield fake
    set_phone_link(None)


@pytest.fixture()
def mp3(tmp_path):
    def make(name="cau-1"):
        path = tmp_path / f"{name}.mp3"
        path.write_bytes(b"ID3" + name.encode())
        return str(path)
    return make


@pytest.fixture()
def player(phone):
    clock = Clock()
    config = ConfigStore()
    config.update({"audio": {"voice_output": "phone"}})
    p = PhoneVoicePlayer(config, clock=clock, duration=lambda path: 2_000)
    yield p, phone, clock
    p.close()


def test_sentence_goes_to_the_phone_and_ends_on_its_event(player, mp3, caplog):
    p, phone, clock = player
    caplog.set_level(logging.INFO, logger="sarae.phone")
    status = p.play_file(SOURCE, mp3(), unmute=True)
    assert status["state"] == PLAYING
    assert (DEV, ["sha-cau-1"]) in phone.ensured
    source = phone.source(VOICE)
    assert source["kind"] == "audio_file" and source["uri"] == "asset://sha-cau-1" and source["loop"] is False
    assert "sarae.item.voice" in phone.visible(), "an audio source is heard only through a visible program item"
    assert p.last_latency_ms is not None and any("Phone voice cau-1.mp3" in r.message for r in caplog.records)
    clock.now += 0.2
    phone.report(VOICE, "active")
    clock.now += 1.0
    assert p.media_status(SOURCE)["state"] == PLAYING
    clock.now += 1.0
    phone.report(VOICE, "ended")
    assert p.media_status(SOURCE)["state"] == ENDED


def test_sentence_ends_by_its_length_when_the_event_never_comes(player, mp3):
    p, phone, clock = player
    p.play_file(SOURCE, mp3())
    phone.report(VOICE, "active")
    clock.now += 3.0
    assert p.media_status(SOURCE)["state"] == PLAYING
    clock.now += 0.6  # 2 s clip + 1.5 s grace
    assert p.media_status(SOURCE)["state"] == ENDED


def test_old_ended_event_does_not_end_the_new_sentence(player, mp3):
    p, phone, clock = player
    p.play_file(SOURCE, mp3())
    phone.report(VOICE, "ended")  # late event of the previous clip, before this one started
    assert p.media_status(SOURCE)["state"] == PLAYING


def test_no_phone_is_a_sentence_that_ended_at_once(player, mp3, caplog):
    p, phone, clock = player
    caplog.set_level(logging.INFO, logger="sarae.phone")
    phone.online.clear()
    assert p.play_file(SOURCE, mp3())["state"] == PLAYING  # callers wait to see it play, then end
    assert p.media_status(SOURCE)["state"] == ENDED
    assert not phone.ensured and any("No phone connected" in r.message for r in caplog.records)


def test_locked_phone_gets_nothing(player, mp3):
    p, phone, clock = player
    phone.locked.add(DEV)
    phone.emit(DEV, "control.lock", {"locked": True})
    p.play_file(SOURCE, mp3())
    assert p.media_status(SOURCE)["state"] == ENDED and not phone.patches()


def test_phone_dropping_mid_sentence_never_holds_the_queue(player, mp3):
    p, phone, clock = player
    p.play_file(SOURCE, mp3())
    phone.report(VOICE, "active")
    phone.online.clear()
    assert p.media_status(SOURCE)["state"] == ENDED


def test_refused_patch_fails_the_sentence_without_hanging(player, mp3):
    p, phone, clock = player

    def broken(device_id, ops, secrets=None, timeout=5.0):
        raise PhoneError("internal", "engine closed")

    phone.patch = broken
    with pytest.raises(AgentError) as caught:
        p.play_file(SOURCE, mp3())
    assert caught.value.code == "PHONE_VOICE_FAILED"
    assert p.media_status(SOURCE)["state"] == ENDED


def test_same_sentence_twice_restarts_the_source(player, mp3):
    p, phone, clock = player
    path = mp3()
    phone.docs[DEV]["sources"].append({"kind": "audio_file", "id": VOICE, "uri": "asset://sha-cau-1"})  # from before
    p.play_file(SOURCE, path)
    assert phone.controls[-1] == (DEV, VOICE, "restart", None), "the same uri would not play again by itself"
    phone.controls.clear()
    p.play_file(SOURCE, mp3("cau-2"))
    assert phone.controls == [], "a new uri starts by itself"
    p.play_file(SOURCE, mp3("cau-2"))
    assert phone.controls[-1] == (DEV, VOICE, "restart", None)


def test_scene_missing_is_added_first(player, mp3):
    p, phone, clock = player
    assert phone.scene() is None
    p.play_file(SOURCE, mp3())
    assert phone.scene()["items"][0]["id"] == "sarae.item.voice"
    assert any(s["id"] == "main" for s in phone.docs[DEV]["scenes"]), "the user's scene stays"


def test_stop_pauses_the_voice_on_the_phone(player, mp3):
    p, phone, clock = player
    p.play_file(SOURCE, mp3())
    assert p.media_action(SOURCE, "stop")["state"] == STOPPED
    assert phone.controls[-1] == (DEV, VOICE, "pause", None)
    assert p.media_status(SOURCE)["state"] == ENDED


def test_stop_while_syncing_never_goes_on_air(player, mp3):
    p, phone, clock = player
    real = phone.ensure_assets

    def stopped_meanwhile(device_id, ids, timeout=120.0):
        p.media_action(SOURCE, "stop")
        return real(device_id, ids, timeout)

    phone.ensure_assets = stopped_meanwhile
    assert p.play_file(SOURCE, mp3())["state"] == STOPPED
    assert phone.source(VOICE) is None


def test_two_phones_end_when_both_ended(player, mp3):
    p, phone, clock = player
    phone.connect("dev-2")
    p.play_file(SOURCE, mp3())
    assert phone.source(VOICE, "dev-2")["uri"] == "asset://sha-cau-1"
    phone.report(VOICE, "active")
    phone.report(VOICE, "active", "dev-2")
    phone.report(VOICE, "ended")
    assert p.media_status(SOURCE)["state"] == PLAYING
    phone.report(VOICE, "ended", "dev-2")
    assert p.media_status(SOURCE)["state"] == ENDED


def test_duration_from_the_call_covers_the_sync(player, mp3):
    p, phone, clock = player
    real = phone.ensure_assets

    def slow(device_id, ids, timeout=120.0):
        clock.now += 0.8  # download over Wi-Fi
        return real(device_id, ids, timeout)

    phone.ensure_assets = slow
    status = p.play_file(SOURCE, mp3())
    assert status["duration_ms"] == 2_800, "the queue's own limit counts from its call"


# --- the voice queue ----------------------------------------------------------------------------------------------------
def _queue(phone, events_):
    config = ConfigStore()
    config.update({"audio": {"voice_output": "phone"}})
    obs = ObsController(config, events_, client_factory=lambda cfg, pw: pytest.fail("no OBS here"))

    def synth(text, voice, output, rate):
        with open(output, "wb") as f:
            f.write(b"ID3fake")

    voice = VoiceService(config, obs, synthesize=synth)
    voice.POLL_SECONDS = 0.01
    return voice


def _wait(predicate, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not predicate():
        time.sleep(0.01)
    return predicate()


def test_voice_queue_speaks_on_the_phone_and_ducks_the_video(phone, events, monkeypatch):
    import sarae_agent.obs.virtual as virtual_module
    monkeypatch.setattr(virtual_module, "probe_duration_ms", lambda path: 60_000)
    from sarae_agent.phone import feed as feed_module

    class NoFeed:  # the video half is tested in test_phone_feed.py
        def __init__(self, *args, **kwargs): pass
        def status(self): return {}
        def close(self): pass

    monkeypatch.setattr(feed_module, "PhoneFeed", NoFeed)
    voice = _queue(phone, events)
    levels = []
    real = voice._obs.set_input_volume_db
    voice._obs.set_input_volume_db = lambda name, db: levels.append(db) or real(name, db)
    stop = threading.Event()

    def phone_plays():  # the phone reports the clip playing, then ended
        seen = set()
        while not stop.is_set():
            source = phone.source(VOICE)
            if source and source["uri"] not in seen:
                seen.add(source["uri"])
                phone.report(VOICE, "active")
                time.sleep(0.05)
                phone.report(VOICE, "ended")
            time.sleep(0.01)

    thread = threading.Thread(target=phone_plays, daemon=True)
    thread.start()
    try:
        assert voice._out.__class__.__name__ == "PhoneVoicePlayer"
        voice.speak("Chị ơi, mẫu này còn size M nha.")
        assert _wait(lambda: voice.status()["stats"]["spoken"] == 1), voice.status()
        assert levels[0] == pytest.approx(-12.0) and levels[-1] == pytest.approx(0.0), "ducked, then restored"
        assert voice.status()["output"] == "phone"
    finally:
        stop.set()
        voice.close()


def test_voice_queue_never_blocks_without_a_phone(phone, events, monkeypatch):
    from sarae_agent.phone import feed as feed_module

    class NoFeed:
        def __init__(self, *args, **kwargs): pass
        def status(self): return {}
        def close(self): pass

    monkeypatch.setattr(feed_module, "PhoneFeed", NoFeed)
    phone.online.clear()
    voice = _queue(phone, events)
    try:
        started = time.monotonic()
        voice.speak("Câu một.")
        voice.speak("Câu hai.")
        assert _wait(lambda: voice.status()["stats"]["spoken"] == 2, 3.0), voice.status()
        assert time.monotonic() - started < 2.5
    finally:
        voice.close()
