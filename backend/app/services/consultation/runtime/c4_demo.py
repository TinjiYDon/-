"""Synthetic C4 input for the A1 standalone demo."""
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consultation_session import ConsultationSessionRow
from app.schemas.consultation.contracts import C4Variant, CaseInput, RoleResult, RoleTask, StateChange
from app.services.consultation.runtime.roles import RoleContext
from app.services.consultation.runtime.testing import FakeModelClient


def load_demo_case(variant: C4Variant) -> CaseInput:
    answer = "假定零假设成立，出现当前结果或更极端结果的概率是 3%。"
    if variant == "uphold":
        answer = "出现当前结果或更极端结果的概率是 3%。"
    rubric = {
        "R1": "说明在零假设成立的条件下，出现当前结果或更极端结果的概率为 0.03。",
        "R2": "指出 0.03 小于 0.05，拒绝零假设。",
    }
    return CaseInput(
        case_id="c4",
        variant=variant,
        question={
            "id": "q_c4_v1",
            "stem": "在显著性水平 0.05 下，得到 p=0.03。请说明 p 值的含义及检验结论。",
        },
        answer=f"{answer}因为 0.03 小于 0.05，所以拒绝零假设。",
        rubric=None if variant == "pending" else rubric,
        initial_grade={
            "id": "grade_01", "score": 1, "max_score": 2,
            "deduction": "R1", "source": "demo_preset",
        },
        learner_state={
            "pvalue": "weak", "significance_level": "mastered", "misconception_id": "mis_01",
        },
        materials=[{
            "id": "mat_c4", "locator": "C4 合成材料第 1 段", "text": rubric["R1"],
        }],
    )


async def demo_inspector(task: RoleTask, _context: RoleContext) -> RoleResult:
    verdict = task.input["case"]["variant"]
    messages = {
        "overturn": "原答已写出零假设成立的前提，建议恢复 R1 得分。",
        "uphold": "原答缺少零假设成立的前提，建议维持扣分。",
        "pending": "R1 原文缺失，暂缓判分。",
    }
    evidence = ["att_01.answer"]
    if verdict != "pending":
        evidence.append("q_c4_v1.R1")
    return RoleResult(
        task_id=task.task_id, role="inspector", status="blocked" if verdict == "pending" else "ok",
        message=messages[verdict], payload={"verdict": verdict, "rubric_id": "R1", "source": "demo"},
        artifact_refs=["grade_01"], claim_refs=[], evidence_refs=evidence, usage_refs=[],
    )


async def demo_grader(task: RoleTask, _context: RoleContext) -> RoleResult:
    inspection = RoleResult.model_validate(task.input["inspection"])
    return RoleResult(
        task_id=task.task_id, role="grader", status="ok",
        message="采纳质检意见，恢复 R1 得分，改判为 2/2。",
        payload={"verdict": "overturn", "score": 2, "max_score": 2, "source": "demo"},
        artifact_refs=["grade_02"], claim_refs=[], evidence_refs=inspection.evidence_refs,
        usage_refs=[],
    )


def demo_context() -> RoleContext:
    context = RoleContext(FakeModelClient([]))
    context.register("inspector", demo_inspector)
    context.register("grader", demo_grader)
    return context


async def apply_demo_result(
    result: RoleResult, session: ConsultationSessionRow, _db: AsyncSession
) -> StateChange:
    before = session.initial_snapshot["learner_state"]
    after = dict(before)
    active_grade = session.initial_snapshot["initial_grade"]["id"]
    withdrawn = []
    verdict = result.payload["verdict"]
    if verdict == "overturn":
        withdrawn = [active_grade, after.pop("misconception_id")]
        active_grade = result.artifact_refs[0]
        after["pvalue"] = "consolidating"
    elif verdict == "pending":
        active_grade = None
        after["pvalue"] = "needs_review"
    return StateChange(
        before=before, after=after, active_grade_id=active_grade, withdrawn_ids=withdrawn,
        evidence_refs=result.evidence_refs,
    )
