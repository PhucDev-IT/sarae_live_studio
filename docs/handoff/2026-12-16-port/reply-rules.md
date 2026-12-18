# Port of viewer-reply rules — completed working tree

Branch `port/reply-rules-1216`; source read-only `F:/Coder/sarae-ai-live-studio`.

## Codex continuation (16 Dec afternoon)

Completed the remaining working-tree code: instant host-action / mixed-size / variant replies; bounded chat
RATE_LIMITED retry after 8.5 seconds with deadline and closed-desk guards; Q&A multiword phrases matched in
any order within a two-word gap, respecting accents; own-name greeting removed from AI text; uncertain admissions
and claims about absent shop orders/reviews removed; dependent sentence after a rejected sentence removed.
Prompt now redirects missing product facts to cart and answers host-action requests using video/cart images.
Other new prompt rules cover quality facts, follow-up focus, main answer first, separate way-out sentence, prices
rounded to thousands, sold-out variants and varied openings.

Validation: quick replies + AI + knowledge: 216 passed before last prompt adjustments; final AI/reply desk/new
port regressions: 102 passed, including deterministic chat retry/deadline tests. Full branch suite was interrupted to avoid competing Chrome processes; use the coordinator integrated run. One initial standalone replies run had a lineup stale-product failure,
which did not reproduce on the final targeted run. No change was made for that unrelated test.

Conflict with target: missing product information previously held for review; source redirects to cart and sends.
Host-action requests previously held for review; source answers immediately with a video/cart line.
No commit, merge, push or version bump: parent reported read-only .git metadata under current session policy.
Code and tests are ready for coordinator integration from this worktree.

Latest follow-ups: mixed-set replies respect facts.size_by=waist (vòng eo), with weight as default; quick replies
44 passed. Rule 7 missing item length now redirects to the cart, matching rule 2; shipping/model-detail review
paths remain unchanged. New regression covers this prompt rule. All earlier TODO sections are superseded by this
completion record. Committed baseline viewer-name improvements remain at 450b56d; continuation changes are uncommitted.


Catalog correctness follow-up: snapshot sync generation now advances strictly beyond persisted product/account
sync timestamps under the transaction, including equal Windows clock ticks and clock rollback. Removed products
remain saved but cannot share the newest generation. Lineup and detail-job queries use the latest account sync,
so an empty snapshot offers no old products and schedules no old product details. Deterministic same-clock,
backward-clock and empty-snapshot regressions added in test_studio_tiktok.py. No schema change.

## Review fixes (17 Dec)

Branch `port/fix-replies-1217` (off `port/integration-1216` 5717e83). Size parts (sizing.py, models.py, rule 5/5b,
`_size_facts`) untouched; the sizing branch owns them.

- Instant lines (`quick_replies.py`, desk `_quick`): no line when the comment is about another product: a number after
  mẫu/mã/giỏ/sp, "lúc nãy"/"hôm qua"/"mẫu kia", a kind of clothing or a fabric the product on air is not, trousers
  when it has none, or a lineup product's name (`about_another_product`, port of the source's product_ref_for /
  names_other_kind / names_other_material). Studio has no cart numbers, so any such number is "another product".
- Stock/price lines: "size gì", "không biết", "dày không", heights (`1m55`, `m55`) are not stock questions; a colour or
  size word no option matches (xl, vàng, "xanh" with only "xanh navy", a lone "M còn ko") goes to the AI.
- Presenter line: "quay lại" only as turning for the camera; mua/tối/mai/giao/ship/đơn and garment words cancel it.
- A line said in the last 20 replies is not repeated (source `_pick`), the AI answers; with the AI off such a
  comment is skipped ("AI đang tắt."), never failed. `_quick` errors are logged and the AI answers.
- `price_words(1_250_000)` -> "1.250.000đ" (source format_price_display).
- Light check: shop-history claims use the source's adjacent-word pattern (no "shop" needed, "đơn tối thiểu" kept);
  uncertainty is dropped only about the shop/product (adds "chưa nắm được"); `allowed_money` also holds every amount
  rounded to the thousand (317.250đ -> "317k" passes, "318k" does not).
- Q&A keywords: an unaccented keyword matches the folded comment again (dev 7f17c26: "doi" answers "Shop có đổi được
  không"); an unaccented phrase must be in order ("phai mau" no longer answers "màu này phải không"); accented keywords
  keep the source's accent-respecting any-order match. NOTE: a single unaccented "phai" again matches "phải" (dev
  behaviour); shops should type "phai màu" with accents.
- Chat retry: per-entry send token bumped on edit, hold/cancel, dismiss and every "Gửi"; a waiting retry runs only
  with a current token, an undismissed card and nothing posted yet. The card then shows CANCELLED ("đã dừng gửi lại",
  ReplyDesk.tsx label). A DUPLICATE after a post keeps "đã hiện trên LIVE"; a retry that runs out of time is EXPIRED
  and counted failed. 5 x 8.5 s unchanged (source CHAT_RETRIES=5).
- Names: `names_viewer` / `soft_answer` match the title-cased name as written ("Mai" vs "mai", "Hồng" vs "màu hồng").
- Prompt: rule 2 = the source's missing-fact order + everyday / non-product questions + "does not replace 10b/12";
  rule 2d quality questions; rule 4 way-out sentence and "câu mẫu (cau_mau) của tư vấn size đọc nguyên văn, không tính
  vào giới hạn"; rule 4c "hết hàng" data said "shop hết rồi", prices to the thousand; rule 6c restored (SEE the back /
  close-up / try-on -> name it, cart pictures; other products -> rule 11). The appended "Quy tắc cập nhật" block is
  folded into the numbered rules, nothing follows the JSON instruction.
