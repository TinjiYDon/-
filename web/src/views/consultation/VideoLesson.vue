<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter, useRoute } from "vue-router";
import { ApiError, getAccessToken, parse, requestApi } from "@/api/client";
import ScenarioPanel from "./ScenarioPanel.vue";

interface Cue { start:number; end:number; text:string }
interface Item { id:string; name:string; status:string; model:string; error?:string }
interface Detail extends Item { cues:Cue[] }
const props=defineProps<{course:string}>();
const emit=defineEmits<{failure:[unknown]}>();
const router=useRouter(), route=useRoute();
const api='/courses/'+encodeURIComponent(props.course)+'/videos';
const list=ref<Item[]>([]), current=ref<Detail>(), player=ref<HTMLVideoElement>();
const url=ref(""), error=ref(""), busy=ref(false), time=ref(0);
const first=ref(0), last=ref(0), strategy=ref("dynamic");
const cues=computed(()=>current.value?.cues || []);
const selected=computed(()=>cues.value.slice(first.value,last.value+1));
const characters=computed(()=>selected.value.reduce((n,c)=>n+c.text.length,0));
const active=computed(()=>cues.value.findIndex(c=>time.value>=c.start && time.value<c.end));
const id=computed(()=>String(route.query.video||""));
const group=computed(()=>String(route.query.group||""));
const follow=ref(true), box=ref<HTMLDivElement>();
let timer:number|undefined, controller:AbortController|undefined;
function stamp(seconds:number){
  return Math.floor(seconds/60).toString().padStart(2,'0')+':'+Math.floor(seconds%60).toString().padStart(2,'0');
}
function fail(e:unknown){
  if(e instanceof ApiError && e.status===401) emit("failure",e);
  else if(!(e instanceof DOMException && e.name==="AbortError"))
    error.value=e instanceof Error?e.message:"操作失败，请重试";
}
function open(video:string){
  return router.push({query:{room:"video",video}});
}
function dispose(){
  controller?.abort();
  window.clearTimeout(timer);
  if(url.value) URL.revokeObjectURL(url.value);
  url.value="";
}
onBeforeUnmount(dispose);
onMounted(async()=>{
  try{
    list.value=await requestApi<Item[]>(api);
    if(!id.value && list.value.length) await router.replace({query:{room:"video",video:list.value[0].id}});
  }catch(e){fail(e)}
});
async function poll(video:string,signal:AbortSignal){
  try{
    const item=await requestApi<Detail>(api+'/'+encodeURIComponent(video),{signal});
    if(signal.aborted)return;
    current.value=item;
    if(item.status==="processing") timer=window.setTimeout(()=>poll(video,signal),2000);
    else if(item.cues.length){
      first.value=Math.min(Math.max(0,Number(route.query.first)||0),item.cues.length-1);
      last.value=Math.min(item.cues.length-1,first.value+23,
        Math.max(first.value,Number(route.query.last??first.value+5)||0));
    }
  }catch(e){fail(e)}
}
watch(id,async video=>{
  dispose();
  current.value=undefined;time.value=0;error.value="";
  if(!video)return;
  controller=new AbortController();
  const {signal}=controller;
  void poll(video,signal);
  try{
    const res=await fetch('/api/v1'+api+'/'+encodeURIComponent(video)+'/file',{
      headers:{Authorization:'Bearer '+getAccessToken()},signal});
    if(!res.ok){await parse(res);return;}
    const blob=await res.blob();
    if(!signal.aborted)url.value=URL.createObjectURL(blob);
  }catch(e){fail(e)}
},{immediate:true});
watch(active,i=>{
  if(follow.value && box.value && i>=0){
    const row=box.value.children[i] as HTMLElement;
    if(row)box.value.scrollTop=row.offsetTop-box.value.clientHeight/3;
  }
},{flush:"post"});
async function upload(event:Event){
  const input=event.target as HTMLInputElement;
  const file=input.files?.[0];input.value="";
  if(!file)return;
  const data=new FormData();data.append("file",file);
  busy.value=true;error.value="";
  try{
    const item=await parse<Item>(await fetch('/api/v1'+api,{
      method:"POST",body:data,headers:{Authorization:'Bearer '+getAccessToken()}}));
    list.value.unshift(item);
    await open(item.id);
  }catch(e){fail(e)}finally{busy.value=false}
}
async function retry(){
  busy.value=true;error.value="";
  try{
    const video=id.value, signal=controller!.signal;
    await requestApi(api+'/'+video+'/retry',{method:"POST",signal});
    await poll(video,signal);
  }catch(e){fail(e)}finally{busy.value=false}
}
function seek(i:number){
  if(!player.value || !cues.value[i])return;
  player.value.currentTime=cues.value[i].start;
  time.value=cues.value[i].start;
  void player.value.play().catch(()=>{error.value="请点击播放器的播放按钮。"});
}
function locate(reference:string){
  if(!reference.startsWith("video_"+id.value+"_"))return;
  seek(Number(reference.split(".p").at(-1))-1);
  player.value?.scrollIntoView({block:"center",behavior:"smooth"});
}
async function start(){
  busy.value=true;error.value="";
  try{
    const data=await requestApi<{session_id:string}>(api+'/'+id.value+'/consultations',{
      method:"POST",body:JSON.stringify({first:first.value,last:last.value,strategy:strategy.value})});
    player.value?.pause();
    await router.push({query:{room:"video",video:id.value,group:data.session_id,first:first.value,last:last.value}});
    document.getElementById("video-group")?.scrollIntoView({behavior:"smooth"});
  }catch(e){fail(e)}finally{busy.value=false}
}
</script>

