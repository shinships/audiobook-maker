from __future__ import annotations

import os
import random
import re
import uuid
import base64
import hashlib
import json
import shutil
import subprocess
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Callable, Iterable, TypeVar


STYLE_GUIDES = {
    "Formal/Academic": {
        "instruction": (
            "Use a formal, academic Vietnamese register. Preserve technical terms, "
            "logical structure, citations, headings, and nuance."
        ),
        "temperature": 0.2,
    },
    "Casual/Conversational": {
        "instruction": (
            "Use natural, conversational Vietnamese that feels easy to read while "
            "staying faithful to meaning and tone."
        ),
        "temperature": 0.35,
    },
    "Creative/Storytelling": {
        "instruction": (
            "Use expressive Vietnamese with a storytelling rhythm. Keep the author's "
            "intent, imagery, pacing, and emotional texture."
        ),
        "temperature": 0.55,
    },
    "Gen-Z": {
        "instruction": (
            "Use fresh, casual Vietnamese with light Gen-Z flavor. Keep slang tasteful "
            "and avoid overdoing memes or changing the meaning."
        ),
        "temperature": 0.45,
    },
}

DEFAULT_TRANSLATION_STYLE = "Gen-Z"
TTS_SPEED_OPTIONS = {
    "1.1x": 1.1,
    "1.2x": 1.2,
    "1.3x": 1.3,
}
DEFAULT_TTS_SPEED_LABEL = "1.2x"
SUPPORTED_EBOOK_EXTENSIONS = {".pdf", ".epub"}
TTS_SENTENCE_ENDINGS = ".!?\u3002\uff01\uff1f\u2026"
TTS_TRAILING_SOFT_PUNCTUATION = ",;:\uff0c\uff1b\uff1a"


@dataclass(frozen=True)
class VoiceOption:
    name: str
    gender: str
    description: str


VOICE_OPTIONS = {
    "Female (Soft)": VoiceOption(
        name="vi-VN-Neural2-A",
        gender="FEMALE",
        description="dịu, mềm",
    ),
    "Male (Professional)": VoiceOption(
        name="vi-VN-Neural2-D",
        gender="MALE",
        description="rõ, chuyên nghiệp",
    ),
    "Nam trẻ trung, rõ ràng": VoiceOption(
        name="vi-VN-Chirp3-HD-Puck",
        gender="MALE",
        description="trẻ, sáng, rõ lời",
    ),
    "Trẻ trung": VoiceOption(
        name="vi-VN-Chirp3-HD-Zephyr",
        gender="FEMALE",
        description="sáng, năng lượng",
    ),
    "Dễ thương": VoiceOption(
        name="vi-VN-Chirp3-HD-Aoede",
        gender="FEMALE",
        description="ngọt, gần gũi",
    ),
    "Trong sáng": VoiceOption(
        name="vi-VN-Chirp3-HD-Kore",
        gender="FEMALE",
        description="trong, rõ lời",
    ),
}

DEFAULT_VOICE_LABEL = "Dễ thương"


# --- TTS engines -----------------------------------------------------------
# "google" = Google Cloud TTS (mặc định, gọi qua mạng, giọng Chirp3-HD).
# "vieneu"  = VieNeu-TTS chạy local (ONNX/CPU, model tự tải lần đầu, offline).
TTS_ENGINE_GOOGLE = "google"
TTS_ENGINE_VIENEU = "vieneu"
TTS_ENGINES = (TTS_ENGINE_GOOGLE, TTS_ENGINE_VIENEU)
# Mặc định VieNeu (local, offline). Google Cloud TTS vẫn còn trong code như một
# engine hợp lệ (dùng qua tham số engine=), nhưng không phải mặc định và app không chọn nó.
DEFAULT_TTS_ENGINE = TTS_ENGINE_VIENEU

# Style đọc của VieNeu (tham số `style` của infer).
VIENEU_STYLES = {"tu_nhien", "tin_tuc", "doc_truyen"}


@dataclass(frozen=True)
class VieneuVoiceOption:
    name: str  # key truyền vào infer(voice=...)
    gender: str
    region: str
    style: str  # tu_nhien | tin_tuc | doc_truyen
    description: str


# 14 giọng preset của VieNeu-TTS v3 Turbo (lấy từ list_preset_voices()). Danh sách
# ổn định theo phiên bản model; nếu đổi model phải cập nhật lại đây.
VIENEU_VOICE_OPTIONS = {
    "Ngọc Linh (kể chuyện)": VieneuVoiceOption("Ngọc Linh", "FEMALE", "Bắc", "doc_truyen", "nữ, Bắc, kể chuyện"),
    "Thái Sơn (kể chuyện)": VieneuVoiceOption("Thái Sơn", "MALE", "Nam", "doc_truyen", "nam, Nam, kể chuyện"),
    "Thanh Bình (kể chuyện)": VieneuVoiceOption("Thanh Bình", "MALE", "Bắc", "doc_truyen", "nam, Bắc, kể chuyện"),
    "Thục Đoan (kể chuyện)": VieneuVoiceOption("Thục Đoan", "FEMALE", "Nam", "doc_truyen", "nữ, Nam, kể chuyện"),
    "Trúc Ly (tự nhiên)": VieneuVoiceOption("Trúc Ly", "FEMALE", "Bắc", "tu_nhien", "nữ, Bắc, tự nhiên"),
    "Đoan Trang (tự nhiên)": VieneuVoiceOption("Đoan Trang", "FEMALE", "Bắc", "tu_nhien", "nữ, Bắc, tự nhiên"),
    "Phạm Tuyên (tự nhiên)": VieneuVoiceOption("Phạm Tuyên", "MALE", "Bắc", "tu_nhien", "nam, Bắc, tự nhiên"),
    "Xuân Vĩnh (tự nhiên)": VieneuVoiceOption("Xuân Vĩnh", "MALE", "Nam", "tu_nhien", "nam, Nam, tự nhiên"),
    "Quang Sơn (tự nhiên)": VieneuVoiceOption("Quang Sơn", "MALE", "Trung", "tu_nhien", "nam, Trung, tự nhiên"),
    "Ngọc Trân (tự nhiên)": VieneuVoiceOption("Ngọc Trân", "FEMALE", "Trung", "tu_nhien", "nữ, Trung, tự nhiên"),
    "Mai Anh (tin tức)": VieneuVoiceOption("Mai Anh", "FEMALE", "Bắc", "tin_tuc", "nữ, Bắc, tin tức"),
    "Minh Đức (tin tức)": VieneuVoiceOption("Minh Đức", "MALE", "Bắc", "tin_tuc", "nam, Bắc, tin tức"),
    "Minh Triết (tin tức)": VieneuVoiceOption("Minh Triết", "MALE", "Nam", "tin_tuc", "nam, Nam, tin tức"),
    "Thùy Dung (tin tức)": VieneuVoiceOption("Thùy Dung", "FEMALE", "Nam", "tin_tuc", "nữ, Nam, tin tức"),
}

DEFAULT_VIENEU_VOICE_LABEL = "Ngọc Linh (kể chuyện)"


@dataclass(frozen=True)
class AppSettings:
    project_id: str
    location: str
    bucket_name: str
    gemini_model: str = "gemini-2.5-flash"
    max_pdf_mb: int = 50
    max_epub_mb: int = 100
    gemini_max_output_tokens: int = 65535
    gemini_thinking_budget: int = 0
    translation_chunk_byte_limit: int = 15000
    pdf_pages_per_translation_chunk: int = 10
    tts_chunk_byte_limit: int = 1800
    tts_sentence_byte_limit: int = 900
    tts_request_timeout_seconds: int = 180
    tts_max_workers: int = 4
    tts_use_rest: bool = True
    translation_cache_dir: str = "outputs/cache/translation_chunks"
    enable_translation_cache: bool = True
    tts_cache_dir: str = "outputs/cache/tts_chunks"
    enable_tts_cache: bool = True
    keep_uploaded_pdfs: bool = False
    api_max_retries: int = 4
    api_retry_base_delay_seconds: float = 1.5
    insights_cache_dir: str = "outputs/cache/insights_docs"
    enable_insights_cache: bool = True
    insights_max_input_bytes: int = 1_500_000
    tts_engine: str = DEFAULT_TTS_ENGINE
    vieneu_precision: str = "int8"
    vieneu_threads: int = 0
    vieneu_mp3_bitrate: str = "128k"
    ffmpeg_path: str = "ffmpeg"


@dataclass(frozen=True)
class TranslationChunk:
    label: str
    text: str | None = None
    pdf_bytes: bytes | None = None
    filename: str | None = None


@dataclass(frozen=True)
class TranslationResult:
    translated_text: str
    source_type: str
    chunk_count: int


@dataclass(frozen=True)
class ChapterInsight:
    title: str
    slug: str
    text: str


@dataclass(frozen=True)
class TopicDefinition:
    title: str
    slug: str
    start_page: int


@dataclass(frozen=True)
class TopicSection:
    title: str
    slug: str
    start_page: int
    text: str


@dataclass(frozen=True)
class TopicExport:
    title: str
    slug: str
    start_page: int
    txt_path: Path
    mp3_path: Path | None
    char_count: int
    tts_chunk_count: int | None




