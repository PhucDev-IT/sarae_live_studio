"""The phone-facing app: pairing, token refresh, the Studio Link WebSocket and asset downloads (ported from the
sarae-ai-live-studio gateway, without its admin listener: the desktop reaches this server through Agent Core IPC).

Uvicorn's access log is off because a request line could carry a token someone put in the URL; this server logs its
own lines without secrets, and the server libraries' loggers go through ``LogGuard``.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Callable

from fastapi import FastAPI, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import models as m
from .assets import AssetRegistry, install_asset_routes
from .control import Controller
from .devices import Devices, FailureLimiter, Refused, TokenReused
from .hub import URL_TOKEN_PARAMS, LinkHub
from .settings import Settings
from .status import StatusTracker

log = logging.getLogger("sarae.phone")

MESSAGES = {"bad_request": "The request is not valid.", "not_found": "Not found.",
            "server_error": "The server hit an unexpected error."}

_BEARER = re.compile(r"(?i)((?:authorization:\s*)?bearer\s+|[a-z_]*(?:token|auth|authorization|bearer)=|authorization:\s*)[^\s&\"']+")


class LogGuard(logging.Filter):
    """For the server libraries' loggers: drop DEBUG records (websockets logs raw headers and frames there) and
    redact anything that looks like a bearer token in the rest."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno < logging.INFO:
            return False
        message = record.getMessage()
        if _BEARER.search(message):
            record.msg, record.args = _BEARER.sub(r"\1***", message), None
        return True


GUARDED_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access", "websockets", "websockets.server",
                   "websockets.protocol", "starlette", "fastapi")


def install_log_guard() -> None:
    for name in GUARDED_LOGGERS:
        logger = logging.getLogger(name)
        if not any(isinstance(f, LogGuard) for f in logger.filters):
            logger.addFilter(LogGuard())


@dataclass
class Gateway:
    """The server's parts; every asyncio object here belongs to the server's event loop."""

    settings: Settings
    devices: Devices
    hub: LinkHub
    controller: Controller
    status: StatusTracker
    assets: AssetRegistry
    refresh_limiter: FailureLimiter
    clock: Callable[[], float]


def create_gateway(settings: Settings, devices: Devices, assets: AssetRegistry,
                   clock: Callable[[], float] = time.time) -> Gateway:
    install_log_guard()
    hub = LinkHub(settings, devices, clock=clock)
    controller = Controller(hub)
    status = StatusTracker(settings, hub, clock=clock)
    limiter = FailureLimiter(clock, settings.pair_fail_limit_per_ip, settings.pair_window_s)
    return Gateway(settings, devices, hub, controller, status, assets, limiter, clock)


def error(status: int, code: str, message: str | None = None, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message or MESSAGES.get(code, code)}},
                        status_code=status, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(Refused)
    async def refused(_: Request, e: Refused) -> JSONResponse:
        headers = {}
        if e.status == 401:
            headers["WWW-Authenticate"] = "Bearer"
        if e.retry_after:
            headers["Retry-After"] = str(e.retry_after)
        return error(e.status, e.code, e.message, headers or None)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        # Field names only, never the values (a pairing code or token could be among them).
        log.info("bad request: %s", [".".join(str(p) for p in err.get("loc", ())) for err in e.errors()])
        return error(422, "bad_request")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, e: StarletteHTTPException) -> JSONResponse:
        return error(e.status_code, "not_found" if e.status_code == 404 else "bad_request")

    @app.exception_handler(Exception)
    async def crashed(_: Request, e: Exception) -> JSONResponse:
        log.exception("unexpected error")
        return error(500, "server_error")


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def create_device_app(gw: Gateway) -> FastAPI:
    app = FastAPI(title="Sarae Studio Link", version=gw.settings.version, docs_url=None, redoc_url=None,
                  openapi_url=None, redirect_slashes=False)
    app.state.gateway = gw
    install_error_handlers(app)

    @app.get("/studio-link/v1/health")
    async def health() -> dict:
        return {"ok": True, "protocols": [1]}

    @app.post("/studio-link/v1/pair")
    async def pair(body: m.PairRequest, request: Request) -> dict:
        return gw.devices.pair(body, _ip(request)).model_dump(mode="json", exclude_none=True)

    @app.post("/studio-link/v1/refresh")
    async def refresh(body: m.RefreshRequest, request: Request) -> dict:
        ip = _ip(request)
        wait = gw.refresh_limiter.retry_after(ip)
        if wait:
            raise Refused("too_many_attempts", 429, retry_after=wait)
        try:
            return gw.devices.refresh(body.refresh_token).model_dump(mode="json", exclude_none=True)
        except TokenReused as e:
            gw.refresh_limiter.failed(ip)
            await gw.hub.disconnect(e.device_id, reason="tokens revoked")
            raise
        except Refused:
            gw.refresh_limiter.failed(ip)
            raise

    @app.websocket("/studio-link/v1")
    async def link(ws: WebSocket) -> None:
        await gw.hub.handle(ws)

    def authenticate(request: Request):
        """The device behind ``Authorization: Bearer``; tokens in the URL are refused like on the WebSocket."""
        if any(k.lower() in URL_TOKEN_PARAMS for k in request.query_params.keys()):
            raise Refused("token_in_url", 400)
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        device = gw.devices.authenticate(token.strip()) if scheme.lower() == "bearer" and token.strip() else None
        if device is None:
            raise Refused("unauthorized", 401)
        return device

    install_asset_routes(app, gw.assets, authenticate, error)
    return app
