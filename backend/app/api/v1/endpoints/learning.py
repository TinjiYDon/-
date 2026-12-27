"""Authenticated workbench and consultation evidence endpoints."""
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.v1.endpoints.consultations import ConsultationUser, configured_model
from app.db import session_scope
from app.models.consultation_learning import ExpertRun
from app.schemas.consultation.contracts import Role, RoleTask
from app.schemas.consultation.phase2 import ACTION_ROLE, Artifact, ImportRef, validate_exchange
from app.schemas.consultation.phase2_http import RunRequest, RunResponse, Trace
from app.services import course_service
from app.services.consultation.domain.artifacts import read_artifact, samples, trace
from app.services.consultation.domain.binding import EXPERTS
from app.services.consultation.domain.practice import PracticeClient
from app.services.consultation.runtime.model_client import ModelCallError
from app.services.consultation.runtime.roles import RoleContext, run_role
from app.services.consultation.runtime.scheduler import coach
from app.core.config import settings

router = APIRouter(tags=["learning"])


def provider(role: Role):
    if role == "coach":
        return None, "demo"
    client = configured_model()
    return (client, "model") if client else (PracticeClient(), "demo")


class Counted:
    def __init__(self, client):
        self.client = client
        self.responses = []

    async def generate(self, request):
        response = await self.client.generate(request)
        self.responses.append(response)
        return response

    def total(self, field):
        values = [getattr(r, field) for r in self.responses]
        return None if None in values else sum(values)


@router.get("/learning/samples")
async def sample_inputs(user: ConsultationUser):
    # Public projection deliberately excludes answer keys, rubrics and hidden scripts.
    return [dict(course=s["course"], label=s["label"], material=s["material"],
                 stem=s["question"]["stem"], options=s["question"]["options"]) for s in samples()]


def public_response(saved):
    response = RunResponse.model_validate(saved)
    result = response.result
    if result.role in ("inspector", "author"):
        info = result.payload["details"]
        question = info.get("question", {})
        result.payload["details"] = {k: info[k] for k in ("stem", "topic", "model") if k in info}
        if result.role == "inspector":
            result.evidence_refs = []
        for a in response.artifacts:
            a.data = {k: question[k] for k in ("stem", "options", "status", "topic") if k in question}
    return response


async def previous(db, user_id, course_id, body, request):
    row = await db.scalar(select(ExpertRun).filter_by(
        user_id=user_id, course_id=course_id, request_id=body.request_id))
    if row and row.request != request:
        raise HTTPException(409, "请求编号已被其他输入使用")
    return public_response(row.response) if row else None


async def prepare(db, uid, course_id, action, params):
    p = dict(params)
    if action not in ("inspect", "grade", "revise"):
        return p
    ref_data = p.pop("import_ref", None)
    if not ref_data and action == "inspect" and "sample" in p:
        example = next((x for x in samples() if x["material"]["topic"] == p["sample"]), None)
        if not example:
            raise LookupError
        p.update(question=example["question"], topic=p["sample"], materials=[example["material"]],
                 artifact={"artifact_id": uuid4().hex, "version": 1})
        return p
    if not ref_data:
        raise ValueError("Missing versioned source")
    ref = ImportRef.model_validate(ref_data)
    row = await db.get(ExpertRun, ref.run_id)
    if not row or (row.user_id, row.course_id) != (uid, course_id):
        raise LookupError
    source = row.response["result"]
    if action == "revise":
        if (source["role"] != "inspector" or source["payload"]["verdict"] != "reject"
                or source["payload"]["artifact"] != ref.model_dump(exclude={"run_id"})):
            raise LookupError
        previous_runs = await db.scalars(select(ExpertRun).filter_by(user_id=uid, course_id=course_id))
        if any(a["artifact_id"] == ref.artifact_id and a["version"] > ref.version
               for run in previous_runs for a in run.response["artifacts"]):
            raise LookupError
        question = source["payload"]["details"]["question"]
        p["feedback"] = source["payload"]["details"]["feedback"]
    else:
        item = await read_artifact(user_id=uid, course_id=course_id, ref=ref, db=db)
        if item.kind != "question":
            raise LookupError
        question = item.data
        if action == "grade" and (source["role"] != "inspector" or
                                  source["payload"]["verdict"] != "approve"):
            raise HTTPException(409, "需要已放行的质检版本")
    p.update(artifact=ref.model_dump(exclude={"run_id"}), question=question, topic=question["topic"],
             materials=source["payload"]["details"]["materials"])
    if action == "grade" and (not isinstance(p.get("answer"), str) or
                              not isinstance(p.get("hint_used", False), bool)):
        raise ValueError("Invalid attempt")
    return p


