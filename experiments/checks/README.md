# B3 离线判定与证据复算

依据 [第三阶段交接说明](../../系统设计/12_第三阶段交接说明_A与B.md) 第 2–4 节。评测器使用 Python 标准库，实测 Python 3.12。读取一个 manifest、单次运行目录或批次。不会启动后端、读取模型配置、访问网络或写回原始记录。工作台复验是另一个命令，需要后端开发依赖。

- [实测与给 A 的 PR 说明](HANDOFF.md)
- [六角色输入、输出与通过条件](evidence/standalone.json)
- [独立产物导入全链路](evidence/provenance.json)
- [C4 三条回归](evidence/variants.json)

## 复现

以下命令均在仓库根执行。A3 合并前，可用单独检出的 a8d0d43 提供样例和矩阵。无需切换当前 B 分支。若已合并 A3，可把 $a 直接设为当前仓库根。

~~~powershell
$py = (Resolve-Path backend/.venv/Scripts/python.exe).Path
& $py -m unittest experiments.checks.test_checks
& $py experiments/checks/replay.py
& $py experiments/checks/alternates.py

git fetch origin feat/eval-runner
$a = Join-Path $env:TEMP ("a3-" + [guid]::NewGuid())
git worktree add --detach $a a8d0d43
& $py -m experiments.checks "$a/experiments/runner/examples/c4-demo" --out experiments/runs/b3-normal
& $py -m experiments.checks "$a/experiments/runner/examples/missing-evidence" --out experiments/runs/b3-failure
# 上一条应返回 1。接着以 A 的演示运行器生成独立批次。
Push-Location $a
& $py experiments/runner/run.py
Pop-Location
$env:B3_BATCH = (Get-ChildItem "$a/experiments/runs/a3-demo-*" -Directory | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
& $py -m experiments.checks $env:B3_BATCH --matrix --out experiments/runs/b3-audit
& $py -m unittest experiments.checks.test_checks -v
~~~

未设 B3_BATCH 时 19 项本地测试，跳过 8 项依赖 A3 矩阵的联调测试。replay.py 可加参数 --root 指向干净克隆，alternates.py 将同一路径作为位置参数。两者分别写 experiments/runs/b3-replay.json 和 b3-alternates.json，使用进程内 SQLite。复验以独立 Python 进程执行，避免与已加载业务配置共用进程。

输出目录可按批次更换，默认 experiments/runs/b3-audit。report.md 每行链接到同目录树中的 verdict.json，report.json 包含每次判定、配对原因和分阶段分策略指标。用 record_path 回到原始批次。event:N 对应同次 events.jsonl 的 seq，文件名后的 #/ 表示从根开始的 JSON 指针，数组从 0 起算。文件名按 manifest.files 解析。重复执行会更新同一输出目录中的派生文件。

默认退出码 0 表示检查执行完毕且无明确失败，仍可能需要复核。1 表示失败、未触发或批次错误。2 表示参数或读取错误。--matrix 要求有 index.csv、同一阶段、每个重复编号包含四个可比对。--strict 对待复核也返回 1。正式验收一起使用两个开关，并自行确认 phase=formal。

## 固定判据与证据抽查顺序

[判据代码](cases.py) 使用本地 [案例](../cases) 的 case.json 或 base.json、expected.json 作为基准。更改规则或案例后，重新执行两组，重新核对记录。缺项、断链和损坏不能缩小分母。[计量](ledger.py) 与业务判据分开，采集成功 recorded 不能直接算通过。

|适用|预设检查与来源|人工复核|
|---|---|---|
|全案 3 项|snapshot 对齐 input、criteria、创建信息和摘要会话。script 核对 interventions 的触发序号、请求、受理及学生事件。end 核对停止原因、终态和未决项|比对两组使用的模型设置、权限、时钟、输入与演示来源|
|C1–C3 各加 1 项|records 按 task_id 关联公开回执与 education_records 的角色、会话、材料位置和版本|确认讲义页码、引用段落和题目版本属于当前会话|
|C1 共 11 项|两次放行各核对题干、选项、评分规则和 v1，再核对两次独立 B 作答及批改。第 1 次概念错，第 2 次正确。另查 correction、mis_p、review 三项|核读 m1.p1、核验原句与变式。误解按 open → explained → verifying → consolidated 转移，纠正、练习、验证均指回本轮。p_value 巩固中、mean 已掌握，复习日 2026-12-30|
|C2 共 8 项|change 检查首版两项计划后先改条件。plan 查 v2 和考试日 2026-12-28，保留 p_value、取消 errors、30 分钟。dispatch 追首个任务及回执。retention 比原始 att1 错题和 mean|检查改条件原文、取消原因、保留项仍可用。放行首题并等待即取快照|
|C3 共 9 项|inject 取首份内置 q_0099 v1。reject 核盲解和复核 A/C、两项引用和讲义。isolation 核旧题未发、未答、未改变学情。revision 逐版连接退回理由。release 核复检、题面与放行|比对 A 和 C 同义，独立重解修订题。公开端答前不泄露选项依据。等待首份合格修订题作答即取快照|
|C4 共 9 项|preset 取原答、R1 错扣和质疑。freeze 先冻结。regrade 核原答及规则、2/2。withdraw 核 grade_01 和 mis_01 撤回、grade_02 生效及无关项。once 查有效作答明细。trace 由摘要回查状态和批改，再查质检|逐字核对“假定零假设成立”和 R1，确认未把复核算成第二次学习。维持或待核实需保留真实结果|

脚本匹配失败不得临时换答案。C2、C3 的 waiting 只在规定快照点成立。替换输入用 [C1 首题 A](../cases/c1/alternate.json)、[C2 改 15 分钟](../cases/c2/alternate.json)、[C3 单解题](../cases/c3/alternate.json)、[C4 维持及缺 R1](../cases/c4/variants.json)。它们用于单独回归，不能混入主矩阵。

## 计量和人工复核

- 逐项 pass、fail、not_triggered。未适用指标在 applicability 标 not_applicable。明确结果不符仍可能证据完整。缺必要证明时查 reason 与 refs。C4 无计数明细时 once 的证据检查失败，若其余链条正常，以 pending_evidence 标识，整例待复核。
- [汇总](report.py) 分开统计不同阶段和策略。完整率分母为预设必查数。仅 C3 歧义草题与 C4 错判属于预置错误。C1 学生答错属于脚本行为，C2 改条件属于外部干预。发现、拦截、进入最终学情或结论分别按确认注入数统计。C2 应保留 2 项。分母为零、无法判断的比例用 null。质量分子仅计人工确认通过，结合 pending 看尚未完成的核查。
- 计费按 source=model 的唯一 usage_id，对照 model_call 和 usage.jsonl。质检两阶段分别计请求，call_index_in_task 是请求顺序。重试取 receipt.retries，C4 当前未给重试明细。失败请求保留。Token 按方向拆已知小计和未知次数。规则教练、空轮不计费。C1–C3 按有效 decision，C4 按专家回执计派单。失败在回执前的 C4 派单需 A 补证。
- 同阶段、案例、pair_id 和 repeat 配对。排除随机请求、会话、运行时间和策略差异，答题版本仍要匹配。模型、提交、输入、初始状态、判据和干预不一致时记录原因。两组用量完整且固定组总量大于零，节约率才为（固定 − 动态）/ 固定。重复尝试不自动选优。
- 人工阅读后按 run_id 建立独立 JSON 对象，每项含 reviewer、note、decision（pass 或 fail）及 verdict.json 中的 fingerprint。使用 --reviews 文件路径重新执行。指纹绑定输入记录和逐项判断，用于避免沿用过期意见。未签字时 reviewer 为 null。人工通过不能覆盖机器失败或缺证，人工否决能将整例判失败。请勿把样例审核人当作真实签字。
