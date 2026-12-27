<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { samples, run, type Receipt, type Sample, type ImportRef } from "../../api/learning";
const props = defineProps<{ courseId: string }>();
const emit = defineEmits<{ (e:"import", ref:ImportRef):void }>();
const roles = [
  ["coach","学习教练","plan"],["knowledge","知识梳理","map"],["author","智能出题","draft"],
  ["inspector","独立质检","inspect"],["grader","批改纠错","grade"],["verifier","资料核验","verify"]
];
const role = ref(roles[0]), library = ref<Sample[]>([]), selected = ref(0);
const sample = computed(() => library.value[selected.value]);
const busy = ref(false), error = ref(""), input = ref(""), hint = ref(false), minutes = ref(30);
const level = ref("weak"), report = ref<Receipt>(), questionRun = ref<Receipt>();
const question = computed(() => questionRun.value?.artifacts[0]);
const target = computed(() => question.value && questionRun.value ? {
  run_id: questionRun.value.run_id, artifact_id: question.value.artifact_id, version: question.value.version
} : undefined);
const accepted = computed(() => questionRun.value?.result.payload.verdict === "approve");
const rejected = computed(() => questionRun.value?.result.payload.verdict === "reject");
const output = computed(() => report.value?.result.payload.details ?? {});
const plan = computed(() => output.value.plan as {reason:string;items:{task_id:string;topic:string;minutes:number}[]} | undefined);
const concepts = computed(() => output.value.concepts as {name:string;definition:string;quote:string;prerequisites:string[]}[] | undefined);
const marks = computed(() => output.value.marks as {criterion:string;earned:number;maximum:number;reason:string}[] | undefined);
const details = computed(() => Object.entries(output.value).filter(([k]) =>
  !["materials","parents","locations","question","target","answer","session_id","constraint_version",
    "plan","concepts","marks","topic","attempt_id"].includes(k)));
const names:Record<string,string> = { concepts:"知识点", inferences:"推测", plan:"复习计划", topic:"主题",
  stem:"题目",marks:"评分明细",feedback:"反馈",misconception:"误解建议",score:"得分",maximum:"满分",
  hint_used:"使用提示",reason:"理由",quote:"讲义摘录",relation:"判断",claim:"待核验内容",missing:"缺失依据",
  model:"模型", error_type:"错误类型" };
