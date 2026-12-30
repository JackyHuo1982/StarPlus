r"""后端数学/理科公式规范化纯函数模块。

职责：
1. 修复 LLM 输出 JSON 时因单反斜杠转义导致的控制字符损坏（\f / \b / \t / \r），
   仅针对明确 LaTeX 命令特征，绝不破坏正常换行与中文。
2. 统一数学定界符（\[...\] -> $$...$$，\(...\) -> $...$），跳过 Markdown 代码块；
   全量模式下对裸露的 LaTeX 数学环境（cases/aligned/matrix 等）自动包裹 $$...$$。
3. 规范化常用理科/物理/化学宏（\degree -> ^\circ，\celsius -> ^\circ\text{C}），
   清理数学公式内部误入的全角逗号/括号/等号（保留 \text{...} 内中文标点），
   修复或清理孤立全角 ＄ 定界符误用。
4. 零外部重型依赖，纯 Python 线性扫描 + 预编译正则，单条执行 < 1ms。
"""

from __future__ import annotations

import re

from app.schemas.perception import PerceptionResult

# ---------------------------------------------------------------------------
# 1. JSON 单反斜杠转义损坏控制字符修复正则（绝不触碰 \n）
# ---------------------------------------------------------------------------

_CTRL_F_RE = re.compile(r"\x0c(rac|orall|lat|rown)")
_CTRL_B_RE = re.compile(
    r"\x08(egin|eta|ar|inom|ig|oldsymbol|oxed|ackslash|ot|ullet|ecause)"
)
_CTRL_T_RE = re.compile(
    r"\t(ext|imes|riangle|heta|o\b|an\b|au\b|herefore|op|ilde|frac)"
)
_CTRL_R_RE = re.compile(r"\r(ight|ho\b|angle|ceil|floor|m\b|ef)")

# ---------------------------------------------------------------------------
# 2. 代码块切分、定界符统一、裸环境与宏规范化正则
# ---------------------------------------------------------------------------

# 匹配 Markdown 围栏代码块（```...```）或行内代码（`...`）
_CODE_SPAN_RE = re.compile(r"(```[\s\S]*?```|`[^`\n]+`)")

# 匹配 \[...\] 与 \(...\)（避免误匹配 LaTeX 换行 \\[6pt] 中的 \\[）
_DISPLAY_BRACKET_RE = re.compile(r"(?<!\\)\\\[(.*?)(?<!\\)\\\]", re.DOTALL)
_INLINE_PAREN_RE = re.compile(r"(?<!\\)\\\((.*?)(?<!\\)\\\)", re.DOTALL)

# 匹配裸输出的常见数学环境
_BARE_ENV_RE = re.compile(
    r"\\begin\{(cases|aligned|align\*?|pmatrix|bmatrix|vmatrix|matrix|array|equation\*?)\}"
    r"(.*?)"
    r"\\end\{\1\}",
    re.DOTALL,
)

# 整段纯裸 LaTeX 表达式判定（无汉字、含明确 LaTeX 数学/化学命令）
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_STRONG_LATEX_CMD_RE = re.compile(
    r"\\(?:frac|dfrac|tfrac|sqrt|ce|binom|vec|overline|widehat|left|right|sum|int|lim|prod|"
    r"pm|mp|times|div|le|ge|leq|geq|ne|neq|approx|infty|pi|theta|alpha|beta|gamma|Delta|sin|cos|tan|log|ln)\b"
)
# 句中嵌入的裸带花括号 LaTeX 命令（精确扫描平衡参数，避免误伤普通文本）
_INLINE_BARE_CMD_RE = re.compile(r"\\(frac|dfrac|tfrac|binom|sqrt|ce)(?![A-Za-z])")

# 常用理科/物理/化学宏
_DEGREE_RE = re.compile(r"(?:\^\{?\\degree\}?|\\degree)(?![a-zA-Z])")
_CELSIUS_RE = re.compile(r"(?:\^\{?\\celsius\}?|\\celsius)(?![a-zA-Z])")
# LLM 双重转义导致的字面量 \n 或 \r\n（仅匹配后非英文字母、前非反斜杠，绝不误伤 \neq/\nabla/\nu 等）
_LITERAL_NEWLINE_RE = re.compile(r"(?<!\\)\\(?:r\\n|n)(?![A-Za-z])")

