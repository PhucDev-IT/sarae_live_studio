# Port: TikTok LIVE chat sender on the new console DOM (14 Dec 2026)

Branch `port/chat-dom-1214` (worktree `.claude/worktrees/chat-dom-1214`). Source: sarae-ai-live-studio commit e1a3546
(plus the earlier sender commits 808ccf3, 960edfa, b576feb, diffed for other DOM drift). Index of all ports:
`docs/handoff/2026-12-16-port-replies-chat-dom-license.md` (maintained by the coordinator).

## Done
- `agent-core/src/sarae_agent/tiktok_chat_sender.py`
  - `chat_list`: also the Chat panel's scrolling area (`flex-grow` + `overflow-y`), the console has no arco list since 14 Dec.
  - `message_row`: looser LIVE-console row selector (class *contains* `text-neutral-text1`).
  - `mention_list`: `[class*='suggest']` excludes `suggestionContainer` (the always-visible "Đề xuất" panel).
  - `_mention` / new `_mention_items`: a suggestion list is accepted only if it holds the viewer's exact @username;
    other visible candidates are skipped (keeps waiting for the real @ popup). Step `MENTION_SKIPPED` carries why.
  - From 960edfa: `BOX_LIMIT = 100` when the box shows no `maxlength`; `units()` counts like the browser (emoji = 2).
- Fixtures: `seller_console_1214.html`, `mention_1214.html` added; `chat_console.js` gets the `suggest_panel` flag.
- Tests: 4 Playwright tests (scrolling-area list, direct reply + confirm on 1214 console, panel not taken for the @
  popup, non-exact suggestion -> NORMAL), 4 unit tests (box limit, emoji units, `_fit` without maxlength, selectors).
- Test run: `test_chat_sender_unit.py test_chat_sender_playwright.py test_studio_tiktok.py` -> 78 passed (Chrome ran).

## Decisions / not ported
- `drop_greeting` (960edfa/b576feb: drop "Tên ơi," after TikTok's @name) is reply wording, not DOM; left for the
  wording port (another agent owns replies.py / ai.py).
- Source room_server's `chat_reply` event `mode`/`steps`: target already returns `mode` + `steps` from
  `ChatSender.send` and logs them in `auto_pin._chat_send_on_worker` (`chat_send ... mode= status= steps=`), and
  `replies.py` keeps `mode` in `comment_delivery`; no replies.py change needed.
- No version bump (coordinator's instruction).

- Checked: with the old sender stashed, 7 of the 8 new tests fail (the non-exact-suggestion one passes either way).

## Status
- Done. Full agent-core suite on this branch: 1105 passed (16 Dec afternoon). Committed on `port/chat-dom-1214`.
  No version bump, no merge, no push.
