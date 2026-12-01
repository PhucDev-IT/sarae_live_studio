"""No OBS: VirtualObs keeps the video clock, Studio plays the video to a virtual camera, the voice to a sound device."""
import threading
import time

import pytest

from sarae_agent.config import ConfigStore
from sarae_agent.errors import AgentError
from sarae_agent.obs.controller import ObsController
from sarae_agent.obs.virtual import VirtualObs
from sarae_agent.voice.local_audio import FRAME_BYTES, SAMPLE_RATE, LocalAudioPlayer
from sarae_agent.voice.tts import VoiceService

VIDEO = "Sarae Video"
RESTART = "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_RESTART"


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture()
def virtual(home):
    clock = Clock()
    obs = VirtualObs(ConfigStore(), clock=clock, duration=lambda path: 10_000, feed=lambda *_: None)
    return obs, clock


def status(obs):
    return obs.send("GetMediaInputStatus", {"inputName": VIDEO})


def test_video_clock_runs_pauses_and_ends(virtual):
    obs, clock = virtual
    obs.send("SetInputSettings", {"inputName": VIDEO, "inputSettings": {"local_file": "a.mp4"}, "overlay": True})
    obs.send("TriggerMediaInputAction", {"inputName": VIDEO, "mediaAction": RESTART})
    clock.now += 4.2
    assert status(obs) == {"mediaState": "OBS_MEDIA_STATE_PLAYING", "mediaDuration": 10_000, "mediaCursor": 4200}
    obs.send("TriggerMediaInputAction", {"inputName": VIDEO, "mediaAction": "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_PAUSE"})
    clock.now += 30
    assert status(obs)["mediaCursor"] == 4200 and status(obs)["mediaState"] == "OBS_MEDIA_STATE_PAUSED"
    obs.send("TriggerMediaInputAction", {"inputName": VIDEO, "mediaAction": "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_PLAY"})
    clock.now += 6
    assert status(obs)["mediaState"] == "OBS_MEDIA_STATE_ENDED" and status(obs)["mediaCursor"] == 10_000


def test_next_video_starts_from_its_first_second(virtual):
    obs, clock = virtual
    obs.send("SetInputSettings", {"inputName": VIDEO, "inputSettings": {"local_file": "a.mp4"}})
    obs.send("TriggerMediaInputAction", {"inputName": VIDEO, "mediaAction": RESTART})
    clock.now += 10.9  # the watchdog sees the end 0.9 s late
    assert status(obs)["mediaState"] == "OBS_MEDIA_STATE_ENDED"
    obs.send("TriggerMediaInputAction", {"inputName": VIDEO, "mediaAction": RESTART})
    assert status(obs)["mediaCursor"] == 0, "the camera shows the video from its start, nothing is skipped"


def test_now_playing_tells_the_camera_file_second_and_level(virtual):
    obs, clock = virtual
    assert obs.now_playing() is None or obs.now_playing().path is None
    obs.send("SetInputSettings", {"inputName": VIDEO, "inputSettings": {"local_file": "a.mp4"}})
    obs.send("TriggerMediaInputAction", {"inputName": VIDEO, "mediaAction": RESTART})
    obs.send("SetInputVolume", {"inputName": VIDEO, "inputVolumeDb": -20.0})  # the voice queue ducks the video
    clock.now += 2.5
    target = obs.now_playing()
    assert (target.path, target.state, target.cursor_ms) == ("a.mp4", "OBS_MEDIA_STATE_PLAYING", 2500)
    assert target.gain == pytest.approx(0.1)


def test_missing_input_and_scene_look_like_obs(virtual):
    obs, _ = virtual
    with pytest.raises(Exception) as caught:
        obs.send("GetInputSettings", {"inputName": "Nope"})
    assert caught.value.code == 600
    item = obs.send("GetSceneItemId", {"sceneName": "x", "sourceName": VIDEO})["sceneItemId"]
    assert item >= 1


