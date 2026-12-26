# 智学 · 多智能体学习会诊室

A0 提供智学课程系统、角色调用接口与离线契约测试。会诊页面和 C4 复核流程由 A1、B1 及后续集成实现。

[第一阶段交接](系统设计/04_第一阶段交接说明_A与B.md) · [架构](系统设计/01_架构方案_v0.2.md) · [技术设计](系统设计/02_技术设计_v0.2.md) · [分工](系统设计/03_GitHub分工与协作_v0.2.md)

## 本地运行

使用 Python 3.11、Node.js 24 和 npm 11。以下 PowerShell 命令从仓库根目录执行，使用 SQLite 验证课程和开发登录。

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest tests/ -q
$env:DATABASE_URL = 'sqlite+aiosqlite:///./local.sqlite3'
$env:INIT_MEDIA_BUCKET = 'false'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

另开终端启动 Web。

```powershell
Set-Location web
npm ci
npm run build
npm run dev
```

浏览器访问 http://localhost:5173 和 http://localhost:8000/docs 。在第三个 PowerShell 终端创建一门课程后刷新首页。

```powershell
$api = 'http://localhost:8000/api/v1'
$login = Invoke-RestMethod -Method Post -Uri "$api/auth/login" -ContentType application/json -Body '{"code":"dev-a0"}'
$headers = @{Authorization = "Bearer $($login.access_token)"}
Invoke-RestMethod -Method Post -Uri "$api/courses" -Headers $headers -ContentType application/json -Body '{"title":"A0 demo"}'
Invoke-RestMethod -Uri "$api/courses"
```

上传依赖 MinIO。完整环境在仓库根运行 `docker compose up -d` 启动 PostgreSQL、Redis、MinIO，在新终端用 backend/.env.example 的配置启动后端。SQLite 与 PostgreSQL 各自保存课程。开发登录仅用于本地。

## A1 / B1 接入

[公共类型](backend/app/schemas/consultation/contracts.py) · [角色入口](backend/app/services/consultation/runtime/roles.py) · [模型替身](backend/app/services/consultation/runtime/testing.py) · [三份回执](backend/tests/consultation/fixtures/receipts.json) · [可运行示例](backend/tests/consultation/runtime/test_contracts.py)

在 backend 运行 `python -m pytest tests/consultation/runtime/test_contracts.py -q`。B 在 app/services/consultation/domain/ 实现 handlers.py、cases.py、state.py，使用 `async def inspector(task, context)` 和 `async def grader(task, context)`。A 在集成时调用 `context.register("inspector", inspector)` 和 `await run_role("inspector", task, context)`。每次运行创建独立 RoleContext。

模型请求用 `await context.model_client.generate(ModelRequest(role=..., task_id=..., prompt=...))`，返回 ModelResponse。测试传入按调用顺序排列的 ModelResponse 列表构造 FakeModelClient，可通过 requests 核查盲解输入。业务结论用 payload.verdict，缺依据时返回 blocked 和 pending。CaseInput.rubric 可为 None。StateChange.active_grade_id 在暂停判分时可为 None。

## 来源

基于 [TinjiYDon/zhixue-multimodal](https://github.com/TinjiYDon/zhixue-multimodal) 的本地 zhixue-multimodal-main 快照，复用 FastAPI、Vue、UniApp、基础设施和相关资料。上游快照未携带 Git 提交号。[上游 MIT 许可](THIRD_PARTY/zhixue/LICENSE) · [上游说明存档](docs/upstream/README.md) · [团队许可](LICENSE)
