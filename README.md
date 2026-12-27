# 智学 · 多智能体学习会诊室

第一阶段将 A1 会诊页与 B1 质检、批改和学情存储接通。学生可以提交质疑，查看教练调度、角色回执，并沿引用回查原答、评分条款和材料。

[第一阶段收尾](系统设计/07_第一阶段收尾.md) · [第一阶段交接](系统设计/04_第一阶段交接说明_A与B.md) · [架构](系统设计/01_架构方案_v0.2.md) · [技术设计](系统设计/02_技术设计_v0.2.md)

## 本地运行

使用 Python 3.11、Node.js 24 和 npm 11。以下 PowerShell 命令从仓库根目录执行，使用 SQLite 验证课程和开发登录。

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest tests/ -q
$env:DATABASE_URL = 'sqlite+aiosqlite:///./local.sqlite3'
$env:INIT_MEDIA_BUCKET = 'false'
$env:AUTH_DEV_LOGIN = 'true'
$env:CONSULTATION_MODE = 'demo'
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
Invoke-RestMethod -Method Post -Uri "$api/courses" -Headers $headers -ContentType application/json -Body '{"title":"C4 Demo"}'
Invoke-RestMethod -Uri "$api/courses"
```

上传依赖 MinIO。完整环境在仓库根运行 `docker compose up -d` 启动 PostgreSQL、Redis、MinIO，在新终端用 backend/.env.example 的配置启动后端。SQLite 与 PostgreSQL 各自保存课程。开发登录仅用于本地。

## 浏览器演示

1. 首页进入 **C4 Demo** 课程，点 **进入学习会诊室**，用开发码 `dev-a0` 登录。
2. 在「演示案例」选择改判、维持原判或待核实，点 **开始会诊**，填入「请核对原答是否满足 R1」并提交。
3. 查看复核记录，点击引用定位题目依据，核对最终分数或暂停计入学情的提示。
4. 刷新会诊 URL 检查记录恢复。登录失效时用同一个开发码重新登录。用 **开启新会诊** 验证其余变体。

## A1 / B1 接入

启动后端前设置 `CONSULTATION_MODE=demo`（PowerShell 用 `$env:CONSULTATION_MODE = 'demo'`）启用 C4 离线演示。演示用预置回执，默认不发模型请求。

模型模式使用 B1 案例与角色，通过支持 JSON 对象响应的 Chat Completions HTTP 接口完成复核。启动前设置 `CONSULTATION_MODE=model`、`CONSULTATION_MODEL_URL`（完整请求地址）、`CONSULTATION_MODEL_NAME`，按服务需要配置 `CONSULTATION_MODEL_API_KEY`。每次调用的结果和可用 Token 用量可从会诊的 `model_call` 事件查看。缺失用量为 `null`。

以 ChatECNU 为例，先在本地设置 `ECNU_CHAT_API_KEY`。按上文完成后端安装并设置 SQLite 和登录环境变量，在运行 Uvicorn 前用下列配置覆盖演示模式。模型模式仍使用合成 C4 题目和预置初判。[ChatECNU 接口说明](https://developer.ecnu.edu.cn/vitepress/llm/api/completions.html)

```powershell
$env:CONSULTATION_MODE = 'model'
$env:CONSULTATION_MODEL_URL = 'https://chat.ecnu.edu.cn/open/api/v1/chat/completions'
$env:CONSULTATION_MODEL_NAME = 'ecnu-max'
$env:CONSULTATION_MODEL_API_KEY = $env:ECNU_CHAT_API_KEY
$env:CONSULTATION_MODEL_TIMEOUT = '45'
```

[公共类型](backend/app/schemas/consultation/contracts.py) · [角色入口](backend/app/services/consultation/runtime/roles.py) · [模型替身](backend/app/services/consultation/runtime/testing.py) · [三份回执](backend/tests/consultation/fixtures/receipts.json) · [可运行示例](backend/tests/consultation/runtime/test_contracts.py)

在 backend 运行 `python -m pytest tests/consultation/runtime/test_contracts.py -q`。B 在 app/services/consultation/domain/ 实现 handlers.py、cases.py、state.py，使用 `async def inspector(task, context)` 和 `async def grader(task, context)`。A 在集成时调用 `context.register("inspector", inspector)` 和 `await run_role("inspector", task, context)`。每次运行创建独立 RoleContext。

模型请求用 `await context.model_client.generate(ModelRequest(role=..., task_id=..., prompt=...))`，返回 ModelResponse。测试传入按调用顺序排列的 ModelResponse 列表构造 FakeModelClient，可通过 requests 核查盲解输入。业务结论用 payload.verdict，缺依据时返回 blocked 和 pending。CaseInput.rubric 可为 None。StateChange.active_grade_id 在暂停判分时可为 None。

## 来源

基于 [TinjiYDon/zhixue-multimodal](https://github.com/TinjiYDon/zhixue-multimodal) 的本地 zhixue-multimodal-main 快照，复用 FastAPI、Vue、UniApp、基础设施和相关资料。上游快照未携带 Git 提交号。[上游 MIT 许可](THIRD_PARTY/zhixue/LICENSE) · [上游说明存档](docs/upstream/README.md) · [团队许可](LICENSE)
