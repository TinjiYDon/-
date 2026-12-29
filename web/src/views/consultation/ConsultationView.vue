<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import WorkbenchView from "../workbench/WorkbenchView.vue";
import type { ImportRef } from "@/api/learning";
import ScenarioPanel from "./ScenarioPanel.vue";
import VideoLesson from "./VideoLesson.vue";
import { ApiError, getAccessToken, loginWithCode, setAccessToken } from "@/api/client";
import {
  createConsultation, getEvents, getSummary, submitChallenge,
  type ReviewEvent, type Summary, type Variant,
} from "@/api/consultation";

const route = useRoute();
const router = useRouter();
const courseId = computed(() => String(route.params.id));
const sessionId = computed(() => typeof route.query.session === "string" ? route.query.session : "");
const loggedIn = ref(Boolean(getAccessToken()));
const code = ref("");
const variant = ref<Variant>("overturn");
const strategy = ref("dynamic");
const challenge = ref("");
const pending = ref<{ id: string; content: string }>();
const summary = ref<Summary>();
const events = ref<ReviewEvent[]>([]);
const busy = ref(false);
const loading = ref(false);
const error = ref("");
const reload = ref(0);

const variants: Record<Variant, string> = {
  overturn: "改判", uphold: "维持原判", pending: "待核实",
};
const statuses = {
  ready: "等待质疑", processing: "复核中", completed: "复核完成",
  needs_review: "待核实", failed: "复核失败",
};
const authors: Record<string, string> = {
  coach: "学习教练", inspector: "独立质检", grader: "批改纠错", system: "系统",
};
const knowledgeStates: Record<string, string> = {
  weak: "薄弱", needs_review: "待核实", consolidating: "巩固中", mastered: "已掌握",
};
const snapshot = computed(() => summary.value?.initial_state);
const change = computed(() => summary.value?.state_change);
const updatedGrade = computed(() => {
  const receipt = events.value.find(event => event.kind === "receipt" && event.author === "grader");
  const data = receipt?.payload.payload as { score?: number; max_score?: number } | undefined;
  return data?.score == null ? undefined : `${data.score}/${data.max_score ?? snapshot.value?.initial_grade.max_score}`;
});

function showError(cause: unknown) {
  if (cause instanceof ApiError && cause.status === 401) {
    setAccessToken("");
    loggedIn.value = false;
    error.value = "登录已失效。请用创建该会诊时的开发码重新登录。";
    return;
  }
  error.value = cause instanceof ApiError ? cause.message : "无法连接后端，请确认服务已启动后重试。";
}

watch([sessionId, loggedIn], () => {
  summary.value = undefined;
  events.value = [];
  pending.value = undefined;
  challenge.value = "";
});

watch([sessionId, loggedIn, reload], ([id, active], _, onCleanup) => {
  if (!id || !active) {
    loading.value = false;
    return;
  }
  const controller = new AbortController();
  let timer: number | undefined;
  onCleanup(() => {
    controller.abort();
    window.clearTimeout(timer);
  });

  async function sync() {
    try {
      const current = await getSummary(id, controller.signal);
      const lastSeq = events.value.at(-1)?.seq ?? 0;
      const batch = await getEvents(id, lastSeq, controller.signal);
      if (controller.signal.aborted) return;
      summary.value = current;
      events.value.push(...batch);
      if (current.status === "processing") timer = window.setTimeout(sync, 750);
    } catch (cause) {
      if (!controller.signal.aborted) showError(cause);
    } finally {
      if (!controller.signal.aborted) loading.value = false;
    }
  }

  loading.value = !summary.value;
  void sync();
}, { immediate: true });

async function login() {
  busy.value = true;
  error.value = "";
  try {
    const result = await loginWithCode(code.value.trim());
    setAccessToken(result.access_token);
    loggedIn.value = true;
    code.value = "";
  } catch (cause) {
    showError(cause);
  } finally {
    busy.value = false;
  }
}

async function start() {
  busy.value = true;
  error.value = "";
  try {
    const created = await createConsultation(courseId.value, variant.value, strategy.value);
    await router.push({ query: { session: created.session_id } });
  } catch (cause) {
    showError(cause);
  } finally {
    busy.value = false;
  }
}

async function send() {
  const id = sessionId.value;
  pending.value ??= { id: crypto.randomUUID(), content: challenge.value.trim() };
  busy.value = true;
  error.value = "";
  try {
    await submitChallenge(id, pending.value.id, pending.value.content);
    if (id === sessionId.value) {
      pending.value = undefined;
      challenge.value = "";
      reload.value += 1;
    }
  } catch (cause) {
    if (id === sessionId.value) {
      showError(cause);
      if (cause instanceof ApiError && cause.status === 409) reload.value += 1;
    }
  } finally {
    busy.value = false;
  }
}

async function importQuestion(ref:ImportRef) {
  await router.push({query:{room:"group", run:ref.run_id, artifact:ref.artifact_id, version:String(ref.version)}});
}

function refresh() {
  error.value = "";
  reload.value += 1;
}