# 成对全角 ＄ 定界符
_PAIRED_FULLWIDTH_DOLLAR_RE = re.compile(r"＄([^＄\n]+?)＄")
# 非转义半角 $ 计数
_UNESCAPED_DOLLAR_RE = re.compile(r"(?<!\\)\$")

# 数学块内保留中文标点的文本宏名称
_TEXT_MACRO_RE = re.compile(
    r"\\(?:text(?:bf|it|rm|sf|tt)?|mbox|hbox)\s*\{"
)

_FULLWIDTH_MATH_TRANS = str.maketrans(
    {
        "，": ",",
        "（": "(",
        "）": ")",
        "＝": "=",
    }
)


def _repair_json_control_chars(text: str) -> str:
    """修复 JSON 单反斜杠转义损坏的控制字符（仅针对明确 LaTeX 命令前缀）。"""
    if "\x0c" in text:
        text = _CTRL_F_RE.sub(r"\\f\1", text)
    if "\x08" in text:
        text = _CTRL_B_RE.sub(r"\\b\1", text)
    if "\t" in text:
        text = _CTRL_T_RE.sub(r"\\t\1", text)
    if "\r" in text:
        text = _CTRL_R_RE.sub(r"\\r\1", text)
    return text


def _normalize_science_macros(text: str) -> str:
    r"""规范化 \degree 与 \celsius 等明确理科宏。"""
    if "\\degree" in text:
        text = _DEGREE_RE.sub(r"^\\circ", text)
    if "\\celsius" in text:
        text = _CELSIUS_RE.sub(r"^\\circ\\text{C}", text)
    return text


def _unescape_literal_newlines(text: str) -> str:
    r"""将普通正文中的双重转义字面量 \n / \r\n 还原为真实换行符（绝不触碰 \neq/\nabla 等 LaTeX 命令）。"""
    if "\\n" not in text and "\\r\\n" not in text:
        return text
    return _LITERAL_NEWLINE_RE.sub("\n", text)


def _normalize_fullwidth_dollars(text: str) -> str:
    """修复成对/混用全角 ＄ 定界符，并清理多余的孤立全角 ＄ 误用。"""
    if "＄" not in text:
        return text

    # 1. 先将同行的成对 ＄...＄ 转为标准 $...$
    text = _PAIRED_FULLWIDTH_DOLLAR_RE.sub(r"$\1$", text)
    if "＄" not in text:
        return text

    # 2. 若仍有残留全角 ＄：若半角未转义 $ 为奇数且仅剩 1 个 ＄，视为混用定界符并转半角配平；
    #    否则视为孤立误用的全角 ＄ 直接清理。
    remaining_fw = text.count("＄")
    ascii_dollars = len(_UNESCAPED_DOLLAR_RE.findall(text))
    if remaining_fw == 1 and (ascii_dollars % 2 == 1):
        return text.replace("＄", "$")
    return text.replace("＄", "")