def load_settings() -> AppSettings:
    return AppSettings(
        project_id=os.getenv("GOOGLE_CLOUD_PROJECT", "").strip(),
        location=os.getenv("GOOGLE_CLOUD_LOCATION", "global").strip(),
        bucket_name=os.getenv("GCS_BUCKET_NAME", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip(),
        max_pdf_mb=int(os.getenv("MAX_PDF_MB", "50")),
        max_epub_mb=int(os.getenv("MAX_EPUB_MB", "100")),
        gemini_max_output_tokens=int(os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "65535")),
        gemini_thinking_budget=int(os.getenv("GEMINI_THINKING_BUDGET", "0")),
        translation_chunk_byte_limit=int(os.getenv("TRANSLATION_CHUNK_BYTE_LIMIT", "15000")),
        pdf_pages_per_translation_chunk=int(os.getenv("PDF_PAGES_PER_TRANSLATION_CHUNK", "10")),
        tts_chunk_byte_limit=int(os.getenv("TTS_CHUNK_BYTE_LIMIT", "1800")),
        tts_sentence_byte_limit=int(os.getenv("TTS_SENTENCE_BYTE_LIMIT", "900")),
        tts_request_timeout_seconds=int(os.getenv("TTS_REQUEST_TIMEOUT_SECONDS", "180")),
        tts_max_workers=int(os.getenv("TTS_MAX_WORKERS", "4")),
        tts_use_rest=os.getenv("TTS_USE_REST", "true").strip().lower()
        in {"1", "true", "yes", "y"},
        translation_cache_dir=os.getenv(
            "TRANSLATION_CACHE_DIR",
            "outputs/cache/translation_chunks",
        ).strip(),
        enable_translation_cache=os.getenv("ENABLE_TRANSLATION_CACHE", "true").strip().lower()
        in {"1", "true", "yes", "y"},
        tts_cache_dir=os.getenv("TTS_CACHE_DIR", "outputs/cache/tts_chunks").strip(),
        enable_tts_cache=os.getenv("ENABLE_TTS_CACHE", "true").strip().lower()
        in {"1", "true", "yes", "y"},
        keep_uploaded_pdfs=os.getenv("KEEP_UPLOADED_PDFS", "false").strip().lower()
        in {"1", "true", "yes", "y"},
        api_max_retries=int(os.getenv("API_MAX_RETRIES", "4")),
        api_retry_base_delay_seconds=float(os.getenv("API_RETRY_BASE_DELAY_SECONDS", "1.5")),
        insights_cache_dir=os.getenv("INSIGHTS_CACHE_DIR", "outputs/cache/insights_docs").strip(),
        enable_insights_cache=os.getenv("ENABLE_INSIGHTS_CACHE", "true").strip().lower()
        in {"1", "true", "yes", "y"},
        insights_max_input_bytes=int(os.getenv("INSIGHTS_MAX_INPUT_BYTES", "1500000")),
        tts_engine=os.getenv("TTS_ENGINE", DEFAULT_TTS_ENGINE).strip().lower(),
        vieneu_precision=os.getenv("VIENEU_PRECISION", "int8").strip(),
        vieneu_threads=int(os.getenv("VIENEU_THREADS", "0")),
        vieneu_mp3_bitrate=os.getenv("VIENEU_MP3_BITRATE", "128k").strip(),
        ffmpeg_path=os.getenv("FFMPEG_PATH", "ffmpeg").strip(),
    )


def missing_settings(settings: AppSettings) -> list[str]:
    missing = []
    if not settings.project_id:
        missing.append("GOOGLE_CLOUD_PROJECT")
    if not settings.location:
        missing.append("GOOGLE_CLOUD_LOCATION")
    if not settings.bucket_name:
        missing.append("GCS_BUCKET_NAME")
    return missing


def validate_pdf_bytes(pdf_bytes: bytes, max_pdf_mb: int) -> None:
    if not pdf_bytes:
        raise ValueError("File PDF đang rỗng.")
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("File này không giống PDF hợp lệ.")
    max_bytes = max_pdf_mb * 1024 * 1024
    if len(pdf_bytes) > max_bytes:
        raise ValueError(f"PDF vượt quá giới hạn {max_pdf_mb} MB.")


def validate_epub_bytes(epub_bytes: bytes, max_epub_mb: int) -> None:
    if not epub_bytes:
        raise ValueError("File EPUB đang rỗng.")
    if not epub_bytes.startswith(b"PK"):
        raise ValueError("File này không giống EPUB hợp lệ.")
    max_bytes = max_epub_mb * 1024 * 1024
    if len(epub_bytes) > max_bytes:
        raise ValueError(f"EPUB vượt quá giới hạn {max_epub_mb} MB.")


def detect_ebook_type(filename: str, file_bytes: bytes) -> str:
    suffix = Path(filename or "").suffix.lower()
    if suffix in SUPPORTED_EBOOK_EXTENSIONS:
        return suffix.removeprefix(".")
    if file_bytes.startswith(b"%PDF-"):
        return "pdf"
    if file_bytes.startswith(b"PK"):
        return "epub"
    raise ValueError("Chỉ hỗ trợ file PDF hoặc EPUB.")


def sanitize_filename(filename: str, default_extension: str = "") -> str:
    base_name = Path(filename or f"upload{default_extension}").name
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", base_name).strip(".-")
    if not safe_name:
        safe_name = f"upload{default_extension}"
    if default_extension and not Path(safe_name).suffix:
        safe_name = f"{safe_name}{default_extension}"
    return safe_name


def upload_pdf_to_gcs(pdf_bytes: bytes, filename: str, settings: AppSettings) -> str:
    from google.cloud import storage

    safe_name = sanitize_filename(filename, ".pdf")
    blob_name = f"ebook-maker/uploads/{uuid.uuid4().hex}-{safe_name}"

    storage_client = storage.Client(project=settings.project_id)
    bucket = storage_client.bucket(settings.bucket_name)
    blob = bucket.blob(blob_name)
    blob.upload_from_string(pdf_bytes, content_type="application/pdf")
    return f"gs://{settings.bucket_name}/{blob_name}"


def delete_gcs_uri(gcs_uri: str, settings: AppSettings) -> None:
    if not gcs_uri.startswith(f"gs://{settings.bucket_name}/"):
        return

    from google.cloud import storage

    blob_name = gcs_uri.removeprefix(f"gs://{settings.bucket_name}/")
    storage_client = storage.Client(project=settings.project_id)
    storage_client.bucket(settings.bucket_name).blob(blob_name).delete()


def build_translation_prompt(
    style: str,
    source_type: str,
    source_label: str,
    chunk_index: int,
    total_chunks: int,
) -> str:
    if style not in STYLE_GUIDES:
        raise ValueError(f"Translation Style không hợp lệ: {style}")

    return f"""
Translate this {source_type} ebook chunk into Vietnamese.

Chunk context:
- Current chunk: {chunk_index}/{total_chunks}
- Source label: {source_label}

Translation style:
{STYLE_GUIDES[style]["instruction"]}

Rules:
- Act as a professional linguist.
- First understand and extract the source text, including headings and reading order.
- Translate faithfully into Vietnamese using the selected style.
- Preserve paragraph breaks, headings, lists, important names, numbers, and citations.
- This is one chunk of a larger ebook; do not mention chunk boundaries.
- Do not summarize unless the source itself summarizes.
- Do not include explanations, notes, markdown fences, or commentary.
- Output only the translated Vietnamese text.
""".strip()


def build_text_translation_prompt(
    text: str,
    style: str,
    source_label: str,
    chunk_index: int,
    total_chunks: int,
) -> str:
    return f"""
{build_translation_prompt(style, "EPUB text", source_label, chunk_index, total_chunks)}

Source text:
<<<SOURCE_TEXT>>>
{text}
<<<END_SOURCE_TEXT>>>
""".strip()


# Bump các phiên bản này mỗi khi đổi prompt tương ứng bên dưới — chúng nằm trong
# cache key nên bump là cách duy nhất để vô hiệu cache cũ.
INSIGHTS_PROMPT_VERSION = "insights-v1"
CHAPTER_INSIGHTS_PROMPT_VERSION = "chapter-insights-v1"
CHAPTER_NARRATIVE_PROMPT_VERSION = "chapter-narrative-v1"
NARRATIVE_FINAL_CHAPTER_TITLE = "Tổng kết"
INSIGHTS_SUMMARY_HEADING = "TÓM TẮT SÁCH"
INSIGHTS_KEY_POINTS_HEADING = "NHỮNG Ý CHÍNH"

_INSIGHTS_OUTPUT_SPEC = f"""
Required output structure (plain text, exactly these two section headings):

{INSIGHTS_SUMMARY_HEADING}
<4-8 đoạn văn tóm tắt trung thực toàn bộ cuốn sách: chủ đề, lập luận chính, kết luận của tác giả>

{INSIGHTS_KEY_POINTS_HEADING}
Ý chính 1. <một ý chính, 2-4 câu hoàn chỉnh>
Ý chính 2. <ý chính tiếp theo>
<8-15 ý chính, mỗi ý bắt đầu bằng "Ý chính N." trên một dòng mới>

Rules:
- Write ONLY in Vietnamese.
- Plain text for text-to-speech: NO markdown symbols (#, *, -, _, |), no bullet characters, no tables, no URLs; write numbers and abbreviations so they read aloud naturally.
- Use complete sentences ending with periods.
- Do not invent content not present in the book; keep author names, terms, and numbers accurate.
- No preamble, no commentary, no closing note. Output starts with "{INSIGHTS_SUMMARY_HEADING}".
""".strip()


def build_insights_prompt(translated_text: str, style: str, source_label: str) -> str:
    if style not in STYLE_GUIDES:
        raise ValueError(f"Translation Style không hợp lệ: {style}")

    return f"""
Read the full Vietnamese book text below and produce ONE Vietnamese document containing a book summary and the key insights.

Source label: {source_label}

Writing style:
{STYLE_GUIDES[style]["instruction"]}

{_INSIGHTS_OUTPUT_SPEC}

Book text:
<<<BOOK_TEXT>>>
{translated_text}
<<<END_BOOK_TEXT>>>
""".strip()


def build_insights_notes_prompt(text: str, style: str, part_index: int, total_parts: int) -> str:
    if style not in STYLE_GUIDES:
        raise ValueError(f"Translation Style không hợp lệ: {style}")

    return f"""
This is part {part_index}/{total_parts} of a Vietnamese book. Write concise Vietnamese notes capturing this part's main arguments, key facts, and conclusions, so the notes can later be merged into a book summary and key insights.

Writing style:
{STYLE_GUIDES[style]["instruction"]}

Rules:
- Write ONLY in Vietnamese, plain text, complete sentences.
- No markdown symbols, no preamble, no commentary.
- Do not invent content not present in the text.

Book part:
<<<BOOK_TEXT>>>
{text}
<<<END_BOOK_TEXT>>>
""".strip()


def build_insights_reduce_prompt(partial_notes: list[str], style: str, source_label: str) -> str:
    if style not in STYLE_GUIDES:
        raise ValueError(f"Translation Style không hợp lệ: {style}")

    joined_notes = "\n\n".join(
        f"Ghi chú phần {index}/{len(partial_notes)}:\n{notes}"
        for index, notes in enumerate(partial_notes, start=1)
    )
    return f"""
Below are Vietnamese notes covering consecutive parts of one book. Merge them into ONE Vietnamese document containing a book summary and the key insights for the whole book.

Source label: {source_label}

Writing style:
{STYLE_GUIDES[style]["instruction"]}

{_INSIGHTS_OUTPUT_SPEC}

Notes:
<<<BOOK_NOTES>>>
{joined_notes}
<<<END_BOOK_NOTES>>>
""".strip()


