# AGENTS.md

Quy ước phối hợp giữa **Claude Code** và **Codex** trên dự án Ebook Maker.
File này là tài liệu chung cho mọi AI agent. Chi tiết kỹ thuật codebase nằm ở `CLAUDE.md`.

## Phân vai

| Agent | Vai trò | Trách nhiệm |
|---|---|---|
| **Claude Code** | Builder chính | Thiết kế, viết, sửa code; viết test; chạy test; cập nhật tài liệu. Là người **đề xuất** thay đổi. |
| **Codex** | Reviewer | Đọc diff, soi bug/lỗi logic/edge case/bảo mật/hiệu năng; **không tự ý viết tính năng mới**. Là người **gác cổng** chất lượng. |

Nguyên tắc: **Claude đề xuất, Codex phản biện.** Code chỉ được coi là "xong" sau khi qua review.

## Quy trình làm việc

1. **Claude build**: hiện thực thay đổi trên một nhánh (không commit thẳng lên `main`/`master` trừ khi được yêu cầu), kèm test, chạy `python -m pytest` xanh.
2. **Claude bàn giao**: tạo diff gọn, kèm mô tả ngắn *cái gì đổi* và *vì sao*. Ghi rõ phần cần Codex soi kỹ (vd: logic cache, byte-chunking, fallback API).
3. **Codex review**: tập trung vào các tiêu chí bên dưới, trả về findings cụ thể (file:dòng + lý do).
4. **Claude xử lý**: sửa theo phản hồi hoặc phản biện lại có dẫn chứng. Lặp tới khi Codex thông qua.
5. **Merge**: chỉ sau khi review pass và test xanh.

## Tiêu chí review cho Codex

Ưu tiên các điểm dễ sai trong dự án này:

- **Byte-chunking UTF-8** (`byte_len`, `split_text_*`): cắt theo byte chứ không phải ký tự — đảm bảo không vỡ ký tự tiếng Việt, không vượt limit của Gemini/TTS.
- **Cache đúng và atomic**: cache key có bao gồm đủ yếu tố ảnh hưởng kết quả không? Ghi `.tmp` → `.replace()` còn nguyên? Đổi prompt/logic dịch mà quên đổi key → cache bẩn.
- **Hai nhánh API (SDK + REST fallback)** đồng bộ: sửa một nhánh phải sửa nhánh kia.
- **Thứ tự ghép audio** sau khi chạy song song (`ThreadPoolExecutor`).
- **Edge case**: file rỗng/hỏng, PDF encrypted, PDF scan không text, EPUB không nội dung, câu siêu dài thiếu dấu câu.
- **Hiệu năng**: gọi mạng/subprocess thừa trong vòng lặp (vd lấy `gcloud` token lặp lại cho mỗi chunk), tải toàn bộ file vào RAM không cần thiết.
- **Bảo mật**: rò rỉ secret, dùng `subprocess` không an toàn, dữ liệu upload GCS không được dọn.
- **Test**: thay đổi logic có test che phủ không? Test có mock API thay vì gọi thật không?

## Quy ước chung (cả hai agent tuân thủ)

- **Test bắt buộc**: mọi thay đổi logic phải có test mock API; `python -m pytest` phải xanh trước khi bàn giao/merge.
- **Logic ở `ebook_maker.py`, UI ở `app.py`** — giữ tách bạch.
- **Tiếng Việt** cho mọi text hướng tới người dùng.
- **Không commit** `.env`, `outputs/`, secrets.
- **Không gọi API thật** (Gemini/TTS/GCS) trong test hay CI.
- Thay đổi nhỏ, dễ review hơn thay đổi to gộp nhiều việc.
