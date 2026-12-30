"""公式规范化与前端安全渲染专项回归测试（覆盖后端 formula_normalizer + 前端 render.js）。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from app.schemas.perception import PerceptionResult
from app.services.formula_normalizer import (
    normalize_formula_text,
    normalize_perception_formulas,
)

ROOT_DIR = Path(__file__).resolve().parents[1]


def test_backend_formula_normalizer_repairs_and_delimiters():
    # 1. JSON 单反斜杠损坏控制字符自愈（保留正常 \n 与中文）
    broken = "解：\x0crac{1}{2} + \times 3 + \triangle ABC + \rightleftharpoons + \x08egin{cases}x=1\n\x08eta=2\\end{cases}"
    fixed = normalize_formula_text(broken, streaming=False)
    assert r"\frac{1}{2}" in fixed
    assert r"\times" in fixed
    assert r"\triangle" in fixed
    assert r"\rightleftharpoons" in fixed
    assert r"\begin{cases}" in fixed
    assert r"\beta=2" in fixed
    assert "\x0c" not in fixed and "\x08" not in fixed

    # 2. 定界符统一与代码块保护
    mixed = r"行内 \(a+b=c\)，行间 \[x^2+y^2=1\]，代码 `\(keep\)` 不变。"
    out = normalize_formula_text(mixed, streaming=False)
    assert "$a+b=c$" in out
    assert "$$x^2+y^2=1$$" in out
    assert r"`\(keep\)`" in out

    # 3. 裸 \begin{cases} 自动包裹 $$...$$，流式模式不破坏
    bare = r"函数 \begin{cases} -x^2+4x, & x \le 4 \\ |\log_2(x-4)|, & x > 4 \end{cases} 如上"
    wrapped = normalize_formula_text(bare, streaming=False)
    assert "$$\\begin{cases}" in wrapped and "\\end{cases}$$" in wrapped
    # 幂等
    assert normalize_formula_text(wrapped, streaming=False) == wrapped

    # 4. 常用理科宏与公式内全角标点规范化（保留 \text{} 内中文标点）
    chem = r"温度 $25\celsius$，角 $30\degree$，条件 $f（x）＝a，\text{（其中，条件）}$"
    out_chem = normalize_formula_text(chem, streaming=False)
    assert r"^\circ\text{C}" in out_chem
    assert r"^\circ" in out_chem
    assert "f(x)=a," in out_chem
    assert r"\text{（其中，条件）}" in out_chem

    # 5. PerceptionResult 规范化不修改原对象
    p = PerceptionResult(
        is_question=True,
        grade="high_school",
        subject="math",
        question_type="calculation",
        stem_md=r"求 \(\x0crac{1}{2}\) 的值".replace(r"\x0c", "\x0c"),
        has_diagram=False,
        diagram_required="no",
        boxes=[],
        features=[],
        uncertain_spans=[r"看不清 \(x\degree\)"],
        student_work_detected=False,
        quality_flags=[],
    )
    p2 = normalize_perception_formulas(p)
    assert p2 is not p
    assert r"$\frac{1}{2}$" in p2.stem_md
    assert r"$x^\circ$" in p2.uncertain_spans[0]


def test_frontend_render_js_security_mathml_and_streaming():
    render_js_url = (ROOT_DIR / "apps" / "web" / "js" / "render.js").as_uri()
    node_script = f"""
    import {{ renderStemHtml, normalizeLatexClient }} from {json.dumps(render_js_url)};

    // Mock window.katex（验证 trust: false、throwOnError: true、MathML 标签保留）与 DOMPurify
    globalThis.window = {{
      katex: {{
        renderToString(tex, opts) {{
          if (opts.trust !== false) throw new Error('KaTeX trust must be false');
          if (opts.throwOnError !== true) throw new Error('KaTeX throwOnError must be true');
          if (tex.includes('BAD_LATEX_FORCE_FAIL')) throw new Error('parse error');
          return `<span class="katex"><math><mover><mi>${{tex.replace(/</g, '&lt;')}}</mi><mo>→</mo></mover></math></span>`;
        }},
      }},
      DOMPurify: {{
        sanitize(html) {{
          // 模拟真实 DOMPurify 仅清洗 Markdown 正文，绝不应接收 KaTeX 输出的 <mover>
          if (html.includes('<mover>')) throw new Error('DOMPurify must run BEFORE KaTeX placeholder restore');
          return html.replace(/<script[\\s\\S]*?<\\/script>/gi, '');
        }},
      }},
    }};

    // 1. 控制字符自愈 + <mover> MathML 标签完整保留 + XSS 拦截（原始 HTML 必须被转义为 &lt;img）
    const html1 = renderStemHtml('向量 $\\\\vec{{a}} < 2$ 与 \\x0crac{{1}}{{2}} <img src=x onerror=alert(1)>');
    if (!html1.includes('<mover>')) throw new Error('MathML <mover> was stripped: ' + html1);
    if (html1.includes('<img') || !html1.includes('&lt;img')) throw new Error('XSS not escaped: ' + html1);

    // 2. 金额 $5 与 $10 不误匹配为公式；乘号 2 * 3 * 4 不误解析为斜体
    const html2 = renderStemHtml('甲有 $5 元，乙有 $10 元，计算 2 * 3 * 4 = 24');
    if (html2.includes('class="katex"')) throw new Error('Currency misparsed as math: ' + html2);
    if (html2.includes('<em>')) throw new Error('Multiply asterisk misparsed as italic: ' + html2);

    // 3. 流式未闭合公式保护
    const html3 = renderStemHtml('推导过程：$$\\\\frac{{a}}{{b', {{ streaming: true }});
    if (!html3.includes('math-streaming')) throw new Error('Unclosed streaming math not protected: ' + html3);

    // 4. 失败公式优雅降级（不出现 katex-error 红字）
    const html4 = renderStemHtml('$BAD_LATEX_FORCE_FAIL$');
    if (!html4.includes('math-fallback') || html4.includes('katex-error')) {{
      throw new Error('Failed math did not fallback cleanly: ' + html4);
    }}

    // 5. 裸 \\begin{{cases}} 规范化
    const norm = normalizeLatexClient('\\\\begin{{cases}}x=1\\\\\\\\y=2\\\\end{{cases}}', {{ streaming: false }});
    if (!norm.includes('$$\\\\begin{{cases}}')) throw new Error('Bare cases env not wrapped: ' + norm);

    // 6. 普通正文双重转义字面量 \\n 还原为真实换行，且绝不误伤 \\neq/\\nabla 与代码块
    const unescaped = normalizeLatexClient('第一行\\\\n第二行，$a \\\\neq b$，`$x\\\\ny$`');
    if (unescaped.includes('第一行\\\\n第二行')) throw new Error('Literal \\\\n was not unescaped: ' + unescaped);
    if (!unescaped.includes('第一行\\n第二行')) throw new Error('Expected real newline: ' + unescaped);
    if (!unescaped.includes('\\\\neq')) throw new Error('\\\\neq was corrupted: ' + unescaped);
    if (!unescaped.includes('`$x\\\\ny$`')) throw new Error('Code span literal \\\\n was corrupted: ' + unescaped);

    // 7. 多小问分组解析：3 个小问独立分组 + 粘性继承 + 单问题不分组 + (1+x) 不误判
    const {{ groupStepsBySubQuestion }} = await import({json.dumps(render_js_url)});
    const multi = groupStepsBySubQuestion([
      {{ stepId: 's1', index: 0, text: '【第(1)问】由 $|x_1 - x_2|=2$ 得 $\\\\sigma_2 = 1$。' }},
      {{ stepId: 's2', index: 1, text: '因此第(1)问结果为 $1$。' }},
      {{ stepId: 's3', index: 2, text: '【第(2)问】利用 $\\\\mu_{{m+1}}=\\\\mu_m$ 化简方差。' }},
      {{ stepId: 's4', index: 3, text: '【第(3)问】通过递推不等式放缩证毕。' }},
    ]);
    if (!multi.isMulti || multi.groups.length !== 3) {{
      throw new Error('Expected 3 sub-question groups: ' + JSON.stringify(multi));
    }}
    if (multi.groups[0].items.length !== 2 || multi.groups[0].items[0].displayText.includes('【第(1)问】')) {{
      throw new Error('Sub-question 1 grouping or prefix stripping failed');
    }}
    if (multi.groups[1].items[0].localIndex !== 0 || multi.groups[2].items[0].localIndex !== 0) {{
      throw new Error('Local step index did not reset per sub-question');
    }}

    const single = groupStepsBySubQuestion([
      {{ stepId: 's1', index: 0, text: '(1+x)^2 = 1 + 2x + x^2' }},
      {{ stepId: 's2', index: 1, text: '整理得最终结果。' }},
    ]);
    if (single.isMulti) {{
      throw new Error('Single question with (1+x) was misclassified as multi: ' + JSON.stringify(single));
    }}

    // 8. 两级嵌套小问：(1) + (2)① + (2)②（显式两级标记 & 上下文防撞 key 两种场景）
    const nested1 = groupStepsBySubQuestion([
      {{ stepId: 's1', index: 0, text: '【第(1)问】求导得 $f\\'(x)=(x-1)e^x+a$。' }},
      {{ stepId: 's2', index: 1, text: '【第(2)问①】由极值点存在条件求 $a$ 的范围。' }},
      {{ stepId: 's3', index: 2, text: '【第(2)问②】证明零点唯一且 $1 < x_1/x_0 < 2$。' }},
    ]);
    if (!nested1.isMulti || nested1.groups.length !== 3 || !nested1.groups[1].isSubLevel || nested1.groups[1].label !== '第 (2) 问 · ①' || nested1.groups[2].label !== '第 (2) 问 · ②') {{
      throw new Error('Explicit nested sub-questions failed: ' + JSON.stringify(nested1));
    }}

    const nested2 = groupStepsBySubQuestion([
      {{ stepId: 's1', index: 0, text: '(1) 求切线方程。' }},
      {{ stepId: 's2', index: 1, text: '(2) 先求导数 $f\\'(x)$。' }},
      {{ stepId: 's3', index: 2, text: '① 求 $a$ 的取值范围。' }},
      {{ stepId: 's4', index: 3, text: '② 证明不等式。' }},
    ]);
    if (!nested2.isMulti || nested2.groups.length !== 4 || nested2.groups[2].key !== 'subq_2_1' || nested2.groups[3].key !== 'subq_2_2') {{
      throw new Error('Contextual nested sub-questions collided or failed: ' + JSON.stringify(nested2));
    }}

    // 9. 阅读理解受控下划线 ++...++ 渲染（不误伤 a++，拦截带属性 XSS <u>）与大题号【第12题】分组
    const ulHtml = renderStemHtml('诗句：++郢①树碧从帆底尽，楚云青向橹前来。++；代码 a++；恶意 <u onclick=alert(1)>x</u>');
    if (!ulHtml.includes('<u class="md-underline">郢①树碧从帆底尽，楚云青向橹前来。</u>')) {{
      throw new Error('Underline ++...++ was not rendered: ' + ulHtml);
    }}
    if (ulHtml.includes('<u onclick') || !ulHtml.includes('&lt;u onclick=')) {{
      throw new Error('XSS attribute on <u> was not escaped: ' + ulHtml);
    }}
    const reading = groupStepsBySubQuestion([
      {{ stepId: 's1', index: 0, text: '【第12题】《西陵峡》为七言律诗，选 B《登高》。' }},
      {{ stepId: 's2', index: 1, text: '【第13题】逐项比对原诗，选 A。' }},
      {{ stepId: 's3', index: 2, text: '【第14题】定位画线句“郢树碧从帆底尽，楚云青向橹前来”赏析动态描写。' }},
    ]);
    if (!reading.isMulti || reading.groups.length !== 3 || reading.groups[0].label !== '第 12 题' || reading.groups[2].label !== '第 14 题') {{
      throw new Error('Reading comprehension numbered question grouping failed: ' + JSON.stringify(reading));
    }}

    // 10. 裸露单行 LaTeX 命令自动补包 $...$（填空题纯公式答案、句中嵌入公式，防重复包裹与防误伤）
    const bare1 = normalizeLatexClient('\\\\frac{{3}}{{4}}', {{ streaming: false }});
    if (bare1 !== '$\\\\frac{{3}}{{4}}$') {{
      throw new Error('Bare fraction was not wrapped: ' + bare1);
    }}
    const bare2 = normalizeLatexClient('-\\\\frac{{\\\\sqrt{{3}}}}{{2}}', {{ streaming: false }});
    if (bare2 !== '$-\\\\frac{{\\\\sqrt{{3}}}}{{2}}$') {{
      throw new Error('Bare negative nested fraction was not wrapped: ' + bare2);
    }}
    const bare3 = normalizeLatexClient('面积最大值为 \\\\frac{{3}}{{4}}，根式 \\\\sqrt[3]{{8}}，化学式 \\\\ce{{H2O}}。', {{ streaming: false }});
    if (!bare3.includes('$\\\\frac{{3}}{{4}}$') || !bare3.includes('$\\\\sqrt[3]{{8}}$') || !bare3.includes('$\\\\ce{{H2O}}$')) {{
      throw new Error('Inline bare latex commands were not wrapped: ' + bare3);
    }}
    const alreadyWrapped = normalizeLatexClient('$\\\\frac{{3}}{{4}}$', {{ streaming: false }});
    if (alreadyWrapped !== '$\\\\frac{{3}}{{4}}$') {{
      throw new Error('Already wrapped fraction was double-wrapped: ' + alreadyWrapped);
    }}
    const safeProse = normalizeLatexClient('选 B；路径 C:\\\\Users\\\\name；代码 `\\\\frac{{3}}{{4}}`', {{ streaming: false }});
    if (safeProse !== '选 B；路径 C:\\\\Users\\\\name；代码 `\\\\frac{{3}}{{4}}`') {{
      throw new Error('Non-latex prose or code span was altered: ' + safeProse);
    }}

    console.log('FORMULA_RENDER_SECURITY_OK');
    """
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"render.js 专项测试失败:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    assert "FORMULA_RENDER_SECURITY_OK" in proc.stdout


def test_backend_unescapes_literal_newline_without_breaking_latex() -> None:
    """后端 normalize_formula_text 还原普通正文中的字面量 \\n，同时完整保留 \\neq/\\nabla 与代码块。"""
    src = r"第一行\n第二行\r\n第三行，$a \neq b$ 与 $\nabla f$，代码：`foo\nbar`"
    out = normalize_formula_text(src, streaming=False)
    assert "第一行\n第二行\n第三行" in out
    assert r"\neq" in out
    assert r"\nabla" in out
    assert r"`foo\nbar`" in out
    assert r"第一行\n" not in out

    # 流式增量模式同样生效
    stream_out = normalize_formula_text(r"步骤结论：\n(1) $\sigma_2 = 1$", streaming=True)
    assert "步骤结论：\n(1)" in stream_out
    assert r"\n" not in stream_out


def test_backend_wraps_bare_latex_commands_without_false_positives() -> None:
    """后端 normalize_formula_text 全量模式自动为模型漏写定界符的裸 LaTeX 命令补包 $...$，不误伤正文与代码。"""
    assert normalize_formula_text(r"\frac{3}{4}", streaming=False) == r"$\frac{3}{4}$"
    assert normalize_formula_text(r"-\frac{\sqrt{3}}{2}。", streaming=False) == r"$-\frac{\sqrt{3}}{2}$。"
    assert (
        normalize_formula_text(r"区域面积最大值为 \frac{3}{4}，且 \ce{H2O} 与 \sqrt[3]{8}。", streaming=False)
        == r"区域面积最大值为 $\frac{3}{4}$，且 $\ce{H2O}$ 与 $\sqrt[3]{8}$。"
    )
    # 已包裹的不重复包裹
    assert normalize_formula_text(r"$\frac{3}{4}$", streaming=False) == r"$\frac{3}{4}$"
    # 代码块、纯选项、Windows 路径不受影响
    assert normalize_formula_text("B", streaming=False) == "B"
    assert normalize_formula_text(r"路径 C:\Users\name 与 `\frac{3}{4}`", streaming=False) == r"路径 C:\Users\name 与 `\frac{3}{4}`"
    # 流式模式不擅自包裹半截命令
    assert normalize_formula_text(r"\frac{3}{4}", streaming=True) == r"\frac{3}{4}"
