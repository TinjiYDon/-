"""Durable scenario orchestration. No transaction spans an expert call."""
from copy import deepcopy
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm.attributes import flag_modified

from app.db import session_scope
from app.models.consultation_session import ConsultationEventRow as Event, ConsultationSessionRow as Row
from app.schemas.consultation.contracts import RoleTask
from app.schemas.consultation.phase2 import ACTION_ROLE, Constraints, validate_exchange
from app.schemas.consultation.phase2_http import ScenarioCreated, ScenarioSummary
from app.schemas.consultation.session import ConsultationAccepted
from . import scheduler as policy
from .model_client import RecordingModelClient
from .roles import run_role
from .sessions import owned_session


class InvalidEvent(ValueError):
    pass


class BudgetExceeded(Exception):
    pass


class Meter:
    def __init__(self, client, state, on_record=None):
        self.on_record = on_record
        self.calls = state["calls"]
        self.tokens = state["tokens"]
        self.records = []
        self.exhausted = False
        self.client = RecordingModelClient(client, state["source"], self.record)

    async def record(self, call):
        self.records.append(call)
        if self.on_record:
            await self.on_record(call)
        self.tokens += ((call.input_tokens if call.input_tokens is not None else self.estimate)
                        + (call.output_tokens if call.output_tokens is not None else 1024))

    async def generate(self, request):
        self.estimate = len(request.prompt.encode()) + 32
        if self.calls >= policy.MAX_CALLS or self.tokens + self.estimate + 1024 > policy.MAX_TOKENS:
            raise BudgetExceeded
        self.calls += 1
        return await self.client.generate(request.model_copy(update={"max_tokens": 1024}))


async def lock(db, sid, uid):
    row = await db.scalar(update(Row).where(*owned_session(sid, uid))
                          .values(last_seq=Row.last_seq).returning(Row))
    if not row or row.case_id == "c4":
        raise InvalidEvent("会诊不存在")
    row.summary = deepcopy(row.summary)
    # JSON columns do not detect nested mutations.
    flag_modified(row, "summary")
    return row


def emit(db, row, kind, author, text, payload=None, refs=None, request_id=None):
    row.last_seq += 1
    db.add(Event(session_id=row.session_id, seq=row.last_seq, kind=kind, author=author,
                 content=text, refs=refs or [], payload=payload or {}, request_id=request_id))
    return f"event:{row.last_seq}"


async def plan(db, row, context, limits, refs):
    s = row.summary
    action = "replan" if s.get("plan") else "plan"
    params = dict(constraints=limits, previous=s.get("plan"), learner_state=s["profile"],
                  evidence_refs=s["evidence"], rejected_refs=s.get("rejected", []), goal=row.goal)
    task = RoleTask(task_id=uuid4().hex, session_id=row.session_id,
                    constraint_version=row.constraint_version, refs=refs,
                    input=dict(action=action, params=params))
    result = await run_role("coach", task, context)
    new = validate_exchange(task, result).details["plan"]
    topic = next((i["topic"] for i in new["items"] if i["topic"] not in s["completed"]),
                 new["items"][0]["topic"])
    if s.get("topic", topic) != topic:
        s.update(stage="start", artifact=None, stem=None, answer=None, mapped=False, repairs=0)
    s.update(plan=new, topic=topic)
    s["trigger"] = emit(db, row, "plan", "coach", result.message, new, refs)


async def create_video(course, uid, context, constraints, strategy, profile, data, source):
    from types import SimpleNamespace

    body = SimpleNamespace(case_id="video", mode="study", goal="根据选中字幕复习课堂内容",
                           strategy=strategy, constraints=constraints, imports=[])
    return await create(course, uid, body, context, profile, source=source,
                        integrated=True, video=data)


