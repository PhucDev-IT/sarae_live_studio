# Hỏi đáp riêng từng sản phẩm (per-product Q&A) — kế hoạch & tiến độ

Bắt đầu: 2026-12-17. Nhánh: `feat/product-qa` (tách từ `dev` @ 7f17c26). Chưa commit gì cho tới khi xong và kiểm tra.

**Claude nào tiếp tục việc này:** đọc file này, rồi `backend.md` và `frontend.md` (mỗi phần có checklist + "Đang làm / Còn lại").
Làm tiếp từ mục chưa tick. Cập nhật file note của phần mình sau MỖI bước xong (không đợi cuối).
Quy tắc repo: chỉ sửa code, không khởi động lại Studio/OBS/Chrome, không đụng phiên LIVE đang chạy. Không tự commit
(người điều phối commit bằng `git -c user.name=PhucDev-IT -c user.email=<email của user> commit ...`, không sửa git config).

## Vì sao
App cũ `sarae-ai-live-studio` (0.1.x) có Hỏi đáp gắn với từng sản phẩm. App này chỉ có Hỏi đáp cấp shop (trang AI)
và "Thông tin sản phẩm" (facts). User muốn có lại Hỏi đáp riêng cho từng sản phẩm.

## Thiết kế đã chốt (hợp đồng giữa backend và frontend — không tự đổi; cần đổi thì ghi vào đây trước)

Dữ liệu: mỗi sản phẩm có `qa: [{keywords: string[], answer: string}]`, cùng hình dạng với Hỏi đáp shop.
- Tối đa **20** câu mỗi sản phẩm; mỗi câu 1–6 từ khóa (mỗi từ ≤ 40 ký tự), trả lời 1–300 ký tự (giống shop).
- Lưu ở cột mới `products.qa TEXT NOT NULL DEFAULT '[]'` (migration giống cột `facts` trong `storage.py`).
- Câu trả lời hứa freeship bị từ chối khi lưu (giống shop, PM 9 Dec 2026).

API:
- `studio.products.update` nhận thêm tham số `qa` (cùng `description`, `facts`; ít nhất một trong ba).
  Trả về `{product}` như cũ, trong đó `product.qa` là danh sách đã làm sạch.
- `studio.products.list` / mọi chỗ trả product: có `qa` (dữ liệu hỏng → `[]`).

Trả lời bình luận (agent-core `replies.py`):
- Câu Q&A của **sản phẩm đang ghim trên sóng** (`_product_on_air()`) được so trước; khớp đúng 1 câu → gửi ngay,
  không gọi AI, `reason = "Q&A sản phẩm: <từ khóa>"`. Không khớp → so Q&A shop như cũ.
- Khi AI tắt: bình luận khớp Q&A sản phẩm đang ghim HOẶC Q&A shop vẫn được nhận vào hàng chờ.
- Q&A của sản phẩm khác (không ghim) không bao giờ dùng để trả lời tức thì.
- AI path: `product_prompt_context` thêm `hoi_dap` của sản phẩm (bỏ câu hứa freeship); prompt nói câu trả lời mẫu
  của sản phẩm ưu tiên hơn của shop khi cùng ý. Giá viết trong câu trả lời mẫu được coi là giá hợp lệ (allowed_money).

Giao diện (desktop):
- Modal "Thông tin sản phẩm cho AI" (ProductsPanel) có thêm mục **"Hỏi đáp riêng của sản phẩm"**: các dòng
  từ khóa (cách nhau dấu phẩy) + câu trả lời, nút thêm/xóa, tối đa 20; lưu cùng nút Lưu của modal.
- Dùng chung một component dòng Q&A với trang AI (tách từ AIPanel ra `QAEditor.tsx`).
- Trang AI, mục "Hỏi đáp có sẵn": thêm gợi ý ngắn "Câu chỉ đúng với một sản phẩm thì thêm trong Thông tin sản phẩm".

## Phân công
| Phần | Ai | File note | Phạm vi file |
|---|---|---|---|
| Backend | subagent A | `backend.md` | chỉ `agent-core/` |
| Frontend | subagent B | `frontend.md` | chỉ `desktop/` |
| Kiểm tra + commit | điều phối | file này | — |

## Trạng thái tổng
- [x] Đọc code, chốt thiết kế, tạo nhánh
- [x] Backend xong + test xanh (migration 12 = cột products.qa)
- [x] Frontend xong + typecheck xanh (điều phối đã đọc diff ProductsPanel/QAEditor: ổn; chưa xem bằng mắt trong app)
- [x] Điều phối kiểm tra chéo + chạy test (2026-12-17): pytest 1123 pass, `tsc -b` sạch, test:products 5/5
- [ ] Commit trên `feat/product-qa` (chờ user đồng ý) → merge vào `dev`
- [ ] Xem modal "Hỏi đáp riêng" bằng mắt trong app (chưa làm: không khởi động lại Studio khi đang LIVE)