_CHAPTER_INSIGHTS_OUTPUT_SPEC = """
Required output structure: for EACH chapter, output exactly this block (plain text):

<<<CHAPTER: tên chương bằng tiếng Việt>>>
TÓM TẮT CHƯƠNG
<2-4 đoạn văn tóm tắt trung thực nội dung chương>

NHỮNG Ý CHÍNH
Ý chính 1. <một ý chính, 2-4 câu hoàn chỉnh>
<3-7 ý chính, mỗi ý bắt đầu bằng "Ý chính N." trên một dòng mới>

Rules:
- The marker line <<<CHAPTER: ...>>> must appear exactly once per chapter, on its own line, keeping the ASCII word CHAPTER unchanged.
- Identify chapters from the book's own headings. If the text has no clear chapters, divide it into 5-10 logical sections with short descriptive Vietnamese names.
- Write ONLY in Vietnamese (except the CHAPTER marker keyword).
- Plain text for text-to-speech: NO markdown symbols (#, *, -, _, |), no bullet characters, no tables, no URLs; write numbers and abbreviations so they read aloud naturally.
- Use complete sentences ending with periods.
- Do not invent content not present in the book; keep author names, terms, and numbers accurate.
- No preamble, no commentary, no closing note. Output starts with the first <<<CHAPTER: ...>>> line.
""".strip()


def build_chapter_insights_prompt(translated_text: str, style: str, source_label: str) -> str:
    if style not in STYLE_GUIDES:
        raise ValueError(f"Translation Style không hợp lệ: {style}")

    return f"""
Read the full Vietnamese book text below and produce a per-chapter Vietnamese digest: for every chapter, a chapter summary and its key insights.

Source label: {source_label}

Writing style:
{STYLE_GUIDES[style]["instruction"]}

{_CHAPTER_INSIGHTS_OUTPUT_SPEC}

Book text:
<<<BOOK_TEXT>>>
{translated_text}
<<<END_BOOK_TEXT>>>
""".strip()


def build_chapter_insights_part_prompt(text: str, style: str, part_index: int, total_parts: int) -> str:
    if style not in STYLE_GUIDES:
        raise ValueError(f"Translation Style không hợp lệ: {style}")

    return f"""
This is part {part_index}/{total_parts} of a Vietnamese book. Produce a per-chapter Vietnamese digest covering ONLY the chapters that appear in this part: for each, a chapter summary and its key insights. If a chapter is cut off at a boundary of this part, summarize the portion present without mentioning the cut.

Writing style:
{STYLE_GUIDES[style]["instruction"]}

{_CHAPTER_INSIGHTS_OUTPUT_SPEC}

Book part:
<<<BOOK_TEXT>>>
{text}
<<<END_BOOK_TEXT>>>
""".strip()


_CHAPTER_NARRATIVE_OUTPUT_SPEC = f"""
Required output structure: for EACH chapter, output exactly this block (plain text):

<<<CHAPTER: tên chương bằng tiếng Việt>>>
<một bài kể liền mạch 250-450 từ tóm lược nội dung và bài học của chương>

Rules:
- The marker line <<<CHAPTER: ...>>> must appear exactly once per chapter, on its own line, keeping the ASCII word CHAPTER unchanged.
- Identify chapters from the book's own headings. If the text has no clear chapters, divide it into 5-10 logical sections with short descriptive Vietnamese names.
- Each chapter block is a seamless narrated piece in the style of audio book summaries (like Blinkist): open with a hook sentence that sparks curiosity, speak directly to the listener as "bạn", weave the chapter's key ideas and the most vivid example or story into flowing paragraphs, and close with one takeaway sentence.
- NO sub-headings, NO numbered lists, NO bullet points inside a chapter — only flowing paragraphs. Where natural, add a short transition sentence connecting from the previous chapter so the whole book listens as one continuous story.
- Write ONLY in Vietnamese (except the CHAPTER marker keyword).
- Plain text for text-to-speech: NO markdown symbols (#, *, -, _, |), no bullet characters, no tables, no URLs; write numbers and abbreviations so they read aloud naturally.
- Use complete sentences ending with periods.
- Do not invent content not present in the book; keep author names, terms, and numbers accurate.
- No preamble, no commentary, no closing note. Output starts with the first <<<CHAPTER: ...>>> line.
""".strip()

_CHAPTER_NARRATIVE_FINAL_BLOCK_RULE = f"""
- After the last chapter, add one final block <<<CHAPTER: {NARRATIVE_FINAL_CHAPTER_TITLE}>>> (150-300 từ) that wraps up the whole book: the single biggest message and the 3-5 most important lessons, still written as flowing paragraphs with no lists.
""".strip()


def build_chapter_narrative_prompt(translated_text: str, style: str, source_label: str) -> str:
    if style not in STYLE_GUIDES:
        raise ValueError(f"Translation Style không hợp lệ: {style}")

    return f"""
Read the full Vietnamese book text below and turn it into a per-chapter narrated Vietnamese digest, in the seamless storytelling style of audio book summary apps like Blinkist.

Source label: {source_label}

Writing style:
{STYLE_GUIDES[style]["instruction"]}

{_CHAPTER_NARRATIVE_OUTPUT_SPEC}
{_CHAPTER_NARRATIVE_FINAL_BLOCK_RULE}

Book text:
<<<BOOK_TEXT>>>
{translated_text}
<<<END_BOOK_TEXT>>>
""".strip()


def build_chapter_narrative_part_prompt(text: str, style: str, part_index: int, total_parts: int) -> str:
    if style not in STYLE_GUIDES:
        raise ValueError(f"Translation Style không hợp lệ: {style}")

    return f"""
This is part {part_index}/{total_parts} of a Vietnamese book. Turn it into a per-chapter narrated Vietnamese digest in the seamless storytelling style of audio book summary apps like Blinkist, covering ONLY the chapters that appear in this part. If a chapter is cut off at a boundary of this part, narrate the portion present without mentioning the cut. Do NOT add any whole-book wrap-up block.

Writing style:
{STYLE_GUIDES[style]["instruction"]}

{_CHAPTER_NARRATIVE_OUTPUT_SPEC}

Book part:
<<<BOOK_TEXT>>>
{text}
<<<END_BOOK_TEXT>>>
""".strip()


_CHAPTER_MARKER_PATTERN = re.compile(r"^\s*<<<CHAPTER:\s*(.+?)\s*>>>\s*$", re.MULTILINE)


def parse_chapter_insights(document: str) -> list[ChapterInsight]:
    matches = list(_CHAPTER_MARKER_PATTERN.finditer(document))
    chapters: list[ChapterInsight] = []
    for index, match in enumerate(matches):
        title = match.group(1).strip()
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(document)
        body = document[start:end].strip()
        if not title or not body:
            continue
        slug = f"{len(chapters) + 1:02d}-{slugify_text(title) or 'chuong'}"
        chapters.append(ChapterInsight(title=title, slug=slug, text=f"{title}\n\n{body}"))
    if not chapters:
        raise RuntimeError("Không tách được chương nào từ kết quả Key Insights theo chương.")
    return chapters


def build_chapter_insights_archive(items: list[tuple[str, str, bytes | None]]) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for slug, text, audio_bytes in items:
            archive.writestr(f"{slug}.txt", text)
            if audio_bytes:
                archive.writestr(f"{slug}.mp3", audio_bytes)
    return buffer.getvalue()


def make_gemini_client(settings: AppSettings):
    from google import genai
    from google.genai import types

    kwargs = {
        "project": settings.project_id,
        "location": settings.location,
        "http_options": types.HttpOptions(api_version="v1"),
    }

    try:
        return genai.Client(vertexai=True, **kwargs)
    except TypeError:
        return genai.Client(enterprise=True, **kwargs)


def is_aiplatform_predict_denied_error(exc: Exception) -> bool:
    message = str(exc)
    return "aiplatform.endpoints.predict" in message or "IAM_PERMISSION_DENIED" in message


def extract_gemini_rest_text(response_body: bytes) -> str:
    data = json.loads(response_body.decode("utf-8"))
    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
    text = "".join(part.get("text", "") for part in parts).strip()
    if not text:
        raise RuntimeError("Gemini REST không trả về text.")
    return text


def _gemini_rest_request(settings: AppSettings, parts: list[dict], style: str, token: str) -> bytes:
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": parts,
            }
        ],
        "systemInstruction": {
            "parts": [
                {
                    "text": (
                        "You are a professional linguist and Vietnamese localization "
                        "editor. Your output must be publication-ready Vietnamese."
                    )
                }
            ]
        },
        "generationConfig": {
            "temperature": STYLE_GUIDES[style]["temperature"],
            "maxOutputTokens": settings.gemini_max_output_tokens,
            "thinkingConfig": {
                "thinkingBudget": settings.gemini_thinking_budget,
            },
        },
    }
    url = (
        "https://aiplatform.googleapis.com/v1/"
        f"projects/{settings.project_id}/locations/{settings.location}/"
        f"publishers/google/models/{settings.gemini_model}:generateContent"
    )
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "x-goog-user-project": settings.project_id,
        },
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=300) as response:
        return response.read()


def generate_content_with_gcloud_rest(
    settings: AppSettings,
    parts: list[dict],
    style: str,
    progress_callback: Callable[[str], None] | None = None,
) -> str:
    def attempt() -> bytes:
        token = gcloud_access_token()
        try:
            return _gemini_rest_request(settings, parts, style, token)
        except urllib.error.HTTPError as exc:
            if exc.code != 401:
                raise
            token = gcloud_access_token(force_refresh=True)
            return _gemini_rest_request(settings, parts, style, token)

    try:
        response_body = call_with_retry(
            attempt, settings, label="Vertex AI Gemini REST", progress_callback=progress_callback
        )
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Vertex AI Gemini REST lỗi {exc.code}: {error_body}") from exc

    return extract_gemini_rest_text(response_body)