function authorLabel(event: ReviewEvent) {
  return event.kind === "challenge" ? "学生" : authors[event.author] ?? event.author;
}

function hasEvidence(ref: string) {
  if (!snapshot.value) return false;
  if (ref.startsWith("event:")) return events.value.some(event => ref === `event:${event.seq}`);
  if (ref === "att_01.answer" || ref === snapshot.value.initial_grade.id) return true;
  if (snapshot.value.materials.some(material => material.id === ref)) return true;
  return Object.keys(snapshot.value.rubric ?? {}).some(key => ref === `${snapshot.value!.question.id}.${key}`);
}
</script>

<template>
  <section class="consultation">
    <RouterLink class="back" :to="{ name: 'course', params: { id: courseId } }">← 返回课程</RouterLink>
    <h1>学习会诊室</h1>
    <nav v-if="loggedIn" class="tabs">
      <RouterLink :to="{query:{room:'video'}}">视频学习</RouterLink>
      <RouterLink :to="{query:{room:'group'}}">多角色群聊</RouterLink>
      <RouterLink :to="{query:{room:'workbench'}}">独立工作台</RouterLink>
      <RouterLink :to="{query:{}}">C4 判分复核</RouterLink>
    </nav>
    <p v-if="!route.query.room" class="intro">
      <template v-if="snapshot?.execution_mode === 'model'">C4 判分复核 · 使用合成案例与模型角色</template>
      <template v-else-if="snapshot">C4 判分复核演示 · 题目、初判与角色回执为样例数据</template>
      <template v-else>C4 判分复核 · 选择一个案例开始</template>
    </p>

    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <form v-if="!loggedIn" class="panel controls" @submit.prevent="login">
      <label for="dev-code">开发登录码</label>
      <input id="dev-code" v-model="code" maxlength="128" required autocomplete="off" placeholder="dev-a0" />
      <button :disabled="busy || !code.trim()">{{ busy ? "登录中…" : "登录" }}</button>
    </form>

    <VideoLesson v-else-if="route.query.room === 'video'" :key="courseId" :course="courseId" @failure="showError" />
    <WorkbenchView v-else-if="route.query.room === 'workbench'" :course-id="courseId" @import="importQuestion" />
    <ScenarioPanel v-else-if="route.query.room === 'group'" :course="courseId" @failure="showError" />
    <template v-else>
      <form class="panel controls" @submit.prevent="start">
        <label for="variant">演示案例</label>
        <select id="variant" v-model="variant">
          <option v-for="(label, value) in variants" :key="value" :value="value">{{ label }}</option>
        </select>
        <select v-model="strategy" aria-label="调度策略">
          <option value="dynamic">动态调度</option><option value="round_robin">固定轮询</option>
        </select>
        <button :disabled="busy">{{ sessionId ? "开启新会诊" : "开始会诊" }}</button>
        <button v-if="sessionId" class="secondary" type="button" :disabled="loading || busy" @click="refresh">
          刷新记录
        </button>
      </form>

      <p v-if="loading" role="status">正在读取会诊记录…</p>

      <div v-if="summary && snapshot" class="workspace">
        <section class="panel transcript">
          <div class="section-heading">
            <h2>复核记录</h2>
            <span class="status" :data-state="summary.status" role="status">{{ statuses[summary.status] }}</span>
          </div>
          <ol v-if="events.length" class="events">
            <li v-for="event in events" :id="`evidence-event:${event.seq}`" :key="event.seq" :data-kind="event.kind">
              <header><strong>{{ authorLabel(event) }}</strong><span>#{{ event.seq }}</span></header>
              <p>{{ event.content }}</p>
              <ul v-if="event.refs.length" class="refs" aria-label="引用">
                <li v-for="reference in event.refs" :key="reference">
                  <a v-if="hasEvidence(reference)" :href="`#evidence-${reference}`">{{ reference }}</a>
                  <span v-else>{{ reference }}</span>
                </li>
              </ul>
            </li>
          </ol>
          <form v-if="summary.status === 'ready'" class="challenge" @submit.prevent="send">
            <label for="challenge">你对哪项扣分有疑问？</label>
            <textarea id="challenge" v-model="challenge" rows="3" maxlength="4000" required
              :disabled="busy || Boolean(pending)" placeholder="例如：请核对我的原答是否满足 R1。" />
            <button :disabled="busy || (!pending && !challenge.trim())">
              {{ busy ? "提交中…" : pending ? "重试提交" : "提交判分质疑" }}
            </button>
          </form>
          <p v-if="summary.unresolved.length" class="unresolved">{{ summary.unresolved.join(" ") }}</p>
        </section>

        <aside class="sidebar">
          <section class="panel">
            <h2>题目与依据</h2>
            <p>{{ snapshot.question.stem }}</p>
            <dl class="evidence">
              <div id="evidence-att_01.answer"><dt>学生原答</dt><dd>{{ snapshot.answer }}</dd></div>
              <div :id="`evidence-${snapshot.initial_grade.id}`">
                <dt>实验预置初判</dt>
                <dd>{{ snapshot.initial_grade.score }}/{{ snapshot.initial_grade.max_score }}
                  <template v-if="snapshot.initial_grade.reason"> · {{ snapshot.initial_grade.reason }}</template>
                  <template v-else-if="snapshot.initial_grade.deduction"> · 扣分项 {{ snapshot.initial_grade.deduction }}</template>
                </dd>
              </div>
              <div v-for="(rule, key) in snapshot.rubric" :id="`evidence-${snapshot.question.id}.${key}`" :key="key">
                <dt>评分条款 {{ key }}</dt><dd>{{ rule }}</dd>
              </div>
              <div v-for="material in snapshot.materials" :id="`evidence-${material.id}`" :key="material.id">
                <dt>参考材料 · {{ material.locator }}</dt><dd>{{ material.text }}</dd>
              </div>
            </dl>
            <p v-if="!snapshot.rubric" class="unresolved">评分条款缺失，等待核实。</p>
          </section>

          <section class="panel">
            <h2>学情与判分</h2>
            <dl class="evidence">
              <div>
                <dt>p 值掌握度</dt>
                <dd>{{ knowledgeStates[snapshot.learner_state.pvalue] }}<template v-if="change">
                  → {{ knowledgeStates[change.after.pvalue] }}
                </template></dd>
              </div>
              <div v-if="change">
                <dt>当前判分</dt>
                <dd v-if="change.active_grade_id === null">暂停计入学情</dd>
                <dd v-else-if="updatedGrade">{{ updatedGrade }}</dd>
                <dd v-else>{{ snapshot.initial_grade.score }}/{{ snapshot.initial_grade.max_score }}</dd>
              </div>
              <div v-if="change?.withdrawn_ids.length">
                <dt>已撤回记录</dt><dd>{{ change.withdrawn_ids.join("、") }}</dd>
              </div>
            </dl>
          </section>
        </aside>
      </div>
    </template>
  </section>
