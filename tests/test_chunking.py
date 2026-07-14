import base64
import io
import json
import urllib.error

from ebook_maker import (
    DEFAULT_TRANSLATION_STYLE,
    DEFAULT_TTS_SPEED_LABEL,
    TTS_SPEED_OPTIONS,
    VOICE_OPTIONS,
    AppSettings,
    byte_len,
    call_with_retry,
    detect_ebook_type,
    is_retryable_api_error,
    output_stem,
    read_translation_cache,
    sha256_bytes,
    split_epub_for_translation,
    split_pdf_auto_for_translation,
    split_pdf_for_translation,
    split_translated_text_by_topics,
    split_text_for_tts,
    split_text_for_translation,
    synthesize_with_gcloud_rest,
    translate_chunks,
    translation_cache_key,
    TranslationChunk,
    TopicDefinition,
    read_tts_cache,
    strip_id3v2_tag,
    tts_cache_key,
    write_tts_cache,
)
from ebook_maker import _resplit_oversized_tts_chunk


def test_split_text_for_tts_keeps_chunks_under_limit():
    text = ("Đây là một câu tiếng Việt có dấu. " * 500).strip()

    chunks = split_text_for_tts(text, max_bytes=480)

    assert len(chunks) > 1
    assert all(byte_len(chunk) <= 480 for chunk in chunks)


def test_split_text_for_tts_handles_long_word():
    text = "a" * 1200

    chunks = split_text_for_tts(text, max_bytes=250)

    assert len(chunks) == 5
    assert "".join(chunk.rstrip(".") for chunk in chunks) == text
    assert all(byte_len(chunk) <= 250 for chunk in chunks)


def test_split_text_for_tts_returns_empty_for_blank_text():
    assert split_text_for_tts("   \n\n  ") == []


def test_split_text_for_tts_breaks_long_unpunctuated_sentence():
    text = ("\U0001D110\U0001D110 Mưa rơi trên thành phố và nhân vật tiếp tục bước đi " * 30).strip()

    chunks = split_text_for_tts(text, max_bytes=500, max_sentence_bytes=120)

    assert len(chunks) > 1
    assert all(byte_len(chunk) <= 500 for chunk in chunks)
    for chunk in chunks:
        sentences = [part.strip() for part in chunk.split(".") if part.strip()]
        assert sentences
        assert all(byte_len(sentence + ".") <= 120 for sentence in sentences)
    assert not chunks[0].startswith("\U0001D110")


def test_split_text_for_tts_strips_repeated_bullets():
    text = "[trang 209]\n\n200\n\nCẢM ƠN.\n\n••••••••••.\n\nGửi mọi người đã giúp tôi."

    chunks = split_text_for_tts(text, max_bytes=500, max_sentence_bytes=120)

    joined = "\n".join(chunks)
    assert "••" not in joined
    assert "[trang" not in joined
    assert "\n200" not in joined
    assert "CẢM ƠN." in joined
    assert "Gửi mọi người" in joined


def test_default_translation_style_and_tts_speed():
    assert DEFAULT_TRANSLATION_STYLE == "Gen-Z"
    assert DEFAULT_TTS_SPEED_LABEL == "1.1x"
    assert TTS_SPEED_OPTIONS[DEFAULT_TTS_SPEED_LABEL] == 1.1


def test_new_voice_labels_are_available():
    for label in ["Nam trẻ trung, rõ ràng", "Trẻ trung", "Dễ thương", "Trong sáng"]:
        assert label in VOICE_OPTIONS
        assert VOICE_OPTIONS[label].name.startswith("vi-VN-")


def test_detect_ebook_type_supports_pdf_and_epub():
    assert detect_ebook_type("book.pdf", b"%PDF-1.7") == "pdf"
    assert detect_ebook_type("book.epub", b"PK\x03\x04") == "epub"


def test_output_stem_keeps_epub_name_clean():
    assert output_stem("my ebook.epub") == "my-ebook"


