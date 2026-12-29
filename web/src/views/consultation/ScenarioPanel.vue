<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import EvidenceDetail from "../workbench/EvidenceDetail.vue";
import { ApiError } from "@/api/client";
import { groupApi, type GroupEvent, type GroupState } from "@/api/consultation";

const props = defineProps<{course:string; video?:boolean}>();
const emit = defineEmits<{failure:[unknown]; seek:[string]}>();
const route = useRoute(), router = useRouter();
const sid = computed(() => String(route.query.group || ""));
const caseId = ref("c1"), strategy = ref("dynamic"), text = ref(""), role = ref("");
const minutes = ref(30), exam = ref(""), onlyP = ref(true);
const run = ref(String(route.query.run || "")), artifact = ref(String(route.query.artifact || ""));
const version = ref(Number(route.query.version || 1));
const record = ref("");
const levels:Record<string,string> = {weak:"薄弱",consolidating:"巩固中",mastered:"已掌握",untested:"未测"};
function inspectEvidence(id:string) {
  record.value=id;
  document.getElementById("evidence")?.scrollIntoView({behavior:"smooth",block:"center"});
}
const state = ref<GroupState>(), events = ref<GroupEvent[]>([]);
const busy = ref(false), error = ref(""), reload = ref(0);
const roles:Record<string,string> = {coach:"学习教练", knowledge:"知识梳理", author:"出题",
  inspector:"独立质检", grader:"批改", verifier:"资料核验"};
const names:Record<string,string> = {...roles, student:"我",system:"系统"};
const statuses = {ready:"计划已生成",processing:"讨论中",waiting:"等待作答",paused:"已暂停",
  completed:"已结束",needs_review:"待核实",failed:"失败"};
const plans = computed(() => events.value.filter(e => e.kind === "plan"));
const question = computed(() => [...events.value].reverse().find(e => e.payload.stem)?.payload);
const active = computed(() => state.value && ["ready","processing","waiting","paused"].includes(state.value.status));
let retry: {key:string; request_id:string}|undefined;

function fail(e:unknown) {
  if (e instanceof ApiError && e.status === 401) emit("failure", e);
  else error.value = e instanceof ApiError ? e.message : "请求失败，请刷新或重试。";
}
watch(sid, () => { events.value=[]; state.value=undefined; retry=undefined; text.value=""; record.value=""; });
watch([sid,reload], ([id],_,cleanup) => {
  if(!id) return;
  const controller = new AbortController();
  let timer:number;
  cleanup(() => { controller.abort(); window.clearTimeout(timer); });
  async function poll() {
    try {
      const current = await groupApi.summary(id, controller.signal);
      const batch = await groupApi.events(id, events.value.at(-1)?.seq ?? 0, controller.signal);
      if(controller.signal.aborted) return;
      state.value=current;
      events.value.push(...batch);
      if(current.status==="processing") timer=window.setTimeout(poll,650);
    } catch(e) { if(!controller.signal.aborted) fail(e); }
  }
  void poll();
},{immediate:true});

async function start() {
  busy.value=true; error.value="";
  try {
    const data = await groupApi.start(props.course, {
      case_id:caseId.value, strategy:strategy.value, mode:"review", goal:"复习假设检验",
      constraints:{available_minutes:60, scope:caseId.value==="c2"?["p_value","errors"]:["p_value"]},
      imports:run.value?[{run_id:run.value,artifact_id:artifact.value,version:version.value}]:[],
    });
    run.value=""; artifact.value=""; version.value=1;
    await router.push({query:{room:"group",group:data.session_id}});
  } catch(e) { fail(e); } finally { busy.value=false; }
}

