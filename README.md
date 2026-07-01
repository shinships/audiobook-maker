# Ebook Maker

MVP Streamlit để dịch PDF/EPUB sang tiếng Việt bằng Vertex AI Gemini, rồi tạo audiobook MP3 bằng Google Cloud Text-to-Speech.

## Setup

1. Tạo Google Cloud project có trial credit.
2. Enable các API: Vertex AI API, Cloud Text-to-Speech API, Cloud Storage API.
3. Tạo một Cloud Storage bucket cùng project.
4. Đăng nhập Application Default Credentials:

```powershell
gcloud auth application-default login
gcloud auth application-default set-quota-project YOUR_PROJECT_ID
gcloud projects add-iam-policy-binding YOUR_PROJECT_ID --member="user:YOUR_EMAIL" --role="roles/serviceusage.serviceUsageConsumer"
```

5. Tạo `.env` từ `.env.example` và điền:

```dotenv
GOOGLE_CLOUD_PROJECT=your-google-cloud-project-id
GOOGLE_CLOUD_LOCATION=global
GCS_BUCKET_NAME=your-gcs-bucket-name
GEMINI_MODEL=gemini-2.5-flash
GEMINI_THINKING_BUDGET=0
PDF_PAGES_PER_TRANSLATION_CHUNK=10
TRANSLATION_CHUNK_BYTE_LIMIT=15000
```

6. Cài dependency và chạy:

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

## Google Cloud trial note

Dùng Vertex AI/Gemini với Google Cloud auth để hợp hướng trial credit. Đừng dùng Gemini API key từ AI Studio nếu mục tiêu là tiêu trial credit Google Cloud.

## App behavior

- Translation Style: Formal/Academic, Casual/Conversational, Creative/Storytelling, Gen-Z.
- Translation Style mặc định: Gen-Z.
- Voice Selection:
  - Female (Soft): `vi-VN-Neural2-A`
  - Male (Professional): `vi-VN-Neural2-D`
  - Trẻ trung: `vi-VN-Chirp3-HD-Zephyr`
  - Dễ thương: `vi-VN-Chirp3-HD-Aoede`
  - Trong sáng: `vi-VN-Chirp3-HD-Kore`