def gemini_generation_config(types, settings: AppSettings, style: str):
    return types.GenerateContentConfig(
        system_instruction=(
            "You are a professional linguist and Vietnamese localization "
            "editor. Your output must be publication-ready Vietnamese."
        ),
        temperature=STYLE_GUIDES[style]["temperature"],
        max_output_tokens=settings.gemini_max_output_tokens,
        thinking_config=types.ThinkingConfig(thinking_budget=settings.gemini_thinking_budget),
    )


def translate_pdf_from_gcs(
    gcs_uri: str,
    style: str,
    settings: AppSettings,
    source_label: str = "PDF",
    chunk_index: int = 1,
    total_chunks: int = 1,
    progress_callback: Callable[[str], None] | None = None,
) -> str:
    from google.genai import types

    client = make_gemini_client(settings)
    try:
        try:
            def attempt():
                return client.models.generate_content(
                    model=settings.gemini_model,
                    contents=[
                        types.Part.from_uri(file_uri=gcs_uri, mime_type="application/pdf"),
                        build_translation_prompt(style, "PDF", source_label, chunk_index, total_chunks),
                    ],
                    config=gemini_generation_config(types, settings, style),
                )

            response = call_with_retry(attempt, settings, label="Gemini PDF", progress_callback=progress_callback)
            translated_text = (getattr(response, "text", "") or "").strip()
        except Exception as exc:
            if not is_aiplatform_predict_denied_error(exc):
                raise
            translated_text = generate_content_with_gcloud_rest(
                settings=settings,
                style=style,
                parts=[
                    {
                        "fileData": {
                            "mimeType": "application/pdf",
                            "fileUri": gcs_uri,
                        }
                    },
                    {
                        "text": build_translation_prompt(
                            style, "PDF", source_label, chunk_index, total_chunks
                        )
                    },
                ],
                progress_callback=progress_callback,
            )
    finally:
        close = getattr(client, "close", None)
        if close:
            close()

    if not translated_text:
        raise RuntimeError("Gemini không trả về bản dịch. Hãy thử PDF khác hoặc model khác.")
    return translated_text


def generate_text_with_gemini(
    prompt: str,
    style: str,
    settings: AppSettings,
    label: str,
    progress_callback: Callable[[str], None] | None = None,
) -> str:
    from google.genai import types

    client = make_gemini_client(settings)
    try:
        try:
            def attempt():
                return client.models.generate_content(
                    model=settings.gemini_model,
                    contents=[prompt],
                    config=gemini_generation_config(types, settings, style),
                )

            response = call_with_retry(attempt, settings, label=label, progress_callback=progress_callback)
            generated_text = (getattr(response, "text", "") or "").strip()
        except Exception as exc:
            if not is_aiplatform_predict_denied_error(exc):
                raise
            generated_text = generate_content_with_gcloud_rest(
                settings=settings,
                style=style,
                parts=[{"text": prompt}],
                progress_callback=progress_callback,
            )
    finally:
        close = getattr(client, "close", None)
        if close:
            close()

    return generated_text.strip()


def translate_text_chunk(
    text: str,
    style: str,
    settings: AppSettings,
    source_label: str,
    chunk_index: int,
    total_chunks: int,
    progress_callback: Callable[[str], None] | None = None,
) -> str:
    prompt = build_text_translation_prompt(
        text=text,
        style=style,
        source_label=source_label,
        chunk_index=chunk_index,
        total_chunks=total_chunks,
    )
    translated_text = generate_text_with_gemini(
        prompt=prompt,
        style=style,
        settings=settings,
        label="Gemini EPUB",
        progress_callback=progress_callback,
    )

    if not translated_text:
        raise RuntimeError("Gemini không trả về bản dịch cho một chunk EPUB.")
    return translated_text


def generate_insights_document(
    translated_text: str,
    style: str,
    settings: AppSettings,
    source_label: str,
    progress_callback: Callable[[str], None] | None = None,
) -> str:
    if style not in STYLE_GUIDES:
        raise ValueError(f"Translation Style không hợp lệ: {style}")

    cache_key = insights_cache_key(translated_text, style, settings)
    cached_text = read_insights_cache(settings, cache_key)
    if cached_text is not None:
        if progress_callback:
            progress_callback("Dùng cache Key Insights & Tóm tắt")
        return cached_text

    if byte_len(translated_text) <= settings.insights_max_input_bytes:
        mode = "single"
        part_count = 1
        insights_text = generate_text_with_gemini(
            prompt=build_insights_prompt(translated_text, style, source_label),
            style=style,
            settings=settings,
            label="Gemini Insights",
            progress_callback=progress_callback,
        )
    else:
        pieces = split_text_for_translation(translated_text, settings.insights_max_input_bytes)
        mode = "map_reduce"
        part_count = len(pieces)
        partial_notes = []
        for index, piece in enumerate(pieces, start=1):
            if progress_callback:
                progress_callback(f"Đang tóm tắt phần {index}/{len(pieces)}")
            partial_notes.append(
                generate_text_with_gemini(
                    prompt=build_insights_notes_prompt(piece, style, index, len(pieces)),
                    style=style,
                    settings=settings,
                    label=f"Gemini Insights {index}/{len(pieces)}",
                    progress_callback=progress_callback,
                )
            )
        if progress_callback:
            progress_callback("Đang gộp ghi chú thành Key Insights & Tóm tắt")
        insights_text = generate_text_with_gemini(
            prompt=build_insights_reduce_prompt(partial_notes, style, source_label),
            style=style,
            settings=settings,
            label="Gemini Insights tổng hợp",
            progress_callback=progress_callback,
        )

    insights_text = insights_text.strip()
    if not insights_text:
        raise RuntimeError("Gemini không trả về Key Insights & Tóm tắt.")

    write_insights_cache(
        settings,
        cache_key,
        insights_text,
        metadata={
            "style": style,
            "model": settings.gemini_model,
            "prompt_version": INSIGHTS_PROMPT_VERSION,
            "text_hash": sha256_text(translated_text),
            "mode": mode,
            "part_count": part_count,
        },
    )
    return insights_text


def generate_chapter_insights(
    translated_text: str,
    style: str,
    settings: AppSettings,
    source_label: str,
    progress_callback: Callable[[str], None] | None = None,
    narrative: bool = False,
) -> list[ChapterInsight]:
    if style not in STYLE_GUIDES:
        raise ValueError(f"Translation Style không hợp lệ: {style}")

    build_full_prompt = build_chapter_narrative_prompt if narrative else build_chapter_insights_prompt
    build_part_prompt = (
        build_chapter_narrative_part_prompt if narrative else build_chapter_insights_part_prompt
    )
    format_label = "liền mạch" if narrative else "theo chương"

    cache_key = chapter_insights_cache_key(translated_text, style, settings, narrative=narrative)
    cached_document = read_insights_cache(settings, cache_key)
    if cached_document is not None:
        if progress_callback:
            progress_callback(f"Dùng cache Key Insights & Tóm tắt {format_label}")
        return parse_chapter_insights(cached_document)

    if byte_len(translated_text) <= settings.insights_max_input_bytes:
        mode = "single"
        part_count = 1
        document = generate_text_with_gemini(
            prompt=build_full_prompt(translated_text, style, source_label),
            style=style,
            settings=settings,
            label="Gemini Insights chương",
            progress_callback=progress_callback,
        )
    else:
        pieces = split_text_for_translation(translated_text, settings.insights_max_input_bytes)
        mode = "parts"
        part_count = len(pieces)
        part_documents = []
        for index, piece in enumerate(pieces, start=1):
            if progress_callback:
                progress_callback(f"Đang tóm tắt chương trong phần {index}/{len(pieces)}")
            part_documents.append(
                generate_text_with_gemini(
                    prompt=build_part_prompt(piece, style, index, len(pieces)),
                    style=style,
                    settings=settings,
                    label=f"Gemini Insights chương {index}/{len(pieces)}",
                    progress_callback=progress_callback,
                )
            )
        document = "\n\n".join(part_documents)

    document = document.strip()
    if not document:
        raise RuntimeError("Gemini không trả về Key Insights & Tóm tắt theo chương.")

    # Parse trước khi ghi cache để output hỏng (thiếu marker) không bị cache lại.
    chapters = parse_chapter_insights(document)

    write_insights_cache(
        settings,
        cache_key,
        document,
        metadata={
            "style": style,
            "model": settings.gemini_model,
            "prompt_version": (
                CHAPTER_NARRATIVE_PROMPT_VERSION if narrative else CHAPTER_INSIGHTS_PROMPT_VERSION
            ),
            "format": "narrative" if narrative else "structured",
            "text_hash": sha256_text(translated_text),
            "mode": mode,
            "part_count": part_count,
            "chapter_count": len(chapters),
        },
    )
    return chapters


def process_pdf_translation(
    pdf_bytes: bytes,
    filename: str,
    style: str,
    settings: AppSettings,
) -> TranslationResult:
    validate_pdf_bytes(pdf_bytes, settings.max_pdf_mb)
    chunks, source_type = split_pdf_auto_for_translation(pdf_bytes, filename, settings)
    translated_chunks = translate_chunks(
        chunks,
        style,
        settings,
        source_type,
        sha256_bytes(pdf_bytes),
    )

    return TranslationResult(
        translated_text="\n\n".join(translated_chunks),
        source_type=source_type,
        chunk_count=len(chunks),
    )


def split_pdf_for_translation(
    pdf_bytes: bytes,
    filename: str,
    settings: AppSettings,
) -> list[TranslationChunk]:
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(BytesIO(pdf_bytes))
    if reader.is_encrypted:
        raise ValueError("PDF đang bị khóa/encrypted, chưa xử lý được.")

    total_pages = len(reader.pages)
    if total_pages == 0:
        raise ValueError("PDF không có trang nào để dịch.")

    pages_per_chunk = max(1, settings.pdf_pages_per_translation_chunk)
    safe_stem = output_stem(filename)
    chunks: list[TranslationChunk] = []

    for start in range(0, total_pages, pages_per_chunk):
        end = min(start + pages_per_chunk, total_pages)
        writer = PdfWriter()
        for page_index in range(start, end):
            writer.add_page(reader.pages[page_index])

        buffer = BytesIO()
        writer.write(buffer)
        label = f"trang {start + 1}-{end}"
        chunks.append(
            TranslationChunk(
                label=label,
                pdf_bytes=buffer.getvalue(),
                filename=f"{safe_stem}-{start + 1}-{end}.pdf",
            )
        )

    return chunks


