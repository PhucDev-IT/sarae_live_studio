"""Studio Link v1 wire models, mirroring the Android ``:core`` and ``:protocol`` modules field by field (ported from the
sarae-ai-live-studio gateway).

JSON is snake_case. Discriminators: ``op`` for frames and patch ops, ``kind`` for sources, ``type`` for requests,
events and scheduled commands, ``clock`` for action times. Unknown fields are ignored (forward compatible). Encoding
omits nulls and fields that were never set, like the Kotlin codec (``explicitNulls = false``, ``encodeDefaults =
false``); discriminators and the few ``@EncodeDefault`` fields are always written.
"""

from __future__ import annotations

from typing import Annotated, Any, ClassVar, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_ID_LENGTH = 64

ERROR_CODES = (
    "bad_request", "unsupported", "unauthorized", "forbidden_role", "control_locked", "expired", "revision_conflict",
    "not_found", "invalid_document", "capacity_exceeded", "busy", "asset_unavailable", "checksum_mismatch", "internal",
)
RETRYABLE_CODES = frozenset({"control_locked", "revision_conflict", "busy", "asset_unavailable", "checksum_mismatch",
                             "internal"})

Role = Literal["observer", "operator", "owner"]
SourceStateName = Literal["idle", "preparing", "active", "buffering", "ended", "failed"]
OutputStateName = Literal["stopped", "starting", "running", "failed", "unavailable"]
HealthStateName = Literal["healthy", "degraded", "error"]
Fit = Literal["contain", "cover", "stretch"]


