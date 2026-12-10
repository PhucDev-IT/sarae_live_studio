"""No OBS: Studio plays the session video to a virtual camera and its sound to the voice device, on VirtualObs' clock."""
import io
import time

import numpy as np
import pytest

from sarae_agent.config import ConfigStore
from sarae_agent.obs import camera as camera_module
from sarae_agent.obs.camera import (ENDED, FRAME_BYTES, PAUSED, PLAYING, SAMPLE_RATE, STOPPED, Camera, CameraFeed,
                                    Target, _AudioFeed)

W, H, FPS = 36, 64, 20  # 9:16; one frame = 50 ms


class FakeVideo:
    """FFmpeg's raw NV12 output: every byte of a frame is its frame number in the file (mod 256)."""

    def __init__(self, args, frames_in_file=220):
        self.args = args
        start = round(float(args[args.index("-ss") + 1]) * FPS)
        size = W * H * 3 // 2
        self.stdout = io.BytesIO(b"".join(bytes([i % 256]) * size for i in range(start, frames_in_file)))
        self.killed = False

    def kill(self):
        self.killed = True


class FakeCameraDevice:
    def __init__(self):
        self.sent = []

    def send(self, frame):
        self.sent.append(int(np.asarray(frame).reshape(-1)[0]))

    def sleep_until_next_frame(self):
        pass

    def close(self):
        pass


class Audio:
    def __init__(self):
        self.seen = []

    def follow(self, target):
        self.seen.append(target)

    def close(self):
        pass