def test_split_text_for_translation_uses_byte_limit():
    text = ("Đây là một đoạn EPUB. " * 100).strip()
    chunks = split_text_for_translation(text, max_bytes=300)
    assert len(chunks) > 1
    assert all(byte_len(chunk) <= 300 for chunk in chunks)


def test_split_pdf_for_translation_chunks_pages():
    from io import BytesIO
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(5):
        writer.add_blank_page(width=72, height=72)
    buffer = BytesIO()
    writer.write(buffer)

    settings = AppSettings(
        project_id="test",
        location="global",
        bucket_name="bucket",
        pdf_pages_per_translation_chunk=2,
    )

    chunks = split_pdf_for_translation(buffer.getvalue(), "book.pdf", settings)

    assert [chunk.label for chunk in chunks] == ["trang 1-2", "trang 3-4", "trang 5-5"]
    assert all(chunk.pdf_bytes for chunk in chunks)


def test_split_pdf_auto_falls_back_for_blank_pdf():
    from io import BytesIO
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    buffer = BytesIO()
    writer.write(buffer)

    settings = AppSettings(project_id="test", location="global", bucket_name="bucket")
    chunks, source_type = split_pdf_auto_for_translation(buffer.getvalue(), "blank.pdf", settings)

    assert source_type == "PDF"
    assert len(chunks) == 1
    assert chunks[0].pdf_bytes


def test_split_epub_for_translation_extracts_text(tmp_path):
    from ebooklib import epub

    book = epub.EpubBook()
    book.set_identifier("test-book")
    book.set_title("Test Book")
    book.set_language("en")

    chapter = epub.EpubHtml(title="Chapter 1", file_name="chap_01.xhtml", lang="en")
    chapter.content = "<h1>Chapter 1</h1><p>Hello world. This is a test.</p>"

    book.add_item(chapter)
    book.toc = (chapter,)
    book.spine = ["nav", chapter]
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())

    epub_path = tmp_path / "book.epub"
    epub.write_epub(str(epub_path), book)

    settings = AppSettings(
        project_id="test",
        location="global",
        bucket_name="bucket",
        translation_chunk_byte_limit=500,
    )

    chunks = split_epub_for_translation(epub_path.read_bytes(), settings)

    assert len(chunks) == 1
    assert "Hello world" in chunks[0].text


def test_translation_cache_roundtrip(tmp_path, monkeypatch):
    settings = AppSettings(
        project_id="test",
        location="global",
        bucket_name="bucket",
        translation_cache_dir=str(tmp_path / "cache"),
    )
    chunk = TranslationChunk(label="chapter 1", text="Hello world")
    file_hash = sha256_bytes(b"book")

    calls = {"count": 0}

    def fake_translate_text_chunk(**kwargs):
        calls["count"] += 1
        return "Xin chào thế giới"

    monkeypatch.setattr("ebook_maker.translate_text_chunk", fake_translate_text_chunk)

    first = translate_chunks([chunk], "Gen-Z", settings, "EPUB", file_hash)
    second = translate_chunks([chunk], "Gen-Z", settings, "EPUB", file_hash)
    cache_key = translation_cache_key(file_hash, "EPUB", "Gen-Z", settings, chunk, 1)

    assert first == ["Xin chào thế giới"]
    assert second == ["Xin chào thế giới"]
    assert calls["count"] == 1
    assert read_translation_cache(settings, cache_key) == "Xin chào thế giới"


def test_strip_id3v2_tag_removes_leading_tag():
    payload = b"\xff\xfbPAYLOAD"
    header = b"ID3" + bytes([3, 0, 0]) + bytes([0, 0, 0, 5]) + b"AAAAA"

    assert strip_id3v2_tag(header + payload) == payload


def test_strip_id3v2_tag_handles_footer_flag():
    payload = b"\xff\xfbPAYLOAD"
    header = b"ID3" + bytes([4, 0, 0x10]) + bytes([0, 0, 0, 5]) + b"AAAAA"
    footer = b"3DI" + bytes([4, 0, 0x10]) + bytes([0, 0, 0, 5])

    assert strip_id3v2_tag(header + footer + payload) == payload