async def create(course, uid, body, context, profile, *, artifact=None, stem=None, source="demo",
                 integrated=False, video=None):
    initial = dict(integrated=integrated, execution_mode=source, learner_state=profile, strategy=body.strategy,
                   imports=[ref.model_dump() for ref in body.imports])
    if video is not None:
        initial["video"] = video
    async with session_scope() as db:
        row = Row(session_id=uuid4().hex, course_id=course, user_id=uid, case_id=body.case_id,
                  variant="scenario", mode=body.mode, goal=body.goal, status="ready",
                  constraint_version=1, last_seq=0, initial_snapshot=initial,
                  summary=dict(source=source, profile=profile, strategy=body.strategy, cursor=0,
                               stage="draft" if artifact else "start", artifact=artifact, stem=stem,
                               completed=[], evidence=[], dispatches=0, repairs=0, idle=0, calls=0, tokens=0,
                               input_tokens=0, output_tokens=0, unresolved=[], inflight=None))
        db.add(row)
        refs = [ref.run_id for ref in body.imports] or ["goal"]
        await plan(db, row, context, body.constraints.model_dump(mode="json"), refs)
        return ScenarioCreated(session_id=row.session_id, status=row.status,
                               initial_state=initial, constraint_version=1)


def finish(db, row, reason):
    s = row.summary
    row.status = "completed" if reason in ("目标达成", "用户结束") else "needs_review"
    if reason != "目标达成":
        s["unresolved"].append(f"未完成：{s['topic']}（{reason}）")
    s["stop"] = reason
    completed = "、".join(s["completed"]) or "暂无"
    s["outcome"] = f"{row.goal} · {reason}。已完成：{completed}。{s.get('last_public', '')}"
    if reason == "目标达成":
        s["outcome"] += "下一步：结合本轮记录安排巩固复习。"
    emit(db, row, "summary", "coach", s["outcome"], {"unresolved": s["unresolved"]},
         s["evidence"])


def public_summary(row):
    s = row.summary
    return ScenarioSummary(session_id=row.session_id, status=row.status, strategy=s["strategy"],
                           plan=s["plan"], outcome=s.get("outcome", ""),
                           evidence_refs=s["evidence"], unresolved=s["unresolved"],
                           usage={k: s[k] for k in ("calls", "input_tokens", "output_tokens", "source")},
                           stop_reason=s.get("stop"))


async def submit(sid, uid, body, context):
    async with session_scope() as db:
        row = await lock(db, sid, uid)
        s = row.summary
        old = await db.scalar(select(Event.seq).where(Event.session_id == sid,
                                                     Event.request_id == body.request_id))
        receipt = ConsultationAccepted(session_id=sid, seq=old or row.last_seq + 1,
                                       request_id=body.request_id)
        if old:
            return receipt, False
        flag_modified(row, "summary")
        kind = body.kind
        if row.status in ("completed", "failed", "needs_review"):
            raise InvalidEvent("会诊已结束")
        if row.status == "paused" and kind not in ("resume", "finish", "change_constraints"):
            raise InvalidEvent("请先恢复会诊")
        data = body.model_dump(mode="json", exclude_unset=True).get("payload")
        trigger = emit(db, row, kind, "student", body.content or kind,
                       {"input": data}, request_id=body.request_id)
        s["trigger"] = trigger
        if kind == "finish":
            finish(db, row, "用户结束")
            return receipt, False
        if kind == "pause":
            row.status = "paused"
            return receipt, False
        if kind == "change_constraints":
            limits = Constraints.model_validate({**s["plan"]["constraints"], **data})
            row.constraint_version += 1
            await plan(db, row, context, limits.model_dump(mode="json"), [trigger])
            if row.status == "paused":
                return receipt, False
        elif kind == "answer":
            if s["stage"] != "approved" or data != s["artifact"]:
                raise InvalidEvent("仅允许回答当前已放行的题目")
            s.update(stage="answered", answer=body.content)
        elif kind == "direct":
            if data == "coach":
                await plan(db, row, context, s["plan"]["constraints"], [trigger])
            elif data not in [ACTION_ROLE[a] for a in policy.candidates(s)]:
                raise InvalidEvent("该角色当前缺少合法输入，不能跳过质检或作答")
            elif s["strategy"] == "round_robin":
                raise InvalidEvent("固定轮询不允许改变角色顺序")
            else:
                s["direct"] = data
        elif kind == "challenge":
            if s["stage"] != "approved":
                raise InvalidEvent("请对当前已放行题提出质疑")
            s.update(stage="draft", challenge=body.content)
        elif kind == "message":
            s["message"] = body.content
        if kind == "direct":
            s["message"] = body.content
        row.status = "processing"
        return receipt, not s["inflight"]