</template>

<style scoped>
.tabs { display:flex; gap:12px 20px; flex-wrap:wrap; margin-bottom:16px }
.tabs a {color:#166961; font-weight:600}
.consultation { color: #192e2a; }
.back { color: #145b50; font-size: .9rem; }
h1 { margin: .65rem 0 .3rem; font-size: clamp(1.8rem, 5vw, 2.6rem); }
h2 { font-size: 1.1rem; margin: 0; }
.intro { margin: 0 0 1rem; color: #49665f; }
.panel { padding: 1rem; border: 1px solid #cbded6; border-radius: .8rem; background: #fbfdfb; }
.controls { display: flex; flex-wrap: wrap; align-items: center; gap: .7rem; margin-bottom: 1rem; }
label, dt { font-weight: 650; }
input, select, textarea, button { font: inherit; border-radius: .45rem; padding: .5rem .65rem; }
input, select, textarea { border: 1px solid #9fbcb2; background: white; color: inherit; }
button { border: 1px solid #145b50; background: #145b50; color: white; cursor: pointer; }
button.secondary { background: white; color: #145b50; }
button:disabled { opacity: .6; cursor: default; }
.workspace { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr); gap: 1rem; }
.sidebar { display: grid; gap: 1rem; align-content: start; }
.section-heading { display: flex; align-items: center; justify-content: space-between; gap: .5rem; }
.status { padding: .22rem .6rem; background: #e1efe8; border-radius: .35rem; font-size: .85rem; }
.status[data-state="needs_review"], .unresolved { color: #785318; background: #fff3dc; }
.status[data-state="failed"], .error { color: #9e2c2c; background: #fff0ed; }
.error, .unresolved { padding: .65rem; border-radius: .4rem; }
.events, .refs { padding: 0; list-style: none; }
.events > li { padding: .7rem; border-left: .2rem solid #729e8b; background: #eef6f1; margin-bottom: .6rem; border-radius: .25rem; overflow-wrap: anywhere; }
.events > li[data-kind="decision"] { border-color: #446cb0; background: #eff4fc; }
.events > li[data-kind="error"] { border-color: #af4646; background: #fff0ed; }
.events header { display: flex; justify-content: space-between; font-size: .85rem; }
.events p { margin: .35rem 0; white-space: pre-wrap; }
.refs { display: flex; flex-wrap: wrap; gap: .3rem .6rem; font-size: .8rem; }
.refs a { color: #145b50; }
.challenge { display: grid; gap: .6rem; margin-top: 1rem; }
.challenge button { justify-self: start; }
.challenge textarea { resize: vertical; }
.evidence { margin-bottom: 0; display: grid; gap: .65rem; }
.evidence > div { padding: .5rem .65rem; background: #f0f5f2; border-radius: .35rem; }
dd { margin: .2rem 0 0; overflow-wrap: anywhere; }
:target { outline: 2px solid #446cb0; outline-offset: 2px; }
@media (max-width: 660px) { .workspace { grid-template-columns: 1fr; } }
</style>