def test_strip_id3v2_tag_is_noop_without_tag():
    payload = b"\xff\xfbPAYLOAD"

    assert strip_id3v2_tag(payload) == payload


def test_is_retryable_api_error_for_http_status_codes():
    retryable = urllib.error.HTTPError(url="http://x", code=429, msg="rate limited", hdrs=None, fp=None)
    not_retryable = urllib.error.HTTPError(url="http://x", code=403, msg="forbidden", hdrs=None, fp=None)

    assert is_retryable_api_error(retryable) is True
    assert is_retryable_api_error(not_retryable) is False


def test_is_retryable_api_error_for_genai_style_code_attribute():
    class ServerError(Exception):
        def __init__(self, code):
            self.code = code
            super().__init__(str(code))

    assert is_retryable_api_error(ServerError(503)) is True
    assert is_retryable_api_error(ServerError(429)) is True
    assert is_retryable_api_error(ServerError(403)) is False


def test_is_retryable_api_error_for_known_exception_names():
    class ServiceUnavailable(Exception):
        pass

    class PermissionDenied(Exception):
        pass

    assert is_retryable_api_error(ServiceUnavailable("503")) is True
    assert is_retryable_api_error(PermissionDenied("403")) is False


def test_call_with_retry_retries_then_succeeds(monkeypatch):
    monkeypatch.setattr("ebook_maker.time.sleep", lambda _seconds: None)
    settings = AppSettings(project_id="test", location="global", bucket_name="bucket", api_max_retries=3)
    calls = {"count": 0}

    def flaky():
        calls["count"] += 1
        if calls["count"] < 3:
            raise urllib.error.HTTPError(url="http://x", code=503, msg="busy", hdrs=None, fp=None)
        return "ok"

    assert call_with_retry(flaky, settings, label="test") == "ok"
    assert calls["count"] == 3


def test_call_with_retry_gives_up_after_max_retries(monkeypatch):
    monkeypatch.setattr("ebook_maker.time.sleep", lambda _seconds: None)
    settings = AppSettings(project_id="test", location="global", bucket_name="bucket", api_max_retries=2)
    calls = {"count": 0}

    def always_fails():
        calls["count"] += 1
        raise urllib.error.HTTPError(url="http://x", code=500, msg="server error", hdrs=None, fp=None)

    try:
        call_with_retry(always_fails, settings, label="test")
        assert False, "expected HTTPError to propagate"
    except urllib.error.HTTPError:
        pass

    assert calls["count"] == 3  # 1 lần gốc + 2 lần retry


def test_call_with_retry_does_not_retry_non_retryable_error(monkeypatch):
    monkeypatch.setattr("ebook_maker.time.sleep", lambda _seconds: None)
    settings = AppSettings(project_id="test", location="global", bucket_name="bucket", api_max_retries=3)
    calls = {"count": 0}

    def forbidden():
        calls["count"] += 1
        raise urllib.error.HTTPError(url="http://x", code=403, msg="forbidden", hdrs=None, fp=None)

    try:
        call_with_retry(forbidden, settings, label="test")
        assert False, "expected HTTPError to propagate"
    except urllib.error.HTTPError:
        pass

    assert calls["count"] == 1


def test_resplit_oversized_tts_chunk_prefers_paragraph_boundaries():
    chunk = "Đoạn một ngắn.\n\nĐoạn hai cũng ngắn.\n\nĐoạn ba."

    pieces = _resplit_oversized_tts_chunk(chunk)

    assert pieces == ["Đoạn một ngắn.", "Đoạn hai cũng ngắn.", "Đoạn ba."]


def test_resplit_oversized_tts_chunk_halves_single_block():
    chunk = "Một câu tiếng Việt khá dài không có xuống dòng ở giữa để chia đoạn được."

    pieces = _resplit_oversized_tts_chunk(chunk)

    assert len(pieces) > 1
    assert all(piece.strip() for piece in pieces)
    assert " ".join(pieces) == chunk


def _make_http_error_400(message: str) -> urllib.error.HTTPError:
    body = json.dumps({"error": {"code": 400, "message": message, "status": "INVALID_ARGUMENT"}}).encode("utf-8")
    return urllib.error.HTTPError(url="http://x", code=400, msg="Bad Request", hdrs=None, fp=io.BytesIO(body))