class Wire(BaseModel):
    """Base for every wire model. ``ALWAYS`` names fields written even when left at their default."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True, frozen=False)
    ALWAYS: ClassVar[tuple[str, ...]] = ()

    def model_post_init(self, _context: Any) -> None:
        for name in type(self).ALWAYS:
            self.__pydantic_fields_set__.add(name)


def encode_obj(model: BaseModel) -> dict[str, Any]:
    """The JSON object for a wire model (nulls and unset defaults left out)."""
    return model.model_dump(mode="json", by_alias=True, exclude_unset=True, exclude_none=True)


# ---------------------------------------------------------------- errors


class ErrorBody(Wire):
    ALWAYS = ("retryable",)
    code: str
    message: str
    retryable: bool = False
    details: Any = None

    @model_validator(mode="before")
    @classmethod
    def _default_retryable(cls, data: Any) -> Any:
        if isinstance(data, dict) and "retryable" not in data:
            data = {**data, "retryable": data.get("code") in RETRYABLE_CODES}
        return data


# ---------------------------------------------------------------- studio document


class Canvas(Wire):
    width: int = 720
    height: int = 1280
    fps: int = 30


class AudioSettings(Wire):
    gain: float = 1.0
    muted: bool = False
    offset_ms: int = 0
    monitor: bool = False


class TextStyle(Wire):
    color: str = "#FFFFFFFF"
    size_px: float = 48.0
    bold: bool = False
    align: Literal["start", "center", "end"] = "start"
    background: str | None = None
    max_lines: int = 3


class VideoFileSource(Wire):
    ALWAYS = ("kind",)
    kind: Literal["video_file"] = "video_file"
    id: str
    name: str = ""
    playlist: list[str]
    loop: bool = True
    audio: AudioSettings = Field(default_factory=AudioSettings)
    keep_active: bool = False


class AudioFileSource(Wire):
    ALWAYS = ("kind",)
    kind: Literal["audio_file"] = "audio_file"
    id: str
    name: str = ""
    uri: str
    loop: bool = False
    audio: AudioSettings = Field(default_factory=AudioSettings)


class ImageSource(Wire):
    ALWAYS = ("kind",)
    kind: Literal["image"] = "image"
    id: str
    name: str = ""
    uri: str


class TextSource(Wire):
    ALWAYS = ("kind",)
    kind: Literal["text"] = "text"
    id: str
    name: str = ""
    text: str
    style: TextStyle = Field(default_factory=TextStyle)


class ColorSource(Wire):
    ALWAYS = ("kind",)
    kind: Literal["color"] = "color"
    id: str
    name: str = ""
    color: str = "#FF000000"


class StreamSource(Wire):
    ALWAYS = ("kind",)
    kind: Literal["stream"] = "stream"
    id: str
    name: str = ""
    url: str
    latency_ms: int = 200
    secret_ref: str | None = None
    audio: AudioSettings = Field(default_factory=AudioSettings)
    keep_active: bool = True


Source = Annotated[
    Union[VideoFileSource, AudioFileSource, ImageSource, TextSource, ColorSource, StreamSource],
    Field(discriminator="kind"),
]


class Crop(Wire):
    left: float = 0.0
    top: float = 0.0
    right: float = 0.0
    bottom: float = 0.0


class Transform(Wire):
    x: float
    y: float
    width: float
    height: float
    rotation: float = 0.0
    fit: Fit = "contain"
    crop: Crop = Field(default_factory=Crop)


class SceneItem(Wire):
    id: str
    source_id: str
    transform: Transform
    visible: bool = True
    opacity: float = 1.0


class Scene(Wire):
    id: str
    name: str = ""
    items: list[SceneItem] = Field(default_factory=list)


class Transition(Wire):
    kind: Literal["cut", "fade"] = "cut"
    duration_ms: int = 0


class Program(Wire):
    scene_id: str
    transition: Transition = Field(default_factory=Transition)


class OutputConfig(Wire):
    id: str
    kind: Literal["preview", "record", "system", "stream_push"]
    width: int | None = None
    height: int | None = None
    rotation: int = 0
    fit: Fit = "contain"


class ProgramTime(Wire):
    ALWAYS = ("clock",)
    clock: Literal["program"] = "program"
    ms: int


class UtcTime(Wire):
    ALWAYS = ("clock",)
    clock: Literal["utc"] = "utc"
    iso: str


ActionTime = Annotated[Union[ProgramTime, UtcTime], Field(discriminator="clock")]


class ScheduledAction(Wire):
    id: str
    at: ActionTime
    command: "DocumentCommand"
    late: Literal["run", "skip"] = "skip"


class StudioDocument(Wire):
    ALWAYS = ("schema_",)
    schema_: int = Field(1, alias="schema")
    revision: int = 0
    canvas: Canvas = Field(default_factory=Canvas)
    sources: list[Source] = Field(default_factory=list)
    scenes: list[Scene] = Field(default_factory=list)
    program: Program | None = None
    outputs: list[OutputConfig] = Field(default_factory=list)
    actions: list[ScheduledAction] = Field(default_factory=list)

    def content(self) -> dict[str, Any]:
        """Everything except the revision, with defaults filled in, for comparing two documents."""
        data = self.model_dump(mode="json", by_alias=True, exclude_none=True)
        data.pop("revision", None)
        return data


# ---------------------------------------------------------------- patch ops


class _Op(Wire):
    ALWAYS = ("op",)


class SourceUpsert(_Op):
    op: Literal["source.upsert"] = "source.upsert"
    source: Source


class SourceRemove(_Op):
    op: Literal["source.remove"] = "source.remove"
    source_id: str


class SceneUpsert(_Op):
    op: Literal["scene.upsert"] = "scene.upsert"
    scene: Scene


class SceneRemove(_Op):
    op: Literal["scene.remove"] = "scene.remove"
    scene_id: str


class ItemUpsert(_Op):
    op: Literal["item.upsert"] = "item.upsert"
    scene_id: str
    item: SceneItem
    index: int | None = None


class ItemRemove(_Op):
    op: Literal["item.remove"] = "item.remove"
    scene_id: str
    item_id: str


class ItemSet(_Op):
    op: Literal["item.set"] = "item.set"
    scene_id: str
    item_id: str
    visible: bool | None = None
    transform: Transform | None = None
    opacity: float | None = None


class AudioSet(_Op):
    op: Literal["audio.set"] = "audio.set"
    source_id: str
    gain: float | None = None
    muted: bool | None = None
    offset_ms: int | None = None
    monitor: bool | None = None


class TextSet(_Op):
    op: Literal["text.set"] = "text.set"
    source_id: str
    text: str


class OutputUpsert(_Op):
    op: Literal["output.upsert"] = "output.upsert"
    output: OutputConfig


class OutputRemove(_Op):
    op: Literal["output.remove"] = "output.remove"
    output_id: str


PatchOp = Annotated[
    Union[SourceUpsert, SourceRemove, SceneUpsert, SceneRemove, ItemUpsert, ItemRemove, ItemSet, AudioSet, TextSet,
          OutputUpsert, OutputRemove],
    Field(discriminator="op"),
]


# ---------------------------------------------------------------- requests (server -> app)


class _Typed(Wire):
    ALWAYS = ("type",)


class DocumentPut(_Typed):
    type: Literal["document.put"] = "document.put"
    document: StudioDocument
    base_revision: int | None = None


class DocumentPatch(_Typed):
    type: Literal["document.patch"] = "document.patch"
    ops: list[PatchOp]
    base_revision: int | None = None


class SetProgramScene(_Typed):
    type: Literal["program.set_scene"] = "program.set_scene"
    scene_id: str
    transition: Transition | None = None
    base_revision: int | None = None


class ScheduleActions(_Typed):
    type: Literal["actions.schedule"] = "actions.schedule"
    actions: list[ScheduledAction]
    base_revision: int | None = None


class CancelActions(_Typed):
    type: Literal["actions.cancel"] = "actions.cancel"
    ids: list[str]
    base_revision: int | None = None


DocumentCommand = Annotated[
    Union[DocumentPut, DocumentPatch, SetProgramScene, ScheduleActions, CancelActions],
    Field(discriminator="type"),
]


class AssetEntry(Wire):
    id: str
    kind: Literal["video", "audio", "image"]
    mime: str
    size: int
    sha256: str
    revision: str
    url: str
    headers: dict[str, str] = Field(default_factory=dict)

    def __repr_args__(self):  # headers may hold a bearer token
        return [(k, v) for k, v in super().__repr_args__() if k != "headers"]


class StatusGet(_Typed):
    type: Literal["status.get"] = "status.get"


class DocumentGet(_Typed):
    type: Literal["document.get"] = "document.get"


class SourceControl(_Typed):
    type: Literal["source.control"] = "source.control"
    source_id: str
    action: Literal["play", "pause", "restart", "seek", "next", "previous"]
    position_ms: int | None = None


class SourcePreload(_Typed):
    type: Literal["source.preload"] = "source.preload"
    source_id: str


class OutputStart(_Typed):
    type: Literal["output.start"] = "output.start"
    output_id: str


class OutputStop(_Typed):
    type: Literal["output.stop"] = "output.stop"
    output_id: str


class AssetsSync(_Typed):
    type: Literal["assets.sync"] = "assets.sync"
    manifest_url: str | None = None
    assets: list[AssetEntry] = Field(default_factory=list)


class AssetsRemove(_Typed):
    type: Literal["assets.remove"] = "assets.remove"
    ids: list[str]


ControlRequest = Annotated[
    Union[StatusGet, DocumentGet, SourceControl, SourcePreload, OutputStart, OutputStop, AssetsSync, AssetsRemove],
    Field(discriminator="type"),
]

ServerRequest = Annotated[
    Union[DocumentPut, DocumentPatch, SetProgramScene, ScheduleActions, CancelActions,
          StatusGet, DocumentGet, SourceControl, SourcePreload, OutputStart, OutputStop, AssetsSync, AssetsRemove],
    Field(discriminator="type"),
]

MUTATING_REQUESTS = frozenset({"document.put", "document.patch", "program.set_scene", "actions.schedule",
                               "actions.cancel"})


class Secret(Wire):
    passphrase: str

    def __repr__(self) -> str:
        return "Secret(***)"

    __str__ = __repr__


class AssetManifest(Wire):
    assets: list[AssetEntry]


class DocumentResult(Wire):
    document: StudioDocument


class RevisionResult(Wire):
    revision: int


class JobResult(Wire):
    job_id: str


# ---------------------------------------------------------------- events (app -> server)


class SourceStatus(Wire):
    id: str
    kind: str
    state: SourceStateName
    error: str | None = None


class OutputStatus(Wire):
    id: str
    state: OutputStateName
    fps: float | None = None
    dropped_frames: int = 0


class ClockStatus(Wire):
    program_ms: int
    utc: str
    server_offset_ms: int | None = None


class DeviceStatus(Wire):
    battery_pct: int | None = None
    thermal: str | None = None
    decoders_in_use: int | None = None


class StatusSnapshot(Wire):
    revision: int
    program_scene: str | None = None
    health: HealthStateName
    sources: list[SourceStatus] = Field(default_factory=list)
    outputs: list[OutputStatus] = Field(default_factory=list)
    clock: ClockStatus
    control_locked: bool = False
    device: DeviceStatus | None = None


class DocumentChanged(_Typed):
    type: Literal["document.changed"] = "document.changed"
    revision: int
    origin: str


class ProgramChanged(_Typed):
    type: Literal["program.changed"] = "program.changed"
    scene_id: str


class SourceStateChanged(_Typed):
    type: Literal["source.state"] = "source.state"
    source_id: str
    state: SourceStateName
    error: str | None = None


class OutputStateChanged(_Typed):
    type: Literal["output.state"] = "output.state"
    output_id: str
    state: OutputStateName
    error: str | None = None


class Health(_Typed):
    type: Literal["health"] = "health"
    state: HealthStateName
    reasons: list[str] = Field(default_factory=list)


class Status(_Typed):
    type: Literal["status"] = "status"
    snapshot: StatusSnapshot


class JobProgress(_Typed):
    type: Literal["job.progress"] = "job.progress"
    job_id: str
    done_bytes: int
    total_bytes: int | None = None


class JobDone(_Typed):
    type: Literal["job.done"] = "job.done"
    job_id: str
    ok: bool
    error: ErrorBody | None = None


class ControlLockChanged(_Typed):
    type: Literal["control.lock"] = "control.lock"
    locked: bool
    reason: str | None = None


class AssetMissing(_Typed):
    type: Literal["asset.missing"] = "asset.missing"
    asset_id: str


AppEvent = Annotated[
    Union[DocumentChanged, ProgramChanged, SourceStateChanged, OutputStateChanged, Health, Status, JobProgress,
          JobDone, ControlLockChanged, AssetMissing],
    Field(discriminator="type"),
]


# ---------------------------------------------------------------- frames


class Resume(Wire):
    link_session_id: str
    last_seq: int


class ServerInfo(Wire):
    name: str
    version: str


class Capabilities(Wire):
    source_kinds: list[str]
    stream_protocols: list[str] = Field(default_factory=list)
    video_codecs: list[str] = Field(default_factory=list)
    audio_codecs: list[str] = Field(default_factory=list)
    image_types: list[str] = Field(default_factory=list)
    max_video_decoders: int | None = None
    canvas_max: list[int] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    requests: list[str] = Field(default_factory=list)


class _Frame(Wire):
    ALWAYS = ("op",)


class Hello(_Frame):
    op: Literal["hello"] = "hello"
    protocols: list[int]
    device_id: str
    app_version: str
    capabilities: Capabilities
    resume: Resume | None = None


class Welcome(_Frame):
    op: Literal["welcome"] = "welcome"
    protocol: int
    link_session_id: str
    server: ServerInfo
    granted_role: Role
    heartbeat_ms: int
    server_time: str


def _check_id(value: str, what: str) -> None:
    if not value.strip() or len(value) > MAX_ID_LENGTH:
        raise ValueError(f"{what} must be 1..{MAX_ID_LENGTH} characters")


class Req(_Frame):
    op: Literal["req"] = "req"
    id: str
    type: str
    data: dict[str, Any] = Field(default_factory=dict)
    expires_at: str | None = None

    @model_validator(mode="after")
    def _valid(self) -> "Req":
        _check_id(self.id, "request id")
        return self

    def __repr_args__(self):  # data may carry secrets
        return [(k, v) for k, v in super().__repr_args__() if k != "data"]


class Res(_Frame):
    op: Literal["res"] = "res"
    id: str
    ok: bool
    result: Any = None
    error: ErrorBody | None = None

    @model_validator(mode="after")
    def _valid(self) -> "Res":
        _check_id(self.id, "response id")
        if self.ok == (self.error is not None):
            raise ValueError("a response has a result when ok, an error otherwise")
        return self


class Evt(_Frame):
    op: Literal["evt"] = "evt"
    seq: int
    type: str
    data: dict[str, Any] = Field(default_factory=dict)
    at: str

    @model_validator(mode="after")
    def _valid(self) -> "Evt":
        if self.seq < 1:
            raise ValueError("seq starts at 1")
        return self


class Ping(_Frame):
    op: Literal["ping"] = "ping"
    t: int


class Pong(_Frame):
    op: Literal["pong"] = "pong"
    t: int
    server_time: str | None = None


Frame = Annotated[Union[Hello, Welcome, Req, Res, Evt, Ping, Pong], Field(discriminator="op")]
FRAME_OPS = frozenset({"hello", "welcome", "req", "res", "evt", "ping", "pong"})


# ---------------------------------------------------------------- pairing


class ServerProfile(Wire):
    ALWAYS = ("role",)
    id: str
    name: str
    link_url: str
    pair_url: str | None = None
    auth: Literal["pairing", "token"]
    tls_pin_sha256: str | None = None
    role: Role = "operator"


class PairingInvite(Wire):
    name: str
    link_url: str
    pair_url: str
    code: str
    tls_pin_sha256: str | None = None

    def __repr__(self) -> str:
        return f"PairingInvite(name={self.name!r}, link_url={self.link_url!r}, pair_url={self.pair_url!r})"

    __str__ = __repr__


class DeviceInfo(Wire):
    ALWAYS = ("platform",)
    install_id: str = Field(min_length=1, max_length=128)
    name: str = Field(max_length=128)
    app_version: str = Field(max_length=64)
    platform: str = Field("android", max_length=32)
    os_version: str | None = Field(None, max_length=64)


class PairRequest(Wire):
    code: str = Field(min_length=1, max_length=64)
    device: DeviceInfo

    def __repr__(self) -> str:
        return f"PairRequest(device={self.device!r})"

    __str__ = __repr__


class PairResponse(Wire):
    device_id: str
    token: str
    token_expires_at: str | None = None
    refresh_token: str | None = None
    refresh_url: str | None = None

    def __repr__(self) -> str:
        return f"PairResponse(device_id={self.device_id!r}, token_expires_at={self.token_expires_at!r})"

    __str__ = __repr__


class RefreshRequest(Wire):
    refresh_token: str = Field(min_length=1, max_length=256)

    def __repr__(self) -> str:
        return "RefreshRequest(***)"

    __str__ = __repr__


ScheduledAction.model_rebuild()
StudioDocument.model_rebuild()
ScheduleActions.model_rebuild()
DocumentPut.model_rebuild()
