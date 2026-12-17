# Port: size / fit / length rules (branch port/size-rules-1216)

Source (read-only reference): F:\Coder\sarae-ai-live-studio, commits be53d8c, b576feb, cf4bb87, b8130c1, 2619446,
d03e8bd, 810af0b, a24279f. Target: agent-core/src/sarae_agent/studio/sizing.py (+ ai.py prompt, models.py chart,
desktop FactsEditor.tsx / productInformation.ts / services/studio.ts).

## Status

Step 1 (sizing.py + its tests) committed (40cb05d). Steps 2 and 3 implemented in the worktree; final verification below. Git metadata is read-only in this session, so the follow-up changes remain uncommitted.

| Source commit | What | Status |
|---|---|---|
| be53d8c | weight required, height picks between two sizes, no size moved down | already present (target ca5edf6 / 52a1a0c / 4d470ff) |
| b576feb | "kg53" unit-first weight; earlier weight used only for fit questions (asks_own_fit) | done (size parts only; names = reply agent) |
| cf4bb87 | length said only when asked; height-only length question answered from chart heights; length of another size | done |
| b8130c1 | way out in its own sentence | done (content only; chat-box fitting = reply agent) |
| 2619446 | kind way out by garment (lên lai / giày có đế / size dài hơn / hơi lửng tầm mắt cá / áo ngắn hơn) | done |
| d03e8bd, 810af0b | intermediate waist steps | folded into a24279f end state |
| a24279f | per product size_by weight (default) / waist; waist+bust chart columns; notes | done |

## Design (target is AI-composed; source builds text in code)

- sizing.advise/advice_for compute the result AND an exact sentence `cau_mau` (no viewer name, target voice
  "shop"/"mình"); ai.py rule 5b tells the AI to say cau_mau verbatim and answer any other point after it.
- facts.sizes rows gain optional waist_min/waist_max/bust_min/bust_max (stored only when set: old data unchanged);
  facts.size_by = "waist" stored only when chosen (absent = weight). size_by waist needs a waist on every row.

## Conflicts with target decisions (source wins)

1. Target said a height >= 5 cm outside the size unasked ("hơi dài/hơi lửng"): now only when the viewer asks (cf4bb87).
2. Target prompt forbade wear advice ("không khuyên xắn gấu hay cách mặc"): source gives a kind way out (2619446).
3. Target used any earlier weight for any size-ish comment (SIZE_TALK); now only for own-fit questions (b576feb).
4. Height + length question with no weight: target only asked the weight; now answers the length from the chart, then asks.
5. Asked-size answers: target's 'Size S hơi chật với mình, mình mặc M vừa hơn nha.' / 'Mặc L sẽ rộng, vừa người mình
   là M nha.' / 'Mình 50kg mặc M vừa đẹp nha.' -> source's 'Mình 53kg mặc size M nha. Size S thì sẽ chật hơn đó.' and,
   for a fit question on the size that fits ('Sai L rộng ko', 'có bị rộng không'), 'Mình 58kg mặc size L là vừa nha.'
   (owner 14 Dec: "vừa", nothing more). These lines come from source 7e85f5f (listed for the reply-rules branch), but
   they are size answers, so they live in sizing's cau_mau here.
6. A weight in two overlapping sizes whose heights differ, with no height: target offered both; now asks the height
   (source sizing.assess clarifiers). A weight in a gap of the chart still offers both (thích ôm / thích rộng).
7. "C lùi ra e xem có dài k" with an earlier weight and no length answer possible: no size advice (the AI's rule 6c
   handles the request to move), as in the source.

Kept from the target (not a rule change, only wording): out-of-chart weight 'Mẫu này có size đến 65kg thôi ạ.'; a
weight in a gap 'Mình 47.8kg mặc S hoặc M đều được, thích rộng thì lấy M nha.'.

Not ported: the source's trousers-length column answers (pants_length_cm / length_cm: "size S quần dài 98 phân",
"cần dài hơn thì có size M quần dài 100 phân"): this app's chart has no length column; lengths stay in the row note and
the AI answers "quần dài bn" from the chart (rule 7). The source's "nằm giữa size S từ 40 đến 47,5 cân với ..." gap
wording and NAMELESS_CALLS openings (the AI adds the name here).

## Tests so far

Baseline (dev 7f17c26): agent-core 904 tests; with the half-done sizing.py only the old sizing tests that expected a
length remark unasked failed.
Step 1: tests/test_studio_sizing.py updated (length only when asked, cau_mau) and +71 ported cases (kg53, fit
questions, length way out by garment, height-only length, follow-ups, move request, waist / bust / size_by):
129 passed; test_studio_ai.py 48 passed.

