# Hỏi đáp từ video LIVE 18/12 — tiến độ

Bắt đầu: 2026-12-18 22:40. User: "dịch transcript rồi phân tích để đưa vào bộ QA, trích thêm thông tin tư vấn sản phẩm bổ ích".
**Claude nào tiếp tục:** đọc file này, làm tiếp từ mục chưa tick. Cập nhật sau mỗi bước.

## Nguồn
- Video: `C:\Users\Phuc\Videos\TikTokLiveRecorder\recordings\linhphuongreview2\TK_linhphuongreview2_2026-12-18_19-57-14_7720624398630193940.mp4`
  (3,58 GB, 9691 s ≈ 2 giờ 41 phút, đã ghi xong).
- Âm thanh tách ra: `output/transcripts/2026-12-18/part_0..3.wav` (16 kHz mono, mỗi phần 2430 s; part_N bắt đầu ở N×2430 s).
- Transcript: `output/transcripts/2026-12-18/part_N.jsonl` ({start, end, text}, giây tính trên cả video), `part_N.done` = phần đã xong.
  Script `output/transcripts/2026-12-18/transcribe.py` (faster-whisper medium, GPU float16, tiếng Việt, VAD) — chạy lại sẽ bỏ qua
  phần đã `.done`: `F:\Coder\sarae-voice-server\.venv\Scripts\python.exe -I transcribe.py "F:/Coder/sarae_live_studio/output/transcripts/2026-12-18" medium`
- User đã tắt LIVE (22:4x) → được dùng GPU. Khi đang LIVE thì KHÔNG dùng GPU.

## Sản phẩm (user nói 2026-12-18)
Cả video nói về MỘT sản phẩm: `79 -[ Sét 3 Chi Tiết ] Áo Ghile Cổ Sen Đính Nơ Kèm Áo Thun Mix Chân Váy Dáng Xòe Xinh Xắn - Thinhhanshop`
(không có trong danh mục app cũ). Có một đoạn ngắn quanh **phút 35** (~2100 s) nói về sản phẩm khác → bỏ đoạn đó
(xem kỹ khoảng 33–38 phút, chỉ bỏ phần nói về sản phẩm khác).

## Đầu ra dự kiến
- `docs/handoff/2026-12-18-live-qa/set-3-chi-tiet.json`: định dạng nút "Nhập JSON" của Studio ({tiktok_product_id?, description?, facts?, qa}),
  Hỏi đáp tối đa 20 câu/sản phẩm, 1–6 từ khóa (từ khóa là các cách hỏi thay thế, khớp một là đủ), trả lời ≤ 300 ký tự, không hứa freeship,
  không ghi giá/tồn kho (giá lấy từ TikTok).
- `docs/handoff/2026-12-18-live-qa/tu-van.md`: thông tin tư vấn bổ ích trích từ lời MC (có mốc thời gian), câu khách hay hỏi.
- Set nỉ P022 đã có 20 câu ở `docs/handoff/2026-12-17-product-qa/p022-set-ni.json` → chỉ bổ sung/thay câu nếu video có ý mới.

## Checklist
- [x] Tách âm thanh 4 phần
- [x] Transcript 4 phần XONG ( ~12 phút âm thanh / 1 phút; lần 1 lỗi PyAV `metadata_errors` → script tự đọc WAV bằng `wave`+numpy)
- [x] Phân tích từng phần (1 subagent / phần → `findings-part-N.md`): [x] part 0 (bỏ 34:47–35:05 = mã số 8) [x] part 1 [x] part 2 (bỏ 83:19–83:35 mã số 3; mới: áo trong cotton co giãn 4 chiều, 50 kg nên lấy M vì áo không co như váy) [x] part 3 (subagent đang chạy 23:1x)
- [x] Soạn Hỏi đáp + tư vấn, kiểm bằng `validate_qa` / `product_facts`
- [x] Báo user (2026-12-18)

