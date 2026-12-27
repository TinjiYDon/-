"""Bind authenticated workbench artifacts and B2 experts to A2 sessions."""
import json
from uuid import uuid4

from fastapi import HTTPException

from app.db import session_scope
from app.models.consultation_learning import ExpertRun
from app.schemas.consultation.contracts import ModelResponse
from app.schemas.consultation.domain.experts import Question
from app.schemas.consultation.phase2 import ImportRef
from app.services.consultation.domain.artifacts import read_artifact
from app.services.consultation.domain.binding import initial_profile, scenario_context
from app.services.consultation.domain.cases import load_scenario
from . import scenario


class LessonDemo:
    """Offline outputs for the synthetic chapter. Never used with configured models."""
    local_only = True

    def __init__(self, questions, ambiguous):
        self.questions = questions
        self.ambiguous = ambiguous

    async def generate(self, request):
        fields = json.loads(request.prompt.splitlines()[-1])
        material = fields.get("materials", [{}])[0]
        text = material.get("text", "")
        if request.role == "knowledge":
            output = dict(concepts=[dict(name=material["topic"], definition=text,
                                         prerequisites=[], quote=text)], inferences=[])
        elif request.role == "author":
            second = fields.get("stage") == "verified"
            if fields["topic"] == "errors":
                q = dict(stem="错拒真实零假设属于哪类错误？",
                         options={"A": "第一类", "B": "第二类"}, answer="A", rubric="单选，1分")
            else:
                q = self.questions[int(second)]
            output = {key: q[key] for key in ("stem", "options", "answer", "rubric")}
            output["explanations"] = {k: text for k in q["options"]}
        elif request.role == "inspector":
            q = fields.get("question", fields)
            if q["options"] == self.ambiguous["options"]:
                choices = ["A", "C"]
            elif q["options"] == self.questions[1]["options"]:
                choices = ["B"]
            elif q["options"] in (self.questions[0]["options"], {"A": "第一类", "B": "第二类"}):
                choices = ["A"]
            else:
                choices = []
            output = (dict(choices=choices, reason=text, quote=text, uncertain=not choices)
                      if "blind" in fields else dict(choices=choices, reasoning="固定选项对照"))
        elif request.role == "grader":
            correct = fields["answer"].strip().upper() == fields["question"]["answer"]
            output = dict(marks=[dict(criterion="单选", earned=int(correct), maximum=1, reason=text)],
                          error_type="none" if correct else "concept", feedback=text)
        elif request.role == "verifier":
            output = dict(relation="support" if fields["claim"] == text else "insufficient",
                          quote=text, reason=text)
        else:
            raise ValueError("Unsupported demo role")
        return ModelResponse(usage_id="demo_" + uuid4().hex, output=output)


async def bind(case_id, imports, course, uid, model):
    case = await load_scenario(case_id)
    item = None
    if imports:
        if len(imports) != 1:
            raise HTTPException(422, "每次只导入一道草题")
        ref = ImportRef.model_validate(imports[0])
        async with session_scope() as db:
            try:
                item = await read_artifact(user_id=uid, course_id=course, ref=ref, db=db)
            except LookupError:
                raise HTTPException(404, "题目版本不存在或已失效") from None
            if item.kind != "question":
                raise HTTPException(422, "仅可导入题目")
            run = await db.get(ExpertRun, ref.run_id)
            if run.response["usage"]["source"] != ("model" if model else "demo"):
                raise HTTPException(409, "工作台和会诊运行模式不一致")
            question = Question.model_validate(item.data)
            sources = [m for m in case.materials if m["topic"] == question.topic]
            if (not sources or run.response["result"]["payload"]["details"]["materials"] != sources
                    or set(question.material_refs) != {m["id"] for m in sources}):
                raise HTTPException(422, "当前会诊仅支持同章材料，请选择 p 值合成样例")
    elif case_id == "c3":
        item = case.artifacts[0]
    if model is None:
        questions = [a.data for a in (await load_scenario("c1")).artifacts]
        model = LessonDemo(questions, (await load_scenario("c3")).artifacts[0].data)
    return case, item, scenario_context(model, case, imported=item)


async def create(course, uid, body, model):
    case, item, context = await bind(body.case_id, body.imports, course, uid, model)
    if not set(body.constraints.scope) <= set(case.constraints.scope):
        raise HTTPException(422, "超出案例材料范围")
    kwargs = {}
    if item:
        question = Question.model_validate(item.data)
        if body.constraints.scope != [question.topic]:
            raise HTTPException(422, "请将复习范围设为导入题目的知识点")
        kwargs.update(artifact=item.model_dump(include={"artifact_id", "version"}),
                      stem=question.public_stem())
    return await scenario.create(course, uid, body, context, initial_profile(case),
                                 source="model" if model else "demo", integrated=True, **kwargs)
