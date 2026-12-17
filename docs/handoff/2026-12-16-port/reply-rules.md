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
