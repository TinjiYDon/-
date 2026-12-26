# 智学学习会诊室 · A0

先读 README.md 和 系统设计/04_第一阶段交接说明_A与B.md。docs/upstream 是上游历史资料。

- A 维护公共类型、runtime、会话、模型注册、路由、登录客户端、Web 入口和依赖。A1 使用 feat/session-c4。
- B 维护 domain、consultation_learning.py、experiments/cases/c4 与对应测试。B1 使用 feat/domain-c4。
- 从已合入 A0 的 main 创建短分支，双方通过 PR 互审。修改公共契约时同步更新样例和测试。
- 在 backend 执行 python -m pytest tests/ -q，在 web 执行 npm run build。单测显式注入 FakeModelClient，真实运行需标明模型与用量来源。
- 仅提交脱敏配置与可复现样例。历史设计、许可与来源说明随项目保留。
