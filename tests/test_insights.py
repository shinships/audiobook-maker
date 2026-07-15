import dataclasses
import io
import zipfile

import pytest

from ebook_maker import (
    INSIGHTS_KEY_POINTS_HEADING,
    INSIGHTS_SUMMARY_HEADING,
    NARRATIVE_FINAL_CHAPTER_TITLE,
    AppSettings,
    build_chapter_insights_archive,
    build_chapter_insights_prompt,
    build_chapter_narrative_prompt,
    build_insights_prompt,
    chapter_insights_cache_key,
    generate_chapter_insights,
    generate_insights_document,
    insights_cache_key,
    parse_chapter_insights,
    read_insights_cache,
    translate_text_chunk,
)


FAKE_INSIGHTS = (
    f"{INSIGHTS_SUMMARY_HEADING}\n"
    "Cuốn sách nói về cách học hiệu quả.\n\n"
    f"{INSIGHTS_KEY_POINTS_HEADING}\n"
    "Ý chính 1. Học đều đặn mỗi ngày quan trọng hơn học dồn."
)


def make_settings(tmp_path, **overrides):
    defaults = dict(
        project_id="test",
        location="global",
        bucket_name="bucket",
        insights_cache_dir=str(tmp_path / "insights_cache"),
    )
    defaults.update(overrides)
    return AppSettings(**defaults)


