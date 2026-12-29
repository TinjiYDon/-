"""Bind server-owned, timed subtitles to ordinary consultation tasks."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from uuid import uuid4

from app.schemas.consultation.contracts import ModelResponse
from app.schemas.consultation.phase2 import Constraints
from .binding import scenario_context

TOPIC = "视频片段"


@dataclass
class VideoLesson:
    materials: list[dict]
    clock: datetime
    constraints: Constraints


def timestamp(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes:02}:{seconds:02}"


def snapshot(video, first, last):
    rows = video.cues[first : last + 1]
    materials = []
    for i, cue in enumerate(rows, first):
        span = f"{timestamp(cue['start'])}–{timestamp(cue['end'])}"
        materials.append(
            dict(
                id=f"video_{video.id}_{i + 1}",
                page=i + 1,
                topic=TOPIC,
                text=cue["text"],
                source=f"{video.name} · {span}",
            )
        )
    return dict(
        video_id=video.id,
        name=video.name,
        first=first,
        last=last,
        clock=datetime.now(timezone.utc).isoformat(),
        materials=materials,
    )


def bind_video(data, model):
    case = VideoLesson(
        data["materials"],
        datetime.fromisoformat(data["clock"]),
        Constraints(scope=[TOPIC], available_minutes=60),
    )
    return case, scenario_context(model or SubtitlePractice(case.materials), case)


class SubtitlePractice:
    """Offline recall drill from real words. No LLM, no synthetic chapter content."""

    local_only = True

    def __init__(self, materials):
        self.lines = [m["text"] for m in materials]
        self.lines.sort(key=len, reverse=True)

    async def generate(self, request):
        fields = json.loads(request.prompt.splitlines()[-1])
        text = self.lines[0][:100]
        if request.role == "knowledge":
            output = dict(
                concepts=[dict(name=TOPIC, definition=text, quote=text, prerequisites=[])], inferences=[]
            )
        elif request.role == "author":
            second = fields.get("stage") == "verified"
            line = text[:45] if not second else text[-45:]
            cut = max(1, len(line) // 2)
            left, right = line[:cut], line[cut:]
            options = {"A": left + right, "B": right + left}
            if options["A"] == options["B"] or options["B"] in text:
                options["B"] = "这段视频没有任何字幕。"
            if second:
                options = {"A": options["B"], "B": options["A"]}
            answer = "B" if second else "A"
            output = dict(
                stem="哪一项与选中字幕的原文顺序一致？",
                options=options,
                answer=answer,
                explanations={k: text for k in options},
                rubric="选择字幕原句得 1 分，否则得 0 分",
            )
        elif request.role == "inspector":
            options = fields["options"] if "blind" not in fields else fields["question"]["options"]
            choices = [k for k, v in options.items() if any(v in line for line in self.lines)]
            output = (
                dict(choices=choices, reason="按字幕逐字比对", quote=text, uncertain=False)
                if "blind" in fields
                else dict(choices=choices, reasoning="本地规则比对选项与字幕")
            )
        elif request.role == "grader":
            correct = fields["answer"].strip().upper() == fields["question"]["answer"]
            output = dict(
                marks=[dict(criterion="原句", earned=int(correct), maximum=1, reason=text)],
                feedback=text,
                error_type="none" if correct else "other",
            )
        elif request.role == "verifier":
            found = any(fields["claim"] in line for line in self.lines)
            output = dict(
                relation="support" if found else "insufficient",
                quote=fields["claim"] if found else "",
                reason="字幕原文匹配" if found else "未找到连续原文",
            )
        else:
            raise ValueError("Unknown video practice task")
        return ModelResponse(usage_id="demo_" + uuid4().hex, output=output)