## Việc dở khác (không thuộc việc này)
- Nhánh `feat/qa-keywords-ai-decides`: merge `dev` 0.4.4 đang STAGED, chưa commit (xem `docs/handoff/2026-12-17-product-qa/phase2-keywords-ai.md`,
  mục "Nhật ký merge"); lần chạy test kiểm tra bị ngắt giữa chừng → cần chạy lại test rồi mới commit. 2 câu "CẦN USER QUYẾT" chưa hỏi user.

## Ghi chú
- Danh mục sản phẩm app cũ (34 SP, Hỏi đáp cũ theo SP, bảng size): `output/transcripts/2026-12-18/catalog.json` (tạo từ `sarae-ai-live-studio/phase1/data/shop/*.yaml`, chỉ đọc).

## BÀN GIAO (2026-12-18 ~23:10) — Claude tiếp theo làm theo thứ tự này
1. Transcript: kiểm tra `output/transcripts/2026-12-18/part_3.done`. Chưa có → chạy lại lệnh ở mục "Nguồn" (bỏ qua phần đã .done).
2. Phân tích: `findings-part-0.md`, `findings-part-1.md` XONG. `findings-part-2.md` có thể đang/đã được subagent viết — nếu file
   thiếu hoặc dở thì viết lại. `findings-part-3.md` (part_3.jsonl, ≈7290–9691 s) chưa làm. Mỗi file theo đúng 6 mục của
   findings-part-0.md (Đoạn bỏ qua / Dữ kiện / Khách hỏi–MC trả lời / Tư vấn / Không dùng cho Hỏi đáp / Nghi ngờ ASR),
   dùng bảng giải mã ASR ở đầu findings-part-0.md.
3. Tổng hợp (sau khi đủ 4 findings) → `docs/handoff/2026-12-18-live-qa/set-3-chi-tiet.json`:
   `{"product": "<tên đầy đủ>", "description": "...", "facts": {sizes, colors, material, shipping:"", notes, extras}, "qa": [...]}`
   - Hỏi đáp ≤ 20 câu, 1–6 từ khóa/câu (≤ 40 ký tự, là các cách hỏi thay thế), trả lời ≤ 300 ký tự, giọng "dạ… nha".
   - KHÔNG ghi giá, voucher, tồn kho, quà "quần đùi/quần bảo hộ tặng khi đã săn trên live" (có điều kiện, không hứa chắc),
     KHÔNG hứa freeship, KHÔNG hứa số ngày giao cụ thể (MC nói lệch 4–7 ngày → chỉ nói "hàng order Quảng Châu, khoảng 1 tuần tùy khu vực" nếu cần, đánh dấu cần user xác nhận).
   - Dữ kiện chắc (part 0+1): vải dạ ép 2 lớp, lót full, đứng form, váy xòe; set = áo trong cổ sen (áo thun/giữ nhiệt cotton dày)
     + gile (đính nơ cố định, ngắn) + chân váy cạp chun (không khóa, sau trơn, gập cạp để ngắn); các món rời; chỉ áo trong bán lẻ;
     màu nâu, đen (đen gọn người, nâu tôn da trắng); size S/M/L nhận ≤ 65 kg: S 40–48, M 49–56, L 57–65 (49 kg mà ≥1m60–1m63 → M);
     MC 1m60/42 kg mặc S; bầu mặc được váy (gile không che bụng bầu lớn); mix: áo trong mặc riêng với quần bò/quần đùi,
     quần tất đen mỏng/tất da, giày búp bê; kiểm hàng/mặc thử khi nhận.
   - Mâu thuẫn cần user xác nhận: quần bảo hộ (váy có lót quần hay quần rời tặng kèm?), cổ sen ở áo trong hay gile (MC: áo trong),
     số ngày giao, 1m6/49 kg ra S hay M.
   - Kiểm: `cd agent-core && uv run python -I -c` với `sarae_agent.studio.models.product_facts` và `knowledge.validate_qa(qa, MAX_PRODUCT_QA)`
     + `qa_free_shipping_problems`. Định dạng đọc được bởi nút "Nhập JSON" (desktop `productImportData`).
