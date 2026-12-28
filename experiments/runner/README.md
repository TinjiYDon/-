# A3 双策略运行器

按根 README 安装后端依赖，从仓库根运行。运行器在进程内启动正式 FastAPI 应用并使用独立临时 SQLite。

```powershell
.\backend\.venv\Scripts\python.exe experiments/runner/run.py
.\backend\.venv\Scripts\python.exe experiments/runner/run.py --case c3 --strategy round_robin
```

默认运行 C1–C4 和两种策略。每次生成独立会话，导出目录为 experiments/runs/a3-demo-*/，批次索引为 index.csv。C1 逐次匹配放行题面，C2 和 C3 在首道符合预期的题放行后取快照，C4 检查复核终态。样例和字段约定见 [examples](./examples/README.md)。

## 真实模型预实验

启动前在当前环境设置 ECNU_CHAT_API_KEY。运行器使用 ChatECNU ecnu-max，单次模型请求超时为 45 秒。批次按案例交替先运行动态组和固定组。

```powershell
.\backend\.venv\Scripts\python.exe experiments/runner/run.py --phase pilot
.\backend\.venv\Scripts\python.exe -m experiments.checks <批次目录> --matrix --out experiments/runs/pilot-audit
```

C1 固定使用两道已编写候选题，选用动作保留派单记录，消耗零次模型请求。两组仍独立质检、批改和核验。C4 的 input.json 保存案例模板，artifacts.json 的 runtime_input 保存本次接口实际使用的初始数据。模型模式还按数据库中与学情关联的生效判分导出 effective_attempts。演示模式沿用公开快照。

业务未达到运行器终点时，保存当次记录并继续后续组合。每次重跑生成新的批次，方便保留失败记录。当前模型调用受请求超时及会诊预算约束，整轮硬截止时间和自动断点续跑仍待补齐。

双方复核预实验并冻结代码、配置与判据后，在干净提交上使用 `--phase formal`。评测器使用 `--matrix --strict`，人工审核按 B3 说明写入独立记录。[查看 B3 判定与复算](../checks/README.md)

## A3 与 B3 联调记录

批次 a3-pilot-0802f9882308 使用 ChatECNU ecnu-max。以下是一次预实验的实际请求数与总 Token。C1 固定候选的选用计入派单，未产生模型费用。

| 案例 | 动态请求数 | 动态 Token | 轮询请求数 | 轮询 Token | 每组可定位证据 |
|---|---:|---:|---:|---:|---:|
| C1 | 8 | 4154 | 8 | 4124 | 11/11 |
| C2 | 3 | 2054 | 4 | 2703 | 8/8 |
| C3 | 5 | 2850 | 8 | 5092 | 9/9 |
| C4 | 5 | 2290 | 5 | 2353 | 9/9 |

合计 46 次请求。八次都达到预定采集点，离线复算无配对错误，业务结果待人工核查。C4 从生效判分导出 att_01 对应 grade_02，旧误解保留为撤回状态。B3 复算同时支持演示回执与模型回执。原始批次和复算报告在本地 experiments/runs 下，批次目录名后加 -audit 可找到报告。预实验使用尚在开发的代码，仅供检验流程。