def _normalize_math_body(body: str) -> str:
    """规范化数学定界符内部内容：转换误入的全角标点，但完整保留 \\text{...} 内中文标点。"""
    body = _normalize_science_macros(body)

    if not any(ch in body for ch in ("，", "（", "）", "＝")):
        return body

    # 若不含文本宏，直接整段转换
    if "\\" not in body or not _TEXT_MACRO_RE.search(body):
        return body.translate(_FULLWIDTH_MATH_TRANS)

    out: list[str] = []
    pos = 0
    n = len(body)
    while pos < n:
        m = _TEXT_MACRO_RE.search(body, pos)
        if m is None:
            out.append(body[pos:].translate(_FULLWIDTH_MATH_TRANS))
            break

        # 宏之前的纯数学部分做全角转半角
        if m.start() > pos:
            out.append(body[pos : m.start()].translate(_FULLWIDTH_MATH_TRANS))

        # 扫描匹配花括号，完整保留 \text{...} 内部内容
        brace_start = m.end() - 1  # 指向 '{'
        depth = 0
        i = brace_start
        while i < n:
            ch = body[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    i += 1
                    break
            i += 1
        out.append(body[m.start() : i])
        pos = i

    return "".join(out)


def _split_math_segments(text: str) -> list[tuple[str, str]]:
    """将非代码块文本线性切分为 ('text', ...)、('inline', ...)、('display', ...) 片段。"""
    segments: list[tuple[str, str]] = []
    n = len(text)
    i = 0
    plain_start = 0

    while i < n:
        ch = text[i]
        # 跳过转义字符（如 \$）
        if ch == "\\" and i + 1 < n:
            i += 2
            continue

        if ch == "$":
            # 判断是 $$ 还是单个 $
            if i + 1 < n and text[i + 1] == "$":
                # 查找闭合 $$
                j = i + 2
                found = -1
                while j < n:
                    if text[j] == "\\" and j + 1 < n:
                        j += 2
                        continue
                    if text[j] == "$" and j + 1 < n and text[j + 1] == "$":
                        found = j
                        break
                    j += 1
                if found != -1:
                    if i > plain_start:
                        segments.append(("text", text[plain_start:i]))
                    segments.append(("display", text[i + 2 : found]))
                    i = found + 2
                    plain_start = i
                    continue
                i += 2
                continue
            else:
                # 查找同行或跨行的闭合单 $（不跨越空行）
                j = i + 1
                found = -1
                while j < n:
                    if text[j] == "\\" and j + 1 < n:
                        j += 2
                        continue
                    if text[j] == "\n" and j + 1 < n and text[j + 1] == "\n":
                        break
                    if text[j] == "$":
                        # 避免把闭合 $$ 误当作单个 $
                        if j + 1 < n and text[j + 1] == "$":
                            break
                        found = j
                        break
                    j += 1
                if found != -1 and found > i + 1:
                    if i > plain_start:
                        segments.append(("text", text[plain_start:i]))
                    segments.append(("inline", text[i + 1 : found]))
                    i = found + 1
                    plain_start = i
                    continue
                i += 1
                continue

        i += 1

    if plain_start < n:
        segments.append(("text", text[plain_start:]))
    return segments


def _consume_balanced_group(text: str, pos: int, open_ch: str, close_ch: str) -> int:
    """从 pos 处（允许前导空白）扫描一组平衡括号，成功返回闭合后索引，失败返回 -1。"""
    n = len(text)
    i = pos
    while i < n and text[i] in " \t":
        i += 1
    if i >= n or text[i] != open_ch:
        return -1
    depth = 0
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def _wrap_bare_latex_commands(text: str) -> str:
    """在非代码块、非数学块的普通文本中，为模型漏写定界符的裸 LaTeX 命令自动补包 $...$。"""
    if "\\" not in text or not _STRONG_LATEX_CMD_RE.search(text):
        return text

    # 情况 A：整段（去掉首尾空白与末尾中文句号）本身不含汉字且含强 LaTeX 命令，例如 "\\frac{3}{4}" 或 "-\\frac{\\sqrt{3}}{2}"
    if "\n" not in text and "$" not in text and not _CJK_RE.search(text):
        m = re.match(r"^(\s*)(.*?)([。；，]?[\s]*)$", text)
        if m:
            lead, core, trail = m.group(1), m.group(2), m.group(3)
            if core and _STRONG_LATEX_CMD_RE.search(core):
                return f"{lead}${_normalize_math_body(core)}${trail}"

    # 情况 B：混合正文中的裸带花括号命令（\frac{a}{b}、\sqrt[n]{x}、\ce{H2O} 等）
    out: list[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        m = _INLINE_BARE_CMD_RE.search(text, pos)
        if m is None:
            out.append(text[pos:])
            break

        cmd = m.group(1)
        end = m.end()
        if cmd in ("frac", "dfrac", "tfrac", "binom"):
            arg1_end = _consume_balanced_group(text, end, "{", "}")
            arg2_end = _consume_balanced_group(text, arg1_end, "{", "}") if arg1_end != -1 else -1
            end = arg2_end
        elif cmd == "sqrt":
            opt_end = _consume_balanced_group(text, end, "[", "]")
            next_pos = opt_end if opt_end != -1 else end
            end = _consume_balanced_group(text, next_pos, "{", "}")
        elif cmd == "ce":
            end = _consume_balanced_group(text, end, "{", "}")
        else:
            end = -1

        if end != -1:
            out.append(text[pos : m.start()])
            raw_cmd = text[m.start() : end]
            out.append(f"${_normalize_math_body(raw_cmd)}$")
            pos = end
        else:
            out.append(text[pos : m.end()])
            pos = m.end()

    return "".join(out)


def _normalize_plain_prose(text: str, *, streaming: bool) -> str:
    """处理非代码块、非数学块内的普通文本。"""
    text = _unescape_literal_newlines(text)
    if not streaming and "\\begin{" in text:
        text = _BARE_ENV_RE.sub(
            lambda m: f"$${_normalize_math_body(m.group(0))}$$",
            text,
        )
    if not streaming and "\\" in text:
        text = _wrap_bare_latex_commands(text)
    return _normalize_science_macros(text)


def _normalize_non_code_chunk(chunk: str, *, streaming: bool) -> str:
    """对非代码块区域执行定界符统一、裸环境包裹与数学块内部标点规范化。"""
    # 1. 全角 ＄ 处理（流式模式不做全局奇偶删除，仅修复明显成对 ＄...＄）
    if "＄" in chunk:
        if streaming:
            chunk = _PAIRED_FULLWIDTH_DOLLAR_RE.sub(r"$\1$", chunk)
        else:
            chunk = _normalize_fullwidth_dollars(chunk)

    # 2. 统一 \[...\] -> $$...$$ 与 \(...\) -> $...$
    if "\\[" in chunk:
        chunk = _DISPLAY_BRACKET_RE.sub(lambda m: f"$${m.group(1)}$$", chunk)
    if "\\(" in chunk:
        chunk = _INLINE_PAREN_RE.sub(lambda m: f"${m.group(1).strip()}$", chunk)

    # 3. 流式模式：避免误判跨 chunk 的未闭合定界符，仅对明确完整的数学段与明确宏做轻量规范化
    if streaming:
        if "$" not in chunk:
            return _normalize_science_macros(_unescape_literal_newlines(chunk))
        segments = _split_math_segments(chunk)
        out: list[str] = []
        for kind, content in segments:
            if kind == "display":
                out.append(f"$${_normalize_math_body(content)}$$")
            elif kind == "inline":
                out.append(f"${_normalize_math_body(content)}$")
            else:
                out.append(_normalize_science_macros(_unescape_literal_newlines(content)))
        return "".join(out)

    # 4. 全量模式：切分已有数学块与普通文本，分别规范化
    segments = _split_math_segments(chunk)
    out = []
    for kind, content in segments:
        if kind == "display":
            out.append(f"$${_normalize_math_body(content)}$$")
        elif kind == "inline":
            out.append(f"${_normalize_math_body(content)}$")
        else:
            out.append(_normalize_plain_prose(content, streaming=False))
    return "".join(out)


def normalize_formula_text(text: str, *, streaming: bool = False) -> str:
    """规范化文本中的 LaTeX/理科公式表示。

    参数：
    - text: 原始文本（题干、步骤、答案或流式 delta）。
    - streaming: True 表示流式增量片段模式（仅执行控制字符自愈、完整定界符统一与明确宏替换，
      不破坏跨包定界符或半截 LaTeX 环境）；False 表示全量文本模式。
    """
    if not text:
        return text

    # 第一步：修复 JSON 单反斜杠转义损坏的控制字符（全量与流式均执行）
    repaired = _repair_json_control_chars(text)

    # 快速通道：无反斜杠、无美元符（含全角）、无代码块时直接返回
    if "\\" not in repaired and "$" not in repaired and "＄" not in repaired:
        return repaired

    # 第二步：跳过 Markdown 代码块，对非代码区域做公式规范化
    if "`" not in repaired:
        return _normalize_non_code_chunk(repaired, streaming=streaming)

    parts = _CODE_SPAN_RE.split(repaired)
    result: list[str] = []
    for idx, part in enumerate(parts):
        if not part:
            continue
        # 奇数索引为正则捕获的代码块，原样保留
        if idx % 2 == 1:
            result.append(part)
        else:
            result.append(_normalize_non_code_chunk(part, streaming=streaming))
    return "".join(result)


def normalize_perception_formulas(perception: PerceptionResult) -> PerceptionResult:
    """对视觉感知结果中的 stem_md 与 uncertain_spans 执行全量公式规范化（纯函数）。"""
    normalized_stem = normalize_formula_text(perception.stem_md, streaming=False)
    normalized_spans = [
        normalize_formula_text(span, streaming=False)
        for span in perception.uncertain_spans
    ]
    return perception.model_copy(
        update={
            "stem_md": normalized_stem,
            "uncertain_spans": normalized_spans,
        }
    )