@pytest.fixture()
def feed(home, monkeypatch):
    monkeypatch.setattr(camera_module, "_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(camera_module, "camera_size", lambda cfg: (W, H))  # tiny frames for the test
    config = ConfigStore()
    config.update({"camera": {"fps": 20}})
    now = {"target": None}
    started = []

    def popen(args):
        started.append(FakeVideo(args))
        return started[-1]

    device = FakeCameraDevice()
    f = CameraFeed(config, lambda: now["target"], camera=lambda w, h, fps: Camera(device, "nv12", "OBS Virtual Camera"),
                   popen=popen, audio=Audio(), start=False)
    assert f._open()
    return f, now, device, started


def show(feed, now, target):
    now["target"] = target
    feed.tick()


def test_camera_shows_the_frame_for_the_clock_second_and_follows_it(feed):
    f, now, device, started = feed
    show(f, now, Target("a.mp4", PLAYING, 1000))
    assert device.sent[-1] == 20 and started[0].args[started[0].args.index("-ss") + 1] == "1.000"
    show(f, now, Target("a.mp4", PLAYING, 1500))
    assert device.sent[-1] == 30 and len(started) == 1, "plays on in the same FFmpeg"
    show(f, now, Target("a.mp4", PLAYING, 200))  # the video looped / seeked back
    assert device.sent[-1] == 4 and len(started) == 2 and started[0].killed
    show(f, now, Target("b.mp4", PLAYING, 0))
    assert device.sent[-1] == 0 and len(started) == 3, "a new file restarts FFmpeg"


def test_pause_holds_the_frame_and_stop_shows_black(feed):
    f, now, device, started = feed
    show(f, now, Target("a.mp4", PLAYING, 3000))
    show(f, now, Target("a.mp4", PAUSED, 3000))
    show(f, now, Target("a.mp4", PAUSED, 3000))
    assert device.sent[-2:] == [60, 60] and len(started) == 1, "paused: the same frame, no new FFmpeg"
    show(f, now, Target("a.mp4", PAUSED, 6000))  # seek while paused: that second's frame
    assert device.sent[-1] == 120 and len(started) == 2
    show(f, now, Target("a.mp4", STOPPED, 0))
    assert device.sent[-1] == 0 and started[-1].killed  # NV12 black: Y = 0


def test_ended_video_keeps_its_last_frame_without_restarting_ffmpeg_each_frame(feed):
    f, now, device, started = feed
    show(f, now, Target("a.mp4", PLAYING, 10_900))
    show(f, now, Target("a.mp4", PLAYING, 11_050))  # past the last frame (11 s file): FFmpeg ran out
    for _ in range(5):
        show(f, now, Target("a.mp4", ENDED, 11_000))
    assert device.sent[-1] == 219 and len(started) == 1


def test_camera_is_always_9_16(home):
    from sarae_agent.config import ConfigError
    config = ConfigStore()
    assert camera_module.camera_size(config.get().camera) == (720, 1280)
    config.update({"camera": {"size": "1080p"}})
    assert camera_module.camera_size(config.get().camera) == (1080, 1920)
    with pytest.raises(ConfigError):
        config.update({"camera": {"size": "1920x1080"}})
    opened = []
    f = CameraFeed(config, lambda: None, camera=lambda w, h, fps: opened.append((w, h)) or Camera(FakeCameraDevice(), "nv12", "x"),
                   audio=Audio(), start=False)
    assert f._open() and opened == [(1080, 1920)]
    assert f.status()["width"] * 16 == f.status()["height"] * 9


def test_no_driver_reports_how_to_fix_it(home):
    config = ConfigStore()

    def missing(*_):
        raise camera_module.AgentError("VIRTUAL_CAMERA_MISSING", "Chưa có driver camera ảo")

    f = CameraFeed(config, lambda: None, camera=missing, audio=Audio(), start=False)
    assert not f._open()
    assert f.status()["state"] == "missing" and "driver" in f.status()["error"]


# --- the video's sound -------------------------------------------------------------------------
class FakeAudioProc:
    def __init__(self, args):
        self.args = args
        start = float(args[args.index("-ss") + 1])
        # Every sample frame holds the second of the file it belongs to (enough to see what is played).
        frames = [int(start + i / SAMPLE_RATE) for i in range(SAMPLE_RATE * 3)]
        self.stdout = io.BytesIO(np.repeat(np.array(frames, dtype=np.int16), 2).tobytes())

    def kill(self):
        pass


class FakeSoundDevice:
    def start(self, feed):
        self.feed = feed

    def pull(self, frames=4800):
        return np.frombuffer(self.feed.send(frames), dtype=np.int16)

    def close(self):
        pass


@pytest.fixture()
def sound(home, monkeypatch):
    monkeypatch.setattr(camera_module, "_ffmpeg", lambda: "ffmpeg")
    clock = {"now": 100.0}
    device = FakeSoundDevice()
    audio = _AudioFeed(ConfigStore(), popen=FakeAudioProc, open_device=lambda device_id: device,
                       find_device=lambda name: None, clock=lambda: clock["now"])
    return audio, device, clock


def wait_buffered(audio, frames):
    end = time.monotonic() + 2
    while len(audio._buffer) < frames * FRAME_BYTES and time.monotonic() < end:
        time.sleep(0.01)


def test_video_sound_follows_the_clock_and_the_duck_level(sound):
    audio, device, clock = sound
    audio.follow(Target("a.mp4", PLAYING, 0))
    wait_buffered(audio, SAMPLE_RATE)
    assert device.pull()[0] == 0
    clock["now"] += 1.2  # the device was late (or the PC slow): what is late is dropped, not played late
    audio.follow(Target("a.mp4", PLAYING, 1200, gain=0.5))
    wait_buffered(audio, 1)
    assert device.pull()[0] == 0, "1 s sample at half level: 1 * 0.5 rounds to 0"
    clock["now"] += 0.1
    audio.follow(Target("a.mp4", PLAYING, 1300, gain=1.0))
    assert device.pull()[0] == 1
    audio.follow(Target("a.mp4", PAUSED, 1300))
    assert not device.pull().any(), "paused: silence"
    audio.follow(Target("a.mp4", STOPPED, 0))
    assert not device.pull().any() and audio._path is None


# --- the driver shipped with the installer -------------------------------------------------------
def test_driver_install_registers_both_dlls_once(tmp_path, monkeypatch):
    from sarae_agent.errors import AgentError
    from sarae_agent.obs import camera_driver
    folder = tmp_path / "obs-virtualcam"
    folder.mkdir()
    for name in camera_driver.DLLS:
        (folder / name).write_bytes(b"MZ")
    registered = {"path": None}
    monkeypatch.setattr(camera_driver, "registered_path", lambda: registered["path"])
    monkeypatch.setattr(camera_driver, "bundled_folder", lambda: folder)
    monkeypatch.setenv("ProgramW6432", str(tmp_path / "Program Files"))
    target = tmp_path / "Program Files" / "Sarae Virtual Camera"
    assert camera_driver.status() == {"installed": False, "path": None, "can_install": True}
    commands = []

    def elevated(arguments):
        commands.append(arguments)
        registered["path"] = str(target / "obs-virtualcam-module64.dll")
        return 0

    assert camera_driver.install(run_elevated=elevated)["installed"]
    assert commands[0].count("regsvr32.exe /i /s") == 2 and "module32" in commands[0] and "module64" in commands[0]
    # registered from Program Files, never from the install folder (an update could not overwrite a loaded DLL)
    assert f'copy /y "{folder}\\*" "{target}"' in commands[0]
    assert f'regsvr32.exe /i /s "{target / "obs-virtualcam-module64.dll"}"' in commands[0]
    assert f'regsvr32.exe /i /s "{folder / "obs-virtualcam-module64.dll"}"' not in commands[0]
    camera_driver.install(run_elevated=elevated)
    assert len(commands) == 1, "already registered (or OBS installed): nothing to do"

    registered["path"] = None
    with pytest.raises(AgentError) as caught:
        camera_driver.install(run_elevated=lambda arguments: 1)
    assert caught.value.code == "CAMERA_DRIVER_FAILED"
    monkeypatch.setattr(camera_driver, "bundled_folder", lambda: None)
    with pytest.raises(AgentError) as caught:
        camera_driver.install(run_elevated=elevated)
    assert caught.value.code == "CAMERA_DRIVER_MISSING"


# --- 720p / 1080p chosen in the settings ------------------------------------------------------------
def test_camera_reopens_at_the_size_chosen_in_the_settings(home):
    config = ConfigStore()
    config.update({"camera": {"fps": 20}})
    opened = []
    f = CameraFeed(config, lambda: None, camera=lambda w, h, fps: opened.append((w, h)) or Camera(FakeCameraDevice(), "nv12", "x"),
                   audio=Audio(), start=False)
    assert f._open() and opened == [(720, 1280)]
    assert not any(f._size_changed() for _ in range(40)), "unchanged: never reopens"
    config.update({"camera": {"size": "1080p"}})
    assert any(f._size_changed() for _ in range(20)), "noticed within a second of frames"
    f._close_camera()
    assert f._open() and opened[-1] == (1080, 1920) and f.status()["width"] == 1080


def test_settings_save_camera_size_but_not_during_a_live(home):
    from types import SimpleNamespace
    from sarae_agent.studio.models import StudioError
    from sarae_agent.studio.replies import ReplyDesk
    config = ConfigStore()
    engine = SimpleNamespace(active=False)
    desk = SimpleNamespace(live=SimpleNamespace(config=config, engine=engine), audio=lambda: {"ok": True})
    ReplyDesk.audio_configure(desk, {"camera_size": "1080p"})
    assert config.get().camera.size == "1080p" and config.get().audio.voice_output == "obs"
    with pytest.raises(StudioError):
        ReplyDesk.audio_configure(desk, {"camera_size": "4k"})
    engine.active = True
    with pytest.raises(StudioError) as caught:
        ReplyDesk.audio_configure(desk, {"camera_size": "720p"})
    assert caught.value.code == "SESSION_LIVE" and config.get().camera.size == "1080p"
    ReplyDesk.audio_configure(desk, {"camera_size": "1080p", "device": "CABLE Input"})  # same size: fine while LIVE
