from __future__ import annotations

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

import streamlit as st

from ebook_maker import (
    DEFAULT_TRANSLATION_STYLE,
    DEFAULT_TTS_ENGINE,
    DEFAULT_TTS_SPEED_LABEL,
    DEFAULT_VIENEU_VOICE_LABEL,
    DEFAULT_VOICE_LABEL,
    STYLE_GUIDES,
    TTS_ENGINE_GOOGLE,
    TTS_ENGINE_VIENEU,
    TTS_SPEED_OPTIONS,
    VIENEU_VOICE_OPTIONS,
    VOICE_OPTIONS,
    build_chapter_insights_archive,
    generate_chapter_insights,
    generate_insights_document,
    load_settings,
    missing_settings,
    output_stem,
    process_ebook_translation,
    synthesize_audiobook_mp3,
)


def friendly_error_message(exc: Exception) -> str:
    message = str(exc)
    if "serviceusage.services.use" in message or "USER_PROJECT_DENIED" in message:
        return (
            "Google Cloud đang thiếu quyền Service Usage Consumer cho account ADC. "
            "Hãy cấp role roles/serviceusage.serviceUsageConsumer trên project rồi thử lại."
        )
    if "SERVICE_DISABLED" in message or "has not been used" in message:
        return "Google Cloud API liên quan chưa bật hoặc vừa bật xong chưa propagate. Đợi vài phút rồi thử lại."
    return message


st.set_page_config(page_title="Ebook Maker", layout="wide")

st.title("PDF sang audiobook tiếng Việt")

settings = load_settings()
missing = missing_settings(settings)

with st.sidebar:
    st.header("Google Cloud")
    if missing:
        st.error("Thiếu: " + ", ".join(missing))
    else:
        st.success("Cấu hình ổn áp")

    st.caption(f"Project: {settings.project_id or 'chưa có'}")
    st.caption(f"Location: {settings.location or 'chưa có'}")
    st.caption(f"Bucket: {settings.bucket_name or 'chưa có'}")
    st.caption(f"Gemini: {settings.gemini_model}")

left, right = st.columns([0.92, 1.08], gap="large")

with left:
    uploaded_file = st.file_uploader("PDF hoặc EPUB", type=["pdf", "epub"])
    translation_style = st.selectbox(
        "Translation Style",
        options=list(STYLE_GUIDES.keys()),
        index=list(STYLE_GUIDES.keys()).index(DEFAULT_TRANSLATION_STYLE),
    )
    tts_engine_label = st.selectbox(
        "TTS Engine",
        options=["Google Cloud", "VieNeu (local, offline)"],
        index=0 if DEFAULT_TTS_ENGINE == TTS_ENGINE_GOOGLE else 1,
    )
    tts_engine = TTS_ENGINE_VIENEU if tts_engine_label.startswith("VieNeu") else TTS_ENGINE_GOOGLE

    if tts_engine == TTS_ENGINE_VIENEU:
        voice_selection = st.selectbox(
            "Voice Selection",
            options=list(VIENEU_VOICE_OPTIONS.keys()),
            index=list(VIENEU_VOICE_OPTIONS.keys()).index(DEFAULT_VIENEU_VOICE_LABEL),
            format_func=lambda label: f"{label} · {VIENEU_VOICE_OPTIONS[label].description}",
        )
        st.caption("VieNeu chạy local trên CPU — chậm hơn Google nhiều, phù hợp bản tóm tắt ngắn. Tốc độ đọc không áp dụng.")
        tts_speed_label = DEFAULT_TTS_SPEED_LABEL
    else:
        voice_selection = st.selectbox(
            "Voice Selection",
            options=list(VOICE_OPTIONS.keys()),
            index=list(VOICE_OPTIONS.keys()).index(DEFAULT_VOICE_LABEL),
            format_func=lambda label: (
                f"{label} · {VOICE_OPTIONS[label].description} · {VOICE_OPTIONS[label].name}"
            ),
        )
        tts_speed_label = st.selectbox(
            "TTS Speed",
            options=list(TTS_SPEED_OPTIONS.keys()),
            index=list(TTS_SPEED_OPTIONS.keys()).index(DEFAULT_TTS_SPEED_LABEL),
        )
    make_full_audiobook = st.checkbox("Audiobook đầy đủ", value=True)
    make_insights = st.checkbox("Tạo Key Insights & Tóm tắt", value=False)
    make_chapter_insights = st.checkbox(
        "Key Insights & Tóm tắt theo chương (MP3 riêng từng chương)", value=False
    )
    chapter_insights_narrative = True
    if make_chapter_insights:
        chapter_format_label = st.selectbox(
            "Kiểu tóm tắt theo chương",
            options=[
                "Liền mạch (kiểu Blinkist)",
                "Cấu trúc (Tóm tắt + Ý chính)",
            ],
        )
        chapter_insights_narrative = chapter_format_label.startswith("Liền mạch")
    run_button = st.button(
        "Bắt đầu xử lý",
        type="primary",
        use_container_width=True,
        disabled=uploaded_file is None
        or bool(missing)
        or not (make_full_audiobook or make_insights or make_chapter_insights),
    )

