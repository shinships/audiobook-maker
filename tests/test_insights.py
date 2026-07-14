import dataclasses

import pytest

from ebook_maker import (
    INSIGHTS_KEY_POINTS_HEADING,
    INSIGHTS_SUMMARY_HEADING,
    AppSettings,
    build_insights_prompt,
    generate_insights_document,
    insights_cache_key,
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
