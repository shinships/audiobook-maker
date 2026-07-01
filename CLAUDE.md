# CLAUDE.md

Hướng dẫn cho Claude Code khi làm việc trong repo này.

## Dự án

Streamlit app dịch ebook **PDF/EPUB → tiếng Việt** bằng Vertex AI Gemini, rồi tạo **audiobook MP3** bằng Google Cloud Text-to-Speech. Toàn bộ giao tiếp người dùng bằng tiếng Việt.

## Cấu trúc

- `ebook_maker.py` — **toàn bộ logic thuần** (chunking, dịch, TTS, cache). Không phụ thuộc Streamlit. Đây là nơi viết và test logic.
- `app.py` — chỉ UI Streamlit, gọi vào `ebook_maker.py`. Giữ nó mỏng.
- `tests/test_chunking.py` — pytest, mock toàn bộ API (không gọi mạng thật).
- `.env` — config runtime (xem `.env.example`); không commit.
- `outputs/` — bản dịch, MP3, và cache (`outputs/cache/...`); đã gitignore.

## Lệnh

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py        # chạy app
python -m pytest                       # chạy test
python -m pytest tests/test_chunking.py::test_split_text_for_tts_handles_long_word   # 1 test
```

## Luồng xử lý

```
PDF/EPUB → split_*_for_translation (chunk theo byte/trang)
        → translate_chunks (Gemini, có cache) → gộp text
        → synthesize_audiobook_mp3 (Google TTS, song song, có cache) → MP3
```

- **PDF có text**: trích bằng `pypdf`, gom chunk dưới `TRANSLATION_CHUNK_BYTE_LIMIT`.
- **PDF scan/ít text** (`< 1500` byte): fallback — cắt PDF theo `PDF_PAGES_PER_TRANSLATION_CHUNK`, upload tạm lên GCS, cho Gemini đọc `gs://...`, xóa sau khi xong.
- **EPUB**: `ebooklib` + `BeautifulSoup` → text → chunk theo byte.

## Quy ước & điều cần biết (non-obvious)

- **Chunk cắt theo BYTE UTF-8, không theo ký tự** — bắt buộc vì tiếng Việt có dấu (`byte_len`). Đừng đổi sang `len()`.
- **Cache là atomic**: ghi `.tmp` rồi `.replace()`. Key = SHA256 của (file_hash + style + model + chunk + continuity_hash) cho dịch, (text + voice + rate) cho TTS. Nếu đổi prompt/logic dịch mà muốn cache mới, phải đổi yếu tố nằm trong key.
- **Nhất quán xuyên chunk**: `translate_chunks` chạy tuần tự và luồn `continuity_context` (đuôi bản dịch chunk trước qua `continuity_tail`, dài `TRANSLATION_CONTINUITY_CHARS`) vào prompt chunk sau để giữ tone/thuật ngữ/xưng hô. Continuity nằm trong cache key nên đổi chunk trước sẽ dịch lại chunk sau — giữ đúng khi sửa. `TRANSLATION_SYSTEM_INSTRUCTION` là system prompt dùng chung cho cả SDK lẫn REST.
- **Hai đường gọi API**: SDK `google-genai`/`google-cloud-texttospeech` là chính; tự fallback sang REST + `gcloud auth print-access-token` khi gặp `IAM_PERMISSION_DENIED` / `USER_PROJECT_DENIED`. Khi sửa logic gọi API, sửa cả hai nhánh cho khớp.
- **`GEMINI_THINKING_BUDGET=0`** là cố ý (tốc độ, tránh timeout chunk dài).
- **TTS chạy `ThreadPoolExecutor`** (`TTS_MAX_WORKERS`), ghép `audio_parts` đúng thứ tự index — giữ nguyên thứ tự khi sửa.
- **Topic-split (`split_translated_text_by_topics`, `export_topic_sections`) là thư viện nội bộ dùng qua script, không nối vào `app.py`/UI.** `topic_definitions` là tham số bắt buộc (không còn default hardcode cho 1 cuốn sách) — xem ví dụ dùng trong README mục "Tách chương theo mục lục".
- **Target language hardcode `vi-VN`** ở cả Gemini prompt lẫn TTS.
- **Token gcloud được cache trong process** (`gcloud_access_token`, TTL 50 phút, tự refresh khi 401) — không spawn subprocess mỗi chunk.
- **Lỗi tạm thời (429/500/502/503/...) tự retry với backoff** qua `call_with_retry`; lỗi permission/IAM thì không retry, đi thẳng fallback REST.

## Khi sửa code

- Logic mới phải kèm test trong `tests/` và mock API (theo mẫu `monkeypatch.setattr("ebook_maker....")`). **Không gọi API thật trong test.**
- Chạy `python -m pytest` trước khi coi là xong.
- Giữ thông điệp/nhãn UI bằng tiếng Việt cho nhất quán.
- Không commit `.env`, `outputs/`, hay secrets.

## Phân vai với Codex

Xem `AGENTS.md`. Tóm tắt: **Claude build/sửa code; Codex review.** Sau khi hoàn thành một thay đổi đáng kể, chuẩn bị diff để Codex review và xử lý phản hồi.
