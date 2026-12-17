# Handoff: per-customer offline limit (branch port/offline-grace-admin)

Worktree: F:\Coder\sarae_live_studio\.claude\worktrees\offline-grace-admin. No version bump, no merge, no push.

## Problem
Studio locks after 72 h without reaching the server and shows the activation-key form, so customers think
they need a new key. PM wants the limit set per customer from the admin page.

## Design (decided)
- Column `licenses.offline_grace_hours INTEGER DEFAULT 72` (identity.sqlite3). NULL = "until license expiry".
  No alembic for this DB: `identity._prepare` adds the column with ALTER TABLE when PRAGMA table_info lacks it;
  existing rows get 72 (today's behaviour).
- Admin API (POST/PATCH /admin/api/customers): `offline_grace_hours` int hours in [24, 8760] or null.
  Admin page select: 3 / 7 / 14 / 30 ngày / "Đến ngày hết hạn".
- Gateway `/license` returns `grace_hours` = stored value, or 87600 (10 years, GRACE_UNTIL_EXPIRY_HOURS) for NULL.
  Old clients clamp to 168 h (7 days) until updated.
- Client account.py: clamp raised to 87600; grace_until = min(checked+grace, expiry); OFFLINE_GRACE_EXPIRED message
  names the real limit; clock-going-back case gets its own message (same reason code).
- Desktop: lock screen for OFFLINE_GRACE_EXPIRED / LICENSE_UNCHECKED says "connect, app reopens by itself" +
  "Kiểm tra lại"; key form hidden behind "Nhập mã kích hoạt mới". Banner without hardcoded "72 giờ".

## Status
- [x] backend identity/admin/CLI/gateway (identity.py: constants + _add_column; studio_admin.py: offline_grace,
      show_offline, set_offline_grace, CLI `set-offline`, `create-customer --offline-days`; admin_main.py: API + page)
- [x] backend tests: 45 OK (41 before). Run from backend/:
      SARAE_DATA_DIR=<scratch> F:/Coder/sarae_live_studio/backend/.venv/Scripts/python.exe -m unittest tests.test_studio_gateway tests.test_studio_admin_voices
      (no pytest in that venv; backend/alembic in the main checkout is an untracked leftover, not used)
- [x] agent-core account.py + tests (30 pass in test_studio_account.py): MAX_GRACE_HOURS 87600; order is now
      clock-back -> LICENSE_EXPIRED -> grace (so a past license date says LICENSE_EXPIRED, not offline);
      grace_until = min(checked+grace, expiry-offset); status() adds `grace_hours` and a per-case message
      (offline_expired_message names the limit, CLOCK_BACK_MESSAGE for the clock case; reason code unchanged)
- [x] desktop: new pure helper src/features/studio/accountLock.ts (+ tests/accountLock.test.ts, script test:account);
      AccountPanel lock screen for OFFLINE_GRACE_EXPIRED/LICENSE_UNCHECKED (WifiOff title, "Kiểm tra lại",
      key form + "Gỡ kích hoạt" behind "Nhập mã kích hoạt mới"); AccountCard shows "Dùng offline tối đa";
      StudioShell banner via offlineBannerText (no "72 giờ"; no date for until-expiry without expiry);
      studio.ts AccountStatus.grace_hours?; styles.css .studio-activation-link
- [x] docs/HYBRID_STUDIO_SERVER.md (license response, Studio rules, CLI set-offline, new section "Giới hạn dùng offline")
- [x] test runs: backend 45 OK; agent-core full suite 1101 passed; desktop `tsc -p tsconfig.json --noEmit
      --incremental false` clean (via a temporary junction to the main checkout's node_modules, removed after) and
      node tests 29 pass (4 new). Lock screen not checked visually (needs a running Core; not started).
- [x] commits: backend / agent-core+desktop / docs+notes (no version bump, no merge, no push)

## Verified facts
- account.py keeps retrying every 30 s (OFFLINE_RETRY_SECONDS) while locked with OFFLINE_GRACE_EXPIRED: the
  record is kept, `tick()` checks when due, a good check resets checked_at -> unlocks by itself.
- tools/studio_admin.py inserted licenses positionally (`VALUES(?,?,?,1)`): must name columns after the ALTER.

## Next steps
Done. Open for the PM: whether the lock screen should still offer "Gỡ kích hoạt" for a connection lock
(now hidden behind "Nhập mã kích hoạt mới"); admin presets are 3/7/14/30 days + until expiry.
