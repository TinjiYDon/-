<script setup lang="ts">
import { ref, watch } from "vue";
import { trace, type Trace } from "../../api/learning";
const props = defineProps<{ sessionId: string; recordId: string }>();
const item = ref<Trace>();
const error = ref("");
watch(() => [props.sessionId, props.recordId], async ([sid, id], _, onCleanup) => {
  let stale = false;
  onCleanup(() => { stale = true; });
  item.value = undefined;
  error.value = "";
  try {
    const result = await trace(sid, id);
    if (!stale) item.value = result;
  } catch { if (!stale) error.value = "该记录不存在，或你无权查看。"; }
}, { immediate: true });
</script>

<template>
  <aside class="trace" aria-live="polite">
    <h3>证据详情</h3>
    <template v-if="item">
      <strong>{{ item.claim }}</strong>
      <p>{{ {support:"支持",conflict:"冲突",insufficient:"缺证"}[item.relation] }} ·
        {{ {accepted:"已采纳",rejected:"已退回",pending:"待核实"}[item.status] }}</p>
      <p>原文位置　{{ item.source_refs.join("、") || "暂不可见" }}</p>
      <p>关联发言　{{ item.event_refs.join("、") || "无" }}</p>
      <span v-for="v in item.versions" :key="v.artifact_id + v.version">{{ v.artifact_id }} · v{{ v.version }}</span>
    </template>
    <p v-else>{{ error || "正在查找记录…" }}</p>
  </aside>
</template>
<style scoped>
.trace {padding:20px;border-left:4px solid #157665;background:#f3f8f7;color:#183e38;overflow-wrap:anywhere}
h3 {margin-top:0} span {display:inline-block;margin:4px;padding:5px 10px;background:white;border-radius:5px}
</style>