4. `tu-van.md`: thông tin tư vấn bổ ích + câu khách hay hỏi (có mốc thời gian), cách MC xử lý phản đối (đắt, giao lâu, giống live không).
5. Báo user (tiếng Việt): file JSON, các điểm cần xác nhận, cách nạp bằng nút "Nhập JSON" (chỉ có ở bản build từ nhánh
   `feat/qa-keywords-ai-decides`; Studio 0.4.4 thì nhập tay).

## Việc dở khác — merge 0.4.4 (nhánh `feat/qa-keywords-ai-decides`, đã push e1d143a)
- Merge `dev` (a66a014) đang STAGED chưa commit; `docs/handoff/2026-12-17-product-qa/phase2-keywords-ai.md` chưa `git add`.
  Subagent báo pytest 1419 pass, typecheck sạch, test:products 9/9 — điều phối chạy lại thì bị ngắt (Claude Code tắt) → CHẠY LẠI rồi
  mới commit (`git -c user.name=PhucDev-IT -c user.email=nguyenvanphuc3603@gmail.com commit`), push nhánh; KHÔNG merge vào dev khi chưa hỏi user.
- 2 câu CẦN USER QUYẾT (chưa hỏi): (1) khớp từ khóa Q&A nguyên cụm (hiện tại) hay dùng `keyword_span` của dev (phân biệt phai/phải, cho đảo thứ tự);
  (2) Q&A hay câu trả lời nhanh `_quick` (còn hàng/giá/size…) ưu tiên hơn — A: giữ (câu nhanh thắng), B: khớp Q&A thì bỏ câu nhanh để AI quyết.

## User trả lời (2026-12-18 ~23:30) + kết quả
- Váy có lót sẵn quần bảo hộ. Giao 4–6 ngày. Cổ sen: áo NGOÀI là gile đính nơ, áo TRONG là áo dài tay cổ sen.
- Size: KHÔNG theo lời MC; tư vấn theo bảng size user đã đặt trong "Thông tin chi tiết" (Studio) → file chỉ chứa Hỏi đáp, không chứa facts/mô tả.
- XONG: `set-3-chi-tiet.json` (16 câu Hỏi đáp, qua `validate_qa`, không freeship; `goi_y_mo_ta`/`goi_y_thong_tin_them` chỉ là gợi ý, không được nạp).
  Script tạo: `output/transcripts/2026-12-18/make_set3.py`.
- Code: nút Nhập JSON giờ chỉ thay phần file CÓ (file chỉ có qa → giữ mô tả + bảng size) — `productInformation.ts` (ImportedInformation optional),
  `ProductsPanel.tsx`, `ProductEnrichment.tsx`, test mới; typecheck sạch, test:products 9/9. Sửa trên nhánh `feat/qa-keywords-ai-decides`
  (cùng merge 0.4.4 đang staged, CHƯA commit).
- XONG `tu-van.md` (6 mục + nguồn hàng); đã chèn khối "Shop đã xác nhận" ở mục 5.
- Còn lại (không thuộc việc video): commit merge 0.4.4 + sửa Nhập JSON trên `feat/qa-keywords-ai-decides` sau khi chạy lại test; 2 câu CẦN USER QUYẾT.

## User quyết câu (2) (2026-12-18): "Để AI quyết"
- Nhánh `feat/qa-before-quick` (worktree `.claude/worktrees/qa-before-quick`, từ dev 15b55e9): trong `replies.py answer()`,
  sau câu phí ship, nếu AI bật và bình luận khớp Q&A (sản phẩm đang ghim hoặc shop, bỏ câu hứa freeship) → gọi AI, KHÔNG gửi câu nhanh
  (`_quick`). Không khớp Q&A → câu nhanh như cũ. AI tắt → như cũ (ingest vẫn bỏ qua trừ phí ship / nhờ người trong video).
  Hàm mới `_qa_hit`. Test: sửa `test_the_shipping_line_comes_first_and_a_qa_hit_goes_to_the_ai_before_the_instant_lines`,
  thêm `test_the_pinned_products_qa_hit_also_goes_to_the_ai_before_the_instant_lines`.
