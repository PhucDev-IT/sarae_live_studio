"""What the server knows about each phone's control state: the document revision, the control lock, ``assets.sync``
jobs and which assets were already sent in the current link session.

Studio's director owns what the phone should show (sarae_agent/phone/feed.py); this module only follows the phone's
answers and events. The control lock is the phone user's ("Take control" or Panic): it is recorded from
``control.lock`` events, ``status`` snapshots and ``control_locked`` answers. Nothing is held back locally while
locked, the phone answers every mutating request with ``control_locked`` itself, and nothing resumes by itself.
Ported (cut down) from the sarae-ai-live-studio gateway controller.
"""
from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel

from . import models as m
from .hub import LinkHub

log = logging.getLogger("sarae.phone.control")

MAX_JOBS = 500


@dataclass
class DeviceControl:
    revision: int | None = None
    locked: bool = False
    lock_reason: str | None = None
    # asset ids the phone confirmed (job.done) in link session ``assets_session``
    assets_session: str | None = None
    assets_sent: set[str] = field(default_factory=set)


@dataclass
class AssetJob:
    """One ``assets.sync`` job on a device, followed through ``job.progress`` and ``job.done``."""

    job_id: str
    device_id: str
    asset_ids: list[str]
    done_bytes: int = 0
    total_bytes: int | None = None
    ok: bool | None = None
    error: m.ErrorBody | None = None
    finished: asyncio.Event = field(default_factory=asyncio.Event)

    def failed_ids(self) -> set[str]:
        """Ids the phone reported as failed; all of them when a failed job names none."""
        if self.ok:
            return set()
        details = self.error.details if self.error is not None else None
        failed = details.get("failed") if isinstance(details, dict) else None
        ids = {f.get("id") for f in failed if isinstance(f, dict)} if isinstance(failed, list) else set()
        ids = {i for i in ids if isinstance(i, str)}
        return ids or set(self.asset_ids)


class Controller:
    def __init__(self, hub: LinkHub):
        self.hub = hub
        self.state: dict[str, DeviceControl] = {}
        self.jobs: "OrderedDict[str, AssetJob]" = OrderedDict()
        # job events that arrived before the job was registered (the phone may finish at once)
        self._early: "OrderedDict[tuple[str, str], list[BaseModel]]" = OrderedDict()
        self._lock_listeners: list[Callable[[str, bool], Any]] = []
        hub.on_connect(self._connected)
        hub.on_event(self._event)

    def control(self, device_id: str) -> DeviceControl:
        return self.state.setdefault(device_id, DeviceControl())

    # ------------------------------------------------------------------ hub callbacks

    def on_lock_change(self, fn: Callable[[str, bool], Any]) -> None:
        self._lock_listeners.append(fn)

    def set_locked(self, device_id: str, locked: bool, reason: str | None) -> None:
        state = self.control(device_id)
        changed = state.locked != locked
        state.locked = locked
        state.lock_reason = (reason or state.lock_reason) if locked else None
        if not changed:
            return
        log.info("device %s: control %s", device_id, "locked by the phone" if locked else "released")
        for fn in self._lock_listeners:
            try:
                fn(device_id, locked)
            except Exception:
                log.exception("device %s: lock listener failed", device_id)

    def _connected(self, device_id: str, resumed: bool) -> None:
        state = self.control(device_id)
        session = self.hub.links[device_id].link_session_id if device_id in self.hub.links else None
        if state.assets_session != session:
            # a new link session: the phone may have been reinstalled or cleared, so send every asset once again
            state.assets_session, state.assets_sent = session, set()

    def _event(self, device_id: str, evt: m.Evt, typed: BaseModel | None) -> None:
        state = self.control(device_id)
        if isinstance(typed, m.ControlLockChanged):
            self.set_locked(device_id, typed.locked, typed.reason)
        elif isinstance(typed, m.DocumentChanged):
            state.revision = typed.revision
        elif isinstance(typed, (m.JobProgress, m.JobDone)):
            job = self.jobs.get(typed.job_id)
            if job is not None and job.device_id == device_id:
                self._apply_job(job, typed)
            else:
                self._early.setdefault((device_id, typed.job_id), []).append(typed)
                while len(self._early) > 100:
                    self._early.popitem(last=False)
        elif isinstance(typed, m.AssetMissing):
            state.assets_sent.discard(typed.asset_id)
        elif isinstance(typed, m.Status):
            state.revision = typed.snapshot.revision
            if typed.snapshot.control_locked != state.locked:
                self.set_locked(device_id, typed.snapshot.control_locked, None)
        elif evt.type == "status" and isinstance(evt.data.get("snapshot"), dict):
            snap = evt.data["snapshot"]
            if isinstance(snap.get("revision"), int):
                state.revision = snap["revision"]
            if isinstance(snap.get("control_locked"), bool) and snap["control_locked"] != state.locked:
                self.set_locked(device_id, snap["control_locked"], None)

    @staticmethod
    def _apply_job(job: AssetJob, typed: BaseModel) -> None:
        if isinstance(typed, m.JobProgress):
            job.done_bytes, job.total_bytes = typed.done_bytes, typed.total_bytes
        elif isinstance(typed, m.JobDone) and not job.finished.is_set():
            job.ok, job.error = typed.ok, typed.error
            job.finished.set()
            log.info("device %s: job %s %s", job.device_id, job.job_id,
                     "done" if typed.ok else f"failed ({typed.error.code if typed.error else '?'})")

    # ------------------------------------------------------------------ answers

    def record_answer(self, device_id: str, res: m.Res) -> None:
        """Follow the revision and the lock from a request's answer."""
        if res.ok:
            if isinstance(res.result, dict) and isinstance(res.result.get("revision"), int):
                self.control(device_id).revision = res.result["revision"]
        elif res.error is not None and res.error.code == "control_locked":
            self.set_locked(device_id, True, res.error.message)

    # ------------------------------------------------------------------ assets

    def register_job(self, device_id: str, job_id: str, asset_ids: list[str]) -> AssetJob:
        job = AssetJob(job_id, device_id, list(asset_ids))
        self.jobs[job_id] = job
        while len(self.jobs) > MAX_JOBS:  # keep the latest jobs only
            self.jobs.popitem(last=False)
        for typed in self._early.pop((device_id, job_id), []):
            self._apply_job(job, typed)
        return job

    def missing_assets(self, device_id: str, asset_ids: list[str]) -> list[str]:
        """Ids not yet confirmed on the phone in its current link session (order kept, duplicates dropped)."""
        state = self.control(device_id)
        session = self.hub.links[device_id].link_session_id if device_id in self.hub.links else None
        if state.assets_session != session:
            state.assets_session, state.assets_sent = session, set()
        out: list[str] = []
        for asset_id in asset_ids:
            if asset_id not in state.assets_sent and asset_id not in out:
                out.append(asset_id)
        return out

    def assets_confirmed(self, device_id: str, session: str | None, asset_ids: list[str]) -> None:
        state = self.control(device_id)
        if state.assets_session == session:
            state.assets_sent.update(asset_ids)
