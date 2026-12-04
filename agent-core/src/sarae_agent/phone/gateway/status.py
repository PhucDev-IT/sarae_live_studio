"""Presence and health per device, from the link state and the periodic ``status`` event (ported from the
sarae-ai-live-studio gateway status tracker).

Presence: ``OFFLINE`` without an open socket or after ``offline_after_s`` without a status; ``STALE`` when two status
intervals passed without one; otherwise ``ONLINE``. Health is the device's own report while ``ONLINE`` and
``unknown`` otherwise; it is never inferred from a source being "playing". The program scene and the source states
follow the latest snapshot plus the ``program.changed`` / ``source.state`` events after it.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel

from . import models as m
from .hub import LinkHub, utc_iso
from .settings import Settings

ONLINE, STALE, OFFLINE = "ONLINE", "STALE", "OFFLINE"


@dataclass
class DeviceStatusView:
    connected: bool = False
    connected_at: float | None = None
    disconnected_at: float | None = None
    last_status_at: float | None = None
    snapshot: dict[str, Any] | None = None
    health: str | None = None
    reasons: list[str] = field(default_factory=list)
    program_scene: str | None = None
    # source id -> {"id", "state", "kind"} in snapshot order, then sources first seen in events
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)


class StatusTracker:
    def __init__(self, settings: Settings, hub: LinkHub, clock: Callable[[], float] = time.time):
        self.settings, self.clock = settings, clock
        self.devices: dict[str, DeviceStatusView] = {}
        hub.on_connect(self._connected)
        hub.on_disconnect(self._disconnected)
        hub.on_event(self._event)

    def _view(self, device_id: str) -> DeviceStatusView:
        return self.devices.setdefault(device_id, DeviceStatusView())

    def _connected(self, device_id: str, resumed: bool) -> None:
        v = self._view(device_id)
        v.connected, v.connected_at = True, self.clock()

    def _disconnected(self, device_id: str) -> None:
        v = self._view(device_id)
        v.connected, v.disconnected_at = False, self.clock()

    def _snapshot(self, v: DeviceStatusView, snap: dict[str, Any]) -> None:
        v.last_status_at = self.clock()
        v.snapshot = snap
        health = snap.get("health")
        v.health = health if isinstance(health, str) else None
        scene = snap.get("program_scene")
        v.program_scene = scene if isinstance(scene, str) else None
        sources: dict[str, dict[str, Any]] = {}
        for s in snap.get("sources") or []:
            if isinstance(s, dict) and isinstance(s.get("id"), str):
                sources[s["id"]] = {"id": s["id"], "state": s.get("state"), "kind": s.get("kind")}
        v.sources = sources

    def _event(self, device_id: str, evt: m.Evt, typed: BaseModel | None) -> None:
        v = self._view(device_id)
        if evt.type == "status" and isinstance(evt.data.get("snapshot"), dict):
            # a snapshot this build cannot fully validate still counts as a sign of life
            self._snapshot(v, evt.data["snapshot"])
        elif isinstance(typed, m.Health):
            v.health, v.reasons = typed.state, list(typed.reasons)
        elif isinstance(typed, m.ProgramChanged):
            v.program_scene = typed.scene_id
        elif isinstance(typed, m.SourceStateChanged):
            entry = v.sources.setdefault(typed.source_id, {"id": typed.source_id, "state": None, "kind": None})
            entry["state"] = typed.state

    def presence(self, device_id: str) -> str:
        v = self.devices.get(device_id)
        if v is None or not v.connected:
            return OFFLINE
        ref = v.last_status_at if v.last_status_at is not None else (v.connected_at or 0.0)
        age = self.clock() - ref
        if age <= 2 * self.settings.status_interval_s:
            return ONLINE
        if age <= self.settings.offline_after_s:
            return STALE
        return OFFLINE

    def view(self, device_id: str) -> dict[str, Any]:
        v = self.devices.get(device_id) or DeviceStatusView()
        presence = self.presence(device_id)
        health = (v.health or "unknown").lower() if presence == ONLINE else "unknown"
        return {
            "presence": presence,
            "connected": v.connected,
            "health": health,
            "health_reasons": list(v.reasons) if presence == ONLINE else [],
            "last_status_at": utc_iso(v.last_status_at) if v.last_status_at else None,
            "program_scene": v.program_scene,
            "sources": [dict(s) for s in v.sources.values()],
        }
