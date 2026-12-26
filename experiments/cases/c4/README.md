# C4 判分争议 · B0 案例与 B1 接入指南

分支 `feat/domain-c4`，基线 `main@9a1df4b`。范围按《04_第一阶段交接说明_A与B》第 4、5、8 节。附 [PR 草稿与答辩要点](PR.md)。

## 复现实验

每个变体建立独立会话。题目 q_c4_v1 已放行，要求解释 p=0.03 并在 0.05 水平给出结论。R1 和 R2 各 1 分。初判明确标为“实验预置”，R1 为 0，R2 为 1。只复核 R1。三组使用同一句质疑“我在第一句写了假设成立，请按 R1 复核”。

| 变体 | 输入差异 | 生效分数 | pvalue 冻结后的结果 | 生效版本 | 下次复习 |
| --- | --- | --- | --- | --- | --- |
| overturn | 原答含条件和正确概率解释 | 2/2 | consolidating | grade_02 | 12 月 29 日 |
| uphold | 原答删除零假设成立的前提 | 1/2 | weak | grade_01 | 12 月 27 日 |
| pending | 原答完整，缺 R1 原文 | 暂停计分 | needs_review | 无 | 暂停 |

- `base.json` 保存题目、标准答案、条款、合成材料 mat_c4 第 1 段、初判、初始误解与档案。原答时间为 2026 年 12 月 26 日，复习模式，未用提示，无更早的 p 值有效作答。mean 表示已掌握的均值知识点。
- `variants.json` 只描述原答和不可用条款。每次加载重新构造独立档案。运行时保留 variant 便于追溯，模型请求与判定均不读取标签作为依据。
- `expected.json` 只供测试比对。前端质疑由实际用户输入。保留仓库根下的 experiments 路径，部署仅复制 backend 时需同时挂载该目录。

从仓库根目录进入已有后端环境运行。首次安装见根 README。

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pytest tests/consultation/runtime/test_contracts.py -q
.\.venv\Scripts\python.exe -m pytest tests/consultation/domain/ -q
.\.venv\Scripts\python.exe -m pytest tests/consultation/domain/test_c4.py -k end_to_end -v
.\.venv\Scripts\python.exe -m pytest tests/ -q
```

## A 集成时需要做的事

1. 在应用建表前导入 `app.models.consultation_learning`，注册 Attempt、Grade、LearningState、ReviewEvent 到已有 Base.metadata。B 的独立测试直接导入这些类。没有新增依赖。
2. 每次运行建立自己的 RoleContext。模型客户端使用 A0 的 generate(ModelRequest) 接口，返回 ModelResponse，output 为解析后的 JSON 对象。每次请求使用独立上下文，不能自动附带会话历史。A 记录 usage_id、模型、预算、真实或替身来源。
3. 由服务端加载并保存案例快照，将已鉴权的用户、课程、会话和当前版本绑定到 SessionBinding。下例展示调用顺序。factory 是 SQLAlchemy async_sessionmaker。实际集成时在同一写事务里补齐 A 的版本检查、去重和事件追加。不要信任浏览器传入的原答、检查回执或分数。

```python
from app.schemas.consultation.contracts import RoleTask
from app.services.consultation.runtime.roles import RoleContext, run_role
from app.services.consultation.domain.cases import load_case
from app.services.consultation.domain.handlers import inspector, grader
from app.services.consultation.domain.state import (
    SessionBinding, seed_case, freeze_grade, apply_result,
)


async def review_c4(factory, client, sid, uid, course_id, version, variant, challenge, request_id):
    case = await load_case("c4", variant)
    session = SessionBinding(sid, uid, course_id, case, version)
    ctx = RoleContext(client)
    ctx.register("inspector", inspector)
    ctx.register("grader", grader)
    # 创建会诊时保存原答与初判
    async with factory.begin() as db:
        await seed_case(session, db)
    # 收到质疑时暂停原判，先提交冻结，再请求模型
    async with factory.begin() as db:
        frozen = await freeze_grade(session, db)

    def make_task(role, inspection=None):
        return RoleTask(
            task_id=f"{request_id}:{role}", session_id=sid, constraint_version=version,
            refs=["att_01.answer", "grade_01"] + ([inspection.task_id] if inspection else []),
            input={"case": case.model_dump(), "challenge": challenge,
                   "inspection": inspection.model_dump() if inspection else None},
        )

    check = await run_role("inspector", make_task("inspector"), ctx)
    result = check
    if check.status == "ok":
        result = await run_role("grader", make_task("grader", check), ctx)
    if result.status == "error":
        raise RuntimeError(result.message)
    async with factory.begin() as db:
        change = await apply_result(result, session, db)
    return frozen, check, result, change
```

## 回执、错误与追溯

- 盲解仅发送 stem，返回 `{"solution":"完整解答"}`。对照和重评请求携带题目、原答、条款、初判、材料、盲解与质疑，重评还带质检意见。模型输出示例为 `{"premise":"假定零假设成立","probability":"出现当前结果或更极端结果的概率是 3%","reason":"原答明确了条件和概率。","uncertain":false}`。缺少某一语义项时该项返回 null。模型不直接决定分数。
- 正常三次调用，缺 R1 时只做一次盲解。运行层应保存两个角色各自的 RoleResult，展示 message、payload.verdict、payload.assessment、evidence_refs 和 usage_refs。artifact_refs 包含旧判，批改还引用质检 task_id。payload.solution 保留盲解。初判来源必须展示“实验预置”。
- 质检 ok 是建议。只有批改 ok 能给出 points 和 score。证据缺失、无效摘录、意见不一致或不确定时返回 blocked / pending，可直接将 blocked 质检传给 apply_result。格式错误返回 error，客户端异常上抛，A 记录故障并保留冻结，禁止回退成预设分数。
- Attempt.case_data 保留原始输入，Grade 保存不可覆盖的版本，LearningState.active_grade_id 决定当前贡献，ReviewEvent.change 保存冻结、撤回和前后状态。用 (session_id, grade_id) 查版本，(session_id, "result:" + task_id) 查处置记录。所有样例引用均限当前会话。查询前 A 必须校验用户和课程权限。
- B 仅 flush。相同任务与相同回执返回原结果，内容冲突或已结案后新判分被拒绝。A 在模型调用前按 request_id 去重，落库前检查实时版本。首次并发建档冲突由 A 回滚后重读。冻结事件只记录一次，重放返回当时快照，刷新以 LearningState 为准。
- 本阶段限定每会话一份 C4 原答。未解决争议允许同一快照再次复核。补发缺失条款涉及快照变更，当前用新实验会话复现，未实现在线补证和跨题长期学情。
