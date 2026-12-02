"""語音合成：預設用 Windows 內建語音（優先曉涵 Yating，其次 Hanhan）；.env 有 Azure 金鑰就改用 Azure。

合成後一律經過 audio.postprocess（聽力補償 EQ＋響度正規化）。
"""
import asyncio
import logging
import os
import threading
from xml.sax.saxutils import escape

import numpy as np

from . import audio

log = logging.getLogger(__name__)
RATE = 0.85  # 語速放慢
_lock = threading.Lock()
_voice_name = None


async def _winrt_synth(text):
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    from winrt.windows.storage.streams import DataReader
    synth = SpeechSynthesizer()
    voices = [v for v in SpeechSynthesizer.all_voices if v.language.lower() == "zh-tw"]
    voice = next((v for v in voices if "Yating" in v.display_name), None) or (voices[0] if voices else None)
    if voice is not None:
        synth.voice = voice
    synth.options.speaking_rate = RATE
    stream = await synth.synthesize_text_to_stream_async(text)
    size = stream.size
    reader = DataReader(stream.get_input_stream_at(0))
    await reader.load_async(size)
    buf = bytearray(size)
    reader.read_bytes(buf)
    return bytes(buf), (voice.display_name if voice else "default")


def _azure(text, key, region):
    import requests
    ssml = ("<speak version='1.0' xml:lang='zh-TW'><voice name='zh-TW-HsiaoChenNeural'>"
            f"<prosody rate='-15%'>{escape(text)}</prosody></voice></speak>")
    r = requests.post(f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1", data=ssml.encode("utf-8"),
                      headers={"Ocp-Apim-Subscription-Key": key, "Content-Type": "application/ssml+xml",
                               "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm"}, timeout=20)
    r.raise_for_status()
    return r.content


def synth_raw(text):
    """回傳未處理的 (float32, 取樣率)。"""
    global _voice_name
    key, region = os.environ.get("AZURE_SPEECH_KEY"), os.environ.get("AZURE_SPEECH_REGION")
    if key and region:
        try:
            return audio.read_wav_bytes(_azure(text, key, region))
        except Exception as e:  # 網路或金鑰問題就退回 Windows 語音
            log.warning("Azure 語音合成失敗，改用 Windows 語音：%s", e)
    with _lock:
        data, _voice_name = asyncio.run(_winrt_synth(text))
    return audio.read_wav_bytes(data)


def synth(text, eq=True):
    """回傳處理過的 WAV bytes。"""
    x, sr = synth_raw(text)
    return audio.wav_bytes(audio.postprocess(x, sr, eq=eq), sr)


def voice_name():
    return _voice_name
