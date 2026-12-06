import subprocess
from pathlib import Path

from sarae_agent.media.probe import MediaInfo
from sarae_agent.phone.feed import AssetSyncer
from sarae_agent.phone.proxy import PhoneProxies, ffmpeg_args, target_size


def info(width, height, rotation=0, duration=60.0, fps="30/1", audio=True):
    return MediaInfo(width, height, fps, rotation, audio, 48000 if audio else None, 2 if audio else None, duration)


def test_target_size_covers_the_canvas_and_skips_small_files():
    assert target_size(info(1080, 1920)) == (720, 1280)
    assert target_size(info(1440, 2560)) == (720, 1280)
    assert target_size(info(1920, 1080, rotation=90)) == (720, 1280)   # displayed portrait
    assert target_size(info(720, 1280)) is None
    assert target_size(info(1920, 1080)) is None                       # covering 720x1280 needs more than 1080 high
    assert target_size(info(800, 1400)) is None                        # within MIN_SCALE: not worth a copy
    assert target_size(info(1080, 1350)) is None                       # 4:5 near the canvas height: as it is
    assert target_size(info(2160, 2700)) == (1024, 1280)               # 4:5 4K: cover keeps the height of 1280


def test_ffmpeg_args_keep_audio_and_frame_rate_and_set_two_second_key_frames(tmp_path):
    args = ffmpeg_args(tmp_path / "a.mp4", tmp_path / "b.mp4", info(1080, 1920, fps="25/1"), (720, 1280), "libx264")
    assert args[args.index("-c:a") + 1] == "copy"
    assert args[args.index("-g") + 1] == "50"
    assert "-r" not in args
    assert "scale=720:1280:flags=lanczos,format=yuv420p" in args


class FakeFfmpeg:
    def __init__(self, fail=()):
        self.fail = set(fail)
        self.encoders = []

    def __call__(self, args, **kwargs):
        encoder = args[args.index("-c:v") + 1]
        self.encoders.append(encoder)
        if encoder in self.fail:
            raise subprocess.CalledProcessError(1, args, stderr="no encoder")
        Path(args[-1]).write_bytes(b"copy")


def proxies(tmp_path, ffmpeg, made=None):
    def probe(path):
        if path.name.endswith(".partial.mp4"):
            return made or info(720, 1280)
        return info(1080, 1920)
    return PhoneProxies(tmp_path / "phone_media", probe=probe, run=ffmpeg, which=lambda _: "ffmpeg")


def test_copy_is_made_once_then_ready(tmp_path):
    source = tmp_path / "live.mp4"
    source.write_bytes(b"original")
    ffmpeg = FakeFfmpeg()
    store = proxies(tmp_path, ffmpeg)
    assert store.ready(source) is None
    copy = store.ensure(source)
    assert copy != source and copy.read_bytes() == b"copy" and copy.parent.name == "phone_media"
    assert store.ready(source) == copy and store.ensure(source) == copy
    assert ffmpeg.encoders == ["h264_nvenc"]
    assert not list(copy.parent.glob("*.partial.mp4"))


def test_without_nvidia_encoder_libx264_is_used(tmp_path):
    source = tmp_path / "live.mp4"
    source.write_bytes(b"original")
    ffmpeg = FakeFfmpeg(fail={"h264_nvenc"})
    store = proxies(tmp_path, ffmpeg)
    assert store.ensure(source).read_bytes() == b"copy"
    assert ffmpeg.encoders == ["h264_nvenc", "libx264"]
    other = tmp_path / "other.mp4"
    other.write_bytes(b"other")
    store.ensure(other)
    assert ffmpeg.encoders[-1] == "libx264" and ffmpeg.encoders.count("h264_nvenc") == 1


def test_failed_or_wrong_copy_falls_back_to_the_original(tmp_path):
    source = tmp_path / "live.mp4"
    source.write_bytes(b"original")
    store = proxies(tmp_path, FakeFfmpeg(fail={"h264_nvenc", "libx264"}))
    assert store.ensure(source) == source and store.ready(source) == source
    wrong = proxies(tmp_path / "w", FakeFfmpeg(), made=info(720, 1280, duration=10.0))
    assert wrong.ensure(source) == source


class FakeLink:
    def __init__(self):
        self.published = []

    def publish_file(self, path, kind):
        self.published.append(Path(path).name)
        return f"asset-{Path(path).name}"


def test_urgent_lane_sends_the_original_and_keeps_it_while_unchanged(tmp_path):
    source = tmp_path / "live.mp4"
    source.write_bytes(b"original")
    link = FakeLink()
    syncer = AssetSyncer(link, proxies(tmp_path, FakeFfmpeg()))
    assert syncer.publish(str(source), urgent=True) == "asset-live.mp4"
    assert syncer.publish(str(source), urgent=False) == "asset-live.mp4"  # never swapped mid-play
    assert link.published == ["live.mp4"]


def test_background_lane_sends_the_phone_copy(tmp_path):
    source = tmp_path / "live.mp4"
    source.write_bytes(b"original")
    link = FakeLink()
    syncer = AssetSyncer(link, proxies(tmp_path, FakeFfmpeg()))
    asset = syncer.publish(str(source), urgent=False)
    assert asset != "asset-live.mp4" and asset.endswith(".mp4")
    assert syncer.path_of(asset) == str(source)
    assert syncer.publish(str(source), urgent=True) == asset