function display(value:unknown) {
  if (Array.isArray(value)) return value.join("、") || "无";
  if (value == null) return "无";
  if (typeof value === "boolean") return value ? "是" : "否";
  const labels:Record<string,string> = {none:"无",concept:"概念错误",calculation:"计算错误",other:"其他",
    support:"讲义支持",conflict:"与讲义冲突",insufficient:"依据不足"};
  return labels[String(value)] ?? String(value);
}
function clear() { report.value = questionRun.value = undefined; error.value = input.value = ""; hint.value = false; }
watch([selected, () => props.courseId], clear);
watch(role, () => { input.value = error.value = ""; report.value = undefined; });
onMounted(async () => { try { library.value = await samples(); } catch { error.value = "无法加载课程，请确认已登录并接入工作台接口。"; } });
async function execute(revise = false) {
  if (busy.value || !sample.value) return;
  const [name,,action] = role.value;
  const m = sample.value.material;
  const p:Record<string,unknown> = {topic:m.topic,materials:[m]};
  if (name === "coach") Object.assign(p, {constraints:{scope:[m.topic], available_minutes:minutes.value}, learner_state:{[m.topic]:level.value}});
  if (name === "author") Object.assign(p, {goal:input.value || sample.value.label, difficulty:"基础",mistake:"常见概念混淆"});
  if (name === "inspector" && !target.value) p.sample = m.topic;
  if (name === "grader") Object.assign(p, {answer:input.value,hint_used:hint.value});
  if (name === "verifier") p.claim = input.value;
  if (revise || name === "inspector" || name === "grader") p.import_ref = target.value;
  error.value = ""; busy.value = true; report.value = undefined;
  const course = props.courseId;
  try {
    const result = await run(course, name, revise ? "revise" : action, p, [m.id], crypto.randomUUID());
    if (course !== props.courseId) return;
    report.value = result;
    if (result.artifacts[0]?.kind === "question") questionRun.value = result;
  } catch (err) { error.value = err instanceof Error ? err.message : "运行失败，请重试"; }
  finally { busy.value = false; }
}
</script>
<template>
  <main class="studio">
    <header><div><small>独立练习　/　六角色</small><h1>学习工作台</h1></div>
      <span>独立档案 · 仅 p 值合成样例可导入会诊</span></header>
    <nav aria-label="选择角色">
      <button v-for="r in roles" :key="r[0]" :disabled="busy" :aria-pressed="role[0]===r[0]" @click="role=r">{{ r[1] }}</button>
    </nav>
    <p v-if="error" role="alert">{{ error }}</p>
    <div v-if="sample" class="columns">
      <section>
        <label>练习资料
          <select v-model="selected" :disabled="busy">
            <option v-for="(s,i) in library" :key="s.material.id" :value="i">{{ s.course }} · {{ s.label }}</option>
          </select>
        </label>
        <blockquote v-if="role[0]!=='grader' || hint">{{ sample.material.text }}<footer>{{ sample.material.source }} · 第 {{ sample.material.page }} 页（改编）</footer></blockquote>
        <template v-if="role[0]==='coach'">
          <label>可用时间（分钟）<input v-model.number="minutes" type="number" min="1" max="600"></label>
          <label>当前水平<select v-model="level"><option value="weak">薄弱</option><option value="mastered">已掌握</option></select></label>
        </template>
        <p v-if="role[0]==='inspector'">{{ target ? "检查当前题目版本。" : "检查本节预设练习。先独立作答，再对照讲义。" }}</p>
        <p v-if="role[0]==='knowledge'">提取定义、前置关系与原文摘录。</p>
        <template v-if="role[0]==='grader'">
          <p v-if="!accepted">请先进入独立质检，取得放行版本。</p>
          <p v-else>{{ question?.data.stem }}<br><span v-for="(v,k) in (question?.data.options as Record<string,string>)" :key="k">{{ k }}. {{ v }}　</span></p>
          <label><input v-model="hint" type="checkbox"> 作答时使用过提示</label>
        </template>
        <label v-if="['author','verifier','grader'].includes(role[0])">{{ role[0]==='author'?'出题要求':role[0]==='grader'?'学生原答':'待核验判断' }}
          <textarea v-model="input" rows="3" maxlength="2000"></textarea>
        </label>
        <button class="go" :disabled="busy || (role[0]==='grader' && !accepted) || (['verifier','grader'].includes(role[0]) && !input.trim())" @click="execute()">{{ busy ? "运行中…" : "运行"+role[1] }}</button>
        <button v-if="role[0]==='author' && rejected" :disabled="busy" @click="execute(true)">按退回意见修订</button>
      </section>
      <section aria-live="polite"><h2>运行结果</h2>
        <div v-if="target" class="version">当前题目 · v{{ target.version }} · {{ accepted?"已放行":rejected?"已退回":"待审" }}
          <button :disabled="busy" @click="clear">清除选择</button>
          <button v-if="!rejected && sample.material.topic==='p_value'" @click="emit('import',target)">导入会诊室</button>
        </div>
        <p v-if="!report">选择角色并运行后，可在这里查看产物和引用。</p>
        <template v-else>
          <h3>{{ report.result.message }}</h3>
          <p v-if="report.usage.source==='demo' && report.result.role!=='coach'">本地演示使用固定练习，核验仅做原文匹配。自定义生成需要模型模式。</p>
          <template v-if="plan">
            <p>{{ plan.reason }}</p>
            <blockquote v-for="item in plan.items" :key="item.task_id">{{ sample.label }} · {{ item.minutes }} 分钟</blockquote>
          </template>
          <article v-for="c in concepts" :key="c.name">
            <b>{{ c.name }}</b><p>{{ c.definition }}</p>
            <small>前置知识　{{ display(c.prerequisites) }}</small><blockquote>“{{ c.quote }}”</blockquote>
          </article>
          <article v-for="m in marks" :key="m.criterion">
            <b>{{ m.criterion }}　{{ m.earned }} / {{ m.maximum }}</b><p>{{ m.reason }}</p>
          </article>
          <div v-for="[key,value] in details" :key="key">
            <b>{{ names[key] || key }}</b><pre>{{ display(value) }}</pre>
          </div>
          <p>依据　{{ report.result.evidence_refs.join(" · ") || "暂无公开引用" }}</p>
          <footer>运行编号　{{ report.run_id }}<br>产物　{{ report.artifacts.map(a=>a.artifact_id+" v"+a.version).join("、") || "无" }}<br>
            来源　{{ report.result.role==="coach" ? "规则教练" : report.usage.source==="demo" ? "内置样例演示（无模型）" : report.usage.source }} · {{ report.usage.calls }} 次调用 · 输入 {{ report.usage.input_tokens ?? "未知" }} / 输出 {{ report.usage.output_tokens ?? "未知" }} Token
          </footer>
        </template>
      </section>
    </div>
  </main>
</template>
<style scoped>
.studio{max-width:1100px;margin:auto;padding:clamp(14px,3vw,36px);color:#183834;background:#f2f6f5;line-height:1.6;overflow-wrap:anywhere}
header,nav,.version{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px}
h1,h2{margin:4px 0 14px} h2{font-size:18px} small,footer,header span{font-size:13px;color:#506a65}
button,select,input,textarea{font:inherit;border:1px solid #c5d7d1;padding:9px 12px;border-radius:8px;color:inherit;background:white;cursor:pointer}
button:disabled{opacity:.52;cursor:default}button:hover:not(:disabled){border-color:#157665}
nav button{flex:1;white-space:nowrap}button[aria-pressed=true],.go{background:#106555;color:white}
.columns{display:grid;grid-template-columns:1fr 1.15fr;gap:16px;margin-top:18px}
section{background:white;min-width:0;border-radius:14px;padding:22px;border:1px solid #dae5e1}
label{display:block;margin-bottom:16px;font-weight:600}select,textarea,input:not([type=checkbox]){box-sizing:border-box;width:100%;margin-top:6px;font-weight:400}
blockquote,.version{background:#edf6f3;border-radius:9px;padding:14px;margin:16px 0}
footer{margin-top:12px}pre{white-space:pre-wrap;font:inherit;background:#f6f8fa;padding:10px}
[role=alert]{color:#972e20}.go{margin-right:8px}
@media(max-width:740px){.columns{grid-template-columns:1fr}section{padding:14px}}
</style>