def extract_pdf_text_sections(pdf_bytes: bytes) -> list[tuple[str, str]]:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(pdf_bytes))
    if reader.is_encrypted:
        raise ValueError("PDF đang bị khóa/encrypted, chưa xử lý được.")

    sections: list[tuple[str, str]] = []
    for page_index, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if not text:
            continue
        sections.append((f"trang {page_index}", text))

    return sections


def split_pdf_text_for_translation(
    pdf_bytes: bytes,
    settings: AppSettings,
) -> list[TranslationChunk]:
    sections = extract_pdf_text_sections(pdf_bytes)
    total_bytes = sum(byte_len(text) for _, text in sections)
    if total_bytes < 1500:
        return []

    chunks: list[TranslationChunk] = []
    buffer = ""
    start_label = ""
    end_label = ""

    def flush_buffer() -> None:
        nonlocal buffer, start_label, end_label
        if not buffer.strip():
            return
        label = start_label if start_label == end_label else f"{start_label}-{end_label}"
        chunks.append(TranslationChunk(label=label, text=buffer.strip()))
        buffer = ""
        start_label = ""
        end_label = ""

    for label, text in sections:
        page_text = f"[{label}]\n{text}"
        pieces = split_text_for_translation(page_text, settings.translation_chunk_byte_limit)
        for piece in pieces:
            candidate = f"{buffer}\n\n{piece}".strip() if buffer else piece
            if byte_len(candidate) <= settings.translation_chunk_byte_limit:
                buffer = candidate
                start_label = start_label or label
                end_label = label
                continue

            flush_buffer()
            buffer = piece
            start_label = label
            end_label = label

    flush_buffer()
    return chunks


def split_pdf_auto_for_translation(
    pdf_bytes: bytes,
    filename: str,
    settings: AppSettings,
    progress_callback: Callable[[str], None] | None = None,
) -> tuple[list[TranslationChunk], str]:
    text_chunks = split_pdf_text_for_translation(pdf_bytes, settings)
    if text_chunks:
        if progress_callback:
            progress_callback(f"PDF có text, dùng local extraction: {len(text_chunks)} chunk")
        return text_chunks, "PDF_TEXT"

    if progress_callback:
        progress_callback("PDF ít/không có text, fallback sang Gemini đọc PDF theo trang")
    return split_pdf_for_translation(pdf_bytes, filename, settings), "PDF"


def html_to_plain_text(html: bytes | str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "svg"]):
        tag.decompose()
    for tag in soup.find_all(["br", "p", "div", "section", "article", "li", "h1", "h2", "h3", "h4", "h5", "h6"]):
        tag.append("\n")

    lines = [line.strip() for line in soup.get_text("\n").splitlines()]
    clean_lines = [line for line in lines if line]
    return "\n".join(clean_lines)


def extract_epub_sections(epub_bytes: bytes) -> list[tuple[str, str]]:
    import ebooklib
    from ebooklib import epub

    with tempfile.NamedTemporaryFile(delete=False, suffix=".epub") as temp_file:
        temp_file.write(epub_bytes)
        temp_path = temp_file.name

    try:
        book = epub.read_epub(temp_path)
    finally:
        Path(temp_path).unlink(missing_ok=True)

    sections: list[tuple[str, str]] = []
    for index, item in enumerate(book.get_items(), start=1):
        if item.get_type() != ebooklib.ITEM_DOCUMENT:
            continue

        text = html_to_plain_text(item.get_content())
        if not text:
            continue

        first_line = text.splitlines()[0][:80]
        label = first_line or item.get_name() or f"chapter-{index}"
        sections.append((label, text))

    if not sections:
        raise ValueError("EPUB không có nội dung text để dịch.")

    return sections


def split_epub_for_translation(
    epub_bytes: bytes,
    settings: AppSettings,
) -> list[TranslationChunk]:
    sections = extract_epub_sections(epub_bytes)
    chunks: list[TranslationChunk] = []
    buffer = ""
    buffer_labels: list[str] = []

    def flush_buffer() -> None:
        nonlocal buffer, buffer_labels
        if not buffer.strip():
            return
        label = ", ".join(buffer_labels[:2])
        if len(buffer_labels) > 2:
            label += f" + {len(buffer_labels) - 2} phần"
        chunks.append(TranslationChunk(label=label or f"EPUB chunk {len(chunks) + 1}", text=buffer.strip()))
        buffer = ""
        buffer_labels = []

    for label, text in sections:
        pieces = split_text_for_translation(text, settings.translation_chunk_byte_limit)
        for piece in pieces:
            candidate = f"{buffer}\n\n{piece}".strip() if buffer else piece
            if byte_len(candidate) <= settings.translation_chunk_byte_limit:
                buffer = candidate
                if label not in buffer_labels:
                    buffer_labels.append(label)
                continue

            flush_buffer()
            buffer = piece
            buffer_labels = [label]

    flush_buffer()
    return chunks


def translate_chunks(
    chunks: list[TranslationChunk],
    style: str,
    settings: AppSettings,
    source_type: str,
    file_hash: str,
    progress_callback: Callable[[str], None] | None = None,
) -> list[str]:
    total_chunks = len(chunks)
    translated_chunks: list[str] = []

    for index, chunk in enumerate(chunks, start=1):
        cache_key = translation_cache_key(
            file_hash=file_hash,
            source_type=source_type,
            style=style,
            settings=settings,
            chunk=chunk,
            chunk_index=index,
        )
        cached_text = read_translation_cache(settings, cache_key)
        if cached_text is not None:
            if progress_callback:
                progress_callback(f"Dùng cache {source_type} chunk {index}/{total_chunks}: {chunk.label}")
            translated_chunks.append(cached_text)
            continue

        if progress_callback:
            progress_callback(f"Đang dịch {source_type} chunk {index}/{total_chunks}: {chunk.label}")

        if chunk.pdf_bytes is not None:
            gcs_uri = upload_pdf_to_gcs(chunk.pdf_bytes, chunk.filename or "chunk.pdf", settings)
            try:
                translated_text = translate_pdf_from_gcs(
                    gcs_uri=gcs_uri,
                    style=style,
                    settings=settings,
                    source_label=chunk.label,
                    chunk_index=index,
                    total_chunks=total_chunks,
                    progress_callback=progress_callback,
                )
            finally:
                if not settings.keep_uploaded_pdfs:
                    try:
                        delete_gcs_uri(gcs_uri, settings)
                    except Exception:
                        pass
        elif chunk.text is not None:
            translated_text = translate_text_chunk(
                text=chunk.text,
                style=style,
                settings=settings,
                source_label=chunk.label,
                chunk_index=index,
                total_chunks=total_chunks,
                progress_callback=progress_callback,
            )
        else:
            raise ValueError("Translation chunk thiếu nội dung.")

        translated_text = translated_text.strip()
        write_translation_cache(
            settings=settings,
            cache_key=cache_key,
            translated_text=translated_text,
            metadata={
                "source_type": source_type,
                "style": style,
                "model": settings.gemini_model,
                "file_hash": file_hash,
                "chunk_index": index,
                "total_chunks": total_chunks,
                "chunk_label": chunk.label,
                "chunk_hash": chunk_content_hash(chunk),
            },
        )
        translated_chunks.append(translated_text)

    return translated_chunks


def process_ebook_translation(
    file_bytes: bytes,
    filename: str,
    style: str,
    settings: AppSettings,
    progress_callback: Callable[[str], None] | None = None,
) -> TranslationResult:
    ebook_type = detect_ebook_type(filename, file_bytes)
    file_hash = sha256_bytes(file_bytes)

    if ebook_type == "pdf":
        validate_pdf_bytes(file_bytes, settings.max_pdf_mb)
        chunks, source_type = split_pdf_auto_for_translation(
            file_bytes,
            filename,
            settings,
            progress_callback,
        )
        translated_chunks = translate_chunks(
            chunks,
            style,
            settings,
            source_type,
            file_hash,
            progress_callback,
        )
        return TranslationResult(
            translated_text="\n\n".join(translated_chunks),
            source_type=source_type,
            chunk_count=len(chunks),
        )

    if ebook_type == "epub":
        validate_epub_bytes(file_bytes, settings.max_epub_mb)
        chunks = split_epub_for_translation(file_bytes, settings)
        translated_chunks = translate_chunks(
            chunks,
            style,
            settings,
            "EPUB",
            file_hash,
            progress_callback,
        )
        return TranslationResult(
            translated_text="\n\n".join(translated_chunks),
            source_type="EPUB",
            chunk_count=len(chunks),
        )

    raise ValueError("Chỉ hỗ trợ file PDF hoặc EPUB.")


def byte_len(text: str) -> int:
    return len(text.encode("utf-8"))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def chunk_content_hash(chunk: TranslationChunk) -> str:
    if chunk.pdf_bytes is not None:
        return sha256_bytes(chunk.pdf_bytes)
    if chunk.text is not None:
        return sha256_text(chunk.text)
    return sha256_text(chunk.label)


def translation_cache_key(
    file_hash: str,
    source_type: str,
    style: str,
    settings: AppSettings,
    chunk: TranslationChunk,
    chunk_index: int,
) -> str:
    payload = {
        "file_hash": file_hash,
        "source_type": source_type,
        "style": style,
        "model": settings.gemini_model,
        "chunk_index": chunk_index,
        "chunk_label": chunk.label,
        "chunk_hash": chunk_content_hash(chunk),
    }
    return sha256_text(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def translation_cache_path(settings: AppSettings, cache_key: str) -> Path:
    return Path(settings.translation_cache_dir) / f"{cache_key}.json"


def read_translation_cache(settings: AppSettings, cache_key: str) -> str | None:
    if not settings.enable_translation_cache:
        return None

    cache_path = translation_cache_path(settings, cache_key)
    if not cache_path.exists():
        return None

    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    translated_text = data.get("translated_text")
    if isinstance(translated_text, str) and translated_text.strip():
        return translated_text.strip()
    return None


def write_translation_cache(
    settings: AppSettings,
    cache_key: str,
    translated_text: str,
    metadata: dict,
) -> None:
    if not settings.enable_translation_cache:
        return

    cache_path = translation_cache_path(settings, cache_key)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "translated_text": translated_text,
        "metadata": metadata,
    }
    temp_path = cache_path.with_suffix(".tmp")
    temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(cache_path)


