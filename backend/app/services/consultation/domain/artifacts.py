"""Resolve private artifacts by authenticated scope, never by browser supplied ownership."""
import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consultation_learning import ExpertRun
from app.models.consultation_session import ConsultationSessionRow, ConsultationEventRow
from app.schemas.consultation.domain.experts import Material, Question
from app.schemas.consultation.phase2 import Artifact, ImportRef
from app.schemas.consultation.phase2_http import Trace
from .cases import CASES
from .progress import history


def samples():
    data = json.loads((CASES.parent / "c1" / "course_samples.json").read_text("utf8"))
    case = json.loads((CASES.parent / "c1" / "case.json").read_text("utf8"))
    data.insert(0, dict(course="概率论与数理统计", label="p 值（C1 合成材料）",
                        material=case["materials"][0], question=case["artifacts"][0]["data"]))
    for sample in data:
        Material.model_validate(sample["material"])
        Question.model_validate(sample["question"])
    return data


async def read_artifact(*, user_id: str, course_id: str, ref: ImportRef,
                        db: AsyncSession) -> Artifact:
    row = await db.get(ExpertRun, ref.run_id)
    if row and row.user_id == user_id and row.course_id == course_id:
        for item in row.response["artifacts"]:
            if item["artifact_id"] == ref.artifact_id and item["version"] == ref.version:
                if item["data"].get("status") == "rejected":
                    break
                newer = await db.scalars(select(ExpertRun).where(
                    ExpertRun.user_id == user_id, ExpertRun.course_id == course_id,
                    ExpertRun.run_id != row.run_id))
                for other in newer:
                    for obj in other.response["artifacts"]:
                        if obj["artifact_id"] == ref.artifact_id and (
                                obj["version"] > ref.version or
                                (obj["version"] == ref.version and obj["data"].get("status") == "rejected")):
                            raise LookupError("Unavailable artifact")
                return Artifact.model_validate(item)
    raise LookupError("Unavailable artifact")


async def trace(db, sid, uid, record_id):
    session = await db.get(ConsultationSessionRow, sid)
    if not session or session.user_id != uid:
        raise LookupError
    rows = await history(db, sid)
    events = list(await db.scalars(select(ConsultationEventRow).where(
        ConsultationEventRow.session_id == sid).order_by(ConsultationEventRow.seq)))
    for row in reversed(rows):
        receipt, entry = row.result["receipt"], row.result["entry"]
        event_refs = [f"event:{e.seq}" for e in events if (e.payload or {}).get("task_id") == row.task_id]
        if record_id not in [row.task_id, *receipt["claim_refs"], *event_refs]:
            continue
        target = entry["artifact"]["artifact_id"]
        versions = {}
        answered = False
        for r in rows:
            item = r.result["entry"]
            if item["artifact"]["artifact_id"] == target:
                versions[item["artifact"]["version"]] = item["artifact"]
                if item["action"] == "grade" and (
                    item["artifact"] == entry["artifact"] or
                    (entry["verdict"] == "reject" and
                     item["artifact"]["version"] > entry["artifact"]["version"])):
                    answered = True
        private = entry["action"] in ("draft", "revise", "inspect") and not answered
        negative = entry["verdict"] in ("reject", "conflict")
        detail = receipt["payload"]["details"]
        claim = detail.get("feedback") or detail.get("claim") or receipt["message"]
        refs = [f"{key} · {detail['locations'][key]}" if key in detail.get("locations", {}) else key
                for key in receipt["evidence_refs"]]
        return Trace(record_id=record_id, claim="作答前隐藏审题细节" if private else claim,
                     relation="conflict" if negative else "support",
                     status="rejected" if negative else "accepted",
                     source_refs=[] if private else refs,
                     event_refs=event_refs, versions=list(versions.values()))
    # A2 records blocked/conflicting receipts as events without applying a
    # learning change. They must still be traceable without exposing a draft.
    for event in events:
        payload = event.payload or {}
        if event.kind != "receipt" or record_id not in (f"event:{event.seq}", payload.get("task_id")):
            continue
        if payload.get("verdict") in ("pending", "conflict"):
            return Trace(record_id=record_id, claim=event.content,
                         relation="conflict" if payload["verdict"] == "conflict" else "insufficient",
                         status="pending", source_refs=[], event_refs=[f"event:{event.seq}"], versions=[])
    raise LookupError
