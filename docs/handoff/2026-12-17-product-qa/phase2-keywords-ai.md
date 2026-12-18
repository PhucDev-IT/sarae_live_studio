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

## Giai đoạn 3 — gộp với dev 0.4.4 (2026-12-18)
- Giai đoạn 2 đã commit trên `feat/qa-keywords-ai-decides` = `e1d143a` (gốc `2c29138`).
- `dev` = `a66a014` (0.4.4: port 16/12 — `quick_replies.py` mới, `knowledge.py`/`replies.py`/`ai.py`/`sizing.py` sửa nhiều,
  migration 12 = cột `products.qa` đã có trong 0.4.4). Cần merge `dev` vào nhánh này, giữ quyết định giai đoạn 2.
- Ghi P022 vào Studio thật: lõi 0.4.3 chạy được ở cổng 8797 nhưng API trả `LICENSE_REQUIRED` (cổng kiểm license, KHÔNG
  được lách). Lõi đó đã tắt. Hướng còn lại: user dùng nút "Nhập JSON" (sau khi có bản build chứa nhánh này) với
  `p022-set-ni.json`, hoặc nhập tay trên 0.4.4.
- [ ] Merge `dev` vào `feat/qa-keywords-ai-decides` (subagent), test xanh
- [ ] Điều phối kiểm tra, commit merge, merge vào `dev` (chờ user)

### Nhật ký merge (subagent ghi)
- 2026-12-18 bước 1: đã chạy `git merge dev --no-commit --no-ff` (dev = a66a014). Xung đột 3 file: `agent-core/src/sarae_agent/studio/knowledge.py`,
  `agent-core/src/sarae_agent/studio/replies.py`, `desktop/src/features/studio/productInformation.ts`. Các file khác tự gộp (ai.py, test_studio_replies.py,
  productInformation.test.ts tự gộp — cần kiểm lại). Dev vẫn trả lời ngay Q&A bằng `qa_match` (AND, dùng `keyword_span`) → giữ quyết định nhánh này (bỏ).
- bước 2 (đã sửa xung đột, CHƯA `git add`, chưa chạy test):
  - `knowledge.py`: giữ `qa_hits` (cụm trọn trên `fold`, khớp MỘT từ khóa) + giữ `_plain_keyword`/`keyword_span` của dev (không dùng cho Q&A nữa);
    bỏ `qa_match` (AND). → CẦN USER QUYẾT: `qa_hits` có nên dùng `keyword_span` cho từng từ khóa không (xem báo cáo).
  - `replies.py`: import quick_replies của dev; `ingest()` AI tắt → bỏ qua trừ `shipping_fee_question` HOẶC `host_action_request`;
    `answer()`: phí ship → `_quick` (dev) → AI tắt thì bỏ qua → AI (không còn nhánh Q&A trả ngay).
  - `productInformation.ts`: import gộp `ShopQA, SizeRow` + `hasWaistEverywhere` (dev); `productImportData` nay đọc thêm waist/bust và `size_by: 'waist'` (+ test).
  - Còn: sửa `tests/test_studio_reply_port.py` (dev test `qa_match`) → chuyển sang `keyword_span`; chạy pytest/typecheck/test:products; kiểm p022.
- bước 3: `tests/test_studio_reply_port.py` (dev) chuyển các assert `qa_match` → `keyword_span` (cùng nghĩa 1 từ khóa); `tests/test_studio_replies.py`
  test dev `test_the_shops_qa_and_the_shipping_line_come_before_the_instant_lines` đổi thành `..._the_shops_qa_is_never_sent_at_once`
  (Q&A shop "còn hàng" không gửi ngay nữa → câu nhanh còn hàng của dev trả lời trước). `uv run pytest -q` = 1419 passed. Còn: desktop + p022 + git add.
- bước 4 (XONG, 2026-12-18): desktop `npm run typecheck` sạch, `npm run test:products` 9/9. `p022-set-ni.json` qua `product_facts` (dev) + `validate_qa`
  (20 câu, không freeship, không trường nào bị bỏ; không có size_by/waist/bust, mặc định theo cân nặng). Đã `git add` 6 file sửa; KHÔNG còn file xung đột;
  merge đang ở trạng thái staged, CHƯA commit (điều phối commit). File này (phase2-keywords-ai.md) chưa `git add`.
- CẦN USER QUYẾT (1): `qa_hits` khớp cụm trọn không dấu (nhánh này) hay dùng `keyword_span` của dev cho từng từ khóa (có dấu thì phân biệt
  "phai"/"phải", cho phép đảo thứ tự/cách ≤2 từ). Hiện giữ cụm trọn.
- CẦN USER QUYẾT (2): thứ tự ưu tiên. Dev: Q&A shop/sản phẩm trả ngay TRƯỚC câu nhanh (`_quick`: còn hàng/giá biến thể, áo quần khác size,
  nhờ người trong video). Nay Q&A chỉ đi qua AI, nên câu nhanh của dev trả lời trước (vd Q&A "còn hàng" của shop không còn được dùng cho
  "còn hàng không shop" — câu nhanh còn hàng trả lời). Lựa chọn: giữ như hiện tại / bỏ qua câu nhanh khi bình luận khớp một Q&A (để AI quyết).
