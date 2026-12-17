# Frontend (desktop) — tiến độ

Hợp đồng: xem `README.md`. Chỉ sửa trong `desktop/`.

## Checklist
- [x] `services/studio.ts`: `Product.qa: ShopQA[]`; `updateProduct` nhận `qa`
- [x] Tách dòng Q&A từ `AIPanel.tsx` ra `features/studio/QAEditor.tsx`, AIPanel dùng lại (hành vi không đổi)
- [x] `ProductsPanel.tsx`: mục "Hỏi đáp riêng của sản phẩm" trong modal, tối đa 20, lưu cùng nút Lưu
- [x] Gợi ý trên trang AI về Q&A theo sản phẩm
- [x] CSS nếu cần (`styles.css`)
- [x] `npm run typecheck` + `npm run test:products` xanh

## Đang làm
Xong. `npm run typecheck` sạch, `npm run test:products` 5/5 pass (2026-12-17). Chưa chạy app (không được khởi động Studio) — điều phối cần xem thử modal bằng mắt khi tiện.

## Ghi chú / quyết định phát sinh
- `studio.ts`: thêm helper `copyQA` (gửi bản sao keywords/answer, dùng cho cả `aiShopSave` và `updateProduct`)
  và `withQA` (product từ Core cũ thiếu `qa` → `qa: []`). `listProducts`, `updateProduct`,
  `updateProductDescription` đều đi qua `withQA`, nên trong UI có thể dùng thẳng `product.qa`.
- `QAEditor.tsx` (mới) export: `QAEditor` (props `items, onChange, max, disabled, keywordPlaceholder?, answerPlaceholder?`;
  chỉ vẽ danh sách dòng + nút "Thêm câu hỏi", tiêu đề/callout do nơi gọi tự vẽ), `QADraft`, `qaDraft(item?)` (id tăng
  toàn cục, bỏ `useRef nextId` cũ), `splitKeywords`, `qaFromDrafts` (bỏ dòng trống, tách từ khóa), `qaKey` (so dirty),
  `qaProblem(items, max)` (thông báo lỗi tiếng Việt: thiếu từ khóa / >6 từ khóa / từ khóa >40 ký tự / thiếu trả lời / >300 ký tự / quá số câu),
  hằng `MAX_ANSWER, MAX_KEYWORDS, MAX_KEYWORD`.
- AIPanel (ShopKnowledgeCard) dùng `QAEditor` với `max={MAX_QA}` (60); markup/hành vi giữ nguyên, KHÔNG thêm chặn
  `qaProblem` phía client cho shop (giữ như cũ, Core tự báo lỗi).
- Gợi ý ở tiêu đề "Hỏi đáp có sẵn" (trang Kiến thức shop — Q&A shop nằm ở đây, không phải trang Trợ lý AI):
  "Câu chỉ đúng với một sản phẩm thì thêm trong “Thông tin sản phẩm” của sản phẩm đó (trang Sản phẩm)."
- ProductsPanel: modal có tab thứ 3 **"Hỏi đáp riêng"** (badge số câu) → tiêu đề "Hỏi đáp riêng của sản phẩm", callout
  (ghim trên LIVE → trả lời ngay, không chờ AI; câu chung cho mọi sản phẩm để ở Kiến thức shop) + `QAEditor` max 20
  (`MAX_PRODUCT_QA`). `save()`: kiểm facts trước, rồi `qaProblem` → lỗi thì chuyển sang tab qa + hiện lỗi;
  gửi `qa: qaFromDrafts(qa)` trong cùng `updateProduct` (luôn gửi, kể cả `[]` để xóa hết).
- Danh sách: tag "Đầy đủ · N dữ kiện · K hỏi đáp" (chỉ thêm phần hỏi đáp khi K>0); `aiInfo` coi sản phẩm chỉ có Q&A là
  'partial' (không còn rơi vào bộ lọc "Chưa có thông tin"); 'full' vẫn = có mô tả + có dữ kiện.
- ProductEnrichment: prop tùy chọn `qa?: ShopQA[]` chỉ để "Xuất JSON" bản nháp có qa đang sửa; AI tự điền chỉ đổi
  mô tả/dữ kiện, không đụng qa. `productInformation.ts` không cần sửa (export spread cả product nên giữ qa).
- Thêm test `tests/productInformation.test.ts`: export giữ `qa`.
- CSS: chỉ thêm `.studio-qa-panel .studio-callout { margin-bottom: 12px; }` (gộp vào dòng `.studio-shop-card .studio-callout`);
  tabpanel Hỏi đáp có class `studio-qa-panel`. Dòng Q&A dùng lại `.studio-qa-list/.studio-qa-row` có sẵn.
- File đổi: `services/studio.ts`, `features/studio/QAEditor.tsx` (mới), `AIPanel.tsx`, `ProductsPanel.tsx`,
  `ProductEnrichment.tsx`, `styles.css`, `tests/productInformation.test.ts`.
