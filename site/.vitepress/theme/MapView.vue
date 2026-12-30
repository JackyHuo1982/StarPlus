<script setup>
import {computed,ref} from 'vue'
import graph from './network.json'
const {nodes,edges,chain}=graph
const tab=ref(0), current=ref('POST /api/v2/solve/stream'), query=ref(''), type=ref('接口')
const entries=Object.keys(nodes).filter(k=>nodes[k][3]!=='流程')
const filters=['接口','函数','前端','数据表']
const matches=computed(()=>entries.filter(k=>nodes[k][3]===type.value&&nodes[k].slice(0,2).join(' ').toLowerCase().includes(query.value.toLowerCase())))
const src=k=>'https://github.com/JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer/blob/main/'+nodes[k][1]+'#L'+nodes[k][2]
const neighbors=out=>edges.filter(e=>e[out?0:1]===current.value).map(e=>[e[out?1:0],e[2]])
function visit(k){current.value=k;type.value=nodes[k][3];query.value=''}
const path=[['识别','POST /api/v2/solve/stream'],['图像资源','POST /api/v2/assets'],['文字重解','POST /api/v2/solve/text/stream'],['讲解','POST /api/v2/solve/step-explain/stream'],['语音','POST /api/v2/speech'],['题库','questions'],['错题本','user_mistakes'],['考点','exam_points']]
</script>
<template>
<div class="explorer">
<div class="modes"><button v-for="(t,i) in ['拍照流程','功能入口','源码关系']" :aria-pressed="tab===i" @click="tab=i">{{t}}</button></div>
<template v-if="tab===0">
<p>Windows 首次拍照主线 · 点节点查看源码。接收端随着事件更新，位置不代表严格时间顺序。</p>
<div class="flow">
<a v-for="k in chain" :key="k" :href="src(k)" target="_blank" rel="noopener" :class="'c'+k">{{nodes[k][0]}} ↗<small>{{nodes[k][1].split('/').pop()}} · L{{nodes[k][2]}}</small></a>
</div>
<p>默认模式的 A、B 两路并发。教材依据模式先等待 B，再启动 A。验算仅在适用时执行。</p>
</template>
<div v-else-if="tab===1" class="picks"><button v-for="[t,k] in path" @click="visit(k);tab=2">{{t}}<small>{{k}} →</small></button></div>
<template v-else>
<div class="filters"><select v-model="type" aria-label="节点类型" @change="query=''"><option v-for="t in filters">{{t}}</option></select><input v-model="query" placeholder="查找接口、文件或符号" aria-label="查找源码"><span>{{matches.length}} 项</span></div>
<div class="results"><button v-for="k in matches" :key="k" :aria-pressed="current===k" @click="current=k">{{nodes[k][0]}} · L{{nodes[k][2]}}</button></div>
<div class="rel"><a :href="src(current)" target="_blank" rel="noopener">{{nodes[current][0]}} ↗<small>{{nodes[current][1]}} · L{{nodes[current][2]}}</small></a>
<div class="picks"><div v-for="out in [false,true]"><strong>{{out?'↓ 下游引用':'↑ 上游引用'}}</strong>
<button v-for="[k,r] in neighbors(out)" @click="visit(k)">{{nodes[k][0]}}<small>{{r}} · L{{nodes[k][2]}}</small></button><p v-if="!neighbors(out).length">未识别直接引用</p></div></div></div>
</template></div>
</template>
<style scoped>
.explorer{font-size:14px;line-height:1.65;overflow-wrap:anywhere}
button,a,select,input{border-radius:10px;border:1px solid var(--vp-c-divider);padding:11px 15px;color:inherit;background:var(--vp-c-bg-soft);text-align:left;min-width:0}
button:hover,button[aria-pressed=true],a:hover{color:var(--vp-c-brand-1);border-color:var(--vp-c-brand-1)}
.modes,.filters{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:18px 0}
.modes button{padding:9px 12px}
.filters input{flex:1}
.flow,.picks{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:14px 0}
.flow a{grid-column:1/-1;position:relative;text-align:center;text-decoration:none}
.flow a.c5,.flow a.c6{grid-column:1;color:var(--vp-c-brand-1)}
.flow a.c7{grid-column:2;grid-row:6/8;align-content:center;color:var(--vp-c-green-1)}
.flow a+a:before{position:absolute;content:'';top:-11px;left:50%;height:10px;width:1px;background:#638bde}
small{display:block;font-size:12px;color:var(--vp-c-text-2)}
.results{display:grid;max-height:168px;overflow:auto;gap:3px}
.rel{margin-top:16px;padding:14px;border:1px solid var(--vp-c-divider);border-radius:14px}
.rel>a{display:block;text-align:center}
.rel button{display:block;width:100%;margin-top:7px;padding:8px;font-size:13px}
@media(max-width:520px){.picks{grid-template-columns:1fr}.explorer{font-size:13px}}
</style>
