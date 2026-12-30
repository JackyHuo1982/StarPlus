# 本地理科渲染依赖

学生端直接加载本目录静态文件。启动服务无需 Node、npm 或外部 CDN。package-lock.json 固定构建所用的依赖及完整性校验值，发行许可见各自的 LICENSE 文件。

复现时将 package.json 和 package-lock.json 复制到临时构建目录，在该目录执行 npm ci --ignore-scripts --no-audit --no-fund。将下列文件从 node_modules 复制到当前目录，保留各自许可证。不要将整个 node_modules 放进 web。

| npm 包 | 构建目录中的文件 | 发布路径 |
|---|---|---|
| katex | dist/katex.min.js、dist/katex.min.css、dist/contrib/mhchem.min.js | 同名 |
| katex | dist/fonts/*.woff2 | fonts/ |
| smiles-drawer | dist/smiles-drawer.min.js | 同名 |
| dompurify | dist/purify.min.js | 同名 |
| modern-screenshot | dist/index.js | modern-screenshot.js |

本次只保留 WOFF2 字体，katex.min.css 的 @font-face 中去掉了 WOFF 和 TTF 回退项。SmilesDrawer 附带的 chroma-js 许可证也一并保留。

## 题干和提示格式

- 行内公式使用 `$x^2$`，独立公式使用 `$$x^2$$`。化学反应可写作 `$\ce{2H2 + O2 -> 2H2O}$`。
- 结构式、函数图、辅助图分别用 smiles、plot、svg 三类代码围栏。SMILES 使用 SmilesDrawer 生成的矢量图。辅助图经过 DOMPurify 和图形属性限制，禁用链接、远程图片、样式和事件。
- 函数图由本地表达式解析器采样，仅作示意。接受 x、pi、显式四则运算、乘方、括号，以及 sin、cos、tan、sqrt、abs、log、exp。log 是自然对数。最多四条曲线，坐标点可附标签。用 * 显式写出乘法。

```smiles
CCO
```

```plot
{"functions":["x^2-1","2*x"],"xDomain":[-5,5],"yDomain":[-5,5],"points":[[1,0,"A"]]}
```

```svg
<svg viewBox="0 0 120 80"><path d="M10 70 L110 70 L10 10 Z" fill="none" stroke="#145746"/></svg>
```

学习长图只在确认后本地导出，使用 2 倍 PNG，附可见提示和通用 Software 元数据。默认不附原图，主动勾选后只嵌入本题图片的像素，不复制相机元数据或账号标识。外部链接不会作为图片加载。题干和练习记录由使用者自行核对后保存。
