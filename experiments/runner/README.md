# A3 本地演示运行器

按根 README 安装后端依赖，从仓库根运行。运行器在进程内启动正式 FastAPI 应用并使用独立临时 SQLite。

```powershell
.\backend\.venv\Scripts\python.exe experiments/runner/run.py
.\backend\.venv\Scripts\python.exe experiments/runner/run.py --case c3 --strategy round_robin
```

默认运行 C1–C4 和两种策略。每次生成独立会话，导出目录为 experiments/runs/a3-demo-*/，批次索引为 index.csv。C1 逐次匹配放行题面，C2 和 C3 在首道符合预期的题放行后取快照，C4 检查复核终态。样例和字段约定见 [examples](./examples/README.md)。

当前为 A3 第一批交付。正式模式还需接入固定候选的真实模型链路、配置冻结、整次运行超时与重跑、用量校验以及 B 的判定器。当前记录使用演示数据，不能用作正式对照。