with right:
    if "translation" not in st.session_state:
        st.info("Upload PDF/EPUB rồi bấm chạy là có bản dịch + MP3.")

if run_button and uploaded_file is not None:
    file_bytes = uploaded_file.getvalue()
    stem = output_stem(uploaded_file.name)

    try:
        with st.status("Đang xử lý ebook...", expanded=True) as status:
            st.write("Đang chia ebook thành chunk")

            translation_result = process_ebook_translation(
                file_bytes=file_bytes,
                filename=uploaded_file.name,
                style=translation_style,
                settings=settings,
                progress_callback=st.write,
            )

            if make_full_audiobook:
                st.write("Đang tạo audiobook bằng Google Cloud TTS")
                audio_bytes, chunk_count = synthesize_audiobook_mp3(
                    text=translation_result.translated_text,
                    voice_label=voice_selection,
                    speaking_rate=TTS_SPEED_OPTIONS[tts_speed_label],
                    settings=settings,
                    progress_callback=st.write,
                    engine=tts_engine,
                )
                st.session_state.audio_bytes = audio_bytes
                st.session_state.tts_chunk_count = chunk_count
            else:
                st.session_state.pop("audio_bytes", None)
                st.session_state.pop("tts_chunk_count", None)

            if make_insights:
                st.write("Đang tạo Key Insights & Tóm tắt")
                insights_text = generate_insights_document(
                    translated_text=translation_result.translated_text,
                    style=translation_style,
                    settings=settings,
                    source_label=uploaded_file.name,
                    progress_callback=st.write,
                )
                st.write("Đang tạo MP3 cho Key Insights & Tóm tắt")
                insights_audio_bytes, insights_chunk_count = synthesize_audiobook_mp3(
                    text=insights_text,
                    voice_label=voice_selection,
                    speaking_rate=TTS_SPEED_OPTIONS[tts_speed_label],
                    settings=settings,
                    progress_callback=st.write,
                    engine=tts_engine,
                )
                st.session_state.insights_text = insights_text
                st.session_state.insights_audio_bytes = insights_audio_bytes
                st.session_state.insights_tts_chunk_count = insights_chunk_count
            else:
                st.session_state.pop("insights_text", None)
                st.session_state.pop("insights_audio_bytes", None)
                st.session_state.pop("insights_tts_chunk_count", None)

            if make_chapter_insights:
                st.write("Đang tạo Key Insights & Tóm tắt theo chương")
                chapters = generate_chapter_insights(
                    translated_text=translation_result.translated_text,
                    style=translation_style,
                    settings=settings,
                    source_label=uploaded_file.name,
                    progress_callback=st.write,
                    narrative=chapter_insights_narrative,
                )
                chapter_results = []
                for index, chapter in enumerate(chapters, start=1):
                    st.write(f"Đang tạo MP3 chương {index}/{len(chapters)}: {chapter.title}")
                    chapter_audio, chapter_chunks = synthesize_audiobook_mp3(
                        text=chapter.text,
                        voice_label=voice_selection,
                        speaking_rate=TTS_SPEED_OPTIONS[tts_speed_label],
                        settings=settings,
                        progress_callback=st.write,
                        engine=tts_engine,
                    )
                    chapter_results.append(
                        {
                            "title": chapter.title,
                            "slug": chapter.slug,
                            "text": chapter.text,
                            "audio_bytes": chapter_audio,
                            "tts_chunk_count": chapter_chunks,
                        }
                    )
                st.session_state.chapter_insights = chapter_results
                st.session_state.chapter_insights_zip = build_chapter_insights_archive(
                    [
                        (item["slug"], item["text"], item["audio_bytes"])
                        for item in chapter_results
                    ]
                )
            else:
                st.session_state.pop("chapter_insights", None)
                st.session_state.pop("chapter_insights_zip", None)

            st.session_state.translation = translation_result.translated_text
            st.session_state.translation_chunk_count = translation_result.chunk_count
            st.session_state.source_type = translation_result.source_type
            st.session_state.output_stem = stem
            st.session_state.voice_selection = voice_selection
            st.session_state.tts_speed_label = tts_speed_label
            st.session_state.translation_style = translation_style
            status.update(label="Xong rồi, ngon!", state="complete", expanded=False)
    except Exception as exc:
        st.error(friendly_error_message(exc))

