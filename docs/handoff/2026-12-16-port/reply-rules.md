# Port of viewer-reply rules from sarae-ai-live-studio (11-15 Dec 2026) - progress notes

Branch `port/reply-rules-1216` (worktree `.claude/worktrees/reply-rules-1216`). Source (read-only):
`F:\Coder\sarae-ai-live-studio`. Target: `agent-core/src/sarae_agent/studio/` (replies.py, ai.py, viewer_name.py,
knowledge.py, new quick_replies.py). Out of scope: size/fit/length-by-measurement (size agent: sizing.py + size parts of
the prompt) and the DOM chat sender `agent-core/src/sarae_agent/tiktok_chat_sender.py` (chat-DOM agent). No version
bump, no merge, no push.

Test command:
`cd agent-core && PYTHONPATH=src F:/Coder/sarae_live_studio/agent-core/.venv/Scripts/python.exe -m pytest tests -q`

History: a first agent read the source and wrote viewer_name.py, quick_replies.py and the replies.py changes without
committing (stopped ~11:27). A second agent checked that work, finished it, added tests and committed it in pieces.

## Status per source commit

| Commit | What | Status |
|---|---|---|
| 7408f7c | "Tui tên là Ngọc" -> Ngọc (name after là/tên) | done (viewer_name.speakable_name) |
| 808ccf3 | chat replies to TikTok comments | already present (comment branch, 8 s / 5 per min, msg_id, manual send, off by default) |
| 960edfa | 100-char box default, emoji = 2 units, drop "Tên ơi," after @name | DOM sender part -> chat-DOM agent. The target's chat text is the AI reply, never the spoken "Tên ơi," clip; a "<viewer> ơi," the AI writes itself is cut from the reply (viewer_name.drop_own_call, see b576feb) |
| b576feb | name said once; chat drops "… ơi," | done: no "Tên ơi," clip when the body already names the viewer (replies._speak + viewer_name.names_viewer); a "<own name> ơi," opening the AI wrote is dropped from the reply (drop_own_call written; wiring into ai.reply pending), so neither voice nor chat says it twice. Size parts (weight said earlier only for fit questions, "kg53") -> size agent |
| 6c00e29 | no cut-off half sentence after a dropped clause | TODO: knowledge.tidy_reply |
| 32630fe | Q&A keywords as phrases; no "chưa có thông tin" -> cart; chat retry after 8.5 s | TODO (knowledge.qa_match, ai prompt); chat retry in working tree, commit pending. Length + height ("C lùi ra e xem có dài k") -> size agent |
| 7e85f5f | host-action requests -> owner line; mixed top/trousers sizes; yes/no from description; cắt gấu; live nick khác; odd nicknames | odd nicknames done (viewer_name); quick_replies (host action, mixed sizes) in working tree, commit pending; prompt TODO. Size bullets -> size agent |
| 9b99530 | colour x size variants priced from page | AI context already present (bien_the, khoang_gia, stock yes/no, page price wins). Instant variant replies in quick_replies (working tree). TODO: prices to the thousand, "hết rồi" wording in the prompt |
| cf4bb87 | quality questions from facts, follow-ups answer the new point, openings not always "Dạ," | "Dạ," rotation done (viewer_name.vary_da / soft_answer(recent), replies._said). Prompt TODO. Size-length part -> size agent |
| 1dceba8 | never "shop chưa có đơn/ai mua/đánh giá" | TODO (tidy_reply + prompt) |
| b8130c1 | answer first, way-out its own sentence so a chat cut keeps it | TODO: prompt rule. Length-answer content -> size agent |
| 06fdb7b | no free shipping | already present (knowledge.py) |
| f3d1f48 | MC script lines learned from a live | skipped (MC script, not a reply rule) |

## Commits on this branch
- (see `git log dev..port/reply-rules-1216 --oneline`)

## Now doing
Committing the work in pieces: viewer names (done) -> quick replies -> chat retry -> knowledge -> prompt.

## Conflicts with target decisions (source preferred)
- (to fill)

## Left for the size agent
- (to fill)

## Test results
- Before any change: 1097 passed.
