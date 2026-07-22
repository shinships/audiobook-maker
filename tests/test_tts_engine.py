import subprocess
import types

import numpy as np
import pytest

from ebook_maker import (
    DEFAULT_VIENEU_VOICE_LABEL,
    TTS_ENGINE_GOOGLE,
    TTS_ENGINE_VIENEU,
    VIENEU_VOICE_OPTIONS,
    VOICE_OPTIONS,
    AppSettings,
    audio_array_to_mp3,
    synthesize_audiobook_mp3,
    tts_cache_key,
)


def make_settings(tmp_path, **overrides):
    defaults = dict(
        project_id="test",
        location="global",
        bucket_name="bucket",
        tts_cache_dir=str(tmp_path / "tts-cache"),
    )
    defaults.update(overrides)
    return AppSettings(**defaults)


def test_tts_cache_key_google_backward_compatible():
    voice = VOICE_OPTIONS["Dễ thương"]

    # engine mặc định = google, và key phải trùng key cũ (không có tham số engine)
    # để không vô hiệu hoá cache MP3 Google đã có.
    assert tts_cache_key("Xin chào", voice, 1.1) == tts_cache_key(
        "Xin chào", voice, 1.1, engine=TTS_ENGINE_GOOGLE
    )
    assert tts_cache_key("Xin chào", voice, 1.1) != tts_cache_key(
        "Xin chào", voice, 1.1, engine=TTS_ENGINE_VIENEU, style="doc_truyen"
    )


def test_tts_cache_key_vieneu_style_and_voice_sensitivity():
    v1 = VIENEU_VOICE_OPTIONS["Ngọc Linh (kể chuyện)"]
    v2 = VIENEU_VOICE_OPTIONS["Thái Sơn (kể chuyện)"]

    base = tts_cache_key("Xin chào", v1, 1.1, engine=TTS_ENGINE_VIENEU, style="doc_truyen")

    assert tts_cache_key("Xin chào", v1, 1.1, engine=TTS_ENGINE_VIENEU, style="doc_truyen") == base
    # speaking_rate ẢNH HƯỞNG key VieNeu vì tốc độ áp qua ffmpeg atempo lên MP3 cuối.
    assert tts_cache_key("Xin chào", v1, 1.3, engine=TTS_ENGINE_VIENEU, style="doc_truyen") != base
    assert tts_cache_key("Xin chào", v1, 1.1, engine=TTS_ENGINE_VIENEU, style="tin_tuc") != base
    assert tts_cache_key("Xin chào", v2, 1.1, engine=TTS_ENGINE_VIENEU, style="doc_truyen") != base


def test_synthesize_audiobook_mp3_invalid_engine(tmp_path):
    settings = make_settings(tmp_path)
    with pytest.raises(ValueError):
        synthesize_audiobook_mp3("Xin chào", "Dễ thương", 1.1, settings, engine="khong-ton-tai")


def test_synthesize_audiobook_mp3_vieneu_invalid_voice(tmp_path):
    settings = make_settings(tmp_path)
    # Nhãn giọng Google không hợp lệ cho engine VieNeu.
    with pytest.raises(ValueError):
        synthesize_audiobook_mp3("Xin chào", "Dễ thương", 1.1, settings, engine=TTS_ENGINE_VIENEU)


def test_synthesize_audiobook_mp3_vieneu_dispatch_and_cache(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    calls = []

    def fake_vieneu(chunks, voice_name, style, settings, speaking_rate=1.0):
        calls.append(
            {
                "chunks": list(chunks),
                "voice_name": voice_name,
                "style": style,
                "speaking_rate": speaking_rate,
            }
        )
        return b"\xff\xfbFAKEMP3"

    monkeypatch.setattr("ebook_maker.synthesize_with_vieneu", fake_vieneu)

    audio, chunk_count = synthesize_audiobook_mp3(
        "Xin chào các bạn.", DEFAULT_VIENEU_VOICE_LABEL, 1.1, settings, engine=TTS_ENGINE_VIENEU
    )

    assert chunk_count >= 1
    assert audio  # có bytes
    voice = VIENEU_VOICE_OPTIONS[DEFAULT_VIENEU_VOICE_LABEL]
    assert calls[0]["voice_name"] == voice.name
    assert calls[0]["style"] == voice.style
    assert calls[0]["speaking_rate"] == 1.1  # tốc độ đọc được truyền xuống VieNeu

    # Lần 2 phải dùng cache -> không gọi backend thêm.
    calls_before = len(calls)
    synthesize_audiobook_mp3(
        "Xin chào các bạn.", DEFAULT_VIENEU_VOICE_LABEL, 1.1, settings, engine=TTS_ENGINE_VIENEU
    )
    assert len(calls) == calls_before


def test_audio_array_to_mp3_builds_ffmpeg_command(tmp_path, monkeypatch):
    settings = make_settings(tmp_path, vieneu_mp3_bitrate="96k", ffmpeg_path="ffmpeg")
    captured = {}

    def fake_run(cmd, input=None, capture_output=False):
        captured["cmd"] = cmd
        captured["input_len"] = len(input) if input else 0
        return types.SimpleNamespace(returncode=0, stdout=b"MP3BYTES", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)

    audio = np.zeros(1000, dtype=np.float32)
    result = audio_array_to_mp3(audio, 48000, settings)

    assert result == b"MP3BYTES"
    assert "libmp3lame" in captured["cmd"]
    assert "96k" in captured["cmd"]
    assert captured["cmd"][0] == "ffmpeg"
    assert captured["input_len"] > 0  # WAV đã được ghi vào buffer
    # Tốc độ mặc định 1.0 -> không thêm bộ lọc atempo.
    assert "-filter:a" not in captured["cmd"]


def test_audio_array_to_mp3_applies_atempo_when_rate_not_one(tmp_path, monkeypatch):
    settings = make_settings(tmp_path, ffmpeg_path="ffmpeg")
    captured = {}

    def fake_run(cmd, input=None, capture_output=False):
        captured["cmd"] = cmd
        return types.SimpleNamespace(returncode=0, stdout=b"MP3BYTES", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)

    audio_array_to_mp3(np.zeros(1000, dtype=np.float32), 48000, settings, speaking_rate=1.2)

    cmd = captured["cmd"]
    assert "-filter:a" in cmd
    assert cmd[cmd.index("-filter:a") + 1] == "atempo=1.2"
    # atempo phải nằm trước codec đầu ra.
    assert cmd.index("-filter:a") < cmd.index("libmp3lame")


def test_audio_array_to_mp3_raises_on_ffmpeg_error(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)

    def fake_run(cmd, input=None, capture_output=False):
        return types.SimpleNamespace(returncode=1, stdout=b"", stderr=b"boom")

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(RuntimeError):
        audio_array_to_mp3(np.zeros(100, dtype=np.float32), 48000, settings)
