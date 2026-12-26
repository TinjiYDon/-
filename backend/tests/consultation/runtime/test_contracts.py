import asyncio
import json
from pathlib import Path

import pytest

from app.schemas.consultation.contracts import (
    CaseInput, ModelRequest, ModelResponse, RoleResult, RoleTask, StateChange,
)
from app.services.consultation.runtime.roles import RoleContext, run_role
from app.services.consultation.runtime.testing import FakeModelClient


samples = Path(__file__).parents[1] / "fixtures" / "receipts.json"


@pytest.mark.parametrize("sample", json.loads(samples.read_text(encoding="utf-8")))
def test_dispatch_sample(sample):
    expected = RoleResult.model_validate(sample)
    task = RoleTask(task_id=expected.task_id, session_id="demo",
                    constraint_version=1, input={"question": "解释 p 值"}, refs=[])
    response = ModelResponse(usage_id=expected.usage_refs[0], output=sample)
    client = FakeModelClient([response])
    context = RoleContext(client)

    async def inspect(request, ctx):
        reply = await ctx.model_client.generate(ModelRequest(
            role="inspector", task_id=request.task_id, prompt=request.input["question"]
        ))
        return RoleResult.model_validate(reply.output)

    context.register("inspector", inspect)
    assert asyncio.run(run_role("inspector", task, context)) == expected
    assert client.requests[0].task_id == task.task_id
    with pytest.raises(LookupError):
        asyncio.run(run_role("grader", task, context))
    with pytest.raises(ValueError):
        context.register("inspector", inspect)


def test_missing_rubric_and_suspended_grade():
    case = CaseInput(case_id="c4", variant="pending", question={"id": "q_c4_v1"},
                     answer="原答", rubric=None, initial_grade={"score": 1},
                     learner_state={"pvalue": "weak"})
    change = StateChange(before=case.learner_state, after={"pvalue": "needs_review"},
                         active_grade_id=None, withdrawn_ids=[], evidence_refs=[])
    assert change.active_grade_id is None
    assert case.rubric is None