def insights_cache_key(translated_text: str, style: str, settings: AppSettings) -> str:
    payload = {
        "text_hash": sha256_text(translated_text),
        "style": style,
        "model": settings.gemini_model,
        "prompt_version": INSIGHTS_PROMPT_VERSION,
        "max_input_bytes": settings.insights_max_input_bytes,
    }
    return sha256_text(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def chapter_insights_cache_key(
    translated_text: str,
    style: str,
    settings: AppSettings,
    narrative: bool = False,
) -> str:
    payload = {
        "text_hash": sha256_text(translated_text),
        "style": style,
        "model": settings.gemini_model,
        "prompt_version": (
            CHAPTER_NARRATIVE_PROMPT_VERSION if narrative else CHAPTER_INSIGHTS_PROMPT_VERSION
        ),
        "max_input_bytes": settings.insights_max_input_bytes,
    }
    return sha256_text(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def insights_cache_path(settings: AppSettings, cache_key: str) -> Path:
    return Path(settings.insights_cache_dir) / f"{cache_key}.json"


def read_insights_cache(settings: AppSettings, cache_key: str) -> str | None:
    if not settings.enable_insights_cache:
        return None

    cache_path = insights_cache_path(settings, cache_key)
    if not cache_path.exists():
        return None

    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    insights_text = data.get("insights_text")
    if isinstance(insights_text, str) and insights_text.strip():
        return insights_text.strip()
    return None


def write_insights_cache(
    settings: AppSettings,
    cache_key: str,
    insights_text: str,
    metadata: dict,
) -> None:
    if not settings.enable_insights_cache:
        return

    cache_path = insights_cache_path(settings, cache_key)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "insights_text": insights_text,
        "metadata": metadata,
    }
    temp_path = cache_path.with_suffix(".tmp")
    temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(cache_path)


def tts_cache_key(
    text: str,
    selected_voice,
    speaking_rate: float,
    engine: str = TTS_ENGINE_GOOGLE,
    style: str | None = None,
) -> str:
    # Giữ nguyên payload cũ cho Google để không vô hiệu hoá cache MP3 đã có; VieNeu
    # dùng payload riêng có engine + style. speaking_rate nằm trong key cả hai engine
    # vì VieNeu áp tốc độ đọc qua ffmpeg atempo lên MP3 cuối (rate khác -> MP3 khác).
    if engine == TTS_ENGINE_GOOGLE:
        payload = {
            "text_hash": sha256_text(text),
            "voice_name": selected_voice.name,
            "voice_gender": selected_voice.gender,
            "speaking_rate": speaking_rate,
        }
    else:
        payload = {
            "engine": engine,
            "text_hash": sha256_text(text),
            "voice_name": selected_voice.name,
            "style": style,
            "speaking_rate": speaking_rate,
        }
    return sha256_text(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def tts_cache_path(settings: AppSettings, cache_key: str) -> Path:
    return Path(settings.tts_cache_dir) / f"{cache_key}.mp3"


def read_tts_cache(settings: AppSettings, cache_key: str) -> bytes | None:
    if not settings.enable_tts_cache:
        return None

    cache_path = tts_cache_path(settings, cache_key)
    if not cache_path.exists():
        return None

    try:
        audio_bytes = cache_path.read_bytes()
    except OSError:
        return None

    return audio_bytes or None


def write_tts_cache(settings: AppSettings, cache_key: str, audio_bytes: bytes) -> None:
    if not settings.enable_tts_cache:
        return

    cache_path = tts_cache_path(settings, cache_key)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = cache_path.with_suffix(".tmp")
    temp_path.write_bytes(audio_bytes)
    temp_path.replace(cache_path)


def _split_utf8_by_byte_limit(text: str, max_bytes: int) -> Iterable[str]:
    chunk: list[str] = []
    chunk_bytes = 0

    for char in text:
        char_bytes = byte_len(char)
        if chunk and chunk_bytes + char_bytes > max_bytes:
            yield "".join(chunk).strip()
            chunk = [char]
            chunk_bytes = char_bytes
        else:
            chunk.append(char)
            chunk_bytes += char_bytes

    if chunk:
        yield "".join(chunk).strip()


def normalize_tts_text(text: str) -> str:
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"(?mi)^\s*\[trang\s+\d+\]\.?\s*$", "\n", text)
    text = re.sub(r"(?m)^\s*\d{1,4}\.?\s*$", "\n", text)
    text = re.sub("[\U0001D100-\U0001D1FF]+", " ", text)
    text = re.sub(r"[•●○◦▪▫■□◆◇★☆✦✧]{2,}", ". ", text)
    text = re.sub(r"(?m)^\s*[-=_*#~]{2,}\s*", " ", text)
    text = re.sub(r"(?m)^\s*[^\w\s]{2,}\.?\s*$", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def slugify_text(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    normalized = unicodedata.normalize("NFKD", text)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Za-z0-9]+", "-", ascii_text).strip("-").lower()
    return slug or "topic"


def _is_page_marker(line: str) -> bool:
    return _page_marker_number(line) is not None


def _page_marker_number(line: str) -> int | None:
    match = re.fullmatch(r"\s*\[trang\s+(\d+)\]\.?\s*", line, flags=re.IGNORECASE)
    if not match:
        return None
    return int(match.group(1))


def _standalone_page_number(line: str) -> int | None:
    match = re.fullmatch(r"\s*(\d{1,4})\.?\s*", line)
    if not match:
        return None
    return int(match.group(1))


def _previous_nonempty_line(lines: list[str], index: int) -> str:
    for candidate in range(index - 1, -1, -1):
        line = lines[candidate].strip()
        if line:
            return line
    return ""


def find_topic_start_indices(
    lines: list[str],
    topic_definitions: Iterable[TopicDefinition],
) -> dict[int, int]:
    start_pages = {topic.start_page for topic in topic_definitions}
    starts: dict[int, int] = {}

    for index, line in enumerate(lines):
        page_number = _standalone_page_number(line)
        if page_number not in start_pages or page_number in starts:
            continue
        previous_marker_number = _page_marker_number(_previous_nonempty_line(lines, index))
        if previous_marker_number is not None and previous_marker_number >= page_number:
            starts[page_number] = index

    return starts


def clean_topic_section_text(text: str) -> str:
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"(?mi)^\s*\[trang\s+\d+\]\.?\s*$", "\n", text)
    text = re.sub(r"(?m)^\s*\d{1,4}\.?\s*$", "\n", text)
    text = re.sub(r"(?i)\s*\[trang\s+\d+\]\s*\d{0,4}\s*", " ", text)
    text = re.sub("[\U0001D100-\U0001D1FF]+", " ", text)
    text = re.sub(r"[•●○◦▪▫■□◆◇★☆✦✧]{2,}\.?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _normalized_heading(text: str) -> str:
    return slugify_text(text).replace("-", "")


def _with_topic_heading(topic: TopicDefinition, section_index: int, body: str) -> str:
    heading = f"{section_index:02d}. {topic.title}"
    body_lines = body.splitlines()
    while body_lines and not body_lines[0].strip():
        body_lines.pop(0)
    if body_lines and _normalized_heading(body_lines[0]) == _normalized_heading(topic.title):
        body_lines.pop(0)
    body = "\n".join(body_lines).strip()
    return f"{heading}\n\n{body}".strip()


def split_translated_text_by_topics(
    translated_text: str,
    topic_definitions: Iterable[TopicDefinition],
) -> list[TopicSection]:
    topics = list(topic_definitions)
    if not topics:
        return []

    lines = translated_text.splitlines()
    start_indices = find_topic_start_indices(lines, topics)
    missing = [str(topic.start_page) for topic in topics if topic.start_page not in start_indices]
    if missing:
        raise ValueError("Không tìm thấy mốc trang chủ đề: " + ", ".join(missing))

    sections: list[TopicSection] = []
    for section_index, topic in enumerate(topics, start=1):
        start = start_indices[topic.start_page]
        if section_index < len(topics):
            end = start_indices[topics[section_index].start_page]
        else:
            end = len(lines)

        raw_section = "\n".join(lines[start:end])
        body = clean_topic_section_text(raw_section)
        sections.append(
            TopicSection(
                title=topic.title,
                slug=topic.slug or f"{section_index:02d}-{slugify_text(topic.title)}",
                start_page=topic.start_page,
                text=_with_topic_heading(topic, section_index, body),
            )
        )

    return sections


def export_topic_sections(
    translated_text: str,
    output_dir: str | Path,
    topic_definitions: Iterable[TopicDefinition],
    settings: AppSettings | None = None,
    voice_label: str | None = None,
    speaking_rate: float = 1.1,
    create_audio: bool = False,
    progress_callback: Callable[[str], None] | None = None,
) -> list[TopicExport]:
    if create_audio and (settings is None or not voice_label):
        raise ValueError("Cần settings và voice_label để tạo MP3 theo chủ đề.")

    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    sections = split_translated_text_by_topics(translated_text, topic_definitions)
    exports: list[TopicExport] = []

    for index, section in enumerate(sections, start=1):
        if progress_callback:
            progress_callback(f"Lưu chủ đề {index}/{len(sections)}: {section.title}")

        txt_path = output_path / f"{section.slug}.txt"
        txt_path.write_text(section.text + "\n", encoding="utf-8")

        mp3_path: Path | None = None
        tts_chunk_count: int | None = None
        if create_audio:
            if progress_callback:
                progress_callback(f"Tạo MP3 chủ đề {index}/{len(sections)}: {section.title}")
            audio_bytes, tts_chunk_count = synthesize_audiobook_mp3(
                text=section.text,
                voice_label=voice_label or "",
                speaking_rate=speaking_rate,
                settings=settings,  # type: ignore[arg-type]
                progress_callback=progress_callback,
            )
            mp3_path = output_path / f"{section.slug}.mp3"
            mp3_path.write_bytes(audio_bytes)

        exports.append(
            TopicExport(
                title=section.title,
                slug=section.slug,
                start_page=section.start_page,
                txt_path=txt_path,
                mp3_path=mp3_path,
                char_count=len(section.text),
                tts_chunk_count=tts_chunk_count,
            )
        )

    manifest = [
        {
            "title": item.title,
            "slug": item.slug,
            "start_page": item.start_page,
            "txt_file": item.txt_path.name,
            "mp3_file": item.mp3_path.name if item.mp3_path else None,
            "char_count": item.char_count,
            "tts_chunk_count": item.tts_chunk_count,
        }
        for item in exports
    ]
    (output_path / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return exports


def has_sentence_ending(text: str) -> bool:
    return text.rstrip().endswith(tuple(TTS_SENTENCE_ENDINGS))


def ensure_sentence_ending(text: str) -> str:
    stripped = text.strip()
    if not stripped or has_sentence_ending(stripped):
        return stripped
    return stripped.rstrip(TTS_TRAILING_SOFT_PUNCTUATION).rstrip() + "."


def finalize_split_piece(piece: str, add_sentence_endings: bool) -> str:
    if add_sentence_endings:
        return ensure_sentence_ending(piece)
    return piece.strip()


def _split_oversized_piece(
    piece: str,
    max_bytes: int,
    add_sentence_endings: bool = False,
) -> Iterable[str]:
    sentence_parts = re.split(r"(?<=[.!?;:\u3002\uff01\uff1f])\s+|\n+", piece)

    for sentence in sentence_parts:
        sentence = sentence.strip()
        if not sentence:
            continue
        if byte_len(sentence) <= max_bytes:
            yield finalize_split_piece(sentence, add_sentence_endings)
            continue

        clauses = re.split(r"(?<=[,;:\uff0c\uff1b\uff1a])\s+", sentence)
        if len(clauses) > 1:
            for clause in clauses:
                if not clause.strip():
                    continue
                if byte_len(clause) <= max_bytes:
                    yield finalize_split_piece(clause, add_sentence_endings)
                else:
                    yield from _split_oversized_piece(clause, max_bytes, add_sentence_endings)
            continue

        words = sentence.split()
        if not words:
            for chunk in _split_utf8_by_byte_limit(sentence, max_bytes):
                yield finalize_split_piece(chunk, add_sentence_endings)
            continue

        buffer = ""
        for word in words:
            candidate = f"{buffer} {word}".strip()
            if byte_len(candidate) <= max_bytes:
                buffer = candidate
                continue

            if buffer:
                yield finalize_split_piece(buffer, add_sentence_endings)
                buffer = ""

            if byte_len(word) <= max_bytes:
                buffer = word
            else:
                for chunk in _split_utf8_by_byte_limit(word, max_bytes):
                    yield finalize_split_piece(chunk, add_sentence_endings)

        if buffer:
            yield finalize_split_piece(buffer, add_sentence_endings)


def split_text_to_byte_chunks(
    text: str,
    max_bytes: int,
    max_piece_bytes: int,
    add_sentence_endings: bool = False,
    normalize_for_tts: bool = False,
) -> list[str]:
    if max_bytes <= 0:
        raise ValueError("max_bytes phải lớn hơn 0.")
    if max_piece_bytes <= 0:
        raise ValueError("max_piece_bytes phải lớn hơn 0.")

    normalized = normalize_tts_text(text) if normalize_for_tts else re.sub(r"\r\n?", "\n", text).strip()
    if not normalized:
        return []

    chunks: list[str] = []
    buffer = ""
    paragraphs = re.split(r"\n\s*\n", normalized)

    for paragraph in paragraphs:
        paragraph = re.sub(r"[ \t]+", " ", paragraph).strip()
        if not paragraph:
            continue

        for piece in _split_oversized_piece(paragraph, max_piece_bytes, add_sentence_endings):
            candidate = f"{buffer}\n\n{piece}".strip() if buffer else piece
            if byte_len(candidate) <= max_bytes:
                buffer = candidate
                continue

            if buffer:
                chunks.append(buffer)
            buffer = piece

    if buffer:
        chunks.append(buffer)

    return chunks


def split_text_for_tts(
    text: str,
    max_bytes: int = 4800,
    max_sentence_bytes: int = 900,
) -> list[str]:
    return split_text_to_byte_chunks(
        text=text,
        max_bytes=max_bytes,
        max_piece_bytes=max(1, min(max_bytes, max_sentence_bytes) - 1),
        add_sentence_endings=True,
        normalize_for_tts=True,
    )


def split_text_for_translation(text: str, max_bytes: int = 15000) -> list[str]:
    return split_text_to_byte_chunks(
        text=text,
        max_bytes=max_bytes,
        max_piece_bytes=max_bytes,
    )


def is_user_project_denied_error(exc: Exception) -> bool:
    message = str(exc)
    return "USER_PROJECT_DENIED" in message or "serviceusage.services.use" in message


_RETRYABLE_HTTP_STATUS_CODES = {408, 429, 500, 502, 503, 504}
_RETRYABLE_EXCEPTION_NAMES = {
    "ResourceExhausted",
    "ServiceUnavailable",
    "InternalServerError",
    "DeadlineExceeded",
    "Aborted",
    "TooManyRequests",
    "BadGateway",
}

T = TypeVar("T")


def is_retryable_api_error(exc: Exception) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in _RETRYABLE_HTTP_STATUS_CODES
    if isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError)):
        return True
    # google-genai (ServerError/ClientError) và một số SDK khác mang HTTP status
    # int ở thuộc tính `code`/`status_code`; bắt theo status thay vì tên class.
    status_code = getattr(exc, "code", None)
    if not isinstance(status_code, int):
        status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int) and status_code in _RETRYABLE_HTTP_STATUS_CODES:
        return True
    return type(exc).__name__ in _RETRYABLE_EXCEPTION_NAMES


