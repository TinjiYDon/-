<script setup lang="ts">
import { onMounted, ref } from "vue";
import { fetchHealth, fetchCourses, getAccessToken, loginWithCode, requestApi, setAccessToken } from "@/api/client";
import { useRouter } from "vue-router";
const router = useRouter();
const title = ref("视频学习");
const code = ref("");
const hasLogin = ref(Boolean(getAccessToken()));
async function createCourse() {
  loading.value = true;
  error.value = null;
  try {
    if (!hasLogin.value) {
      setAccessToken((await loginWithCode(code.value.trim())).access_token);
      hasLogin.value = true;
      code.value = "";
    }
    const course = await requestApi<{id:string}>("/courses", {
      method:"POST",body:JSON.stringify({title:title.value.trim()})
    });
    await router.push({name:"consultation",params:{id:course.id},query:{room:"video"}});
  } catch(e) {
    error.value = e instanceof Error ? e.message : "创建失败";
    hasLogin.value = false;
  } finally { loading.value = false; }
}

const health = ref<unknown>(null);
const courses = ref<Array<{ id: string; title: string }>>([]);
const error = ref<string | null>(null);
const loading = ref(false);

onMounted(async () => {
  try {
    health.value = await fetchHealth();
  } catch (e) {
    // health check failed
  }

  try {
  loading.value = true;
  courses.value = await fetchCourses();
} catch (e) {
  error.value = "无法获取课程，请确认后端已启动。";
} finally {
  loading.value = false;
}
});
</script>

<template>
  <section>
    <h1>我的课程</h1>
    <form @submit.prevent="createCourse">
      <input aria-label="课程名称" v-model="title" maxlength="100" placeholder="课程名称" required/>
      <input v-if="!hasLogin" aria-label="开发登录码" v-model="code" placeholder="开发登录码，如 dev-a0" required/>
      <button :disabled="loading || !title.trim() || (!hasLogin && !code.trim())">创建课程并上传视频</button>
    </form>

    <details><summary>服务状态</summary>
    <pre v-if="health">{{ JSON.stringify(health, null, 2) }}</pre>
    </details>
    <p v-if="error" class="err">{{ error }}</p>

    <h2>课程列表</h2>

<p v-if="loading">
  加载中...
</p>

<p v-else-if="courses.length === 0">
  暂无课程
</p>

<div v-else class="course-list">
  <div
    v-for="c in courses"
    :key="c.id"
    class="course-card"
  >
    <h3>{{ c.title }}</h3>
    <router-link :to="{name:'consultation',params:{id:c.id},query:{room:'video'}}">视频学习与会诊 →</router-link>

    <p>
      课程ID：{{ c.id }}
    </p>

    <router-link :to="`/course/${c.id}`">
  <button>
    进入课程
  </button>
</router-link>
  </div>
</div>
  </section>
</template>

<style scoped>
form{display:flex;flex-wrap:wrap;gap:10px;padding:18px;background:#eef7f6;border-radius:14px;margin-bottom:16px}
input,form button{font:inherit;padding:10px;border:1px solid #c5dada;border-radius:8px}
form button{background:#12665f;color:white}a{color:#12665f}
.course-card{overflow-wrap:anywhere}
.err {
  color: #b91c1c;
}
pre {
  background: #f3f4f6;
  padding: 0.75rem;
  overflow: auto;
}
code {
  background: #f3f4f6;
  padding: 0 0.25rem;
}
.course-list {
  display: flex;
  flex-wrap: wrap;
  gap: 20px;
}

.course-card {
  width: 240px;
  padding: 20px;
  border: 1px solid #ddd;
  border-radius: 10px;
  background: white;
}

.course-card h3 {
  margin-top: 0;
}

button {
  padding: 8px 16px;
  cursor: pointer;
}
</style>