<template>
  <section class="studio">
    <header>
      <div><h2>课堂视频</h2><small>MP4 · 默认上限 200 MB · 本机中文转写</small></div>
      <label class="upload">{{busy?"处理中…":"＋ 上传视频"}}
        <input class="picker" aria-label="上传视频" type="file" accept=".mp4,video/mp4" :disabled="busy" @change="upload"/>
      </label>
    </header>
    <p v-if="error" role="alert">{{error}}</p>
    <select v-if="list.length" aria-label="切换视频" :value="id" :disabled="busy" @change="open(($event.target as HTMLSelectElement).value)">
      <option v-for="v in list" :key="v.id" :value="v.id">{{v.name}}</option>
    </select>
    <p v-if="!id" class="empty">上传一段有中文讲解的课程视频。转写完成后，可点击字幕回看，或选取片段交给学习会诊室。</p>
    <div v-else class="workspace">
      <div>
        <video v-if="url" ref="player" :src="url" controls playsinline preload="metadata"
          @timeupdate="time=player?.currentTime||0" @error="error='浏览器无法播放，请尝试 H.264 / AAC 编码的 MP4。'"></video>
        <div v-else class="loading">正在读取本地视频…</div>
        <p class="caption">{{cues[active]?.text||" "}}</p>
      </div>
      <section class="transcript">
        <header><strong>中文字幕 · {{cues.length}}</strong><label><input v-model="follow" type="checkbox"/> 跟随播放</label></header>
        <p v-if="current?.status==='processing'" role="status">正在本机转写，首次运行可能需要下载模型。可离开页面，稍后回来查看。</p>
        <div v-if="current?.status==='failed'"><p role="alert">{{current.error}}</p><button :disabled="busy" @click="retry">重新转写</button></div>
        <div ref="box" class="lines">
          <button v-for="(cue,i) in cues" :key="i" :disabled="!url" :class="{active:i===active,selected:i>=first&&i<=last}" @click="seek(i)">
            <time>{{stamp(cue.start)}}</time><span>{{cue.text}}</span>
          </button>
        </div>
      </section>
    </div>
    <section v-if="cues.length" class="selection">
      <strong>用字幕发起多角色会诊</strong>
      <div class="controls">
        <label>从 <select v-model.number="first" @change="last=Math.min(cues.length-1, first+5)">
          <option v-for="(cue,i) in cues" :key="i" :value="i">#{{i+1}} {{stamp(cue.start)}}</option>
        </select></label>
        <label>到 <select v-model.number="last">
          <option v-for="(cue,i) in cues.slice(first,first+24)" :key="i" :value="first+i">#{{first+i+1}} {{stamp(cue.end)}}</option>
        </select></label>
        <select v-model="strategy" aria-label="策略"><option value="dynamic">动态调度</option><option value="round_robin">固定轮询</option></select>
        <button :disabled="busy||!characters||characters>4000" @click="start">{{group?"另开会诊":"新建会诊"}}</button>
      </div>
      <small>已选 {{selected.length}} 条 · {{characters}} / 4000 字。自动字幕可能有误。演示模式按原句练习，模型模式将选中字幕发送给配置的模型服务。</small>
    </section>
    <div v-if="group && current" id="video-group">
      <h3>本次会诊 · 字幕 #{{Number(route.query.first)+1}} 至 #{{Number(route.query.last)+1}}</h3>
      <ScenarioPanel :key="group" :course="course" video @failure="fail" @seek="locate"/>
    </div>
  </section>
</template>

<style scoped>
.studio{color:#163e42;line-height:1.55}
header,.controls{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
header{margin:14px 0}h2{margin:0;font-size:22px}
small,time{color:#47696c}
button,.upload,select{font:inherit;border-radius:9px;padding:9px 14px;cursor:pointer;box-sizing:border-box;max-width:100%}
button,.upload{background:#11655d;color:white;border:0;position:relative}
.picker{position:absolute;inset:0;width:100%;opacity:0;cursor:pointer}
.upload:focus-within{outline:2px solid #2475b0}
button:disabled{opacity:.55;cursor:wait}
select{background:white;border:1px solid #c4d9da;color:inherit}
.workspace{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(0,1fr);gap:16px;margin:16px 0}
video,.loading{width:100%;aspect-ratio:16/9;display:grid;place-items:center;background:#102528;color:white;border-radius:14px;max-height:55vh}
.caption{text-align:center;min-height:1.6em;margin:10px 0;overflow-wrap:anywhere}
.transcript,.selection,.empty{border:1px solid #d6e4e4;padding:16px;border-radius:14px}
.transcript header{margin:0 0 10px;font-size:14px}
.lines{position:relative;overflow:auto;max-height:290px}
.lines button{display:flex;text-align:left;width:100%;gap:10px;padding:10px 8px;background:white;color:inherit;border-left:3px solid transparent;overflow-wrap:anywhere}
.lines .selected{border-color:#83c6b9}
.lines .active,.lines button:hover{background:#def3ed;color:#09544e}
time{font:13px/1.9 monospace}
.selection{background:#f4f9f8;margin-bottom:20px}
.controls{justify-content:flex-start;margin:12px 0}
[role=alert]{color:#9b3724}
@media(max-width:740px){.workspace{grid-template-columns:1fr}.lines{max-height:210px}}
</style>
