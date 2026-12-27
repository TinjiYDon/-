"""Synthetic A2 dependencies, selected only by explicit demo configuration."""
from app.schemas.consultation.contracts import RoleResult
from app.schemas.consultation.phase2 import ACTION_ROLE
from .roles import RoleContext
from .scheduler import coach
from .testing import FakeModelClient

QUESTION = "p 值描述哪个条件下的概率？ A. 零假设成立  B. 备择假设成立"
AMBIGUOUS = QUESTION + "  C. 原假设为真"


async def expert(task, context):
    action, p = task.input["action"], task.input["params"]
    ref = p.get("artifact")
    details, verdict = {}, None
    errors = p["topic"] == "errors"
    evidence = ["demo:lecture:2" if errors else "demo:lecture:1"]
    if action == "map":
        message = "已定位两类错误的定义。" if errors else "已定位合成讲义第 1 页的 p 值定义。"
    elif action in ("draft", "revise"):
        version = ref["version"] + 1 if action == "revise" else 1
        ref = dict(artifact_id=ref["artifact_id"] if action == "revise" else task.task_id,
                   version=version)
        details["stem"] = (QUESTION if p["stage"] != "verified" else
                           "判断：p 值是零假设为真的概率。 A. 对  B. 错")
        if errors:
            details["stem"] = ("错拒真实零假设属于？ A. 第一类错误  B. 第二类错误"
                               if p["stage"] != "verified" else
                               "判断：漏拒错误零假设属于第一类错误。 A. 对  B. 错")
        message = "已按退回意见修订。" if action == "revise" else "已生成待审练习。"
    elif action == "inspect":
        verdict = "reject" if "C. 原假设为真" in p["stem"] else "approve"
        message = "A 与 C 含义相同，退回修订。" if verdict == "reject" else "质检放行。"
    elif action == "grade":
        correct = "B" if p["stem"].startswith("判断") else "A"
        verdict = "correct" if p["answer"].strip().upper() == correct else "wrong"
        message = "独立作答正确。" if verdict == "correct" else "条件概率理解有误，需核验。"
    elif action == "verify":
        verdict = "support"
        message = ("合成讲义第 2 页：第一类错误指错拒真实零假设。" if errors else
                   "合成讲义第 1 页：p 值的计算以零假设成立为前提。")
    else:
        raise ValueError("Unknown action")
    return RoleResult(task_id=task.task_id, role=ACTION_ROLE[action], status="ok",
                      message=message, payload=dict(action=action, artifact=ref,
                                                    verdict=verdict, details=details),
                      artifact_refs=[ref["artifact_id"]] if ref else [],
                      claim_refs=[], evidence_refs=evidence, usage_refs=[])


def demo_roles():
    context = RoleContext(FakeModelClient([]))
    for role in set(ACTION_ROLE.values()):
        context.register(role, coach if role == "coach" else expert)
    return context
