"""The bounded PCM format accepted from Jarvis's signed speech worker."""

from __future__ import annotations

import struct

from jarvis_core.media_documents import MediaError

SPEECH_COMMAND = "speech.synthesize"
SPEECH_SCHEMA = "jarvis.speech.v1"
SPEECH_SECONDS = 45
SPEECH_MAX_BYTES = 2 * 1024 * 1024
SPEECH_CHUNK_BYTES = 64 * 1024
_WAV = struct.Struct("<4sI4s4sIHHIIHH4sI")


def speech_wav(payload):
    if type(payload) is not bytes or not _WAV.size < len(payload) <= SPEECH_MAX_BYTES:
        raise MediaError("tts_wav_invalid")
    (riff, riff_size, wave, fmt, fmt_size, encoding, channels, rate, byte_rate,
     block_align, bits, data, data_size) = _WAV.unpack_from(payload)
    if (riff != b"RIFF" or riff_size != len(payload) - 8 or wave != b"WAVE"
            or fmt != b"fmt " or fmt_size != 16 or encoding != 1 or channels != 1
            or not 8000 <= rate <= 48000 or byte_rate != rate * 2
            or block_align != 2 or bits != 16 or data != b"data"
            or data_size != len(payload) - _WAV.size or data_size % 2):
        raise MediaError("tts_wav_invalid")
    frames = data_size // 2
    if frames > rate * SPEECH_SECONDS:
        raise MediaError("tts_audio_limit")
    return rate, frames
