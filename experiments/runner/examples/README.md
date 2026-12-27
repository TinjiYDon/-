# A3 导出样例

- c4-demo 为真实应用在本地 demo 的一次完整导出，包含复核和最终结论。真实模型调用数为零。
- missing-evidence 为故意构造的失败样例，用于检测证据缺失、失败请求与未知 Token。不得计入正式实验。
- 判定器以 manifest 为入口，读取同级 input、criteria、events、artifacts、summary、interventions 和 usage。按交接说明另写 verdict.json。记录状态 recorded 表示采集完成，业务结果由 B 的判据判定。
- usage 中 source=model 的请求计实际模型调用。call_index_in_task 是同一任务的请求顺序，质检两阶段分别记录。失败请求可有未知 Token。示例不含真实学生数据。
