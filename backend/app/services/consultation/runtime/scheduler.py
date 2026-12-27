"""Deterministic coach and routing policy shared by both experiment arms."""
from app.schemas.consultation.contracts import RoleResult, RoleTask
from app.schemas.consultation.phase2 import ACTION_ROLE, Constraints, Plan
from .roles import RoleContext

ORDER = ("knowledge", "verifier", "author", "inspector", "grader")
MAX_DISPATCH = 8
MAX_CALLS = 24
MAX_TOKENS = 60000


def make_plan(params, version, refs):
    limits = Constraints.model_validate(params["constraints"])
    profile = params["learner_state"]
    old = params.get("previous") or {}
    rank = {"needs_review": 0, "weak": 1, "untested": 2, "consolidating": 3, "mastered": 4}
    topics = sorted(dict.fromkeys(limits.scope), key=lambda t: rank.get(profile.get(t), 2))
    topics = topics[:limits.available_minutes]
    minutes, remainder = divmod(limits.available_minutes, len(topics))
    items = [dict(task_id="study-" + topic, topic=topic, minutes=minutes + int(i < remainder))
             for i, topic in enumerate(topics)]
    current = {item["task_id"]: item for item in items}
    previous = {item["task_id"]: item for item in old.get("items", [])}
    keep = [key for key in previous if current.get(key) == previous[key]]
    redo = [key for key in previous if key in current and key not in keep]
    reason = f"优先复习 {topics[0]}（{profile.get(topics[0], 'untested')}），总时长 {limits.available_minutes} 分钟。"
    if limits.exam_date:
        reason += f"按 {limits.exam_date} 考试安排调整，保留原学情建议。"
    if params.get("rejected_refs"):
        reason += "已剔除未通过质检的题目。"
    return Plan(constraint_version=version, constraints=limits, items=items, trigger_refs=refs,
                retained_refs=keep + params.get("evidence_refs", []),
                cancelled_refs=[key for key in previous if key not in current],
                redo_refs=redo, reason=reason)


async def coach(task: RoleTask, context: RoleContext) -> RoleResult:
    action, params = task.input["action"], task.input["params"]
    if action in ("plan", "replan"):
        plan = make_plan(params, task.constraint_version, task.refs)
        message, details = plan.reason, {"plan": plan.model_dump(mode="json")}
    elif action == "summarize":
        message, details = params["outcome"], {"unresolved": params["unresolved"]}
    else:
        raise ValueError("Unsupported coach action")
    return RoleResult(task_id=task.task_id, role="coach", status="ok", message=message,
                      payload={"action": action, "details": details}, artifact_refs=[],
                      claim_refs=[], evidence_refs=task.refs, usage_refs=[])


def candidates(s):
    if s["stage"] == "start":
        return ["map", "draft"] if not s.get("mapped") else ["draft"]
    return {
        "draft": ["inspect"], "rejected": ["revise"] if s["repairs"] < 2 else [],
        "answered": ["grade"], "wrong": ["verify"], "verified": ["draft"],
        "approved": [], "done": [], "blocked": [],
    }[s["stage"]]


REASONS = {
    "map": "尚缺知识点依据，先梳理讲义", "draft": "根据当前目标与错因准备练习",
    "inspect": "草题必须先独立质检", "revise": "质检退回，引用问题修订",
    "grade": "收到已放行题的作答", "verify": "核验争议或错误的讲义依据",
}


def choose(s, options):
    """Only legal actions participate. Empty slots advance without dispatch."""
    skipped = []
    if s["strategy"] == "dynamic":
        preferred = s.get("direct")
        if not preferred and "draft" in options:
            if (s["profile"].get(s["topic"]) == "mastered"
                    or s["plan"]["constraints"]["available_minutes"] <= 30):
                preferred = "author"
        return next((a for a in options if ACTION_ROLE[a] == preferred), options[0]), skipped
    for _ in ORDER:
        role = ORDER[s["cursor"]]
        s["cursor"] = (s["cursor"] + 1) % len(ORDER)
        for action in options:
            if ACTION_ROLE[action] == role:
                return action, skipped
        skipped.append(role)
    raise ValueError("No eligible expert")


def stale(task, state):
    p = task.input["params"]
    if p["topic"] not in state["plan"]["constraints"]["scope"]:
        return True
    return (p.get("artifact") != state.get("artifact")
            or p["topic"] != state["topic"]
            or p["stage"] != state["stage"]
            or (task.input["action"] in ("draft", "revise")
                and p["constraints"] != state["plan"]["constraints"]))


def stop_reason(s):
    if s["stage"] == "done":
        return "目标达成"
    if s["stage"] == "blocked":
        return "缺少依据或存在冲突，暂缓"
    if s["stage"] == "rejected" and s["repairs"] >= 2:
        return "两次返修后仍未放行"
    if s["idle"] >= 2:
        return "连续两次派单无进展"
    if s["dispatches"] >= MAX_DISPATCH or s["calls"] >= MAX_CALLS or s["tokens"] >= MAX_TOKENS:
        return "预算耗尽"
    return None