## Next steps

1. sizing.py: unit-first kg, waist/bust parsing, asks_own_fit, length-only-when-asked, way out, waist/size_by, cau_mau.
2. models.py: waist/bust columns, size_by; ai.py: schema, analyze prompt, _size_facts, rule 5b, pass size_by/product.
3. desktop: SizeRow fields, FactsEditor columns + "Chọn size theo", productInformation merge, test.
4. Port tests (tests/test_studio_sizing.py) with the source's real comments; run suite; commit.

## Follow-up implementation (16 Dec evening)

- `models.py`: validate optional waist/bust min/max (30–200 cm), reject reversed/non-finite/boolean ranges; `size_by` accepts weight/waist. Waist mode requires a complete waist range for every row. Old facts stay byte-compatible in shape (optional fields stored only when set).
- `ai.py`: extraction schema/prompt support waist/bust + size_by; context hides absent measurements. Pass product name/description and sizing mode to `advice_for`; prompt reads `cau_mau` verbatim and removes contradictory old one-sentence/no-hem-advice rules.
- Desktop: selector for weight/waist, waist/bust chart inputs, range validation and horizontal chart scrolling. Information merge fills new cells without overwriting known data; detects inverted ranges and only switches to waist mode when the complete chart supports it.
- New core contract tests: legacy compatibility, invalid waist charts, save/reload + waist-only viewer comment reaching the advisor. Desktop merge tests: waist/bust filling, incomplete/conflicting chart safety, explicit sizing mode preserved.
- Desktop productInformation tests: 6 passed. Worktree TypeScript check needs dependencies: main node_modules exists but absent locally; creating a junction was rejected by the filesystem sandbox. Coordinator will typecheck the integrated copy.
- Full branch suite stopped at coordinator request to avoid competing Chrome sessions; integrated full suite is running. Final targeted core verification (sizing + AI + size contract + product enrichment): 199 passed (3.30 s). No version bump, merge, push, or git metadata writes performed.

## Review fixes (17 Dec)

Branch `port/fix-sizing-1217` (off `port/integration-1216` 5717e83). Each finding probed first, then fixed with a
regression test using the exact inputs (tests/test_studio_sizing.py "review fixes", test_studio_size_contract.py,
desktop/tests/productInformation.test.ts).

1. Weight hidden by a waist/bust/hip number before it ("eo 70 52kg", "v1 88 v2 70 52kg", "mông 90 52kg", "eo 70-52kg"…):
   the circumference spans are blanked (offsets kept) before height/weight are read; "eo 52kg" is a weight. "eo 62
   52kg" now answers like "52kg eo 62". A "170 60kg" pair is a height + weight, not a 170-60 weight range.
2. Bare "hong/hông" (= "không") dropped from the hip words; "vòng hông" kept.
3. size_by waist accepts a row with one end of the waist ("eo dưới 70" S): models.py, FactsEditor check,
   productInformation (`hasWaistEverywhere`).
4. Fill-only "Điền thông tin" never switches size_by (weight is not stored, so absent may be a saved choice); an explicit
   replace switches to waist only when every size has a waist; nothing switches back to weight; warnings say why.
5. product_analyze: AI size_by waist with a size lacking any waist -> keeps weight + warning (was AI_INVALID_RESULT).
6. Prompt: rule 5 example "Mình 54kg mặc size M nha." ("vừa" only for fit questions); a measurement the chart lacks is
   answered as the source does (reply_lane a24279f: advise by the weight, or ask the weight/height; no remark on it),
   not "skip silently" and not the cart. Rule 5b now matches cau_mau for waist products (waist decides; weight only ->
   size + ask waist; height only -> ask weight).
7. Source guards for "m": one digit is a height next to a weight, alone only m4-m6 with no space and not after
   size/sz/sai; "M7 có dài k" / "size m 5" read no height (no length claim; the AI asks). "M7 muốn mặc s dc k" now gets
   no TU_VAN_SIZE (was ASK_WEIGHT) as in the source.
8. "là vừa" only with a fit word (rộng/chật/vừa/kích/ôm) and no waist/bust note; "mặc L có được" -> "… size L nha."
9. "1 mét 58 53kg" -> 1m58; "170 60kg" -> 1m70 60kg.
10. "quần lưng cao" / "cạp lưng" / "quần lửng" are not length questions; "chất" (with accent) is not "chật"; "m có …"
    (mình có) is not size M unless "M có dài/rộng…", and a size named with a size word wins ("m có size L" -> L).