def prepare(db, row):
    s = row.summary
    reason = policy.stop_reason(s)
    if reason:
        finish(db, row, reason)
        return
    options = policy.candidates(s)
    if not options:
        if s["stage"] == "approved":
            row.status = "waiting"
        else:
            finish(db, row, "无合法输入")
        return
    action, skipped = policy.choose(s, options)
    directed = s.pop("direct", None)
    refs = [s["trigger"]]
    for role in skipped:
        emit(db, row, "noop", role, "无合法输入，跳过", refs=refs)
    role = ACTION_ROLE[action]
    task_id = uuid4().hex
    reason = policy.REASONS[action]
    if directed == role:
        reason = "学生指定该角色，输入满足执行条件"
    elif action == "draft" and "map" in options:
        reason = ("可用时间不超过 30 分钟，直接练习"
                  if s["plan"]["constraints"]["available_minutes"] <= 30 else
                  "当前知识点已掌握，直接练习")
    decision = emit(db, row, "decision", "coach", reason,
                    dict(task_id=task_id, candidates=options, action=action, role=role,
                         strategy=s["strategy"], constraint_version=row.constraint_version), refs)
    params = {k: s.get(k) for k in ("stage", "topic", "artifact", "stem", "answer",
                                     "message", "challenge", "feedback")}
    params.update(constraints=s["plan"]["constraints"], goal=row.goal)
    if action == "inspect":
        for key in ("answer", "message", "challenge", "feedback", "goal"):
            params.pop(key)
    s["dispatches"] += 1
    s["inflight"] = task_id
    return RoleTask(task_id=task_id, session_id=row.session_id, refs=[decision, *refs],
                    constraint_version=row.constraint_version, input=dict(action=action, params=params))


def transition(s, reply, result):
    action = reply.action
    if result.status == "blocked":
        s.update(stage="blocked")
        return "缺少依据，暂缓处理"
    if action == "map":
        s["mapped"] = True
    elif action in ("draft", "revise"):
        if not reply.artifact or not reply.details.get("stem"):
            raise ValueError("Missing question")
        if action == "revise":
            if reply.artifact.version <= s["artifact"]["version"]:
                raise ValueError("Revision must advance version")
            s["repairs"] += 1
        s.update(artifact=reply.artifact.model_dump(), stem=reply.details["stem"],
                 stage="draft", answer=None)
        return "新草题等待独立质检"
    elif action == "inspect":
        if reply.verdict == "reject":
            s.setdefault("rejected", []).append(s["artifact"]["artifact_id"])
            s.update(stage="rejected", feedback=result.message)
            return "质检退回，未发放该版本"
        s["stage"] = "approved"
        return "质检通过，请作答"
    elif action == "grade":
        if not result.evidence_refs or reply.verdict not in ("correct", "wrong", "partial"):
            s["stage"] = "blocked"
            return "评分依据不足"
        s["stage"] = "done" if reply.verdict == "correct" else "wrong"
        s["feedback"] = result.message
    elif action == "verify":
        if reply.verdict != "support" or not result.evidence_refs:
            s["stage"] = "blocked"
            return "依据缺失或冲突，暂缓采纳"
        s.update(stage="verified", feedback=result.message, repairs=0)
    return result.message


