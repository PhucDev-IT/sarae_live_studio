"""The desktop "Điện thoại" page: the Studio Link server for Android Live Studio phones (``studio.phone.*``).

Only the PhoneLink lifecycle and pairing calls of sarae_agent/phone/api.py are used here; what the phones play is the
director's job (sarae_agent/phone/feed.py, voice.py).
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from sarae_agent.config import ConfigStore, phone_output
from sarae_agent.phone.api import PhoneError, PhoneLink, phone_link
from sarae_agent.studio.models import StudioError

log = logging.getLogger(__name__)

CONFIG_FIELDS = {"enabled", "name", "port"}
PHONE_ERRORS = {
    "not_running": ("PHONE_NOT_RUNNING", "Máy chủ điện thoại chưa chạy. Bật lại ở trang Điện thoại."),
    "not_found": ("PHONE_NOT_FOUND", "Không tìm thấy điện thoại này nữa."),
    "offline": ("PHONE_OFFLINE", "Điện thoại đang mất kết nối."),
    "timeout": ("PHONE_TIMEOUT", "Điện thoại không trả lời kịp. Thử lại sau ít giây."),
}


def studio_error(exc: PhoneError) -> StudioError:
    code, message = PHONE_ERRORS.get(exc.code, ("PHONE_ERROR", ""))
    return StudioError(code, message or f"Máy chủ điện thoại chưa làm được việc này: {exc.message or exc.code}"[:200],
                       {"reason": exc.code})


class StudioPhone:
    """Turns the Studio Link server on/off from the saved ``config.phone`` and answers the pairing page."""

    def __init__(self, config: ConfigStore, *, live_running: Callable[[], bool] = lambda: False):
        self.config = config
        self.live_running = live_running
        self._lock = threading.Lock()  # one configure/start/stop at a time
        self._used = False  # the link was made, so close() stops it
        self._closed = False  # Core shutdown: a late start() does nothing

    def _link(self) -> PhoneLink:
        try:
            link = phone_link(self.config)
        except ImportError as exc:  # a build without the phone server
            raise StudioError("PHONE_UNAVAILABLE", "Bản Studio này chưa có máy chủ điện thoại.") from exc
        self._used = True
        return link

    # --- Core lifecycle --------------------------------------------------------------------
    def start(self) -> None:
        """At Core startup: start the listener when the operator turned it on. Never raises (errors go to status)."""
        if not self.config.get().phone.enabled:
            return
        with self._lock:
            if self._closed:
                return
            try:
                self._link().start()
            except Exception:  # noqa: BLE001 - the rest of Studio starts regardless
                log.exception("Phone link did not start")

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if not self._used:
                return
            try:
                self._link().stop()
            except Exception:  # noqa: BLE001
                log.exception("Phone link did not stop cleanly")

    # --- studio.phone.* --------------------------------------------------------------------
    def status(self, params: dict | None = None) -> dict[str, Any]:
        if params:
            raise StudioError("VALIDATION_ERROR", "Unexpected parameters.", {"fields": sorted(map(str, params))})
        config = self.config.get()
        cfg = config.phone
        try:
            state = dict(self._link().status())
        except StudioError as exc:
            state = {"running": False, "error": exc.message, "link_url": None, "pair_url": None, "tls_pin": None,
                     "devices": []}
        except Exception as exc:  # noqa: BLE001 - the page still shows the saved settings
            log.exception("Phone status failed")
            state = {"running": False, "error": f"Không đọc được trạng thái điện thoại: {exc}"[:200],
                     "link_url": None, "pair_url": None, "tls_pin": None, "devices": []}
        state.setdefault("devices", [])
        return {**state, "enabled": cfg.enabled, "name": cfg.name, "port": cfg.port,
                "voice_output": config.audio.voice_output}

    def configure(self, params: dict) -> dict[str, Any]:
        unknown = set(params) - CONFIG_FIELDS
        if unknown:
            raise StudioError("VALIDATION_ERROR", "Unexpected parameters.", {"fields": sorted(map(str, unknown))})
        if "enabled" in params and not isinstance(params["enabled"], bool):
            raise StudioError("VALIDATION_ERROR", "Giá trị bật/tắt không hợp lệ.", {"field": "enabled"})
        if "name" in params:
            if not isinstance(params["name"], str) or not params["name"].strip() or len(params["name"].strip()) > 80:
                raise StudioError("VALIDATION_ERROR", "Tên máy chủ cần từ 1 đến 80 ký tự.", {"field": "name"})
            params = {**params, "name": params["name"].strip()}
        if "port" in params and (isinstance(params["port"], bool) or not isinstance(params["port"], int)
                                 or not 1024 <= params["port"] <= 65535):
            raise StudioError("VALIDATION_ERROR", "Cổng cần là số từ 1024 đến 65535.", {"field": "port"})
        with self._lock:
            before = self.config.get()
            enabled = params.get("enabled", before.phone.enabled)
            restart = enabled and before.phone.enabled and params.get("port", before.phone.port) != before.phone.port
            if phone_output(before) and self.live_running() and (not enabled or restart):
                raise StudioError("SESSION_LIVE", "Phiên LIVE đang phát qua điện thoại. Dừng phiên trước khi tắt "
                                  "hoặc đổi cổng máy chủ điện thoại.")
            try:
                self.config.update({"phone": dict(params)})
            except Exception as exc:  # noqa: BLE001 - ConfigError names the field
                raise StudioError("VALIDATION_ERROR", f"Cài đặt điện thoại không hợp lệ: {str(exc)[:160]}") from exc
            link = self._link() if enabled or self._used else None
            if link is not None:
                try:
                    if not enabled or restart:
                        link.stop()
                    if enabled:
                        link.start()
                except Exception:  # noqa: BLE001 - the error shows in status()
                    log.exception("Phone link start/stop failed")
        return self.status()

    def invite(self, params: dict | None = None) -> dict[str, Any]:
        if params:
            raise StudioError("VALIDATION_ERROR", "Unexpected parameters.", {"fields": sorted(map(str, params))})
        if not self.config.get().phone.enabled:
            raise StudioError("PHONE_DISABLED", "Bật máy chủ điện thoại trước khi ghép điện thoại.")
        try:
            invite = self._link().create_invite()
        except PhoneError as exc:
            raise studio_error(exc) from exc
        return {"code": invite["code"], "expires_at": invite["expires_at"], "qr": invite["qr"]}

    def revoke(self, params: dict) -> dict[str, Any]:
        if set(params) != {"device_id"} or not isinstance(params["device_id"], str) \
                or not 0 < len(params["device_id"]) <= 128:
            raise StudioError("VALIDATION_ERROR", "Cần mã điện thoại hợp lệ.", {"field": "device_id"})
        try:
            self._link().revoke(params["device_id"])
        except PhoneError as exc:
            raise studio_error(exc) from exc
        return self.status()