def call_with_retry(
    func: Callable[[], T],
    settings: AppSettings,
    label: str,
    progress_callback: Callable[[str], None] | None = None,
) -> T:
    attempt = 0
    while True:
        try:
            return func()
        except Exception as exc:
            if attempt >= settings.api_max_retries or not is_retryable_api_error(exc):
                raise
            delay = min(20.0, settings.api_retry_base_delay_seconds * (2**attempt))
            delay += random.uniform(0, delay * 0.25)
            attempt += 1
            if progress_callback:
                progress_callback(
                    f"{label} lỗi tạm thời ({type(exc).__name__}), "
                    f"thử lại lần {attempt}/{settings.api_max_retries} sau {delay:.1f}s"
                )
            time.sleep(delay)


_ACCESS_TOKEN_TTL_SECONDS = 50 * 60
_access_token_lock = threading.Lock()
_access_token_cache: dict[str, float | str] = {}


def gcloud_access_token(force_refresh: bool = False) -> str:
    with _access_token_lock:
        cached_token = _access_token_cache.get("token")
        cached_at = _access_token_cache.get("fetched_at", 0.0)
        if (
            not force_refresh
            and isinstance(cached_token, str)
            and (time.monotonic() - cached_at) < _ACCESS_TOKEN_TTL_SECONDS
        ):
            return cached_token

        gcloud_cmd = (
            os.getenv("GCLOUD_CMD")
            or shutil.which("gcloud.cmd")
            or shutil.which("gcloud")
            or str(Path.home() / "AppData/Local/Google/Cloud SDK/google-cloud-sdk/bin/gcloud.cmd")
        )
        result = subprocess.run(
            [gcloud_cmd, "auth", "print-access-token"],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        token = result.stdout.strip()
        if not token:
            raise RuntimeError("Không lấy được access token từ gcloud.")

        _access_token_cache["token"] = token
        _access_token_cache["fetched_at"] = time.monotonic()
        return token


def _gcloud_tts_request(
    chunk: str,
    selected_voice: VoiceOption,
    speaking_rate: float,
    settings: AppSettings,
    token: str,
) -> bytes:
    payload = {
        "input": {"text": chunk},
        "voice": {
            "languageCode": "vi-VN",
            "name": selected_voice.name,
            "ssmlGender": selected_voice.gender,
        },
        "audioConfig": {
            "audioEncoding": "MP3",
            "speakingRate": speaking_rate,
        },
    }
    request = urllib.request.Request(
        "https://texttospeech.googleapis.com/v1/text:synthesize",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "x-goog-user-project": settings.project_id,
        },
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=settings.tts_request_timeout_seconds) as response:
        return response.read()


_TTS_RESPLIT_MAX_DEPTH = 4