async function send(kind:string, content:string, payload?:unknown) {
  if(busy.value) return;
  busy.value=true; error.value="";
  const key=JSON.stringify([sid.value,kind,content,payload]);
  if(retry?.key!==key) retry={key, request_id:crypto.randomUUID()};
  try {
    await groupApi.send(sid.value,{kind,content,payload,request_id:retry.request_id});
    retry=undefined; text.value=""; reload.value++;
  } catch(e) { fail(e); } finally { busy.value=false; }
}
function change() {
  const scope=onlyP.value?["p_value"]:["p_value","errors"];
  const content=[exam.value && exam.value+" 考试", "剩 "+minutes.value+" 分钟",
    onlyP.value?"只复习 p 值":"复习 p 值与两类错误"].filter(Boolean).join("，");
  void send("change_constraints", content, {scope,available_minutes:minutes.value,exam_date:exam.value||undefined});
}
function postMessage() {
  const content = text.value.trim();
  if (!props.video && !role.value && /分钟|明天考|只复习/.test(content)) {
    const duration = content.match(/(\d+)\s*分钟/);
    if (duration) minutes.value = Number(duration[1]);
    if (content.includes("明天考")) {
      const tomorrow = new Date();
      tomorrow.setDate(tomorrow.getDate()+1);
      exam.value = [tomorrow.getFullYear(), String(tomorrow.getMonth()+1).padStart(2,"0"),
        String(tomorrow.getDate()).padStart(2,"0")].join("-");
    }
    if (/只复习\s*p/i.test(content)) onlyP.value=true;
    error.value="请核对复习条件，点击「应用并重排」后生效。";
    document.getElementById("replan")?.focus();
    return;
  }
  void send(role.value?"direct":"message",content,role.value||undefined);
}
function locate(reference:string) {
  if (props.video && reference.startsWith("video_")) return emit("seek", reference);
  if (reference.startsWith("event:") && events.value.some(e=>e.kind==="receipt" && reference==="event:"+e.seq)) record.value=reference;
  document.getElementById(reference)?.scrollIntoView({behavior:"smooth",block:"center"});
}
</script>

