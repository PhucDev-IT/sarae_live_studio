# Backend (agent-core) — tiến độ

Hợp đồng: xem `README.md`. Chỉ sửa trong `agent-core/`.

## Checklist
- [x] `knowledge.py`: tách hàm kiểm tra danh sách Q&A dùng chung (shop: tối đa 60, sản phẩm: tối đa 20)
- [x] `storage.py`: migration cột `products.qa TEXT NOT NULL DEFAULT '[]'`
- [x] `service.py`: `_serialize_product` trả `qa`; `studio.products.update` nhận `qa` (từ chối freeship); `product_context` có `qa`
- [x] `transport.py`: kiểm tra `studio.products.update` chuyển `qa` qua được
- [x] `ai.py`: `product_prompt_context` thêm `hoi_dap`; câu prompt ưu tiên Q&A sản phẩm
- [x] `replies.py`: so Q&A sản phẩm đang ghim trước Q&A shop (cả lúc nhận khi AI tắt, cả lúc trả lời)
- [x] Test mới trong `agent-core/tests/` + toàn bộ test studio xanh

## Đang làm
**Xong** (2026-12-17). Test: `cd agent-core && uv run pytest -q` = 1123 passed (studio: 664 passed; file mới `tests/test_studio_product_qa.py` 26 passed). Không có test nào hỏng sẵn từ trước.

## Ghi chú / quyết định phát sinh
- knowledge.py: thêm `MAX_PRODUCT_QA = 20`, `validate_qa(qa, limit)` (dùng chung, `validate_shop` gọi với MAX_QA), `qa_prompt_context(qa)` (bỏ câu freeship, dạng `{tu_khoa, tra_loi}`), `qa_free_shipping_problems(qa)` ("Câu Q&A n"). `shop_prompt_context`/`shop_free_shipping_problems` giờ gọi các hàm này, hành vi shop không đổi.
- storage.py: migration số **12** = `ALTER TABLE products ADD COLUMN qa TEXT NOT NULL DEFAULT '[]'`. (DB đã lên 12 mở bằng bản Studio cũ sẽ báo "requires a newer version" — hành vi có sẵn cho mọi migration.)
- service.py: import `MAX_PRODUCT_QA, qa_free_shipping_problems, validate_qa` từ knowledge. `_serialize_product` thêm `product["qa"]` (parse + validate_qa; lỗi/thiếu cột → `[]`). `_update_product` nhận `qa`: validate (≤20) rồi từ chối freeship (`VALIDATION_ERROR`, `details.field = "qa"`, message giống shop_save). Thông báo thiếu tham số đổi thành "Provide the product description, facts or Q&A to update." `product_context` có key `qa` (danh sách `{keywords, answer}`).
- transport.py: KHÔNG cần sửa — products.update/list đi qua `service.dispatch` + `_thumbnail_url` (copy cả dict), tham số được kiểm bằng tập key trong route table của service.
- ai.py: `product_prompt_context` thêm key `hoi_dap` = `qa_prompt_context(product["qa"])` CHỈ KHI có ít nhất 1 câu (sản phẩm không có Q&A thì prompt không đổi). Bỏ câu freeship. Vì `reply()` tính `allowed_money(product_prompt_context(product), ...)`, giá trong câu trả lời mẫu của sản phẩm tự thành giá hợp lệ. `product_brief` (MAU_KHAC) KHÔNG có hoi_dap → Q&A sản phẩm khác không lọt vào prompt. Quy tắc 10 của prompt thêm: PRODUCT.hoi_dap ưu tiên hơn SHOP.hoi_dap khi cùng ý. `product_analyze` cũng thấy hoi_dap trong PRODUCT (vô hại, không sửa).
- service.py: thêm `product_qa(product_id) -> list` (chỉ SELECT cột qa, rẻ; không có/hỏng → `[]`) cho đường trả lời tức thì.
- replies.py: thêm `_product_qa(product_id)` (lỗi bất kỳ → `[]` + log warning) và `_has_ready_answer(text)` (AI tắt: nhận vào hàng chờ nếu khớp Q&A sản phẩm đang ghim HOẶC Q&A shop — khớp thô, không lọc freeship, giống hành vi cũ của shop để câu hỏi phí ship vẫn tới quy tắc SHIP_FEE_REPLY). Trong `answer()`: thứ tự = câu hỏi phí ship (giữ ưu tiên cũ) → Q&A sản phẩm (`reason = "Q&A sản phẩm: <từ khóa>"`) → Q&A shop → AI. Câu Q&A sản phẩm hứa freeship bị bỏ qua và rơi xuống Q&A shop.
- Test mới `agent-core/tests/test_studio_product_qa.py`: validate (giới hạn 20/6/40/300, gộp từ khóa trùng, freeship bị từ chối `details={"field":"qa"}`), giữ qa qua TikTok sync, migration 12 (DB cũ → `qa: []`), cột qa hỏng → `[]`, desk: Q&A sản phẩm ghim trả lời trước, Q&A sản phẩm khác không dùng, câu phí ship giữ ưu tiên, câu freeship trong DB không bao giờ nói, lỗi đọc qa → rơi về Q&A shop, AI tắt vẫn nhận câu khớp Q&A sản phẩm ghim, `hoi_dap` trong prompt + giá trong câu mẫu thành giá hợp lệ.
- Không lệch so với README.md. Chỉ thêm (ngoài hợp đồng, nội bộ backend): `StudioService.product_qa()`; key `hoi_dap` chỉ xuất hiện khi sản phẩm có ≥1 câu (không freeship).