async def execute(task, context, meter):
    original = context.model_client
    if not getattr(original, "local_only", False):
        context.model_client = meter
    try:
        for attempt in range(2):
            try:
                result = await run_role(ACTION_ROLE[task.input["action"]], task, context)
                reply = validate_exchange(task, result)
                if result.status != "error":
                    return result, reply, attempt
            except BudgetExceeded:
                raise
            except Exception:
                # Never expose provider exceptions or prompts to the event stream.
                pass
            if len(meter.records) > 1:
                break
        return None, None, attempt
    finally:
        context.model_client = original


def record_cost(db, row, task, meter):
    s = row.summary
    s.update(tokens=meter.tokens, calls=meter.calls)
    for call in meter.records:
        for key in ("input_tokens", "output_tokens"):
            value = getattr(call, key)
            s[key] = None if value is None or s[key] is None else s[key] + value
        emit(db, row, "model_call", call.role, "调用失败" if call.error else "调用完成",
             call.model_dump(), task.refs)


async def drive(sid, uid, context, apply_result=None):
    """Claim one dispatch at a time; a concurrent event can supersede its result."""
    while True:
        async with session_scope() as db:
            row = await lock(db, sid, uid)
            if row.status != "processing" or row.summary["inflight"]:
                return
            task = prepare(db, row)
            if not task:
                return
            meter = Meter(context.model_client, row.summary)
        try:
            result, reply, retries = await execute(task, context, meter)
        except BudgetExceeded:
            result, reply, retries = None, None, 0
            meter.exhausted = True
        async with session_scope() as db:
            row = await lock(db, sid, uid)
            s = row.summary
            if task.task_id != s["inflight"]:
                return
            s["inflight"] = None
            record_cost(db, row, task, meter)
            if row.status != "processing" or policy.stale(task, s):
                emit(db, row, "stale", "system", "状态或任务依赖已变，回执不生效",
                     {"task_id": task.task_id, "constraint_version": task.constraint_version}, task.refs)
                continue
            if meter.exhausted:
                finish(db, row, "预算耗尽")
                return
            if not result:
                emit(db, row, "error", "system", "专家执行失败", {"retries": retries}, task.refs)
                finish(db, row, "专家执行失败")
                return
            before = (s["stage"], s.get("mapped"))
            try:
                message = transition(s, reply, result)
                if apply_result and result.status == "ok" and s["stage"] != "blocked":
                    change = await apply_result(result, row, db)
                    if change.state_change:
                        s["profile"] = change.state_change.after
                        emit(db, row, "state_change", "system", "学情已重算",
                             change.state_change.model_dump(exclude={"evidence_refs"}), task.refs)
            except Exception:
                # Roll back any partial domain writes before recording a safe error.
                await db.rollback()
                row = await lock(db, sid, uid)
                row.summary["inflight"] = None
                record_cost(db, row, task, meter)
                finish(db, row, "产物校验或写入失败")
                return
            data = dict(task_id=task.task_id, action=reply.action, verdict=reply.verdict,
                        retries=retries, usage_refs=result.usage_refs,
                        constraint_version=task.constraint_version)
            if s["stage"] == "approved":
                data.update(artifact=s["artifact"], stem=s["stem"])
            # Inspection references encode correct option IDs. Keep them private in EducationRecord.
            public_refs = [] if reply.action == "inspect" else result.evidence_refs
            refs = [*task.refs, *public_refs]
            event = emit(db, row, "receipt", result.role, message, data, refs)
            if s["stage"] not in ("rejected", "blocked", "draft"):
                s["evidence"] = list(dict.fromkeys([*s["evidence"], event, *public_refs]))
            s["idle"] = s["idle"] + 1 if before == (s["stage"], s.get("mapped")) else 0
            s.update(trigger=event, last_public=message)
            if s["stage"] == "done":
                s["completed"].append(s["topic"])
                remaining = [i["topic"] for i in s["plan"]["items"]
                             if i["topic"] not in s["completed"]]
                if remaining:
                    s.update(stage="start", topic=remaining[0], mapped=False, stem=None,
                             answer=None, artifact=None, feedback=None, repairs=0)
            flag_modified(row, "summary")
