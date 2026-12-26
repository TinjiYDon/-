import { createRouter, createWebHistory } from "vue-router";
import HomeView from "@/views/HomeView.vue";
import CourseView from "@/views/CourseView.vue";
import ConsultationView from "@/views/consultation/ConsultationView.vue";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
  {
    path: "/",
    name: "home",
    component: HomeView
  },
  {
    path: "/course/:id",
    name: "course",
    component: CourseView
  },
  {
    path: "/course/:id/consultation",
    name: "consultation",
    component: ConsultationView,
  }
],
});
