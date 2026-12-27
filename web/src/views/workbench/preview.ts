import { createApp } from "vue";
import Workbench from "./WorkbenchView.vue";
import { type ImportRef } from "../../api/learning";
import * as api from "../../api/client";

// Serve on the dedicated preview port documented in the B2 handoff.
const note = document.querySelector("#note")!;
const button = document.querySelector<HTMLButtonElement>("#go")!;
button.onclick = async () => {
  button.disabled = true;
  try {
    if (!api.getAccessToken()) {
      const login = await api.loginWithCode("dev-b2-preview");
      api.setAccessToken(login.access_token);
    }
    const title = "B2 独立练习";
    const courses = await api.fetchCourses();
    const course = courses.find(c => c.title === title) ??
      await api.requestApi<{id:string}>("/courses", {method:"POST", body:JSON.stringify({title})});
    createApp(Workbench, {
      courseId: course.id,
      onImport: (ref:ImportRef) => {
        note.textContent = "待交给会诊室的导入引用（预览不会创建会诊） " + JSON.stringify(ref);
        note.scrollIntoView();
      }
    }).mount("#studio");
    button.hidden = true;
    note.textContent = "独立预览 · 演示模式只使用内置样例。";
  } catch (e) {
    note.textContent = String(e);
    button.disabled = false;
  }
};
