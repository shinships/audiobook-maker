# Codex review: Cải thiện nhất quán bản dịch (tone/thuật ngữ/xưng hô)

## Mục tiêu
Sách dài bị chia nhiều chunk dịch độc lập → tone, thuật ngữ, cách xưng hô có thể trôi
giữa các chunk. Thay đổi này thêm "continuity context" xuyên chunk mà không phá cấu
trúc dịch tuần tự + cache hiện có.

## Thay đổi chính (`ebook_maker.py`)

1. **`TRANSLATION_SYSTEM_INSTRUCTION`** — gộp system prompt (trước lặp 2 chỗ: SDK
   path và REST path) thành 1 hằng số, thêm yêu cầu giữ nhất quán terminology/tone/
   xưng hô xuyên suốt sách. Dùng chung ở `gemini_generation_config` và
   `_gemini_rest_request`.

2. **`continuity_tail(text, max_chars)`** (hàm mới) — lấy đuôi bản dịch của chunk vừa
   xong, cắt tại ranh giới đoạn/câu (`\n\n`, `\n`, `. `, `! `, `? `) để không bắt đầu
   giữa câu. `max_chars <= 0` → tắt tính năng, trả nguyên text.

3. **`build_translation_prompt` / `build_text_translation_prompt`** — thêm tham số
   `continuity_context: str = ""`. Khi có, chèn block `<<<PREVIOUS_VIETNAMESE>>>...`
   vào prompt kèm chỉ dẫn "chỉ tham khảo, không dịch lại/lặp lại nó".

4. **`translate_pdf_from_gcs` / `translate_text_chunk`** — nhận thêm
   `continuity_context`, truyền vào prompt builder. Refactor nhỏ:
   `translate_pdf_from_gcs` giờ build `prompt` một lần rồi dùng lại cho cả nhánh SDK
   và REST fallback (trước đây gọi `build_translation_prompt` riêng ở mỗi nhánh —
   giờ đảm bảo 2 nhánh luôn thấy đúng 1 prompt).

5. **`translate_chunks`** — thêm biến `continuity_context = ""` trước vòng lặp, cập
   nhật sau mỗi chunk (`continuity_tail(translated_text, settings.translation_continuity_chars)`)
   **kể cả khi chunk đó là cache-hit** (đọc `cached_text` để tính tail) — để giữ
   chuỗi liên tục nhất quán bất kể chunk trước có phải gọi API thật hay không.

6. **`translation_cache_key`** — thêm `continuity_context: str = ""`, hash vào
   payload dưới field `continuity_hash`. Có chủ đích: đổi continuity (vd đổi
   `TRANSLATION_CONTINUITY_CHARS`, hoặc chunk trước đổi nội dung) → cache miss, dịch
   lại. Tránh phục vụ bản dịch cũ không khớp bối cảnh mới.

7. **`AppSettings.translation_continuity_chars: int = 700`** + đọc từ env
   `TRANSLATION_CONTINUITY_CHARS` trong `load_settings()`.

## Điểm cần Codex soi kỹ

- **Tuần tự hóa**: `translate_chunks` vốn đã là vòng `for` tuần tự (không dùng
  ThreadPoolExecutor như nhánh TTS), nên việc chunk N phụ thuộc output chunk N-1
  không phá song song hóa nào có sẵn. Xác nhận lại không có chỗ nào khác gọi
  `translate_pdf_from_gcs`/`translate_text_chunk` song song mà giờ cần continuity.
- **Cache invalidation phạm vi rộng**: vì `continuity_hash` nằm trong key, và
  continuity của chunk N phụ thuộc output chunk N-1, một thay đổi nhỏ ở chunk 1
  (vd style/model đổi) sẽ làm cache toàn bộ các chunk sau bị miss theo chuỗi. Đây là
  đánh đổi cố ý (đúng > rẻ) nhưng đáng xác nhận có chấp nhận được về chi phí API
  không, nhất là với sách rất dài.
- **`continuity_tail` cắt theo ký tự (`len`), không theo byte** — khác quy ước
  "cắt theo BYTE UTF-8" của phần chunk dịch/TTS trong CLAUDE.md. Đây là lựa chọn có
  chủ đích vì đây là *ngữ cảnh tham khảo* đưa vào prompt (không phải chunk gửi giới
  hạn kích thước API), nhưng đáng double-check có nên đổi sang `byte_len` cho nhất
  quán quy ước hay giữ `len()` vì đơn giản hơn khi cắt theo câu.
- **Prompt injection qua nội dung sách**: `continuity_context` được nội suy trực
  tiếp vào prompt text (giống cách `chunk.text` vốn đã được nội suy). Không có gì
  mới về rủi ro so với luồng hiện tại, nhưng đáng nhìn lại cùng lúc.
- **Test mới** (`tests/test_chunking.py`): `test_continuity_tail_*`,
  `test_build_translation_prompt_includes_continuity_context`,
  `test_translate_chunks_threads_continuity_between_chunks`,
  `test_translate_chunks_disables_continuity_with_zero`. Tất cả mock
  `translate_text_chunk`, không gọi API thật — theo đúng quy ước
  `monkeypatch.setattr("ebook_maker....")`.

## Đã xử lý từ review round trước

- **[P1 — FIXED] `TRANSLATION_CONTINUITY_CHARS=0` không tắt continuity.** Trước đây
  `continuity_tail` với `max_chars <= 0` trả nguyên văn text chunk trước (thay vì `""`),
  nên `translate_chunks` nhét toàn bộ bản dịch chunk trước vào prompt chunk sau —
  ngược với docs/.env (`0 = tắt`), gây phình token + cache miss dây chuyền. Sửa:
  tách `if max_chars <= 0: return ""` lên đầu `continuity_tail`
  ([ebook_maker.py](ebook_maker.py) hàm `continuity_tail`). Test
  `test_continuity_tail_disabled_with_zero` trước khóa sai hành vi (assert trả full
  text) → sửa thành assert `""`, và thêm
  `test_translate_chunks_disables_continuity_with_zero` xác nhận cả 2 chunk nhận
  `continuity_context == ""`.

## Đã chạy
- `.\.venv\Scripts\python.exe -m pytest -q` → 32 passed (trong `.venv`).
  (Lưu ý: Python global thiếu `pytest` và là môi trường externally-managed — luôn dùng
  `.venv` theo CLAUDE.md.)

## Diff đầy đủ
Xem `git diff` trên branch hiện tại (`master`, chưa commit). File thay đổi:
`ebook_maker.py`, `tests/test_chunking.py`, `.env.example`, `README.md`, `CLAUDE.md`.
