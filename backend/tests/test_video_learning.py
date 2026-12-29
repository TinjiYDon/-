"""Private, timed video -> education roles. No network, model or GPU required."""

import json
from fractions import Fraction
import os
from pathlib import Path
import wave

import pytest

from app.core.config import settings
from app.services.multimedia import video_learning as media
from app.services.consultation.runtime.testing import FakeModelClient

HEADER = b"\x00\x00\x00\x18ftypisom" + bytes(24)
CUES = [
    dict(start=0.0, end=2.5, text="开场白不会进入选中的教学内容。"),
    dict(start=3.2, end=8.5, text="普通队列遵循先进先出的原则。"),
]


@pytest.fixture
def library(client, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "consultation_mode", "demo")
    monkeypatch.setattr(media, "VIDEOS", tmp_path)
    course = client.post("/api/v1/courses", json={"title": "课堂"}).json()["id"]
    return "/api/v1/courses/" + course + "/videos"


def send(client, library, content=HEADER, name="lesson.mp4"):
    return client.post(library, files={"file": (name, content, "video/mp4")})


@pytest.fixture
def lesson(client, library, monkeypatch):
    monkeypatch.setattr(media, "transcribe", lambda path, name: CUES)
    response = send(client, library, name="../视频.mp4")
    assert response.status_code == 202 and response.json()["name"] == "视频.mp4"
    return library + "/" + response.json()["id"]


def test_library(client, library, lesson):
    assert client.get(lesson).json()["cues"] == CUES
    (video,) = client.get(library).json()
    assert video["status"] == "ready" and "cues" not in video
    response = client.get(lesson + "/file", headers={"Range": "bytes=4-7"})
    assert response.status_code == 206 and response.content == b"ftyp"
    assert client.post(lesson + "/retry").status_code == 409
    assert client.get("/api/v1/courses/missing/videos/" + video["id"]).status_code == 404
    token = client.post("/api/v1/auth/login", json={"code": "dev-another-video-user"}).json()[
        "access_token"
    ]
    client.headers["Authorization"] = "Bearer " + token
    assert client.get(library).json() == []
    assert client.get(lesson + "/file").status_code == 404
    assert client.get(lesson).status_code == 404
    assert client.post(lesson + "/consultations", json={"first": 0, "last": 1}).status_code == 404
    client.headers.clear()
    assert client.get(lesson + "/file").status_code == 401


def test_invalid(client, library, monkeypatch):
    assert send(client, library, name="lesson.doc").status_code == 422
    assert send(client, library, content=b"text").status_code == 422
    assert send(client, library, content=b"").status_code == 422
    monkeypatch.setattr(settings, "upload_max_bytes", 16)
    assert send(client, library).status_code == 413
    assert not list(media.VIDEOS.iterdir())
    assert client.get(library).json() == []


def test_failure_retry(client, library, monkeypatch):
    def fail(*args):
        raise media.VideoError("无法加载语音模型")

    monkeypatch.setattr(media, "transcribe", fail)
    url = library + "/" + send(client, library).json()["id"]
    data = client.get(url).json()
    assert data["status"] == "failed" and not data["cues"] and data["error"] == "无法加载语音模型"
    assert client.post(url + "/consultations", json=dict(first=0, last=1)).status_code == 409
    monkeypatch.setattr(media, "transcribe", lambda *_: CUES)
    assert client.post(url + "/retry").status_code == 202
    assert client.get(url).json()["cues"] == CUES


@pytest.mark.parametrize("a,b", [(-1, 0), (1, 0), (0, 2), (0, 24)])
def test_selection(client, lesson, a, b):
    assert client.post(lesson + "/consultations", json=dict(first=a, last=b)).status_code == 422


def study(client, lesson, first, last, strategy):
    response = client.post(
        lesson + "/consultations", json=dict(first=first, last=last, strategy=strategy)
    )
    assert response.status_code == 201, response.text
    created = response.json()
    path = "/api/v1/consultations/" + created["session_id"]

    def act(kind, request_id, **body):
        res = client.post(path + "/events", json=dict(kind=kind, request_id=request_id, **body))
        assert res.status_code == 202, res.text
        return client.get(path + "/events").json()

    log = act("resume", "begin")
    question = log[-1]["payload"]
    assert question.get("verdict") == "approve", log
    log = act("answer", "answer1", payload=question["artifact"], content="B")
    if log[-1]["payload"].get("verdict") == "approve":
        log = act("answer", "answer2", payload=log[-1]["payload"]["artifact"], content="B")
    summary = client.get(path + "/summary").json()
    assert summary["status"] == "completed", summary
    assert summary["usage"]["calls"] == 0
    assert any(
        r.startswith("video_") and r.endswith(".p" + str(first + 1)) for r in summary["evidence_refs"]
    )
    return created, log


@pytest.mark.parametrize("strategy", ["dynamic", "round_robin"])
def test_video_group(client, lesson, strategy):
    created, log = study(client, lesson, 1, 1, strategy)
    assert "开场白" not in str(created) + str(log)
    assert "普通队列" in str(log)
    assert {e["author"] for e in log if e["kind"] == "receipt"} == {
        "inspector",
        "grader",
        "author",
        "knowledge",
        "verifier",
    }


def test_model_receives_only_selected_text(client, lesson, monkeypatch):
    from app.api.v1.endpoints import consultations
    from app.schemas.consultation.contracts import ModelResponse

    model = FakeModelClient(
        [
            ModelResponse(
                usage_id="map01",
                output=dict(
                    concepts=[
                        dict(name="队列", definition="先进先出", prerequisites=[], quote="先进先出")
                    ],
                    inferences=[],
                ),
            )
        ]
    )
    monkeypatch.setattr(consultations, "configured_model", lambda: model)
    data = client.post(lesson + "/consultations", json=dict(first=1, last=1)).json()
    url = "/api/v1/consultations/" + data["session_id"] + "/events"
    client.post(url, json=dict(kind="resume", request_id="start"))
    fields = json.loads(model.requests[0].prompt.splitlines()[-1])
    assert fields["materials"] == data["initial_state"]["video"]["materials"]
    assert fields["materials"][0]["text"] == CUES[1]["text"]
    assert "开场白" not in str(model.requests)


def test_pcm_matches_video_clock(tmp_path):
    av = pytest.importorskip("av")
    wav = str(tmp_path / "timed.wav")
    rate = 16000
    with wave.open(wav, "wb") as audio:
        audio.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        for position, sample in ((3, b"\x01\x00"), (4, b"\x02\x00"), (8, b"\x03\x00")):
            frame = av.AudioFrame(format="s16", layout="mono", samples=2)
            frame.sample_rate = rate
            frame.time_base = Fraction(1, rate)
            frame.pts = rate + position
            frame.planes[0].update(sample * 2)
            media.write_timed_audio(audio, frame, origin=1, limit=9)
    with wave.open(wav, "rb") as audio:
        assert audio.readframes(20) == bytes.fromhex("0000 0000 0000 0100 0100 0200 0000 0000 0300")


@pytest.mark.skipif(not os.getenv("VIDEO_TEST_MP4"), reason="supply a short spoken Chinese MP4")
def test_real_speech(client, library):
    response = send(client, library, Path(os.environ["VIDEO_TEST_MP4"]).read_bytes())
    url = library + "/" + response.json()["id"]
    data = client.get(url).json()
    assert data["status"] == "ready", data
    assert all(0 <= c["start"] < c["end"] and c["text"] for c in data["cues"])
    study(client, url, 0, min(5, len(data["cues"]) - 1), "dynamic")