- TTS Speed: `1.1x`, `1.2x`, `1.3x`; mặc định `1.1x`.
- Hỗ trợ upload `.pdf` và `.epub`.
- PDF được chia thành các file PDF nhỏ theo `PDF_PAGES_PER_TRANSLATION_CHUNK`, upload tạm lên GCS, gửi vào Gemini bằng `gs://...`, rồi xóa sau khi dịch nếu `KEEP_UPLOADED_PDFS=false`.
- PDF/EPUB có text được gom thành chunk dưới `TRANSLATION_CHUNK_BYTE_LIMIT`, rồi gửi từng chunk sang Gemini.
- Để bản dịch nhất quán tone/thuật ngữ/xưng hô xuyên suốt cuốn sách, mỗi chunk được đưa `TRANSLATION_CONTINUITY_CHARS` ký tự cuối của chunk trước làm "bối cảnh liên tục" (chỉ để tham chiếu, không dịch lại). Đặt `0` để tắt.
- Translation cache bật mặc định: mỗi chunk dịch xong được lưu dưới `TRANSLATION_CACHE_DIR`, nên retry cùng file/style/model sẽ dùng lại chunk đã dịch. Cache key gồm cả bối cảnh liên tục, nên chunk sẽ dịch lại nếu chunk trước đổi.
- `GEMINI_THINKING_BUDGET=0` để job dịch chạy nhanh hơn, tránh timeout ở chunk dài.
- Text dài được chia thành chunk dưới `TTS_CHUNK_BYTE_LIMIT`, mặc định `1800` bytes để tránh timeout với voice Chirp HD.
- Mỗi câu TTS được bẻ dưới `TTS_SENTENCE_BYTE_LIMIT`, mặc định `900` bytes, để tránh lỗi câu quá dài khi ebook thiếu dấu câu.
- TTS cache bật mặc định: mỗi đoạn MP3 được lưu dưới `TTS_CACHE_DIR`, retry sẽ nối lại từ đoạn đã cache.
- `TTS_MAX_WORKERS=4` tạo nhiều đoạn audio song song rồi ghép lại đúng thứ tự.
- TTS ưu tiên ADC qua Google SDK; nếu ADC gặp lỗi quota `USER_PROJECT_DENIED` khi chạy local, app tự fallback sang token từ `gcloud auth print-access-token`.
- `gcloud auth print-access-token` được cache trong process (TTL 50 phút) thay vì gọi lại cho mỗi chunk; tự refresh khi gặp lỗi 401.
- Lỗi tạm thời từ Gemini và TTS (HTTP 408/429/500/502/503/504, timeout, hoặc lỗi `ResourceExhausted`/`ServiceUnavailable`/... từ Google SDK) được tự động retry với exponential backoff + jitter, tối đa `API_MAX_RETRIES` lần (mặc định 4), delay khởi điểm `API_RETRY_BASE_DELAY_SECONDS` (mặc định 1.5s, tăng gấp đôi mỗi lần, tối đa 20s/lần). Lỗi quyền hạn (permission/IAM) không được retry, đi thẳng vào nhánh fallback REST như cũ.
- Các đoạn MP3 được ghép bằng cách nối byte thô (`b"".join(...)`), không remux qua ffmpeg. Mỗi đoạn được strip ID3v2 tag (nếu có) trước khi ghép để tránh nhiễu giữa file. Cách này hoạt động tốt trong thực tế vì MP3 là codec theo frame, nhưng vẫn có rủi ro nhỏ: nếu một đoạn có Xing/LAME header (VBR), tổng thời lượng hiển thị trên một số player có thể không chính xác dù audio vẫn phát đúng. Nếu cần ghép "sạch" tuyệt đối, cân nhắc remux qua ffmpeg/pydub (chưa làm vì cần cài ffmpeg như một dependency hệ thống).

## Chunk tuning

- Ebook PDF 200-300 trang: nên để `PDF_PAGES_PER_TRANSLATION_CHUNK=8` đến `12`.
- EPUB/PDF dài: giữ `TRANSLATION_CHUNK_BYTE_LIMIT=15000` đến `25000`; giảm xuống nếu request Gemini bị timeout.
- Nếu bản dịch bị thiếu đoạn, giảm page/chunk hoặc byte/chunk rồi chạy lại.
- Nếu lỗi ở bước TTS, chạy lại cùng file/style/voice sẽ không dịch lại các chunk Gemini đã cache.

## Test

```powershell
python -m pytest
```

## Tách chương theo mục lục (script, ngoài UI)

`app.py` chỉ dịch + tạo 1 file MP3 cho cả ebook. Nếu muốn tách bản dịch thành nhiều phần theo mục lục (ví dụ mỗi chương một file TXT + MP3 riêng), dùng `export_topic_sections` trong `ebook_maker.py` bằng script, không qua UI:

```python
from ebook_maker import (
    TopicDefinition,
    export_topic_sections,
    load_settings,
    process_ebook_translation,
)

settings = load_settings()
result = process_ebook_translation(file_bytes, "book.pdf", "Gen-Z", settings)

# Mục lục tự định nghĩa: title, slug, trang bắt đầu trong VĂN BẢN ĐÃ DỊCH
topics = [
    TopicDefinition("Chương 1", "01-chuong-1", 1),
    TopicDefinition("Chương 2", "02-chuong-2", 15),
]

exports = export_topic_sections(
    translated_text=result.translated_text,
    output_dir="outputs/book",
    topic_definitions=topics,
    settings=settings,
    voice_label="Nam trẻ trung, rõ ràng",
    create_audio=True,
)
```

`split_translated_text_by_topics` định vị từng chương bằng cách tìm số trang đứng riêng một dòng (kiểu mục lục PDF: `[trang N]` rồi số trang `N` lặp lại đầu chương) — `start_page` trong `TopicDefinition` phải khớp số trang gốc của ebook, không phải số thứ tự chương.
