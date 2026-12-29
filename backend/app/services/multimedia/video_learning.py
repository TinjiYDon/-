"""Local, single-worker video transcription. No sample data or remote ASR."""

import asyncio
from functools import lru_cache
import logging
import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock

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


def transcribe(path, name):
    try:
        import imageio_ffmpeg
        import av
    except ImportError as exc:
        raise VideoError("请在后端安装 requirements-video.txt 后重试。") from exc
    with SERIAL, TemporaryDirectory() as tmp:
        wav = str(Path(tmp) / "speech.wav")
        with av.open(str(path), format="mov", options={"protocol_whitelist": "file"}) as container:
            if not container.streams.video or not container.streams.audio:
                raise VideoError("请上传同时包含画面和声音的 MP4 文件。")
            if not container.duration or not 0 < container.duration <= 3 * 3600 * av.time_base:
                raise VideoError("无法读取视频时长或视频超过 3 小时。")
            duration = container.duration / av.time_base
        # Preserve the media clock, including a delayed start of the audio track.
        args = [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-nostdin",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-vn",
            "-af",
            "aresample=async=1:first_pts=0",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-t",
            str(duration),
            wav,
        ]
        subprocess.run(
            args, check=True, timeout=600, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        try:
            model = load_model(name)
        except Exception as exc:
            raise VideoError("无法加载语音模型。请检查模型目录或网络后重试。") from exc
        segments, _ = model.transcribe(
            wav,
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