def test_controller_uses_the_virtual_clock_without_obs(home, events, monkeypatch):
    import sarae_agent.obs.virtual as virtual_module
    closed = []

    class Feed:
        def __init__(self, config, target):
            pass

        def status(self):
            return {"state": "ready", "camera": "OBS Virtual Camera", "error": None}

        def close(self):
            closed.append(True)

    monkeypatch.setattr(virtual_module, "CameraFeed", Feed)
    config = ConfigStore()
    config.update({"audio": {"voice_output": "device"}})
    sockets = []
    obs = ObsController(config, events, client_factory=lambda cfg, pw: sockets.append(cfg) or object())
    status = obs.connect()
    assert not sockets, "no OBS websocket without OBS"
    assert status["connected"] and status["virtual"] and status["obs_version"] == "Camera ảo"
    assert status["camera"]["camera"] == "OBS Virtual Camera"
    config.update({"audio": {"voice_output": "obs"}})
    obs._make_client()  # back to OBS: the camera is freed
    assert closed == [True] and len(sockets) == 1


# --- voice to a sound device -------------------------------------------------------------------
class FakeDevice:
    def __init__(self, name, log):
        self.name, self.log, self.feed = name, log, None

    def start(self, feed):
        self.feed = feed
        self.log.append(("start", self.name))

    def pump(self, frames=4800):
        return self.feed.send(frames)

    def close(self):
        self.log.append(("close", self.name))


