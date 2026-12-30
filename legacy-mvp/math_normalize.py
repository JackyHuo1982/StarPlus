"""Conservative display normalization. No evaluation or edits to the question stem."""
import re

_PROTECTED = re.compile(r'(\x60{3}[\s\S]*?(?:\x60{3}|$)|\x60[^\x60]*\x60|\$\$[\s\S]*?\$\$|\$[^$\n]*\$|\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]|\\ce\{(?:[^{}]|\{[^{}]*\})*\})')
_SUP="⁰¹²³⁴⁵⁶⁷⁸⁹"
_SUB="₀₁₂₃₄₅₆₇₈₉"
_TRANS=str.maketrans(_SUP+_SUB,"0123456789"*2)


def typography(text):
    """Some OCR results contain literal numeric markup. Never parse arbitrary HTML."""
    if "<" not in text:
        return text
    def convert(m):
        tag,value=m.groups()
        digits=_SUP if tag.lower()=="sup" else _SUB
        return value.translate(str.maketrans("0123456789",digits))
    return re.sub(r"<(sup|sub)>([0-9]{1,8}|[①-⑳])</\1>",convert,text,flags=re.I)

_SYMBOLS={"∠":r"\angle ","△":r"\triangle ","⊥":r"\perp ","∥":r"\parallel ",
          "∽":r"\sim ","≌":r"\cong ","≤":r"\le ","≥":r"\ge ","≠":r"\ne ",
          "×":r"\times ","÷":r"\div ","π":r"\pi ","−":"-","°":r"^{\circ}"}
_RUN=re.compile(r"(?:\\(?:sin|cos|tan|log|ln|sqrt|angle|triangle|times|perp|parallel|cdot) +(?=[a-zA-Z0-9])|[A-Za-z0-9α-ωΓ-Ω√∠△⊥∥∽≌≤≥≠×÷π−°²³⁰¹⁴-⁹₀-₉⁺⁻+\-*/=(){}\[\]^_\\.:|∞±′])+")
_CMD=re.compile(r"\\(?:[dt]?frac|sqrt|sin|cos|tan|log|ln|angle|triangle|times|cdot|perp|parallel|boxed|mathrm|pi|theta|alpha|beta|gamma|Delta|infty|leq?|geq?|ne[q]?|sum|pm|vec|overline|approx|div)\b")
_ROOT=re.compile(r"√(\((?:[^()]|\([^()]*\))*\)|\d+(?:\.\d+)?|[A-Za-z](?:[_^]\{[0-9]+\})?)")


def _convert(run):
    if not (_CMD.search(run) or re.search(r"[√∠△⊥∥∽≌⁰¹²³⁴-⁹₀-₉]|[A-Za-z0-9][_^][{0-9]"
                                          r"|\\[dt]?frac\d\d|\\sqrt\d|e\^[-−]$|(?:sin|cos|tan)\d+°",run)):
        return run
    if (run.count("(")!=run.count(")") or run.count("{")!=run.count("}")
        or re.search(r"[A-Za-z]{4,}",re.sub(r"\\[A-Za-z]+"," ",run))
        or re.search(r"[⁺⁻]|[A-Z][a-z]?[₀-₉]|[A-Z][a-z]?[⁰¹²³⁴-⁹]+[+−-]",run)
        or re.search(r"\\(?:sqrt|[dt]?frac|mathrm|boxed|vec|overline)$|\\[dt]?frac\{[^{}]*\}$|[_^\\]$",run)):
        return run
    text=re.sub(r"\\([dt]?frac)(\d)(\d)(?!\d)",r"\\\1{\2}{\3}",run)
    text=re.sub(r"(?<![a-zA-Z])([vVaAF])([∥⊥])(′{0,2})(?![A-Za-z])",
                lambda m:m[1]+(r"_{\parallel}" if m[2]=="∥" else r"_{\perp}")+"'"*len(m[3]),text)
    text=re.sub(r"e\^[-−]$",r"e^{-}",text)
    text=re.sub(r"(?<![\\A-Za-z])(sin|cos|tan)(?=\d+°)",r"\\\1 ",text)
    text=re.sub(r"[⁰¹²³⁴-⁹]+",lambda m:"^{"+m[0].translate(_TRANS)+"}",text)
    text=re.sub(r"[₀-₉]+",lambda m:"_{"+m[0].translate(_TRANS)+"}",text)
    text=re.sub(r"(?<![\\A-Za-z])(sin|cos|tan)(?=∠|\()",r"\\\1",text)
    for _ in range(6):
        if "√" not in text:break
        text=_ROOT.sub(lambda m:r"\sqrt{"+(m[1][1:-1] if m[1].startswith("(") else m[1])+"}",text)
    if "√" in text:return run
    text="".join(_SYMBOLS.get(c,c) for c in text).rstrip()
    text=re.sub(r"(^|=)(\d*\\sqrt\{\d+\})/(\d+)(?=$|=)",r"\1\\frac{\2}{\3}",text)
    return "$"+text+"$"


def _plain(text):
    if "$" in text:return text
    return _RUN.sub(lambda m:_convert(m[0]),text)


def normalize(text):
    parts=_PROTECTED.split(text)
    for i in range(0,len(parts),2):
        value=_plain(parts[i])
        if value!=parts[i]:
            # Adjacent dollar delimiters are otherwise read as display math.
            if i and parts[i-1].endswith("$") and value.startswith("$"):
                value=" "+value
            if i+1<len(parts) and parts[i+1].startswith("$") and value.endswith("$"):
                value+=" "
        parts[i]=value
    return "".join(parts)


def stable_prefix(text):
    # Only commit prose boundaries. Incomplete formula prefixes such as
    # "x\cos " and "AB=" can acquire another operand on the next SSE frame.
    if "\x60" in text or "\\(" in text or "\\[" in text or "\\ce" in text:
        return ""
    return re.sub(r"[^\u4e00-\u9fff，。；：！？、\n]+$","",text)
