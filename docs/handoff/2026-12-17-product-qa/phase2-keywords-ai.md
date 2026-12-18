# Giai đoạn 2 — từ khóa "hoặc", AI quyết định (như app cũ) + chép set nỉ P022

Bắt đầu: 2026-12-17. Nhánh: `feat/qa-keywords-ai-decides` (từ `dev` @ 2c29138, đã có Hỏi đáp riêng sản phẩm).
**Claude nào tiếp tục:** đọc `README.md` (giai đoạn 1, đã merge + push) rồi file này. Tick checklist sau mỗi bước.
Quy tắc: chỉ sửa code; không khởi động lại Studio/OBS/Chrome; không đụng LIVE/DB AppData; không tự commit.

## User đã chọn (2026-12-17)
1. Từ khóa của một câu Hỏi đáp là **các cách hỏi thay thế nhau**: bình luận chứa MỘT từ khóa (cả cụm, khớp không dấu,
   ranh giới từ) là khớp. Trước đây phải chứa TẤT CẢ.
2. **Không trả lời ngay theo từ khóa nữa** (cả Q&A shop và Q&A sản phẩm). Giống app cũ (`sarae-ai-live-studio`
   `phase1/src/sarae_director/knowledge.py` `candidates()` + Tier 1): từ khóa chỉ để đánh dấu câu mẫu có thể đúng,
   AI đọc và quyết định dùng hay không. Lý do: khớp 1 từ khóa mà trả ngay thì dễ sai ("đỏ đô còn size M không").
   Hệ quả user chấp nhận: AI tắt thì Hỏi đáp không tự trả lời được.
3. Câu "màu gì" của P022: ghi có 2 màu nâu và đỏ đô (không chỉ đỏ đô như app cũ).
4. Không phân tích video, chỉ dùng dữ liệu app cũ.

## Thiết kế backend
- `knowledge.py`: thay `qa_match` (một câu, AND, ≤12 chữ) bằng `qa_hits(text, qa) -> list[dict]`: các câu có ÍT NHẤT
  một từ khóa xuất hiện như một cụm trọn trong `fold(text)` (ranh giới từ, như `contains_phrase` app cũ). Không giới hạn số chữ.
- `replies.py`: bỏ đường trả lời tức thì bằng Q&A (shop + sản phẩm) và `_has_ready_answer`. Giữ nguyên câu trả lời cố định
  phí ship (`shipping_fee_question` → `SHIP_FEE_REPLY`). Khi AI tắt: bỏ qua "AI đang tắt", TRỪ câu hỏi phí ship (vẫn trả câu cố định).
- `ai.py`: trong `reply()`, tính câu khớp của Q&A sản phẩm đang ghim và Q&A shop; đánh dấu trong context gửi AI
  (vd mỗi mục `hoi_dap` có `"khop": true`). Prompt: câu mẫu `khop=true` là câu khách có thể đang hỏi — đúng ý thì trả lời
  theo nội dung đó (được rút gọn, không thêm sự thật mới), không đúng ý thì bỏ qua; PRODUCT.hoi_dap thắng SHOP.hoi_dap.
- Kiểm tra lưu (1–6 từ khóa, ≤40 ký tự, trả lời ≤300, freeship bị chặn) giữ nguyên.

## Thiết kế frontend (điều phối tự làm — chỉ đổi chữ)
- Trang Kiến thức shop: mô tả trang + callout dưới "Hỏi đáp có sẵn" đổi sang: mỗi từ khóa là một cách khách hay hỏi,
  khớp một là đủ; AI đọc câu mẫu khớp và trả lời theo đó khi đúng ý.
- Modal sản phẩm, tab "Hỏi đáp riêng": callout bỏ "trả lời ngay, không chờ AI".