@pytest.fixture()
def player(home):
    config = ConfigStore()
    config.update({"audio": {"voice_output": "device", "device": "CABLE Input (VB-Audio Virtual Cable)",
                             "monitor_device": "Headphones"}})
    log, opened = [], []
    names = {"id-cable": "CABLE Input (VB-Audio Virtual Cable)", "id-phones": "Headphones"}

    def open_device(device_id):
        device = FakeDevice(names[device_id], log)
        opened.append(device)
        return device

    pcm = b"\x01\x00" * 2 * (SAMPLE_RATE // 10)  # 0.1 s stereo
    p = LocalAudioPlayer(config, devices=lambda: [{"name": n, "id": i} for i, n in names.items()],
                         decode=lambda path: pcm, open_device=open_device)
    return p, log, opened, config


def test_plays_to_cable_and_headphones_until_drained(player):
    p, log, opened, _ = player
    first = p.play_file("Sarae Voice", "x.mp3")
    assert first["state"] == "OBS_MEDIA_STATE_PLAYING" and first["duration_ms"] == 100
    assert [d.name for d in opened] == ["CABLE Input (VB-Audio Virtual Cable)", "Headphones"]
    cable = opened[0]
    assert len(cable.pump()) == 4800 * FRAME_BYTES  # 0.1 s = 4800 frames, all of it
    assert p.media_status("")["state"] == "OBS_MEDIA_STATE_PLAYING"
    cable.pump(), cable.pump()  # two silent periods: the buffer reached the speaker
    assert p.media_status("")["state"] == "OBS_MEDIA_STATE_ENDED"
    assert ("close", "CABLE Input (VB-Audio Virtual Cable)") in log and ("close", "Headphones") in log


def test_missing_cable_fails_clearly_and_missing_headphones_do_not(player):
    p, _, opened, config = player
    config.update({"audio": {"monitor_device": "Loa cũ"}})
    assert p.play_file("", "x.mp3")["state"] == "OBS_MEDIA_STATE_PLAYING"
    assert len(opened) == 1
    config.update({"audio": {"device": "CABLE Input 16ch"}})
    with pytest.raises(AgentError) as caught:
        p.play_file("", "x.mp3")
    assert caught.value.code == "AUDIO_DEVICE_MISSING"


def test_stop_ends_the_sentence(player):
    p, *_ = player
    p.play_file("", "x.mp3")
    assert p.media_action("", "stop")["state"] == "OBS_MEDIA_STATE_STOPPED"
    assert p.media_status("")["state"] == "OBS_MEDIA_STATE_ENDED"


def test_voice_queue_plays_to_the_device_and_never_touches_obs(home, events, player):
    p, log, opened, config = player
    obs = ObsController(config, events, client_factory=lambda cfg, pw: pytest.fail("no OBS here"))

    def synth(text, voice, output, rate):
        with open(output, "wb") as f:
            f.write(b"ID3fake")

    voice = VoiceService(config, obs, synthesize=synth)
    voice.POLL_SECONDS = 0.01
    voice._local = p

    def drain():  # the sound card's thread
        while not stop.is_set():
            for device in list(opened):
                if device.feed is not None:
                    try:
                        device.pump()
                    except (StopIteration, ValueError):
                        pass
            time.sleep(0.005)

    stop = threading.Event()
    pump = threading.Thread(target=drain, daemon=True)
    pump.start()
    try:
        voice.speak("Chị ơi, mẫu này còn size M nha.")
        end = time.monotonic() + 5
        while time.monotonic() < end and voice.status()["stats"]["spoken"] < 1:
            time.sleep(0.01)
        assert voice.status()["stats"]["spoken"] == 1, voice.status()
        assert voice.status()["output"] == "device" and not voice.status()["ducked"]
    finally:
        stop.set()
        voice.close()


def test_video_session_loops_on_the_virtual_clock(home, events, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from sarae_agent.obs.controller import ObsSettingsStore
    from sarae_agent.playback import engine as playback_engine
    from sarae_agent.playback.engine import PlaybackEngine

    monkeypatch.setattr(playback_engine, "probe_media", lambda path: SimpleNamespace(rotation=0))
    monkeypatch.setattr(playback_engine, "obs_file", lambda path, info: path)
    monkeypatch.setattr(playback_engine.time, "sleep", lambda s: None)
    config = ConfigStore()
    config.update({"audio": {"voice_output": "device"}, "obs": {"dual_mode": True}})
    obs = ObsController(config, events, client_factory=lambda cfg, pw: pytest.fail("no OBS here"))
    clock = Clock()
    obs._virtual = VirtualObs(config, clock=clock, duration=lambda path: 30_000, feed=lambda *_: None)
    video = tmp_path / "ao-thun.mp4"
    video.write_bytes(b"x")
    positions = []
    engine = PlaybackEngine(resolve=lambda media_id: video, client_factory=obs.requests_for,
                            store=ObsSettingsStore(config, obs), on_position=positions.append)
    assert not engine.dual_mode, "one source without OBS, even with A/B saved for OBS"
    engine.video_play(1, "m1", loop=True)
    clock.now += 12.5
    engine.tick()
    assert positions[-1]["position_ms"] == 12_500
    clock.now += 18.4  # ran out 0.9 s before the tick
    engine.tick()
    clock.now += 0.1
    engine.tick()
    assert engine.loop_iteration == 1 and positions[-1]["iteration"] == 1
    assert 90 <= positions[-1]["position_ms"] <= 110, "the next loop plays from its start on the camera"
    assert config.get().obs.dual_mode, "the A/B choice for OBS is kept"


def test_stop_while_decoding_never_goes_on_air(player):
    p, _, opened, _ = player
    decode = p._decode

    def slow_decode(path):
        p.media_action("", "stop")  # emergency stop arrives while the MP3 is being decoded
        return decode(path)

    p._decode = slow_decode
    assert p.play_file("", "x.mp3")["state"] == "OBS_MEDIA_STATE_STOPPED"
    assert opened == [], "the cable was never opened"


def test_device_that_stops_calling_back_still_ends(player):
    p, _, opened, _ = player
    p.play_file("", "x.mp3")
    opened[0].running = False  # cable removed: miniaudio stops the device
    assert p.media_status("")["state"] == "OBS_MEDIA_STATE_ENDED"


def test_test_targets_do_not_use_saved_devices(player):
    p, _, opened, config = player
    config.update({"audio": {"device": "", "monitor_device": ""}})
    p.play_file("test", "x.mp3", targets=("CABLE Input (VB-Audio Virtual Cable)", ""))
    assert [d.name for d in opened] == ["CABLE Input (VB-Audio Virtual Cable)"]
    assert config.get().audio.device == ""