def test_synthesize_with_gcloud_rest_resplits_on_sentence_too_long(monkeypatch):
    settings = AppSettings(project_id="test", location="global", bucket_name="bucket")
    voice = VOICE_OPTIONS["Nam trẻ trung, rõ ràng"]
    chunk = "Tiêu đề.\n\nMột câu bình thường ở đây."

    monkeypatch.setattr("ebook_maker.gcloud_access_token", lambda force_refresh=False: "token")

    calls = []

    def fake_request(chunk_text, selected_voice, speaking_rate, settings, token):
        calls.append(chunk_text)
        if chunk_text == chunk:
            raise _make_http_error_400(
                'This request contains sentences that are too long. Sentence starting with: "X" is too long.'
            )
        audio = f"audio-for-{chunk_text}".encode("utf-8")
        return json.dumps({"audioContent": base64.b64encode(audio).decode("ascii")}).encode("utf-8")

    monkeypatch.setattr("ebook_maker._gcloud_tts_request", fake_request)

    result = synthesize_with_gcloud_rest([chunk], voice, 1.1, settings)

    assert calls[0] == chunk
    assert calls[1:] == ["Tiêu đề.", "Một câu bình thường ở đây."]
    expected = "audio-for-Tiêu đề.".encode("utf-8") + "audio-for-Một câu bình thường ở đây.".encode("utf-8")
    assert result == expected


def test_synthesize_with_gcloud_rest_reraises_non_too_long_400(monkeypatch):
    settings = AppSettings(project_id="test", location="global", bucket_name="bucket")
    voice = VOICE_OPTIONS["Nam trẻ trung, rõ ràng"]

    monkeypatch.setattr("ebook_maker.gcloud_access_token", lambda force_refresh=False: "token")

    def fake_request(chunk_text, selected_voice, speaking_rate, settings, token):
        raise _make_http_error_400("Invalid voice name.")

    monkeypatch.setattr("ebook_maker._gcloud_tts_request", fake_request)

    try:
        synthesize_with_gcloud_rest(["Xin chào"], voice, 1.1, settings)
        assert False, "expected RuntimeError to propagate"
    except RuntimeError as exc:
        assert "Invalid voice name" in str(exc)


def test_tts_cache_roundtrip(tmp_path):
    settings = AppSettings(
        project_id="test",
        location="global",
        bucket_name="bucket",
        tts_cache_dir=str(tmp_path / "tts-cache"),
    )
    voice = VOICE_OPTIONS["Nam trẻ trung, rõ ràng"]
    cache_key = tts_cache_key("Xin chào", voice, 1.1)

    write_tts_cache(settings, cache_key, b"mp3bytes")

    assert read_tts_cache(settings, cache_key) == b"mp3bytes"


def test_split_translated_text_by_topics_skips_toc_page_numbers():
    topics = [
        TopicDefinition("Chủ đề một", "01-chu-de-mot", 1),
        TopicDefinition("Chủ đề hai", "02-chu-de-hai", 30),
        TopicDefinition("Chủ đề ba", "03-chu-de-ba", 88),
    ]
    translated_text = """
[trang 5]

6

1

30

[trang 6]

88

[trang 10]

1

Nội dung thật của chủ đề một.

[trang 39]

30

Nội dung thật của chủ đề hai.

[trang 97]

88

Nội dung thật của chủ đề ba.
"""

    sections = split_translated_text_by_topics(translated_text, topics)

    assert [section.title for section in sections] == ["Chủ đề một", "Chủ đề hai", "Chủ đề ba"]
    assert sections[0].text.startswith("01. Chủ đề một")
    assert "Nội dung thật của chủ đề một." in sections[0].text
    assert "Nội dung thật của chủ đề hai." not in sections[0].text
    assert "[trang" not in sections[0].text
    assert "\n30\n" not in sections[1].text
    assert "Nội dung thật của chủ đề ba." in sections[2].text