def _resplit_oversized_tts_chunk(chunk: str) -> list[str]:
    # Google Cloud TTS (đặc biệt giọng Chirp3-HD) có thể từ chối một request với lỗi
    # "sentences that are too long" ngay cả khi tổng byte nằm dưới tts_chunk_byte_limit
    # — bộ tách câu nội bộ của Google không nhận diện đúng ranh giới khi nhiều "câu"
    # ngắn kiểu tiêu đề (vd "TÓM TẮT CHƯƠNG.", "Ý chính 1.") bị nối liền trong một
    # request. Khi gặp lỗi này, tách nhỏ lại theo đoạn ("\n\n") rồi gửi từng đoạn riêng.
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", chunk) if p.strip()]
    if len(paragraphs) > 1:
        return paragraphs
    half_bytes = max(1, byte_len(chunk) // 2)
    pieces = list(_split_oversized_piece(chunk, max_bytes=half_bytes, add_sentence_endings=False))
    return pieces if len(pieces) > 1 else [chunk]


def is_tts_sentence_too_long_message(message: str) -> bool:
    return "too long" in message.lower()


def synthesize_with_gcloud_rest(
    chunks: list[str],
    selected_voice: VoiceOption,
    speaking_rate: float,
    settings: AppSettings,
) -> bytes:
    return b"".join(
        _synthesize_rest_piece_with_resplit(chunk, selected_voice, speaking_rate, settings)
        for chunk in chunks
    )


def _synthesize_rest_piece_with_resplit(
    chunk: str,
    selected_voice: VoiceOption,
    speaking_rate: float,
    settings: AppSettings,
    depth: int = 0,
) -> bytes:
    def attempt() -> bytes:
        token = gcloud_access_token()
        try:
            return _gcloud_tts_request(chunk, selected_voice, speaking_rate, settings, token)
        except urllib.error.HTTPError as exc:
            if exc.code != 401:
                raise
            token = gcloud_access_token(force_refresh=True)
            return _gcloud_tts_request(chunk, selected_voice, speaking_rate, settings, token)

    # Không truyền progress_callback: hàm này chạy trong worker thread của
    # ThreadPoolExecutor (xem synthesize_audiobook_mp3), và gọi Streamlit
    # (st.write) từ thread nền không an toàn.
    try:
        response_body = call_with_retry(attempt, settings, label="Google Cloud TTS")
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        if exc.code == 400 and is_tts_sentence_too_long_message(error_body) and depth < _TTS_RESPLIT_MAX_DEPTH:
            pieces = _resplit_oversized_tts_chunk(chunk)
            if len(pieces) > 1:
                return b"".join(
                    _synthesize_rest_piece_with_resplit(
                        piece, selected_voice, speaking_rate, settings, depth + 1
                    )
                    for piece in pieces
                )
        raise RuntimeError(f"Google Cloud TTS REST lỗi {exc.code}: {error_body}") from exc

    data = json.loads(response_body.decode("utf-8"))
    return base64.b64decode(data["audioContent"])


def synthesize_with_google_client(
    chunks: list[str],
    selected_voice: VoiceOption,
    speaking_rate: float,
    settings: AppSettings,
) -> bytes:
    from google.cloud import texttospeech
    import google.auth

    credentials, _ = google.auth.default(quota_project_id=settings.project_id)
    client = texttospeech.TextToSpeechClient(credentials=credentials)
    voice = texttospeech.VoiceSelectionParams(
        language_code="vi-VN",
        name=selected_voice.name,
        ssml_gender=getattr(texttospeech.SsmlVoiceGender, selected_voice.gender),
    )
    audio_config = texttospeech.AudioConfig(
        audio_encoding=texttospeech.AudioEncoding.MP3,
        speaking_rate=speaking_rate,
    )

    return b"".join(
        _synthesize_sdk_piece_with_resplit(client, voice, audio_config, chunk, settings)
        for chunk in chunks
    )


def _synthesize_sdk_piece_with_resplit(
    client,
    voice,
    audio_config,
    chunk: str,
    settings: AppSettings,
    depth: int = 0,
) -> bytes:
    from google.cloud import texttospeech

    def attempt():
        return client.synthesize_speech(
            input=texttospeech.SynthesisInput(text=chunk),
            voice=voice,
            audio_config=audio_config,
        )

    # Không truyền progress_callback ở đây, cùng lý do như synthesize_with_gcloud_rest.
    try:
        response = call_with_retry(attempt, settings, label="Google Cloud TTS SDK")
    except Exception as exc:
        if is_tts_sentence_too_long_message(str(exc)) and depth < _TTS_RESPLIT_MAX_DEPTH:
            pieces = _resplit_oversized_tts_chunk(chunk)
            if len(pieces) > 1:
                return b"".join(
                    _synthesize_sdk_piece_with_resplit(
                        client, voice, audio_config, piece, settings, depth + 1
                    )
                    for piece in pieces
                )
        raise
    return response.audio_content


# --- VieNeu-TTS (local) backend --------------------------------------------
_vieneu_model_lock = threading.Lock()
_vieneu_model_cache: dict[tuple, object] = {}


def get_vieneu_model(settings: AppSettings):
    # Model VieNeu nặng (tải + load ~40s lần đầu). Cache theo (precision, threads)
    # trong process, khoá lại vì infer chạy tuần tự trên một instance.
    from vieneu import Vieneu

    key = (settings.vieneu_precision, settings.vieneu_threads)
    with _vieneu_model_lock:
        model = _vieneu_model_cache.get(key)
        if model is None:
            model = Vieneu(precision=settings.vieneu_precision, threads=settings.vieneu_threads)
            _vieneu_model_cache[key] = model
        return model


def audio_array_to_mp3(
    audio, sample_rate: int, settings: AppSettings, speaking_rate: float = 1.0
) -> bytes:
    # numpy float32 -> WAV PCM16 trong RAM -> ffmpeg (libmp3lame) -> MP3 bytes.
    # VieNeu không có tham số tốc độ khi tổng hợp, nên tăng/giảm tốc độ đọc bằng
    # bộ lọc `atempo` của ffmpeg (đổi nhịp, giữ nguyên cao độ). atempo nhận 0.5–2.0.
    import io

    import soundfile as sf

    buffer = io.BytesIO()
    sf.write(buffer, audio, sample_rate, format="WAV", subtype="PCM_16")
    tempo_filter: list[str] = []
    if abs(speaking_rate - 1.0) > 1e-3:
        tempo_filter = ["-filter:a", f"atempo={speaking_rate:g}"]
    proc = subprocess.run(
        [
            settings.ffmpeg_path, "-hide_banner", "-loglevel", "error",
            "-i", "pipe:0",
            *tempo_filter,
            "-codec:a", "libmp3lame", "-b:a", settings.vieneu_mp3_bitrate,
            "-write_id3v2", "0", "-f", "mp3", "pipe:1",
        ],
        input=buffer.getvalue(),
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            "Chuyển WAV sang MP3 bằng ffmpeg thất bại: "
            + proc.stderr.decode("utf-8", errors="replace")[:500]
        )
    return proc.stdout


def synthesize_with_vieneu(
    chunks: list[str],
    voice_name: str,
    style: str,
    settings: AppSettings,
    speaking_rate: float = 1.0,
) -> bytes:
    import numpy as np

    model = get_vieneu_model(settings)
    arrays = [model.infer(chunk, voice=voice_name, style=style) for chunk in chunks]
    audio = np.concatenate(arrays) if len(arrays) > 1 else arrays[0]
    return audio_array_to_mp3(audio, model.sample_rate, settings, speaking_rate=speaking_rate)


def strip_id3v2_tag(audio_bytes: bytes) -> bytes:
    if len(audio_bytes) < 10 or audio_bytes[:3] != b"ID3":
        return audio_bytes

    flags = audio_bytes[5]
    size = (
        (audio_bytes[6] & 0x7F) << 21
        | (audio_bytes[7] & 0x7F) << 14
        | (audio_bytes[8] & 0x7F) << 7
        | (audio_bytes[9] & 0x7F)
    )
    has_footer = bool(flags & 0x10)
    tag_length = 10 + size + (10 if has_footer else 0)
    return audio_bytes[tag_length:]


def synthesize_audiobook_mp3(
    text: str,
    voice_label: str,
    speaking_rate: float,
    settings: AppSettings,
    progress_callback: Callable[[str], None] | None = None,
    engine: str | None = None,
) -> tuple[bytes, int]:
    engine = (engine or settings.tts_engine or DEFAULT_TTS_ENGINE).strip().lower()
    if engine not in TTS_ENGINES:
        raise ValueError(f"TTS engine không hợp lệ: {engine}")

    if engine == TTS_ENGINE_VIENEU:
        if voice_label not in VIENEU_VOICE_OPTIONS:
            raise ValueError(f"Giọng VieNeu không hợp lệ: {voice_label}")
        selected_voice = VIENEU_VOICE_OPTIONS[voice_label]
        vieneu_style = selected_voice.style
    else:
        if voice_label not in VOICE_OPTIONS:
            raise ValueError(f"Voice Selection không hợp lệ: {voice_label}")
        if speaking_rate not in TTS_SPEED_OPTIONS.values():
            raise ValueError("Tốc độ đọc TTS không hợp lệ.")
        selected_voice = VOICE_OPTIONS[voice_label]
        vieneu_style = None

    chunks = split_text_for_tts(
        text,
        max_bytes=settings.tts_chunk_byte_limit,
        max_sentence_bytes=settings.tts_sentence_byte_limit,
    )
    if not chunks:
        raise ValueError("Không có text để tạo audio.")

    audio_parts: list[bytes | None] = [None] * len(chunks)

    def synthesize_chunk(index: int, chunk: str) -> tuple[int, bytes, bool]:
        cache_key = tts_cache_key(chunk, selected_voice, speaking_rate, engine=engine, style=vieneu_style)
        cached_audio = read_tts_cache(settings, cache_key)
        if cached_audio is not None:
            return index, strip_id3v2_tag(cached_audio), True

        if engine == TTS_ENGINE_VIENEU:
            audio_part = synthesize_with_vieneu(
                chunks=[chunk],
                voice_name=selected_voice.name,
                style=vieneu_style,
                settings=settings,
                speaking_rate=speaking_rate,
            )
        elif settings.tts_use_rest:
            audio_part = synthesize_with_gcloud_rest(
                chunks=[chunk],
                selected_voice=selected_voice,
                speaking_rate=speaking_rate,
                settings=settings,
            )
        else:
            try:
                audio_part = synthesize_with_google_client(
                    chunks=[chunk],
                    selected_voice=selected_voice,
                    speaking_rate=speaking_rate,
                    settings=settings,
                )
            except Exception as exc:
                if not is_user_project_denied_error(exc):
                    raise
                audio_part = synthesize_with_gcloud_rest(
                    chunks=[chunk],
                    selected_voice=selected_voice,
                    speaking_rate=speaking_rate,
                    settings=settings,
                )

        audio_part = strip_id3v2_tag(audio_part)
        write_tts_cache(settings, cache_key, audio_part)
        return index, audio_part, False

    # VieNeu chạy tuần tự trên một model instance (CPU-bound, không an toàn đa luồng).
    if engine == TTS_ENGINE_VIENEU:
        max_workers = 1
    else:
        max_workers = max(1, min(settings.tts_max_workers, len(chunks)))
    if progress_callback:
        progress_callback(f"TTS dùng {max_workers} worker cho {len(chunks)} đoạn")

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(synthesize_chunk, index, chunk): index
            for index, chunk in enumerate(chunks, start=1)
        }
        completed = 0
        for future in as_completed(futures):
            index, audio_part, from_cache = future.result()
            audio_parts[index - 1] = audio_part
            completed += 1
            if progress_callback:
                action = "Dùng cache" if from_cache else "Xong"
                progress_callback(f"{action} TTS đoạn {index}/{len(chunks)} ({completed}/{len(chunks)})")

    return b"".join(part or b"" for part in audio_parts), len(chunks)


def output_stem(filename: str) -> str:
    safe_name = sanitize_filename(filename)
    return Path(safe_name).stem or "audiobook"
