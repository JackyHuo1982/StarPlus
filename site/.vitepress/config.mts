import {defineConfig} from 'vitepress'
import {createHash} from 'node:crypto'
const groups=[
 ['用户指南','guide',[['选择平台',''],['双端功能','features'],['安装与入口','install'],['Windows 升级','upgrade'],['Android 升级','android-upgrade'],['拍题与学习','study'],['模型和语音','models'],['配置示例','model-examples'],['备份与恢复','backup'],['常见问题','faq']]],
 ['技术架构','architecture',[['阅读路线',''],['01–03 运行环境','runtime'],['04–07 感知与求解','solve'],['08–12 学习与互动','learning'],['13–14 数据与知识','data'],['15–16 调度与构建','delivery'],['双端差异','platform-differences'],['数据质量','data-quality']]],
 ['开发指南','development',[['目录与模块',''],['环境与构建','build'],['接口索引','api'],['数据字典','database'],['测试与验收','testing'],['教学库维护','catalog-maintenance']]],
 ['参与项目','release',[['发布检查',''],['教学库更新验收','catalog-4'],['阅读本站源码','../handbook']]]
]
const base='/StarPlus-V1.1.0-HomeEdition-Installer/'
export default defineConfig({
 base,lang:'zh-CN',title:'StarPlus V1.1.0 HomeEdition Installer',description:'StarPlus V1.1.0 HomeEdition Installer · 拍照辅导使用手册与开发者文档',
 appearance:{initialValue:'dark'},head:[['link',{rel:'icon',href:base+'logo.svg'}]],
 markdown:{config(md){
 const orig=md.renderer.rules.fence
 md.renderer.rules.fence=(tokens,i,...args)=>{
 if(tokens[i].info.trim()!=='mermaid')return orig(tokens,i,...args)
 const id='fig'+createHash('sha256').update(tokens[i].content.trim()).digest('hex').slice(0,12)
 const u=base+'figures/'+id+'.svg'
 return '<figure class="arch"><a href="'+u+'" target="_blank" rel="noopener"><img src="'+u.slice(base.length-1)+'" alt="架构图，打开可放大查看" />打开原图 ↗</a></figure>'
 }
 }},
 themeConfig:{logo:'/logo.svg',siteTitle:'StarPlus V1.1.0 HomeEdition Installer',nav:[{text:'使用手册',link:'/guide/'},{text:'技术架构',link:'/architecture/'},{text:'源码地图',link:'/map'},{text:'开发指南',link:'/development/'},{text:'发布准备',link:'/release/'}],
 sidebar:groups.map(([text,dir,links])=>({text,collapsed:false,items:links.map(([text,file])=>({text,link:file.startsWith('../')?'/handbook':'/'+dir+'/'+file}))})),
 search:{provider:'local',options:{translations:{button:{buttonText:'搜索文档',buttonAriaLabel:'搜索文档'},modal:{noResultsText:'没有匹配内容',resetButtonTitle:'清空输入'}}}},
 outline:{label:'本页导航',level:[2,3]},docFooter:{prev:'上一篇',next:'下一篇'},sidebarMenuLabel:'文档目录',returnToTopLabel:'返回顶部',darkModeSwitchLabel:'深色模式',
 socialLinks:[{icon:'github',link:'https://github.com/JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer'}]
 }
})
