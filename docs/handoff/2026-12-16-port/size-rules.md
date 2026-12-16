# Port: size / fit / length rules (branch port/size-rules-1216)

Source (read-only reference): F:\Coder\sarae-ai-live-studio, commits be53d8c, b576feb, cf4bb87, b8130c1, 2619446,
d03e8bd, 810af0b, a24279f. Target: agent-core/src/sarae_agent/studio/sizing.py (+ ai.py prompt, models.py chart,
desktop FactsEditor.tsx / productInformation.ts / services/studio.ts).

## Status

Step: analysis done, writing code (nothing committed yet besides this note).

| Source commit | What | Status |
|---|---|---|
| be53d8c | weight required, height picks between two sizes, no size moved down | already present (target ca5edf6 / 52a1a0c / 4d470ff) |
| b576feb | "kg53" unit-first weight; earlier weight used only for fit questions (asks_own_fit) | to port (size parts only; names = other agent) |
| cf4bb87 | length said only when asked; height-only length question answered from chart heights; length of another size | to port |
| b8130c1 | way out in its own sentence | to port (content only; chat-box fitting = other agent) |
| 2619446 | kind way out by garment (lên lai / giày có đế / size dài hơn / hơi lửng tầm mắt cá / áo ngắn hơn) | to port |
| d03e8bd, 810af0b | intermediate waist steps | folded into a24279f end state |
| a24279f | per product size_by weight (default) / waist; waist+bust chart columns; notes | to port |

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

## Tests so far

Baseline (dev, before changes): running.

## Next steps

1. sizing.py: unit-first kg, waist/bust parsing, asks_own_fit, length-only-when-asked, way out, waist/size_by, cau_mau.
2. models.py: waist/bust columns, size_by; ai.py: schema, analyze prompt, _size_facts, rule 5b, pass size_by/product.
3. desktop: SizeRow fields, FactsEditor columns + "Chọn size theo", productInformation merge, test.
4. Port tests (tests/test_studio_sizing.py) with the source's real comments; run suite; commit.