if "translation" in st.session_state:
    st.divider()
    preview_col, audio_col = st.columns([1.12, 0.88], gap="large")

    with preview_col:
        st.subheader("Bản dịch")
        st.text_area(
            "Preview",
            value=st.session_state.translation,
            height=460,
            label_visibility="collapsed",
        )
        st.download_button(
            "Tải TXT",
            data=st.session_state.translation.encode("utf-8"),
            file_name=f"{st.session_state.output_stem}.vi.txt",
            mime="text/plain",
            use_container_width=True,
        )

    with audio_col:
        st.subheader("Audiobook")
        if "audio_bytes" in st.session_state:
            st.audio(st.session_state.audio_bytes, format="audio/mp3")
            source_type = st.session_state.get("source_type", "PDF")
            translation_chunk_count = st.session_state.get("translation_chunk_count", 1)
            tts_chunk_count = st.session_state.get("tts_chunk_count", st.session_state.get("chunk_count", 0))
            st.caption(
                f"{st.session_state.translation_style} · "
                f"{source_type} · "
                f"{st.session_state.voice_selection} · "
                f"{st.session_state.tts_speed_label} · "
                f"{translation_chunk_count} chunk dịch · "
                f"{tts_chunk_count} đoạn TTS"
            )
            st.download_button(
                "Tải MP3",
                data=st.session_state.audio_bytes,
                file_name=f"{st.session_state.output_stem}.vi.mp3",
                mime="audio/mpeg",
                use_container_width=True,
            )
        else:
            st.caption("Chưa tạo audiobook đầy đủ cho lần chạy này.")

if "insights_text" in st.session_state:
    st.divider()
    st.subheader("Key Insights & Tóm tắt")
    insights_text_col, insights_audio_col = st.columns([1.12, 0.88], gap="large")

    with insights_text_col:
        st.text_area(
            "Insights preview",
            value=st.session_state.insights_text,
            height=320,
            label_visibility="collapsed",
        )
        st.download_button(
            "Tải TXT Insights",
            data=st.session_state.insights_text.encode("utf-8"),
            file_name=f"{st.session_state.output_stem}.insights.vi.txt",
            mime="text/plain",
            use_container_width=True,
        )

    with insights_audio_col:
        st.audio(st.session_state.insights_audio_bytes, format="audio/mp3")
        st.caption(
            f"{st.session_state.voice_selection} · "
            f"{st.session_state.tts_speed_label} · "
            f"{st.session_state.insights_tts_chunk_count} đoạn TTS"
        )
        st.download_button(
            "Tải MP3 Insights",
            data=st.session_state.insights_audio_bytes,
            file_name=f"{st.session_state.output_stem}.insights.vi.mp3",
            mime="audio/mpeg",
            use_container_width=True,
        )

if "chapter_insights" in st.session_state:
    st.divider()
    st.subheader("Key Insights & Tóm tắt theo chương")
    st.download_button(
        "Tải ZIP tất cả chương (TXT + MP3)",
        data=st.session_state.chapter_insights_zip,
        file_name=f"{st.session_state.output_stem}.chapters.vi.zip",
        mime="application/zip",
        use_container_width=True,
    )
    for index, chapter in enumerate(st.session_state.chapter_insights, start=1):
        with st.expander(f"{index}. {chapter['title']} · {chapter['tts_chunk_count']} đoạn TTS"):
            st.text_area(
                "Nội dung chương",
                value=chapter["text"],
                height=220,
                label_visibility="collapsed",
                key=f"chapter_text_{chapter['slug']}",
            )
            st.audio(chapter["audio_bytes"], format="audio/mp3")
            st.download_button(
                "Tải MP3 chương này",
                data=chapter["audio_bytes"],
                file_name=f"{st.session_state.output_stem}.{chapter['slug']}.vi.mp3",
                mime="audio/mpeg",
                use_container_width=True,
                key=f"chapter_mp3_{chapter['slug']}",
            )
