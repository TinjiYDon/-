"""Explicit, local demo for the workbench. No remote requests or usage claims.

This client only handles the curated single-choice examples. Free-form source
analysis requires a configured model.
"""
import json
from uuid import uuid4

from fastapi import HTTPException

from app.schemas.consultation.contracts import ModelResponse
from .artifacts import samples


class PracticeClient:
    def __init__(self):
        self.library = samples()

    async def generate(self, request):
        fields = json.loads(request.prompt.splitlines()[-1])
        if "materials" in fields:
            sample = next((s for s in self.library if [s["material"]] == fields["materials"]), None)
        else:
            sample = next((s for s in self.library if s["question"]["stem"] == fields["stem"]
                           and s["question"]["options"] == fields["options"]), None)
        if not sample:
            raise HTTPException(422, "本地演示仅支持内置样例。自定义教学内容需要模型模式。")
        q, text = sample["question"], sample["material"]["text"]
        answer = q["answer"]
        if request.role == "knowledge":
            output = dict(concepts=[dict(name=sample["label"], definition=text,
                                        prerequisites=[], quote=text)], inferences=[])
        elif request.role == "author":
            output = {k: q[k] for k in ("stem", "options", "answer", "rubric")}
            output["explanations"] = {k: text if k == answer else "与本节定义或计算不符。"
                                      for k in q["options"]}
        elif request.role == "inspector":
            output = (dict(choices=[answer], reason=text, quote=text, uncertain=False)
                      if "blind" in fields else dict(choices=[answer], reasoning="本地题库演示"))
        elif request.role == "grader":
            correct = fields["answer"].strip().upper() == answer
            output = dict(marks=[dict(criterion="单选", earned=int(correct), maximum=1, reason=text)],
                          error_type="none" if correct else "other",
                          feedback=("回答正确。" if correct else "请回看讲义。") + text)
        elif request.role == "verifier":
            found = fields["claim"].strip() in text
            output = dict(relation="support" if found else "insufficient",
                          quote=text if found else "",
                          reason="找到逐字引用。" if found else "演示只验证连续原文，其他表述需要模型。")
        else:
            raise ValueError("Unsupported exercise")
        return ModelResponse(usage_id="demo_" + uuid4().hex, output=output)
