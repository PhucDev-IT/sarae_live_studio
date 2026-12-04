"""Decoding and encoding of Studio Link frames, requests and events (the Python twin of the Android
``StudioLinkCodec``; ported from the sarae-ai-live-studio gateway)."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, TypeAdapter, ValidationError

from . import models as m

PROTOCOL_VERSION = 1
MAX_FRAME_BYTES = 1 << 20
SECRETS = "secrets"

_frames: TypeAdapter = TypeAdapter(m.Frame)
_requests: TypeAdapter = TypeAdapter(m.ServerRequest)
_events: TypeAdapter = TypeAdapter(m.AppEvent)
_secrets: TypeAdapter = TypeAdapter(dict[str, m.Secret])

REQUEST_TYPES = frozenset(
    cls.model_fields["type"].default for cls in (
        m.DocumentPut, m.DocumentPatch, m.SetProgramScene, m.ScheduleActions, m.CancelActions, m.StatusGet,
        m.DocumentGet, m.SourceControl, m.SourcePreload, m.OutputStart, m.OutputStop, m.AssetsSync, m.AssetsRemove)
)
EVENT_TYPES = frozenset(
    cls.model_fields["type"].default for cls in (
        m.DocumentChanged, m.ProgramChanged, m.SourceStateChanged, m.OutputStateChanged, m.Health, m.Status,
        m.JobProgress, m.JobDone, m.ControlLockChanged, m.AssetMissing)
)


class ProtocolError(Exception):
    """A frame or message that cannot be accepted; ``code`` is a Studio Link error code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

    def body(self) -> m.ErrorBody:
        return m.ErrorBody(code=self.code, message=str(self))


def _short(e: ValidationError) -> str:
    # Field locations and kinds only, never the offending values (they could be secrets).
    return "; ".join(f"{'.'.join(str(p) for p in err['loc'])}: {err['type']}" for err in e.errors()[:3])


def decode_frame(text: str | bytes) -> m.Hello | m.Welcome | m.Req | m.Res | m.Evt | m.Ping | m.Pong:
    raw = text.encode("utf-8") if isinstance(text, str) else text
    if len(raw) > MAX_FRAME_BYTES:
        raise ProtocolError("bad_request", f"frame larger than {MAX_FRAME_BYTES} bytes")
    try:
        element = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise ProtocolError("bad_request", "not JSON") from None
    if not isinstance(element, dict) or not isinstance(element.get("op"), str):
        raise ProtocolError("bad_request", "missing op")
    if element["op"] not in m.FRAME_OPS:
        raise ProtocolError("unsupported", f"unknown op '{element['op'][:32]}'")
    try:
        return _frames.validate_python(element)
    except ValidationError as e:
        raise ProtocolError("bad_request", f"invalid frame '{element['op']}': {_short(e)}") from None


def encode(model: BaseModel) -> dict[str, Any]:
    return m.encode_obj(model)


def encode_frame(frame: BaseModel) -> str:
    return json.dumps(m.encode_obj(frame), ensure_ascii=False, separators=(",", ":"))


def decode_request(req: m.Req) -> tuple[BaseModel, dict[str, m.Secret]]:
    """The typed request and the secrets sent beside it (kept out of the typed form)."""
    if req.type not in REQUEST_TYPES:
        raise ProtocolError("unsupported", f"unknown request type '{req.type[:64]}'")
    data = {k: v for k, v in req.data.items() if k != SECRETS}
    try:
        secrets = _secrets.validate_python(req.data.get(SECRETS) or {})
        return _requests.validate_python({**data, "type": req.type}), secrets
    except ValidationError as e:
        raise ProtocolError("bad_request", f"invalid {req.type}: {_short(e)}") from None


def request_frame(request_id: str, request: BaseModel, secrets: dict[str, m.Secret] | None = None,
                  expires_at: str | None = None) -> m.Req:
    data = encode(request)
    req_type = data.pop("type")
    if secrets:
        data[SECRETS] = {k: encode(v) for k, v in secrets.items()}
    kwargs: dict[str, Any] = {"id": request_id, "type": req_type}
    if data:
        kwargs["data"] = data
    if expires_at:
        kwargs["expires_at"] = expires_at
    return m.Req(**kwargs)


def decode_event(evt: m.Evt) -> BaseModel:
    """Typed event; unknown types raise ``unsupported`` and should be ignored by servers."""
    if evt.type not in EVENT_TYPES:
        raise ProtocolError("unsupported", f"unknown event type '{evt.type[:64]}'")
    try:
        return _events.validate_python({**evt.data, "type": evt.type})
    except ValidationError as e:
        raise ProtocolError("bad_request", f"invalid {evt.type}: {_short(e)}") from None


def event_frame(seq: int, at: str, event: BaseModel) -> m.Evt:
    data = encode(event)
    evt_type = data.pop("type")
    return m.Evt(seq=seq, type=evt_type, data=data, at=at)


def success(request_id: str, result: BaseModel | dict | None = None) -> m.Res:
    body = encode(result) if isinstance(result, BaseModel) else (result if result is not None else {})
    return m.Res(id=request_id, ok=True, result=body)


def failure(request_id: str, code: str, message: str, retryable: bool | None = None) -> m.Res:
    err: dict[str, Any] = {"code": code, "message": message}
    if retryable is not None:
        err["retryable"] = retryable
    return m.Res(id=request_id, ok=False, error=m.ErrorBody.model_validate(err))


def validate(adapter_type: Any, data: Any) -> Any:
    return TypeAdapter(adapter_type).validate_python(data)