@router.post("/courses/{course_id}/agents/{role}/runs")
async def standalone(course_id: str, role: Role, body: RunRequest, user: ConsultationUser,
                     dependency=Depends(provider)) -> RunResponse:
    if not await course_service.get_course(course_id):
        raise HTTPException(404, "课程不存在")
    action = body.input.action
    if ACTION_ROLE[action] != role:
        raise HTTPException(422, "角色与任务不一致")
    if role == "coach" and action not in ("plan", "replan"):
        raise HTTPException(422, "独立教练只支持计划任务")
    uid = user.user_id
    request = dict(role=role, **body.model_dump(mode="json"))
    run_id = uuid4().hex
    client, source = dependency
    meter = Counted(client)
    try:
        async with session_scope() as db:
            old = await previous(db, uid, course_id, body, request)
            if old:
                return old
            p = await prepare(db, uid, course_id, action, body.input.params)
        task = RoleTask(task_id=run_id, session_id=run_id, constraint_version=1,
                        input=dict(action=action, params=p), refs=body.refs)
        ctx = RoleContext(meter)
        ctx.register(role, coach if role == "coach" else EXPERTS[role])
        result = await run_role(role, task, ctx)
        payload = validate_exchange(task, result)
    except ModelCallError:
        raise HTTPException(502, "模型请求失败") from None
    except KeyError:
        raise HTTPException(422, "缺少任务必填参数") from None
    except LookupError:
        raise HTTPException(404, "找不到有效产物") from None
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(422, "专家输入或输出不符合约定") from None
    info = result.payload["details"]
    if source == "model":
        info["model"] = settings.consultation_model_name
    artifacts = []
    if result.status == "ok":
        ref = payload.artifact.model_dump() if payload.artifact else dict(artifact_id=run_id, version=1)
        kind = "question" if role in ("author", "inspector") else action
        if kind != "question":
            ref = dict(artifact_id=run_id, version=1)
        else:
            info["materials"] = p["materials"]
        artifacts.append(Artifact(**ref, kind=kind, data=info["question"] if kind == "question" else info))
    response = RunResponse(run_id=run_id, result=result, artifacts=artifacts, usage=dict(
        calls=0 if source == "demo" else len(meter.responses),
        input_tokens=None if source == "demo" else meter.total("input_tokens"),
        output_tokens=None if source == "demo" else meter.total("output_tokens"), source=source))
    saved = response.model_dump(mode="json")
    try:
        async with session_scope() as db:
            db.add(ExpertRun(run_id=run_id, user_id=uid, course_id=course_id,
                             request_id=body.request_id, request=request, response=saved))
    except IntegrityError:
        async with session_scope() as db:
            return await previous(db, uid, course_id, body, request)
    return public_response(saved)


@router.get("/courses/{course_id}/agents/runs/{run_id}")
async def read_run(course_id: str, run_id: str, user: ConsultationUser) -> RunResponse:
    async with session_scope() as db:
        row = await db.get(ExpertRun, run_id)
        if not row or (row.user_id, row.course_id) != (user.user_id, course_id):
            raise HTTPException(404, "运行记录不存在")
        return public_response(row.response)


@router.get("/consultations/{sid}/trace/{record_id}")
async def evidence(sid: str, record_id: str, user: ConsultationUser) -> Trace:
    async with session_scope() as db:
        try:
            return await trace(db, sid, user.user_id, record_id)
        except LookupError:
            raise HTTPException(404, "记录不存在") from None
