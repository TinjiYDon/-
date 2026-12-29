"""Local, single-worker video transcription. No sample data or remote ASR."""

import asyncio
from functools import lru_cache
import logging
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic
import wave

from app.db import session_scope
from app.models.video import LessonVideo

ROOT = Path(__file__).resolve().parents[3] / "storage"
VIDEOS = ROOT / "videos"
SERIAL = Lock()
logger = logging.getLogger(__name__)


class VideoError(Exception):
    pass


def model_name():
    return os.getenv("VIDEO_WHISPER_MODEL") or (
        "asr-base" if (ROOT / "asr-base/model.bin").is_file() else "base"
    )


@lru_cache(maxsize=1)
def load_model(name):
    from faster_whisper import WhisperModel

    path = ROOT / name
    return WhisperModel(str(path) if path.is_dir() else name, device="cpu", compute_type="int8")


def extract_speech(path, wav_path):
    try:
        import av
    except ImportError as exc:
        raise VideoError("请在后端安装 requirements-video.txt 后重试。") from exc
    # Decode only the uploaded file and disable external MP4 data references.
    options = {"enable_drefs": "0", "protocol_whitelist": "file"}
    with path.open("rb") as source, av.open(source, format="mov", options=options) as container:
        if not container.streams.video or not container.streams.audio:
            raise VideoError("请上传同时包含画面和声音的 MP4 文件。")
        if not container.duration or not 0 < container.duration <= 3 * 3600 * av.time_base:
            raise VideoError("无法读取视频时长或视频超过 3 小时。")
        duration = container.duration / av.time_base
        origin = (container.start_time or 0) / av.time_base
        rate = 16000
        resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
        deadline = monotonic() + 600
        with wave.open(str(wav_path), "wb") as audio:
            audio.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            for frame in container.decode(audio=0):
                if monotonic() >= deadline:
                    raise VideoError("提取音轨超时，请缩短视频后重试。")
                for pcm in resampler.resample(frame):
                    write_timed_audio(audio, pcm, origin, round(duration * rate))
            for pcm in resampler.resample(None):
                write_timed_audio(audio, pcm, origin, round(duration * rate))
            if not audio.getnframes():
                raise VideoError("没有可解码的音轨。")
    return duration


def write_timed_audio(audio, frame, origin, limit):
    """Match PCM positions to the video clock, filling gaps and trimming overlaps."""
    cursor = audio.getnframes()
    start = round((frame.time - origin) * frame.sample_rate) if frame.time is not None else cursor
    end = min(limit, start + frame.samples)
    if end <= max(cursor, start):
        return
    silence = bytes(32_000)
    while cursor < start:
        samples = min(start - cursor, len(silence) // 2)
        audio.writeframesraw(silence[: samples * 2])
        cursor += samples
    audio.writeframesraw(bytes(frame.planes[0])[(cursor - start) * 2 : (end - start) * 2])


def transcribe(path, name):
    with SERIAL, TemporaryDirectory() as tmp:
        wav = Path(tmp) / "speech.wav"
        duration = extract_speech(path, wav)
        try:
            model = load_model(name)
        except Exception as exc:
            raise VideoError("无法加载语音模型。请检查模型目录或网络后重试。") from exc
        segments, _ = model.transcribe(
            str(wav),
            language="zh",
            vad_filter=True,
            beam_size=3,
            word_timestamps=True,
            condition_on_previous_text=False,
        )
        cues = []
        for s in segments:
            words = s.words or []
            start = s.start
            text = ""
            for i, w in enumerate(words):
                if not text:
                    start = w.start
                text += w.word
                if (
                    i == len(words) - 1
                    or len(text) >= 32
                    or w.end - start >= 7
                    or text.endswith(("。", "！", "？", "，", ",", "?", "!"))
                    and len(text) >= 7
                ):
                    add_cue(cues, start, w.end, text, duration)
                    text = ""
            if not words:
                add_cue(cues, s.start, s.end, s.text, duration)
        if not cues:
            raise VideoError("没有识别到有效中文语音，请检查视频音轨。")
        return cues


def add_cue(cues, start, end, text, duration):
    start, end = round(start, 3), round(min(duration, end), 3)
    if text.strip() and math.isfinite(start) and math.isfinite(end) and 0 <= start < end:
        cues.append(dict(start=start, end=end, text=text.strip()))


async def process(video_id):
    async with session_scope() as db:
        video = await db.get(LessonVideo, video_id)
        name = video.model
    try:
        cues = await asyncio.to_thread(transcribe, VIDEOS / f"{video_id}.mp4", name)
        error = None
    except VideoError as exc:
        cues, error = [], str(exc)
    except Exception:
        logger.exception("Video transcription failed for %s", video_id)
        cues, error = [], "转写失败，请检查 MP4 是否可解码及本地语音依赖。"
    async with session_scope() as db:
        video = await db.get(LessonVideo, video_id)
        video.status = "failed" if error else "ready"
        video.error = error
        video.cues = cues
