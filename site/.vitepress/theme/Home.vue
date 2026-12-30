<script setup>
import {ref} from 'vue'
import {withBase as url} from 'vitepress'
const slide=ref(0)
const shots=[['拍照辅导','student','选择单题或整卷，也可以让手机把照片传到电脑。'],['上传与框选','crop','自编的三角形例题，演示怎样把题干和两个小问框在一起。'],['家长入口','parent','家长凭管理码进入后台，学生使用拍照辅导无需进入管理页。']]
const cards=[['01','用户指南','从安装开始，学会拍题、追问和分步理解。','guide/'],['02','技术架构','跟着 16 张图读懂双模型、向量召回和验算。','architecture/'],['03','开发指南','定位工程目录、接口、数据库和构建步骤。','development/']]
</script>
<template>
<div class="landing">
<section class="planet">
<div><p class="eyebrow">星奕辅导　/　K12 学习助手</p>
<h1>StarPlus V1.1.0 HomeEdition Installer</h1>
<h2>从拍下一道题，到看懂每一步。</h2>
<p>用手机拍题，在电脑上逐步阅读讲解。遇到没看懂的步骤，可以展开追问，或听老师用更口语化的方式讲一遍。</p>
<div class="actions"><a :href="url('/guide/')">开始使用　→</a><a :href="url('/map.html')">探索源码地图</a></div>
</div><img :src="url('/orbit.svg')" alt="三角形、轨道和蓝色星球">
</section>
<div class="portals"><a v-for="[n,t,d,l] in cards" :key="l" :href="url('/'+l)"><span>{{n}}　/</span><b>{{t}}<i>↗</i></b><p>{{d}}</p></a></div>
<section class="tour">
<div><p class="eyebrow">WINDOWS　/　界面导览</p><h2>在电脑大屏上看题</h2>
<button v-for="([title,file,desc],i) in shots" :key="file" :aria-pressed="slide===i" @click="slide=i">{{title}}<small v-if="slide===i">{{desc}}</small></button>
<a :href="url('/public-demo.html')">播放框选演示 →</a></div>
<a :href="url('/'+shots[slide][1]+'.png')" target="_blank" rel="noopener"><img :src="url('/'+shots[slide][1]+'.png')" :alt="shots[slide][0]"></a>
</section>
<footer>Windows 家庭版 v1.1.0　 ·　 Android v1.1.0　 ·　 私有评审版 <a :href="url('/release/')">查看发布条件 ↗</a></footer>
</div>
</template>
