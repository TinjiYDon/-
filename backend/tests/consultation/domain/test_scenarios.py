import asyncio
import json

import pytest
from pydantic import TypeAdapter

from app.schemas.consultation.phase2 import Artifact
from app.schemas.consultation.phase2_http import EventRequest
from app.services.consultation.domain.cases import CASES, load_scenario


@pytest.mark.parametrize("case_id", ["c1", "c2", "c3"])
def test_case_inputs(case_id):
    case = asyncio.run(load_scenario(case_id))
    folder = CASES.parent / case_id
    alt = json.loads((folder / "alternate.json").read_text(encoding="utf8"))
    expected = json.loads((folder / "expected.json").read_text(encoding="utf8"))
    assert case.clock.utcoffset() is not None
    assert case.learner_state["mean"] == "mastered"
    sources = {m["id"] for m in case.materials if m["page"] and m["text"]}
    for item in case.artifacts:
        assert set(item.data["material_refs"]) <= sources
    if case_id == "c1":
        assert [a.artifact_id for a in case.artifacts] == [s["artifact_id"] for s in case.script]
        first, second = case.artifacts
        assert first.data["answer"] != case.script[0]["content"]
        assert second.data["answer"] == case.script[1]["content"]
        assert first.data["answer"] == alt["script"][0]["content"]
    elif case_id == "c2":
        parse = TypeAdapter(EventRequest).validate_python
        change = parse(case.script[0]["event"]).payload
        assert change.available_minutes == expected["max_minutes"]
        assert change.scope == expected["scope"]
        assert parse(alt["event"]).payload.model_fields_set == {"available_minutes"}
    else:
        question = case.artifacts[0]
        assert question.artifact_id == case.script[0]["import_artifact"]
        assert question.version == expected["reject"]["version"]
        assert Artifact.model_validate(alt).data["options"] != question.data["options"]
    case.learner_state.clear()
    assert asyncio.run(load_scenario(case_id)).learner_state


def test_c4_stays_on_original_loader():
    with pytest.raises(ValueError):
        asyncio.run(load_scenario("c4"))