## Checklist
- [x] Backend (subagent): knowledge/replies/ai + test, `cd agent-core && uv run pytest -q` xanh
- [x] Frontend chữ (điều phối) + `npm run typecheck` (AIPanel: mô tả trang + callout; ProductsPanel: callout tab Hỏi đáp riêng)
- [x] Soạn dữ liệu P022 theo định dạng app mới → `docs/handoff/2026-12-17-product-qa/p022-set-ni.json` (facts qua `product_facts` OK; 20 câu Q&A: gộp qa-100+102 màu, qa-095+111 quần bảo hộ/hở; mô tả viết lại từ dữ kiện cũ; không có giá — giá lấy từ TikTok)
- [x] Nút **Nhập JSON** trong modal sản phẩm (user cho phép 2026-12-17): `productImportData` trong `productInformation.ts` (đọc file Xuất JSON hoặc {description, facts, qa}; từ chối file của sản phẩm TikTok khác), nút cạnh Xuất JSON trong `ProductEnrichment.tsx`, nạp vào bản nháp (chưa lưu), test mới; typecheck + test:products 6/6; đã thử nạp p022-set-ni.json OK
- [ ] Ghi P022 vào Studio thật: thử chạy lõi 0.4.3 (worktree `.claude/worktrees/v043`, không đổi schema) trong terminal của user để gọi API `studio.products.update` (mô tả + dữ kiện) — lệnh bị auto mode chặn, chờ user cho phép. Hỏi đáp chỉ ghi được sau khi cài bản mới (migration 12).
- [x] Điều phối kiểm tra chéo (2026-12-17): pytest 1128 pass, `tsc -b` sạch; P022 qua `validate_qa` (20 câu, không freeship)
- [ ] Commit trên `feat/qa-keywords-ai-decides` + merge `dev` (chờ user)

## Đang làm
Code xong, chưa commit. Còn: ghi P022 vào Studio (chờ user cho phép chạy lõi), commit/merge.

## Ghi chú
- API Studio cần token ngẫu nhiên mỗi lần chạy → không ghi thẳng vào Studio từ shell. Dữ liệu P022 đưa vào qua giao diện.
- Studio đang cài (0.4.3) chưa có cột `qa`: Hỏi đáp sản phẩm chỉ nhập được sau khi cập nhật bản mới (sau LIVE).

## Giai đoạn 2 — backend
- [x] Bước 1 `knowledge.py`: `qa_match` → `qa_hits(text, qa)` (khớp MỘT từ khóa, cụm trọn trên `fold`, không giới hạn số chữ).
  `qa_prompt_context(qa, comment=None)` và `shop_prompt_context(shop, comment=None)`: có comment thì mục khớp có `"khop": true`
  (không khớp thì không có key). `QA_MAX_WORDS` giữ lại vì `shipping_fee_question` còn dùng. Docstring module đã sửa.
- [x] Bước 2 `replies.py`: bỏ `_product_qa`, `_has_ready_answer`, nhánh "Q&A sản phẩm"/"Q&A của shop" trong `answer()`;
  import chỉ còn `SHIP_FEE_REPLY, shipping_fee_question`. `ingest()`: AI tắt → "AI đang tắt." trừ `shipping_fee_question(text)`.
  `service.product_qa` giữ lại (test dùng), chỉ sửa docstring.
- [x] Bước 3 `ai.py`: `product_prompt_context(product, comment=None)`; `reply_prompt` gọi nó với comment (đánh dấu PRODUCT.hoi_dap);
  `StudioAI.reply()` gọi `shop_prompt_context(load_shop(...), comment)` (đánh dấu SHOP.hoi_dap). `allowed_money` vẫn dùng
  `product_prompt_context(product)` (không đổi). Quy tắc 10 của prompt viết lại phần hoi_dap (khop = true → đúng ý thì theo
  tra_loi, rút gọn được, không thêm dữ kiện; không đúng ý thì bỏ qua; PRODUCT thắng SHOP).
- [x] Bước 4 test (chi tiết bên dưới)
- Bước 4 test: `tests/test_studio_knowledge.py` xong (qa_match → qa_hits, OR, cụm trọn, khop). Còn: test_studio_replies.py,
  test_studio_product_qa.py, test_studio_ai.py, rồi chạy toàn bộ `uv run pytest -q`.
- Bước 4 test (tiếp): test_studio_product_qa.py (desk: Q&A → AI; AI tắt chỉ phí ship; `test_the_ai_sees_which_qa_the_comment_hits`
  khop cho PRODUCT + SHOP, Q&A sản phẩm không ghim không vào prompt) và test_studio_replies.py đã sửa. Còn: chạy toàn bộ suite.
- **Backend XONG** (2026-12-17): `cd agent-core && uv run pytest -q` = 1128 passed. Chưa commit (chờ điều phối/user).