- Test dev 15b55e9 (trước thay đổi này): pytest 1419 pass, typecheck sạch, test:products 9/9.
- Câu (1) (khớp nguyên cụm hay `keyword_span`) user CHƯA trả lời → giữ nguyên cụm.

## Trạng thái cuối (2026-12-18)
- `dev` = merge `feat/qa-keywords-ai-decides` (15b55e9: test 1419 pass, typecheck sạch, test:products 9/9)
  + merge `feat/qa-before-quick` (Q&A khớp → AI quyết trước câu nhanh; test 1420 pass) — đã push.
- Còn câu (1) chưa có quyết định của user: khớp từ khóa nguyên cụm (đang dùng) hay `keyword_span` của 0.4.4.

## Subagent: kiểm tra desktop + review keyword_span (2026-12-18)

Worktree `.claude/worktrees/qa-keyword-span` (nhánh `feat/qa-keyword-span`, chưa commit). Không chạy pytest (agent khác đang chạy).

**Lệnh và kết quả (trong `desktop/`)**
- `npm ci` (worktree chưa có node_modules): OK.
- `npm run typecheck` (`tsc -b`): pass, 0 lỗi.
- `npm run test:products`: 9/9 pass, 0 fail.

**Review `git diff` (qa_hits dùng keyword_span) — không thấy lỗi thật**
- Từ khóa rỗng / chỉ dấu câu (`"???"`): bị lọc bởi `if fold(word)`, keyword_span cũng trả None → không khớp. Bình luận rỗng / `None`: `fold(text or "")` trả `[]`.
- Chữ "đ" và chữ hoa: keyword_span dùng `.lower()` + so `fold()` (đ→d) → "Đổi Size" khớp "doi size dc ko", "đổi size" khớp "ĐỔI SIZE ĐƯỢC KO" (đã thử bằng python của venv, không pytest).
- Caller: `replies.py::_qa_hit` truyền `entry["comment"]` + lọc câu freeship như cũ; `qa_prompt_context` chỉ gọi khi có comment. Kiểu trả về không đổi → không ảnh hưởng.
- Lưu ý (đúng thiết kế, không phải lỗi): từ khóa trộn có dấu và không dấu như "kiem hàng" KHÔNG khớp "kiểm hàng" khi khách gõ có dấu, vì chữ không dấu trong từ khóa có dấu được hiểu đúng như gõ ("phai màu" không khớp "phải", review 17/12). Từ khóa có dấu thì các chữ có thể đảo thứ tự trong cửa sổ ("hàng kiểm" khớp "kiểm hàng"); AI vẫn quyết định có dùng câu mẫu hay không.

**Chữ trên UI**
- `ProductsPanel.tsx`, `QAEditor.tsx`: không còn câu nói "khớp nguyên cụm" hay "có dấu hay không dấu đều được" → không sửa. Gợi ý mới ở `AIPanel.tsx` đúng với hành vi.

**File đã sửa:** chỉ file README này.

## User quyết câu (1): "Chuyển sang 0.4.4" — nhánh `feat/qa-keyword-span` (worktree `.claude/worktrees/qa-keyword-span`, từ dev de19dbb)
- `knowledge.qa_hits` khớp từng từ khóa bằng `keyword_span` (từ nguyên, chen tối đa 2 chữ, khách gõ có dấu thì dấu phải đúng,
  từ khóa lưu không dấu so không dấu). Test mới `test_qa_hits_matches_as_the_old_app`; dòng hướng dẫn AIPanel.tsx sửa theo.
- Kết quả: pytest 1428 pass; typecheck sạch; test:products 9/9 (subagent, mục trên).
- Lưu ý: từ khóa trộn có dấu/không dấu ("kiem hàng") không khớp khách gõ có dấu "kiểm hàng" → nên gõ từ khóa có dấu đầy đủ hoặc không dấu hết.
- Đã commit trên nhánh; CHƯA merge vào dev (chờ user).