def test_insights_cache_roundtrip(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    translated_text = "Bản dịch tiếng Việt của cuốn sách."

    calls = {"count": 0}

    def fake_generate_text_with_gemini(**kwargs):
        calls["count"] += 1
        return FAKE_INSIGHTS

    monkeypatch.setattr("ebook_maker.generate_text_with_gemini", fake_generate_text_with_gemini)

    first = generate_insights_document(translated_text, "Gen-Z", settings, "book.epub")
    second = generate_insights_document(translated_text, "Gen-Z", settings, "book.epub")
    cache_key = insights_cache_key(translated_text, "Gen-Z", settings)

    assert first == FAKE_INSIGHTS
    assert second == FAKE_INSIGHTS
    assert calls["count"] == 1
    assert read_insights_cache(settings, cache_key) == FAKE_INSIGHTS


def test_insights_cache_key_sensitivity(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    base_key = insights_cache_key("văn bản", "Gen-Z", settings)

    assert insights_cache_key("văn bản", "Gen-Z", settings) == base_key
    assert insights_cache_key("văn bản khác", "Gen-Z", settings) != base_key
    assert insights_cache_key("văn bản", "Formal/Academic", settings) != base_key
    assert (
        insights_cache_key(
            "văn bản", "Gen-Z", dataclasses.replace(settings, gemini_model="gemini-other")
        )
        != base_key
    )

    monkeypatch.setattr("ebook_maker.INSIGHTS_PROMPT_VERSION", "insights-v999")
    assert insights_cache_key("văn bản", "Gen-Z", settings) != base_key


def test_generate_insights_document_map_reduce_for_long_text(tmp_path, monkeypatch):
    settings = make_settings(tmp_path, insights_max_input_bytes=200)
    translated_text = ("Đây là một câu tiếng Việt có dấu. " * 30).strip()

    prompts = []

    def fake_generate_text_with_gemini(**kwargs):
        prompts.append(kwargs["prompt"])
        if "<<<BOOK_NOTES>>>" in kwargs["prompt"]:
            return FAKE_INSIGHTS
        return f"Ghi chú giả cho phần {len(prompts)}."

    monkeypatch.setattr("ebook_maker.generate_text_with_gemini", fake_generate_text_with_gemini)

    result = generate_insights_document(translated_text, "Gen-Z", settings, "book.epub")

    assert result == FAKE_INSIGHTS
    assert len(prompts) >= 3
    map_prompts, reduce_prompt = prompts[:-1], prompts[-1]
    assert all("<<<BOOK_TEXT>>>" in prompt for prompt in map_prompts)
    assert "<<<BOOK_NOTES>>>" in reduce_prompt
    assert all(f"Ghi chú giả cho phần {i}." in reduce_prompt for i in range(1, len(prompts)))
    assert INSIGHTS_SUMMARY_HEADING in reduce_prompt
    assert INSIGHTS_KEY_POINTS_HEADING in reduce_prompt


def test_generate_insights_document_raises_on_empty_response(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)

    monkeypatch.setattr("ebook_maker.generate_text_with_gemini", lambda **kwargs: "")

    with pytest.raises(RuntimeError):
        generate_insights_document("văn bản", "Gen-Z", settings, "book.epub")


def test_translate_text_chunk_uses_shared_helper(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    captured = {}

    def fake_generate_text_with_gemini(**kwargs):
        captured.update(kwargs)
        return "Xin chào thế giới"

    monkeypatch.setattr("ebook_maker.generate_text_with_gemini", fake_generate_text_with_gemini)

    result = translate_text_chunk(
        text="Hello world",
        style="Gen-Z",
        settings=settings,
        source_label="book.epub",
        chunk_index=1,
        total_chunks=1,
    )

    assert result == "Xin chào thế giới"
    assert "<<<SOURCE_TEXT>>>" in captured["prompt"]
    assert "Hello world" in captured["prompt"]


def test_build_insights_prompt_structure():
    prompt = build_insights_prompt("Nội dung sách.", "Gen-Z", "book.epub")

    assert INSIGHTS_SUMMARY_HEADING in prompt
    assert INSIGHTS_KEY_POINTS_HEADING in prompt
    assert "<<<BOOK_TEXT>>>" in prompt
    assert "<<<END_BOOK_TEXT>>>" in prompt
    assert "Nội dung sách." in prompt

    with pytest.raises(ValueError):
        build_insights_prompt("Nội dung sách.", "Kiểu không tồn tại", "book.epub")


FAKE_CHAPTER_DOC = (
    "<<<CHAPTER: Khởi đầu hành trình>>>\n"
    "TÓM TẮT CHƯƠNG\n"
    "Chương mở đầu giới thiệu nhân vật chính.\n\n"
    "NHỮNG Ý CHÍNH\n"
    "Ý chính 1. Hành trình bắt đầu từ một quyết định nhỏ.\n\n"
    "<<<CHAPTER: Thử thách đầu tiên>>>\n"
    "TÓM TẮT CHƯƠNG\n"
    "Nhân vật đối mặt khó khăn đầu tiên.\n\n"
    "NHỮNG Ý CHÍNH\n"
    "Ý chính 1. Khó khăn là cơ hội để trưởng thành.\n"
)


def test_parse_chapter_insights_splits_chapters():
    chapters = parse_chapter_insights(FAKE_CHAPTER_DOC)

    assert len(chapters) == 2
    assert chapters[0].title == "Khởi đầu hành trình"
    assert chapters[0].slug == "01-khoi-dau-hanh-trinh"
    assert chapters[0].text.startswith("Khởi đầu hành trình\n\n")
    assert "TÓM TẮT CHƯƠNG" in chapters[0].text
    assert "<<<CHAPTER" not in chapters[0].text
    assert chapters[1].slug == "02-thu-thach-dau-tien"
    assert "Khó khăn là cơ hội" in chapters[1].text


def test_parse_chapter_insights_raises_without_markers():
    with pytest.raises(RuntimeError):
        parse_chapter_insights("Chỉ là văn bản thường, không có marker chương nào.")


def test_generate_chapter_insights_cache_roundtrip(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    translated_text = "Bản dịch tiếng Việt của cuốn sách."

    calls = {"count": 0}

    def fake_generate_text_with_gemini(**kwargs):
        calls["count"] += 1
        return FAKE_CHAPTER_DOC

    monkeypatch.setattr("ebook_maker.generate_text_with_gemini", fake_generate_text_with_gemini)

    first = generate_chapter_insights(translated_text, "Gen-Z", settings, "book.epub")
    second = generate_chapter_insights(translated_text, "Gen-Z", settings, "book.epub")

    assert calls["count"] == 1
    assert first == second
    assert [chapter.title for chapter in first] == ["Khởi đầu hành trình", "Thử thách đầu tiên"]


def test_chapter_insights_cache_key_differs_from_whole_book_key(tmp_path):
    settings = make_settings(tmp_path)

    assert chapter_insights_cache_key("văn bản", "Gen-Z", settings) != insights_cache_key(
        "văn bản", "Gen-Z", settings
    )


def test_generate_chapter_insights_parts_for_long_text(tmp_path, monkeypatch):
    settings = make_settings(tmp_path, insights_max_input_bytes=200)
    translated_text = ("Đây là một câu tiếng Việt có dấu. " * 30).strip()

    prompts = []

    def fake_generate_text_with_gemini(**kwargs):
        prompts.append(kwargs["prompt"])
        return f"<<<CHAPTER: Chương phần {len(prompts)}>>>\nTÓM TẮT CHƯƠNG\nNội dung phần {len(prompts)}."

    monkeypatch.setattr("ebook_maker.generate_text_with_gemini", fake_generate_text_with_gemini)

    chapters = generate_chapter_insights(translated_text, "Gen-Z", settings, "book.epub")

    assert len(prompts) >= 2
    assert all("<<<BOOK_TEXT>>>" in prompt for prompt in prompts)
    assert len(chapters) == len(prompts)
    assert chapters[0].title == "Chương phần 1"


def test_generate_chapter_insights_does_not_cache_unparseable_output(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)

    calls = {"count": 0}

    def fake_generate_text_with_gemini(**kwargs):
        calls["count"] += 1
        return "Văn bản không có marker chương."

    monkeypatch.setattr("ebook_maker.generate_text_with_gemini", fake_generate_text_with_gemini)

    with pytest.raises(RuntimeError):
        generate_chapter_insights("văn bản", "Gen-Z", settings, "book.epub")

    cache_key = chapter_insights_cache_key("văn bản", "Gen-Z", settings)
    assert read_insights_cache(settings, cache_key) is None


def test_build_chapter_insights_prompt_structure():
    prompt = build_chapter_insights_prompt("Nội dung sách.", "Gen-Z", "book.epub")

    assert "<<<CHAPTER:" in prompt
    assert "TÓM TẮT CHƯƠNG" in prompt
    assert "<<<BOOK_TEXT>>>" in prompt
    assert "Nội dung sách." in prompt

    with pytest.raises(ValueError):
        build_chapter_insights_prompt("Nội dung sách.", "Kiểu không tồn tại", "book.epub")


def test_build_chapter_narrative_prompt_structure():
    prompt = build_chapter_narrative_prompt("Nội dung sách.", "Gen-Z", "book.epub")

    assert "<<<CHAPTER:" in prompt
    assert "Blinkist" in prompt
    assert NARRATIVE_FINAL_CHAPTER_TITLE in prompt
    assert "<<<BOOK_TEXT>>>" in prompt
    assert "Nội dung sách." in prompt
    assert "TÓM TẮT CHƯƠNG" not in prompt

    with pytest.raises(ValueError):
        build_chapter_narrative_prompt("Nội dung sách.", "Kiểu không tồn tại", "book.epub")


def test_chapter_insights_cache_key_narrative_differs(tmp_path):
    settings = make_settings(tmp_path)

    structured_key = chapter_insights_cache_key("văn bản", "Gen-Z", settings)
    narrative_key = chapter_insights_cache_key("văn bản", "Gen-Z", settings, narrative=True)

    assert structured_key != narrative_key
    assert chapter_insights_cache_key("văn bản", "Gen-Z", settings, narrative=False) == structured_key


FAKE_NARRATIVE_DOC = (
    "<<<CHAPTER: Khởi đầu hành trình>>>\n"
    "Bạn đã bao giờ tự hỏi một quyết định nhỏ có thể thay đổi cả cuộc đời chưa? "
    "Chương mở đầu kể về nhân vật chính và quyết định rời quê hương của anh. "
    "Bài học ở đây là mọi hành trình lớn đều bắt đầu từ một bước chân nhỏ.\n\n"
    "<<<CHAPTER: Tổng kết>>>\n"
    "Cuốn sách nhắc bạn rằng lòng can đảm quan trọng hơn sự hoàn hảo."
)


def test_generate_chapter_insights_narrative_uses_narrative_prompt(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    captured = {}

    def fake_generate_text_with_gemini(**kwargs):
        captured["prompt"] = kwargs["prompt"]
        return FAKE_NARRATIVE_DOC

    monkeypatch.setattr("ebook_maker.generate_text_with_gemini", fake_generate_text_with_gemini)

    chapters = generate_chapter_insights(
        "Bản dịch tiếng Việt.", "Gen-Z", settings, "book.epub", narrative=True
    )

    assert "Blinkist" in captured["prompt"]
    assert "TÓM TẮT CHƯƠNG" not in captured["prompt"]
    assert [chapter.title for chapter in chapters] == [
        "Khởi đầu hành trình",
        NARRATIVE_FINAL_CHAPTER_TITLE,
    ]

    # Cache của narrative không được lẫn với cache structured cùng input.
    structured_key = chapter_insights_cache_key("Bản dịch tiếng Việt.", "Gen-Z", settings)
    assert read_insights_cache(settings, structured_key) is None
    narrative_key = chapter_insights_cache_key(
        "Bản dịch tiếng Việt.", "Gen-Z", settings, narrative=True
    )
    assert read_insights_cache(settings, narrative_key) == FAKE_NARRATIVE_DOC


def test_build_chapter_insights_archive_contains_txt_and_mp3():
    archive_bytes = build_chapter_insights_archive(
        [
            ("01-chuong-mot", "Nội dung chương một.", b"mp3-data-1"),
            ("02-chuong-hai", "Nội dung chương hai.", None),
        ]
    )

    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        names = set(archive.namelist())
        assert names == {"01-chuong-mot.txt", "01-chuong-mot.mp3", "02-chuong-hai.txt"}
        assert archive.read("01-chuong-mot.mp3") == b"mp3-data-1"
        assert archive.read("02-chuong-hai.txt").decode("utf-8") == "Nội dung chương hai."