<template>
  <section class="group" id="goal">
    <form v-if="!video" class="card row" @submit.prevent="start">
      <select v-model="caseId" aria-label="案例" id="scenario">
        <option value="c1">C1 概念复习</option><option value="c2">C2 条件变化</option>
        <option value="c3">C3 歧义题 · 实验预置</option>
      </select>
      <select v-model="strategy" aria-label="策略">
        <option value="dynamic">动态调度</option><option value="round_robin">固定轮询</option>
      </select>
      <button id="create-group" :disabled="busy">新建会诊</button>
      <details><summary>{{ run ? "已选工作台草题 v"+version+"，新建后复检" : "导入工作台草题" }}</summary>
        <input v-model.trim="run" placeholder="运行编号" />
        <input v-model.trim="artifact" placeholder="产物编号" :required="!!run" />
        <input v-model.number="version" type="number" min="1" aria-label="产物版本" />
      </details>
    </form>
    <p v-if="video && state" class="notice">{{ state.usage.source==='model' ? '模型模式 · 使用所选字幕' : '字幕原句练习 · 本地规则演示' }} · 点击字幕引用可回看</p>
    <p v-else-if="video">正在读取会诊…</p>
    <p v-else class="notice">{{ state ? (state.usage.source==="model" ? "模型模式 · 真实请求" : "本地演示 · 固定样例，不消耗模型额度") : "创建后先核对计划，再开始讨论。工作台导入请选择 C1 的 p 值合成材料。" }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <div v-if="state" class="layout">
      <section class="card">
        <header class="row"><strong>{{ statuses[state.status] }}</strong>
          <span>{{ state.strategy==="dynamic"?"动态调度":"固定轮询" }}</span>
          <button class="light" @click="reload++">刷新</button>
        </header>
        <article v-for="e in events" :key="e.seq" :id="'event:'+e.seq" :class="e.kind">
          <small>#{{ e.seq }} · {{ names[e.author] || e.author }}
            <b v-if="e.payload.role"> → {{ names[e.payload.role] }}</b></small>
          <p>{{ e.content }}</p>
          <template v-if="e.kind==='state_change' && e.payload.after">
            <p v-if="video && e.payload.after['视频片段']">视频片段 · {{ levels[e.payload.after['视频片段']] }}</p>
            <p v-if="e.payload.after.p_value">p 值 · {{ levels[e.payload.before?.p_value || ''] }} → {{ levels[e.payload.after.p_value] }}</p>
            <p v-if="e.payload.after.errors">两类错误 · {{ levels[e.payload.after.errors] }}</p>
            <small v-for="(review,topic) in e.payload.after.reviews" :key="topic">
              {{ video ? topic : topic==='p_value'?'p 值':'两类错误' }}建议复习日 {{ review.next_review_at }}
            </small>
          </template>
          <button v-if="e.kind==='receipt'" class="ref trace-button" @click="inspectEvidence('event:'+e.seq)">查证据</button>
          <button v-for="reference in e.refs" :key="reference" class="ref" @click="locate(reference)">{{ video && reference.startsWith("video_") ? '回看字幕 '+reference.split('.p').at(-1) : reference }}</button>
        </article>
        <fieldset v-if="active" :disabled="busy">
          <div class="row">
            <button v-if="['ready','paused'].includes(state.status)" id="resume" @click="send('resume','继续讨论')">开始 / 继续</button>
            <button v-else class="light" @click="send('pause','暂停')">暂停</button>
            <button class="light" @click="send('finish','结束会诊')">结束会诊</button>
          </div>
          <template v-if="state.status!=='paused'">
            <p id="question" v-if="state.status==='waiting'">{{ question?.stem }}</p>
            <textarea v-model="text" placeholder="输入答案、问题或指定角色的任务" />
            <div class="row">
              <template v-if="state.status==='waiting'">
                <button id="answer" :disabled="!text.trim()" @click="send('answer',text,question?.artifact)">提交答案</button>
                <button class="light" :disabled="!text.trim()" @click="send('challenge',text)">质疑题目</button>
              </template>
              <select v-model="role" aria-label="指定角色"><option value="">群聊</option>
                <option v-for="(label,key) in roles" :key="key" :value="key">{{ label }}</option>
              </select>
              <button class="light" :disabled="!text.trim()" @click="postMessage">发送</button>
            </div>
          </template>
        </fieldset>
        <div v-else><h3>会诊小结</h3>{{ state.outcome }}
          <p v-for="u in state.unresolved" :key="u">{{ u }}</p>
          <button v-for="r in state.evidence_refs" :key="r" class="ref" @click="locate(r)">{{ r }}</button>
        </div>
      </section>
      <aside>
        <form v-if="active && !video" class="card" @submit.prevent="change">
          <h3>修改复习条件</h3>
          <label>剩余分钟 <input v-model.number="minutes" required min="1" type="number" /></label>
          <label>考试日期 <input v-model="exam" type="date" /></label>
          <label><input v-model="onlyP" type="checkbox" /> 只复习 p 值</label>
          <button id="replan" :disabled="busy">应用并重排</button>
        </form>
        <section class="card" v-for="p in [...plans].reverse()" :key="p.seq">
          <strong>复习计划 v{{ p.payload.constraint_version }}</strong>
          <p v-for="i in p.payload.items" :key="i.task_id">{{ video ? i.topic : i.topic==="p_value"?"p 值":"两类错误" }} · {{ i.minutes }} 分钟</p>
          <small v-if="p.payload.retained_refs?.length">保留 {{ p.payload.retained_refs.join('、') }}</small>
          <small v-if="p.payload.cancelled_refs?.length">取消 {{ p.payload.cancelled_refs.join('、') }}</small>
          <small v-if="p.payload.redo_refs?.length">重做 {{ p.payload.redo_refs.join('、') }}</small>
        </section>
        <div id="evidence"><EvidenceDetail v-if="record" :key="record+events.length" :session-id="sid" :record-id="record" /></div>
        <section v-if="!video" class="card">
          <strong>合成讲义 · 引用定位</strong>
          <p id="m1.p1">第 1 页 · p 值描述在零假设成立时，得到当前或更极端结果的概率。</p>
          <p id="m2.p2">第 2 页 · 第一类错误是错拒真实零假设，第二类错误是未拒绝错误的零假设。</p>
        </section>
        <small>{{ state.usage.source }} · {{ state.usage.calls }} 次模型调用 · 输入 {{ state.usage.input_tokens ?? '未知' }} / 输出 {{ state.usage.output_tokens ?? '未知' }} Token</small>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.group{color:#193943;overflow-wrap:anywhere}
.layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(270px,32%);gap:18px;align-items:start}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.card{background:white;border:1px solid #d6e4e4;border-radius:15px;padding:18px;margin-bottom:14px}
.notice,small{color:#47636d;display:block;line-height:1.7}
article{padding:12px 0;border-bottom:1px solid #edf1f1}
article p{margin:5px 0;white-space:pre-wrap}
.decision,.plan{color:#12635f}
button,select,input,textarea{font:inherit;padding:8px;border:1px solid #cbdedc;border-radius:8px;max-width:100%;box-sizing:border-box}
button{cursor:pointer;background:#12665f;color:white}
.light,.ref{background:#eef7f6;color:#13645d}
.ref{font-size:12px;margin:2px;padding:3px 6px}
button:disabled{opacity:.55;cursor:default}
label,textarea{display:block;margin:12px 0}
textarea{width:100%;min-height:78px}
fieldset{border:0;padding:12px 0;margin:0;min-width:0}
[role=alert]{color:#a33320}
@media(max-width:760px){.layout{grid-template-columns:1fr}}
</style>
