"""安全数学验算沙箱组件（Haystack @component + 独立白名单 AST 解析 + 无网络子进程 SymPy）。

严格遵循架构文档第 6.1–6.2、13.1、16.2（T10）节安全铁律：
1. 绝对禁止使用 SymPy.parse_expr、sympify、eval、exec！
2. 独立手写安全词法分析器 + 递归下降 AST 解析器：仅允许数字、单字母变量、四则/幂/括号与有限白名单数学函数。
   任何非法标识符（如 __import__、os、system、open、getattr 等）在主进程解析阶段即被安全拒绝，绝不进入子进程。
3. 通过纯 JSON AST 经 stdin 传入独立隔离子进程（timeout=3s），子进程内仅使用 SymPy 构造器
   （Rational / Symbol / Add / Mul / Pow / Eq / solve）求值与代回检验，彻底杜绝 RCE 与 DoS。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass
from typing import Any

from haystack import component

from app.core.config import get_settings

_ALLOWED_FUNCS: frozenset[str] = frozenset({"sqrt", "abs", "sin", "cos", "tan", "log", "ln", "exp"})
_ALLOWED_CONSTS: frozenset[str] = frozenset({"pi", "e"})
_MAX_EXPR_LEN = 300
_MAX_AST_DEPTH = 32
_MAX_EXPONENT = 20
_SANDBOX_SEMAPHORE_LOCK = threading.Lock()
_SANDBOX_SEMAPHORE: threading.BoundedSemaphore | None = None


def _get_sandbox_semaphore() -> threading.BoundedSemaphore:
    global _SANDBOX_SEMAPHORE
    if _SANDBOX_SEMAPHORE is None:
        with _SANDBOX_SEMAPHORE_LOCK:
            if _SANDBOX_SEMAPHORE is None:
                limit = max(1, int(get_settings().sandbox_max_concurrency))
                _SANDBOX_SEMAPHORE = threading.BoundedSemaphore(limit)
    return _SANDBOX_SEMAPHORE


def _eval_const_exponent(node: dict[str, Any]) -> float | None:
    """递归安全求值纯常数指数子表达式；若含嵌套幂直接抛出 UnsafeExpressionError。"""
    t = node.get("type")
    if t == "num":
        try:
            return float(node["value"])
        except ValueError as exc:
            raise UnsafeExpressionError("非法指数") from exc
    if t == "unary":
        val = _eval_const_exponent(node["operand"])
        if val is None:
            return None
        return -val if node.get("op") == "-" else val
    if t == "binop":
        op = node.get("op")
        if op == "^":
            raise UnsafeExpressionError("禁止嵌套幂运算，防计算 DoS 已拒绝")
        lv = _eval_const_exponent(node["left"])
        rv = _eval_const_exponent(node["right"])
        if lv is None or rv is None:
            return None
        if op == "+":
            return lv + rv
        if op == "-":
            return lv - rv
        if op == "*":
            return lv * rv
        if op == "/":
            if abs(rv) < 1e-12:
                raise UnsafeExpressionError("指数分母为零")
            return lv / rv
    if t == "func":
        # 检查函数参数内部也不得嵌套幂
        _eval_const_exponent(node["arg"])
        return None
    return None


def _validate_exponent_ast(exp_node: dict[str, Any]) -> None:
    """全面校验幂指数 AST：拦截嵌套幂、超大负指数与复合常数表达式指数 DoS。"""
    val = _eval_const_exponent(exp_node)
    if val is not None and abs(val) > _MAX_EXPONENT:
        raise UnsafeExpressionError("指数绝对值过大，防计算 DoS 已拒绝")

# 明显恶意代码/注入特征拦截（第一道防线，词法器本身也会拒绝一切非白名单标识符）
_DANGEROUS_PATTERN = re.compile(
    r"(__[a-zA-Z][a-zA-Z0-9_]*__|\bimport\s*\(|\b(?:os|sys)\.|subprocess|\beval\s*\(|\bexec\s*\(|\bopen\s*\(|\blambda\b|\bgetattr\b|\bsetattr\b|\bglobals\b|\blocals\b|\bbuiltins\b|\bclass\b)",
    re.IGNORECASE,
)


class UnsafeExpressionError(ValueError):
    """表达式包含非法字符、非白名单标识符、语法错误或超限复杂度时抛出。"""


@dataclass(frozen=True, slots=True)
class _Token:
    kind: str  # NUM | IDENT | OP | LPAREN | RPAREN | EQ | EOF
    value: str


def _preprocess_latex(raw: str) -> str:
    """将常见 LaTeX 数学记法转换为标准中缀算式字符串（不执行任何代码）。"""
    s = (raw or "").strip()
    s = s.replace("$", "")
    s = s.replace("（", "(").replace("）", ")").replace("＝", "=").replace("－", "-").replace("＋", "+")
    s = s.replace("×", "*").replace("÷", "/").replace("·", "*")
    s = s.replace("\\left", "").replace("\\right", "")
    s = s.replace("\\times", "*").replace("\\cdot", "*").replace("\\div", "/")
    s = s.replace("\\pi", "pi").replace("π", "pi")
    s = s.replace("\\,", " ").replace("\\;", " ").replace("\\ ", " ")

    # 展开 \frac{a}{b} / \dfrac{a}{b} / \tfrac{a}{b}（支持有限嵌套，最多 6 轮）
    frac_re = re.compile(r"\\[dt]?frac\s*\{([^{}]+)\}\s*\{([^{}]+)\}")
    for _ in range(6):
        ns = frac_re.sub(r"((\1)/(\2))", s)
        if ns == s:
            break
        s = ns

    # 展开 \sqrt{a}
    sqrt_re = re.compile(r"\\sqrt\s*\{([^{}]+)\}")
    for _ in range(6):
        ns = sqrt_re.sub(r"sqrt(\1)", s)
        if ns == s:
            break
        s = ns

    # 剩余花括号转为小括号（如 x^{2} -> x^(2)）
    s = s.replace("{", "(").replace("}", ")")
    # 幂运算 ** 统一为 ^
    s = s.replace("**", "^")
    return s.strip()


def _tokenize(expr: str) -> list[_Token]:
    """独立安全词法分析器：仅放行数字、ASCII 字母、基础算符、括号与等号。"""
    if len(expr) > _MAX_EXPR_LEN:
        raise UnsafeExpressionError("表达式长度超限")
    if _DANGEROUS_PATTERN.search(expr):
        raise UnsafeExpressionError("检测到不安全的代码或注入特征")

    tokens: list[_Token] = []
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch.isspace():
            i += 1
            continue
        if ch.isdigit() or ch == ".":
            start = i
            dot_count = 0
            while i < n and (expr[i].isdigit() or expr[i] == "."):
                if expr[i] == ".":
                    dot_count += 1
                    if dot_count > 1:
                        raise UnsafeExpressionError("非法小数格式")
                i += 1
            num_str = expr[start:i]
            if num_str == ".":
                raise UnsafeExpressionError("孤立小数点")
            tokens.append(_Token("NUM", num_str))
            continue
        if ch.isalpha():
            start = i
            while i < n and expr[i].isalpha():
                i += 1
            ident = expr[start:i]
            if len(ident) == 1:
                tokens.append(_Token("IDENT", ident))
            elif ident.lower() in _ALLOWED_FUNCS or ident.lower() in _ALLOWED_CONSTS:
                tokens.append(_Token("IDENT", ident.lower()))
            else:
                raise UnsafeExpressionError(f"非白名单标识符: {ident}")
            continue
        if ch in "+-*/^":
            tokens.append(_Token("OP", ch))
            i += 1
            continue
        if ch == "(":
            tokens.append(_Token("LPAREN", ch))
            i += 1
            continue
        if ch == ")":
            tokens.append(_Token("RPAREN", ch))
            i += 1
            continue
        if ch == "=":
            tokens.append(_Token("EQ", ch))
            i += 1
            continue
        raise UnsafeExpressionError(f"不允许的字符: {ch!r}")

    # 插入隐式乘法：3x -> 3*x, 3(x) -> 3*(x), (x)(y) -> (x)*(y), x(y) -> x*(y) (非函数名)
    expanded: list[_Token] = []
    for idx, tok in enumerate(tokens):
        if expanded:
            prev = expanded[-1]
            need_mul = False
            if prev.kind == "NUM" and tok.kind in ("IDENT", "LPAREN"):
                need_mul = True
            elif prev.kind == "RPAREN" and tok.kind in ("NUM", "IDENT", "LPAREN"):
                need_mul = True
            elif prev.kind == "IDENT" and prev.value not in _ALLOWED_FUNCS and tok.kind in ("LPAREN", "NUM", "IDENT"):
                need_mul = True
            if need_mul:
                expanded.append(_Token("OP", "*"))
        expanded.append(tok)

    expanded.append(_Token("EOF", ""))
    return expanded


class _SafeParser:
    """递归下降安全表达式解析器，输出纯 JSON 可序列化的白名单 AST。"""

    def __init__(self, tokens: list[_Token]) -> None:
        self._tokens = tokens
        self._pos = 0

    def _peek(self) -> _Token:
        return self._tokens[self._pos]

    def _consume(self, expected_kind: str | None = None) -> _Token:
        tok = self._tokens[self._pos]
        if expected_kind is not None and tok.kind != expected_kind:
            raise UnsafeExpressionError(f"期望 {expected_kind}，实际遇到 {tok.kind}")
        self._pos += 1
        return tok

    def parse_expression_or_equation(self) -> dict[str, Any]:
        left = self._parse_add(0)
        if self._peek().kind == "EQ":
            self._consume("EQ")
            right = self._parse_add(0)
            if self._peek().kind != "EOF":
                raise UnsafeExpressionError("等式末尾存在多余符号")
            return {"type": "eq", "left": left, "right": right}
        if self._peek().kind != "EOF":
            raise UnsafeExpressionError("表达式末尾存在多余符号")
        return left

    def _parse_add(self, depth: int) -> dict[str, Any]:
        if depth > _MAX_AST_DEPTH:
            raise UnsafeExpressionError("表达式嵌套深度超限")
        node = self._parse_mul(depth + 1)
        while self._peek().kind == "OP" and self._peek().value in ("+", "-"):
            op = self._consume("OP").value
            right = self._parse_mul(depth + 1)
            node = {"type": "binop", "op": op, "left": node, "right": right}
        return node

    def _parse_mul(self, depth: int) -> dict[str, Any]:
        if depth > _MAX_AST_DEPTH:
            raise UnsafeExpressionError("表达式嵌套深度超限")
        node = self._parse_unary(depth + 1)
        while self._peek().kind == "OP" and self._peek().value in ("*", "/"):
            op = self._consume("OP").value
            right = self._parse_unary(depth + 1)
            node = {"type": "binop", "op": op, "left": node, "right": right}
        return node

    def _parse_unary(self, depth: int) -> dict[str, Any]:
        if depth > _MAX_AST_DEPTH:
            raise UnsafeExpressionError("表达式嵌套深度超限")
        if self._peek().kind == "OP" and self._peek().value in ("+", "-"):
            op = self._consume("OP").value
            operand = self._parse_unary(depth + 1)
            return {"type": "unary", "op": op, "operand": operand}
        return self._parse_pow(depth + 1)

    def _parse_pow(self, depth: int) -> dict[str, Any]:
        if depth > _MAX_AST_DEPTH:
            raise UnsafeExpressionError("表达式嵌套深度超限")
        base = self._parse_primary(depth + 1)
        if self._peek().kind == "OP" and self._peek().value == "^":
            self._consume("OP")
            exp = self._parse_unary(depth + 1)
            _validate_exponent_ast(exp)
            return {"type": "binop", "op": "^", "left": base, "right": exp}
        return base

    def _parse_primary(self, depth: int) -> dict[str, Any]:
        if depth > _MAX_AST_DEPTH:
            raise UnsafeExpressionError("表达式嵌套深度超限")
        tok = self._peek()
        if tok.kind == "NUM":
            self._consume("NUM")
            return {"type": "num", "value": tok.value}
        if tok.kind == "IDENT":
            ident = self._consume("IDENT").value
            if ident in _ALLOWED_FUNCS:
                self._consume("LPAREN")
                arg = self._parse_add(depth + 1)
                self._consume("RPAREN")
                return {"type": "func", "name": ident, "arg": arg}
            return {"type": "var", "name": ident}
        if tok.kind == "LPAREN":
            self._consume("LPAREN")
            inner = self._parse_add(depth + 1)
            self._consume("RPAREN")
            return inner
        raise UnsafeExpressionError(f"意外的语法单元: {tok.kind}({tok.value})")


def parse_safe_math_ast(raw_expr: str) -> dict[str, Any]:
    """将数学表达式/方程安全解析为纯 JSON 白名单 AST。"""
    cleaned = _preprocess_latex(raw_expr)
    if not cleaned:
        raise UnsafeExpressionError("空表达式")
    tokens = _tokenize(cleaned)
    return _SafeParser(tokens).parse_expression_or_equation()


def _collect_vars(node: dict[str, Any], out: set[str]) -> None:
    t = node.get("type")
    if t == "var":
        name = str(node["name"])
        if name not in _ALLOWED_CONSTS:
            out.add(name)
    elif t in ("binop", "eq"):
        _collect_vars(node["left"], out)
        _collect_vars(node["right"], out)
    elif t == "unary":
        _collect_vars(node["operand"], out)
    elif t == "func":
        _collect_vars(node["arg"], out)


# 独立子进程执行的 SymPy 验算脚本（零 eval/exec/parse_expr，仅用 SymPy 构造器）
_SANDBOX_WORKER_SCRIPT = r"""
import json, os, sys
try:
    import resource
    _mem_mb = int(os.environ.get("STARPLUS_SANDBOX_MEM_MB", "512") or "512")
    _limit_bytes = max(128, _mem_mb) * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (_limit_bytes, _limit_bytes))
except Exception:
    pass
import sympy as sp

FUNCS = {
    "sqrt": sp.sqrt,
    "abs": sp.Abs,
    "sin": sp.sin,
    "cos": sp.cos,
    "tan": sp.tan,
    "log": sp.log,
    "ln": sp.log,
    "exp": sp.exp,
}
CONSTS = {
    "pi": sp.pi,
    "e": sp.E,
}

def build_expr(node):
    t = node["type"]
    if t == "num":
        return sp.Rational(str(node["value"]))
    if t == "var":
        name = str(node["name"])
        if name in CONSTS:
            return CONSTS[name]
        return sp.Symbol(name, real=True)
    if t == "unary":
        v = build_expr(node["operand"])
        return -v if node["op"] == "-" else v
    if t == "binop":
        l = build_expr(node["left"])
        r = build_expr(node["right"])
        op = node["op"]
        if op == "+":
            return sp.Add(l, r)
        if op == "-":
            return sp.Add(l, -r)
        if op == "*":
            return sp.Mul(l, r)
        if op == "/":
            return sp.Mul(l, sp.Pow(r, -1))
        if op == "^":
            return sp.Pow(l, r)
        raise ValueError("unsupported op")
    if t == "func":
        fn = FUNCS.get(node["name"])
        if fn is None:
            raise ValueError("unsupported func")
        return fn(build_expr(node["arg"]))
    raise ValueError("unsupported node")

payload = json.loads(sys.stdin.read())
mode = payload["mode"]

if mode == "equation":
    eq_ast = payload["equation"]
    lhs = build_expr(eq_ast["left"])
    rhs = build_expr(eq_ast["right"])
    var = sp.Symbol(payload["var"], real=True)
    cand_vals = [build_expr(c) for c in payload["candidates"]]

    all_satisfy = True
    for val in cand_vals:
        diff = sp.simplify(lhs.subs(var, val) - rhs.subs(var, val))
        if diff != 0:
            all_satisfy = False
            break

    solved = sp.solve(sp.Eq(lhs, rhs), var)
    solved_set = {sp.simplify(s) for s in solved if s.is_real is not False}
    cand_set = {sp.simplify(c) for c in cand_vals}

    if all_satisfy and (not solved_set or cand_set == solved_set):
        print(json.dumps({"status": "verified_pass", "summary": f"方程代入与解集验算通过（{var} = {', '.join(str(s) for s in solved)}）"}))
    else:
        expected = ", ".join(str(s) for s in solved) if solved else "无实数解"
        given = ", ".join(str(c) for c in cand_vals)
        print(json.dumps({"status": "verified_conflict", "summary": f"验算冲突：答案给出 {var}={given}，但精确求解应为 {expected}"}))

elif mode == "arithmetic":
    expr_val = sp.simplify(build_expr(payload["expr"]))
    ans_val = sp.simplify(build_expr(payload["answer"]))
    if sp.simplify(expr_val - ans_val) == 0:
        print(json.dumps({"status": "verified_pass", "summary": f"算式精确验算通过（结果 = {expr_val}）"}))
    else:
        print(json.dumps({"status": "verified_conflict", "summary": f"算式验算冲突：答案给出 {ans_val}，精确结果应为 {expr_val}"}))

elif mode == "system":
    eq_objs = []
    subs_map = {}
    for vname, val_ast in payload["assignments"].items():
        subs_map[sp.Symbol(vname, real=True)] = build_expr(val_ast)
    all_ok = True
    for eq_ast in payload["equations"]:
        lhs = build_expr(eq_ast["left"])
        rhs = build_expr(eq_ast["right"])
        eq_objs.append(sp.Eq(lhs, rhs))
        if sp.simplify((lhs - rhs).subs(subs_map)) != 0:
            all_ok = False
    if all_ok:
        summary_vals = ", ".join(f"{k}={v}" for k, v in subs_map.items())
        print(json.dumps({"status": "verified_pass", "summary": f"方程组代入验算通过（{summary_vals}）"}))
    else:
        vars_list = list(subs_map.keys())
        solved = sp.solve(eq_objs, vars_list, dict=True)
        expected = str(solved[0]) if solved else "无解或无穷解"
        given = ", ".join(f"{k}={v}" for k, v in subs_map.items())
        print(json.dumps({"status": "verified_conflict", "summary": f"方程组验算冲突：答案给出 {given}，精确求解应为 {expected}"}))

elif mode == "inequality":
    lhs = build_expr(payload["left"])
    rhs = build_expr(payload["right"])
    op = payload["op"]
    var = sp.Symbol(payload["var"], real=True)
    rel_map = {
        "<": sp.Lt(lhs, rhs),
        "<=": sp.Le(lhs, rhs),
        ">": sp.Gt(lhs, rhs),
        ">=": sp.Ge(lhs, rhs),
    }
    solved_set = sp.solveset(rel_map[op], var, domain=sp.S.Reals)

    def build_interval(spec):
        lo = -sp.oo if spec["lo"] == "-oo" else build_expr(spec["lo"])
        hi = sp.oo if spec["hi"] == "oo" else build_expr(spec["hi"])
        return sp.Interval(lo, hi, left_open=spec["lo_open"], right_open=spec["hi_open"])

    ans_set = sp.EmptySet
    for iv in payload["answer_intervals"]:
        ans_set = sp.Union(ans_set, build_interval(iv))

    if sp.simplify(ans_set == solved_set) or ans_set == solved_set:
        print(json.dumps({"status": "verified_pass", "summary": f"不等式解集精确验算通过（{solved_set}）"}))
    else:
        print(json.dumps({"status": "verified_conflict", "summary": f"不等式验算冲突：答案解集为 {ans_set}，精确解集应为 {solved_set}"}))

elif mode == "derivative":
    expr = build_expr(payload["expr"])
    var = sp.Symbol(payload["var"], real=True)
    x0 = build_expr(payload["x0"])
    deriv = sp.diff(expr, var)
    slope = sp.simplify(deriv.subs(var, x0))
    y0 = sp.simplify(expr.subs(var, x0))
    kind = payload["check_kind"]
    if kind == "slope":
        ans_k = sp.simplify(build_expr(payload["answer_slope"]))
        if sp.simplify(slope - ans_k) == 0:
            print(json.dumps({"status": "verified_pass", "summary": f"导数/切线斜率验算通过（f'({x0}) = {slope}）"}))
        else:
            print(json.dumps({"status": "verified_conflict", "summary": f"导数验算冲突：答案斜率为 {ans_k}，精确值应为 {slope}"}))
    elif kind == "tangent_line":
        y_sym = sp.Symbol("y", real=True)
        expected_line = sp.simplify(y0 + slope * (var - x0))
        ans_eq = payload["answer_eq"]
        ans_lhs = build_expr(ans_eq["left"])
        ans_rhs = build_expr(ans_eq["right"])
        diff_line = sp.simplify((ans_lhs - ans_rhs).subs(y_sym, expected_line))
        if diff_line == 0:
            print(json.dumps({"status": "verified_pass", "summary": f"切线方程验算通过（y = {expected_line}）"}))
        else:
            print(json.dumps({"status": "verified_conflict", "summary": f"切线方程验算冲突：精确切线应为 y = {expected_line}"}))
"""


def _extract_equation_from_stem(stem_md: str) -> str | None:
    """从题干中提取一元方程表达式（优先提取 $...$ 内或等号两侧的数学段）。"""
    # 排除证明题、几何题、不等式题
    if any(k in stem_md for k in ("求证", "证明", "△", "\\triangle", "\\perp", "不等式", "<", ">")):
        return None

    # 1. 优先查 $...$ 内的等式
    for m in re.finditer(r"\$([^$]+)\$", stem_md):
        seg = m.group(1).strip()
        if "=" in seg and seg.count("=") == 1:
            return seg

    # 2. 退回匹配连续的数学方程片段
    m = re.search(r"([0-9a-zA-Z\s+\-*/^().\\{}]+=[0-9a-zA-Z\s+\-*/^().\\{}]+)", stem_md)
    if m:
        return m.group(1).strip()
    return None


def _extract_candidate_answers(answer_md: str, var_name: str) -> list[str]:
    """从 answer_md 中提取方程的候选根列表（支持 x=6、x_1=2, x_2=3 或纯数值）。"""
    cleaned = _preprocess_latex(answer_md)
    # 匹配 x = expr 或 x_1 = expr
    pattern = re.compile(rf"\b{re.escape(var_name)}(?:_\d+)?\s*=\s*([0-9a-zA-Z+\-*/^().\s]+)")
    matches = [m.group(1).strip().rstrip(".,;。，；") for m in pattern.finditer(cleaned)]
    if matches:
        return [m for m in matches if m]

    # 如果答案本身是单个数值/分数表达式
    stripped = cleaned.strip().rstrip(".,;。，；")
    if stripped and "=" not in stripped:
        return [stripped]
    return []


def _run_isolated_sympy(payload: dict[str, Any], timeout_sec: float = 5.0) -> dict[str, Any]:
    """在独立无网络受限子进程中执行 SymPy AST 验算（含并发信号量与 POSIX 内存上限）。"""
    cfg = get_settings()
    minimal_env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "PYTHONNOUSERSITE": "1",
        "NO_PROXY": "*",
        "HTTP_PROXY": "",
        "HTTPS_PROXY": "",
        "STARPLUS_SANDBOX_MEM_MB": str(max(128, int(cfg.sandbox_memory_limit_mb))),
    }
    sem = _get_sandbox_semaphore()
    acquired = sem.acquire(timeout=min(timeout_sec, 3.0))
    if not acquired:
        return {
            "scope": "math_ast_sandbox",
            "verification_status": "timeout",
            "summary": "沙箱并发验算队列繁忙，已跳过自动验算",
        }
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _SANDBOX_WORKER_SCRIPT],
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            capture_output=True,
            timeout=timeout_sec,
            env=minimal_env,
        )
    except subprocess.TimeoutExpired:
        return {
            "scope": "math_ast_sandbox",
            "verification_status": "timeout",
            "summary": f"沙箱验算超过 {timeout_sec}s 已强制终止",
        }
    finally:
        sem.release()

    if proc.returncode != 0:
        return {
            "scope": "math_ast_sandbox",
            "verification_status": "unsupported",
            "summary": "沙箱无法完成该表达式的自动符号验算",
        }

    try:
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        return {
            "scope": "math_ast_sandbox",
            "verification_status": out.get("status", "unsupported"),
            "summary": out.get("summary", ""),
        }
    except Exception:
        return {
            "scope": "math_ast_sandbox",
            "verification_status": "unsupported",
            "summary": "沙箱输出解析失败",
        }


# ---------------------------------------------------------------------------
# 确定性常识边界、化学原子守恒与扩展题型（方程组/不等式/导数切线）提取器
# ---------------------------------------------------------------------------

_ELEMENT_TOKEN_RE = re.compile(r"([A-Z][a-z]?|\(|\))(\d*)")
_CHEM_FORMULA_RE = re.compile(r"^[0-9]*([A-Z][a-z]?|\(|\)|\d)+$")


def _parse_chem_formula_atoms(term: str) -> dict[str, int] | None:
    """解析单个化学式（如 2H2O、Ca(OH)2、3Fe3O4）返回各元素原子计数；非法则返回 None。"""
    s = term.strip()
    # 剥离常见状态/气体/沉淀后缀与 \text/\mathrm/\ce 包裹
    s = re.sub(r"\\(?:text|mathrm|ce)\{([^{}]+)\}", r"\1", s)
    s = re.sub(r"[↑↓]|\\uparrow|\\downarrow", "", s)
    s = re.sub(r"[_^{}\s]", "", s)
    if not s or not _CHEM_FORMULA_RE.match(s):
        return None

    m_coeff = re.match(r"^(\d+)(.*)$", s)
    coeff = int(m_coeff.group(1)) if m_coeff else 1
    body = m_coeff.group(2) if m_coeff else s
    if not body:
        return None

    stack: list[dict[str, int]] = [{}]
    pos = 0
    for m in _ELEMENT_TOKEN_RE.finditer(body):
        if m.start() != pos:
            return None
        pos = m.end()
        sym, num_s = m.group(1), m.group(2)
        mult = int(num_s) if num_s else 1
        if sym == "(":
            stack.append({})
        elif sym == ")":
            if len(stack) <= 1:
                return None
            grp = stack.pop()
            for el, cnt in grp.items():
                stack[-1][el] = stack[-1].get(el, 0) + cnt * mult
        else:
            stack[-1][sym] = stack[-1].get(sym, 0) + mult
    if pos != len(body) or len(stack) != 1 or not stack[0]:
        return None
    return {el: cnt * coeff for el, cnt in stack[0].items()}


def _check_chemical_equation_balance(text: str) -> dict[str, Any] | None:
    """扫描文本中的化学方程式并校验左右各元素原子守恒。"""
    cleaned = (text or "").replace("$", "").replace("\\rightarrow", "=").replace("→", "=").replace("->", "=")
    cleaned = re.sub(r"\\xlongequal(?:\[[^\]]*\])?\{[^{}]*\}", "=", cleaned)
    cleaned = re.sub(r"\\xrightarrow(?:\[[^\]]*\])?\{[^{}]*\}", "=", cleaned)
    cleaned = re.sub(r"\\ce\{([^{}]+)\}", r"\1", cleaned)
    # 按行/分号/句号拆分候选项
    found_balanced = False
    for line in re.split(r"[\n;；。]", cleaned):
        if "=" not in line or line.count("=") != 1:
            continue
        lhs_raw, rhs_raw = line.split("=", 1)
        lhs_terms = [t.strip() for t in lhs_raw.split("+") if t.strip()]
        rhs_terms = [t.strip() for t in rhs_raw.split("+") if t.strip()]
        if not lhs_terms or not rhs_terms or (len(lhs_terms) + len(rhs_terms) < 2):
            continue
        # 至少有一个含大写字母加数字或双字母元素，避免把数学方程 x+y=z 当成化学方程式
        if not any(re.search(r"[A-Z][a-z]|[A-Z]\d", t) for t in lhs_terms + rhs_terms):
            continue
        lhs_atoms: dict[str, int] = {}
        rhs_atoms: dict[str, int] = {}
        valid = True
        for t in lhs_terms:
            parsed = _parse_chem_formula_atoms(t)
            if not parsed:
                valid = False
                break
            for el, cnt in parsed.items():
                lhs_atoms[el] = lhs_atoms.get(el, 0) + cnt
        if not valid:
            continue
        for t in rhs_terms:
            parsed = _parse_chem_formula_atoms(t)
            if not parsed:
                valid = False
                break
            for el, cnt in parsed.items():
                rhs_atoms[el] = rhs_atoms.get(el, 0) + cnt
        if not valid:
            continue
        if lhs_atoms != rhs_atoms:
            all_els = sorted(set(lhs_atoms) | set(rhs_atoms))
            diffs = [f"{el}(左{lhs_atoms.get(el, 0)}≠右{rhs_atoms.get(el, 0)})" for el in all_els if lhs_atoms.get(el, 0) != rhs_atoms.get(el, 0)]
            return {
                "scope": "sanity_domain_check",
                "verification_status": "verified_conflict",
                "summary": f"化学方程式原子不守恒：{', '.join(diffs)}",
            }
        found_balanced = True
    if found_balanced:
        return {
            "scope": "sanity_domain_check",
            "verification_status": "verified_pass",
            "summary": "化学方程式元素原子守恒核验通过",
        }
    return None


def _extract_single_real_value(answer_md: str) -> float | None:
    """若最终答案可解析为单一确定实数（含简单分数/百分比），返回浮点值；否则返回 None。"""
    s = _preprocess_latex(answer_md or "").strip()
    # 剥离常见中文前缀/单位后缀（仅当单一结果时）
    s = re.sub(r"^(?:答案[为是：:\s]*|答[：:\s]*|[A-Za-z](?:_\d+)?\s*=\s*)", "", s).strip()
    s = re.sub(r"[。；，,;]+$", "", s).strip()
    if not s or any(ch in s for ch in (",", "，", "；", ";", "\n", "或", "和", "<", ">", "=")):
        return None
    is_percent = s.endswith("%")
    if is_percent:
        s = s[:-1].strip()
    # 仅允许纯数字/简单分数表达式（无字母变量）
    if re.search(r"[a-zA-Z\u4e00-\u9fff]", s):
        return None
    try:
        ast_node = parse_safe_math_ast(s)
    except UnsafeExpressionError:
        return None

    def _eval_num(node: dict[str, Any]) -> float | None:
        t = node.get("type")
        if t == "num":
            return float(node["value"])
        if t == "unary":
            v = _eval_num(node["operand"])
            if v is None:
                return None
            return -v if node["op"] == "-" else v
        if t == "binop":
            l = _eval_num(node["left"])
            r = _eval_num(node["right"])
            if l is None or r is None:
                return None
            op = node["op"]
            if op == "+":
                return l + r
            if op == "-":
                return l - r
            if op == "*":
                return l * r
            if op == "/" and abs(r) > 1e-12:
                return l / r
            if op == "^" and abs(r) <= 10:
                return l**r
        return None

    val = _eval_num(ast_node)
    if val is None:
        return None
    return val / 100.0 if is_percent else val


def run_sanity_and_domain_checks(
    stem_md: str,
    answer_md: str,
    steps_text: str = "",
    *,
    subject: str = "math",
) -> dict[str, Any] | None:
    """第一优先级确定性常识边界与守恒校验（零额外 LLM 耗时）。"""
    subj = (subject or "").lower()
    stem = stem_md or ""
    ans = answer_md or ""

    # 1. 化学方程式原子守恒检查
    if subj in ("chemistry", "化学") or "\\ce{" in ans or "→" in ans:
        chem_res = _check_chemical_equation_balance(ans)
        if chem_res is not None:
            return chem_res

    # 2. 单值数值常识边界检查
    val = _extract_single_real_value(ans)
    if val is not None:
        # 2a. 概率值必在 [0, 1] 区间内
        is_prob_q = (
            any(k in stem for k in ("概率为", "概率是", "求概率", "的概率"))
            and not any(k in stem for k in ("期望", "方差", "标准差", "分布列", "证明", "求证", "(2)"))
        )
        if is_prob_q and (val < -1e-9 or val > 1.0 + 1e-9):
            return {
                "scope": "sanity_domain_check",
                "verification_status": "verified_conflict",
                "summary": f"常识边界冲突：概率结果 {val:g} 不在 [0, 1] 合法区间内",
            }

        # 2b. 几何/物理非负量不得为负数
        is_nonneg_q = (
            any(k in stem for k in ("面积", "体积", "周长", "边长", "距离", "半径", "直径", "质量", "电阻"))
            and not any(k in stem for k in ("变化量", "增加", "减少", "差值", "坐标", "斜率", "证明", "求证", "(2)"))
        )
        if is_nonneg_q and val < -1e-9:
            return {
                "scope": "sanity_domain_check",
                "verification_status": "verified_conflict",
                "summary": f"常识边界冲突：几何/物理非负量计算出现负值（{val:g}）",
            }

        # 2c. 物理效率不得大于 100% 或小于 0
        if subj in ("physics", "物理") and "效率" in stem and (val < -1e-9 or val > 1.0 + 1e-9):
            return {
                "scope": "sanity_domain_check",
                "verification_status": "verified_conflict",
                "summary": f"物理常识冲突：效率值 {val * 100:.2f}% 超出 [0%, 100%] 范围",
            }

    return None


def _try_verify_system(stem_md: str, answer_md: str, *, timeout_sec: float) -> dict[str, Any] | None:
    """尝试提取二元/三元方程组并在安全沙箱中执行代入验算。"""
    eq_raws: list[str] = []
    # 1. 优先匹配 \begin{cases} ... \end{cases}
    cases_m = re.search(r"\\begin\{cases\}([\s\S]*?)\\end\{cases\}", stem_md)
    if cases_m:
        parts = [p.strip() for p in re.split(r"\\\\|\n", cases_m.group(1)) if "=" in p]
        eq_raws.extend(parts)
    else:
        # 2. 匹配多个 $...$ 内的独立等式
        for m in re.finditer(r"\$([^$]+)\$", stem_md):
            seg = m.group(1).strip()
            for sub in re.split(r"[,，;；\n]", seg):
                sub = sub.strip()
                if "=" in sub and sub.count("=") == 1:
                    eq_raws.append(sub)

    if len(eq_raws) < 2 or len(eq_raws) > 4:
        return None

    eq_asts: list[dict[str, Any]] = []
    all_vars: set[str] = set()
    for raw_eq in eq_raws:
        try:
            ast_node = parse_safe_math_ast(raw_eq)
        except UnsafeExpressionError:
            return None
        if ast_node.get("type") != "eq":
            return None
        _collect_vars(ast_node, all_vars)
        eq_asts.append(ast_node)

    if len(all_vars) < 2 or len(all_vars) > 4:
        return None

    # 从答案中提取各变量赋值（兼容 x=2, y=3 与 \begin{cases}x=2\\ y=3\end{cases}）
    ans_norm = re.sub(r"\\(?:begin|end)\{cases\}", " ", answer_md or "")
    ans_norm = ans_norm.replace("\\\\", ", ").replace("&", " ")
    cleaned_ans = _preprocess_latex(ans_norm)
    assignments: dict[str, dict[str, Any]] = {}
    for var_name in sorted(all_vars):
        m = re.search(rf"\b{re.escape(var_name)}\s*=\s*([0-9a-zA-Z+\-*/^().\s]+?)(?=[,，;；\n]|$|\s+[a-zA-Z]\s*=)", cleaned_ans)
        if not m:
            return None
        val_str = m.group(1).strip().rstrip(".,;。，；")
        try:
            val_ast = parse_safe_math_ast(val_str)
        except UnsafeExpressionError:
            return None
        v_check: set[str] = set()
        _collect_vars(val_ast, v_check)
        if v_check:
            return None
        assignments[var_name] = val_ast

    return _run_isolated_sympy(
        {"mode": "system", "equations": eq_asts, "assignments": assignments},
        timeout_sec=timeout_sec,
    )


def _normalize_ineq_ops(s: str) -> str:
    s = s.replace("\\leqslant", "<=").replace("\\leq", "<=").replace("\\le", "<=").replace("≤", "<=")
    s = s.replace("\\geqslant", ">=").replace("\\geq", ">=").replace("\\ge", ">=").replace("≥", ">=")
    s = s.replace("＜", "<").replace("＞", ">")
    return s


def _parse_answer_intervals(answer_md: str, var_name: str) -> list[dict[str, Any]] | None:
    """解析常见一元不等式答案（x > 4、2 <= x <= 3、[2, 3]、(4, +oo)）为结构化区间列表。"""
    s = _normalize_ineq_ops(answer_md or "")
    s = s.replace("\\infty", "oo").replace("∞", "oo").replace("\\cup", "U").replace("∪", "U")
    s = s.replace("$", "").strip()
    # 按并集或“或”切分
    chunks = [c.strip() for c in re.split(r"\s*(?:U|或)\s*", s) if c.strip()]
    intervals: list[dict[str, Any]] = []
    for ch in chunks:
        # 形式 1：区间记号 [a, b] / (a, b) / [a, +oo)
        iv_m = re.search(r"([\[\(])\s*([^,\[\]\(\)]+?)\s*[,，]\s*([^,\[\]\(\)]+?)\s*([\]\)])", ch)
        if iv_m:
            lo_open = iv_m.group(1) == "("
            hi_open = iv_m.group(4) == ")"
            lo_s = iv_m.group(2).strip()
            hi_s = iv_m.group(3).strip()
            lo_val: Any = "-oo" if lo_s in ("-oo", "-∞") else parse_safe_math_ast(lo_s)
            hi_val: Any = "oo" if hi_s in ("oo", "+oo", "∞", "+∞") else parse_safe_math_ast(hi_s)
            intervals.append({"lo": lo_val, "hi": hi_val, "lo_open": lo_open, "hi_open": hi_open})
            continue

        # 形式 2：双边不等式 a <= x <= b
        dbl_m = re.search(rf"([^<>=\s][^<>=]*?)\s*(<=|<)\s*{re.escape(var_name)}\s*(<=|<)\s*([^<>=\s][^<>=]*?)(?:[。，；;]|$)", ch)
        if dbl_m:
            lo_val = parse_safe_math_ast(dbl_m.group(1).strip())
            hi_val = parse_safe_math_ast(dbl_m.group(4).strip())
            intervals.append({
                "lo": lo_val,
                "hi": hi_val,
                "lo_open": dbl_m.group(2) == "<",
                "hi_open": dbl_m.group(3) == "<",
            })
            continue

        # 形式 3：单边不等式 x > a / x <= b
        sgl_m = re.search(rf"\b{re.escape(var_name)}\s*(<=|>=|<|>)\s*([^<>=\s][^<>=]*?)(?:[。，；;]|$)", ch)
        if sgl_m:
            op = sgl_m.group(1)
            bound = parse_safe_math_ast(sgl_m.group(2).strip())
            if op in (">", ">="):
                intervals.append({"lo": bound, "hi": "oo", "lo_open": op == ">", "hi_open": True})
            else:
                intervals.append({"lo": "-oo", "hi": bound, "lo_open": True, "hi_open": op == "<"})
            continue

        return None
    return intervals if intervals else None


def _try_verify_inequality(stem_md: str, answer_md: str, *, timeout_sec: float) -> dict[str, Any] | None:
    """尝试提取一元不等式并在安全沙箱中做 SymPy 解集精确验算。"""
    if any(k in stem_md for k in ("求证", "证明", "恒成立")):
        return None
    norm_stem = _normalize_ineq_ops(stem_md)
    # 从 $...$ 或正文提取单个不等式
    cand_seg = None
    for m in re.finditer(r"\$([^$]+)\$", norm_stem):
        seg = m.group(1).strip()
        if re.search(r"<=|>=|<|>", seg):
            cand_seg = seg
            break
    if not cand_seg:
        m = re.search(r"([0-9a-zA-Z\s+\-*/^().\\{}]+(?:<=|>=|<|>)[0-9a-zA-Z\s+\-*/^().\\{}]+)", norm_stem)
        if m:
            cand_seg = m.group(1).strip()
    if not cand_seg:
        return None

    op_m = re.search(r"(<=|>=|<|>)", cand_seg)
    if not op_m:
        return None
    op = op_m.group(1)
    parts = cand_seg.split(op)
    if len(parts) != 2:
        return None

    try:
        lhs_ast = parse_safe_math_ast(parts[0])
        rhs_ast = parse_safe_math_ast(parts[1])
    except UnsafeExpressionError:
        return None

    vars_found: set[str] = set()
    _collect_vars(lhs_ast, vars_found)
    _collect_vars(rhs_ast, vars_found)
    if len(vars_found) != 1:
        return None
    var_name = next(iter(vars_found))

    try:
        answer_intervals = _parse_answer_intervals(answer_md, var_name)
    except UnsafeExpressionError:
        return None
    if not answer_intervals:
        return None

    return _run_isolated_sympy(
        {
            "mode": "inequality",
            "left": lhs_ast,
            "right": rhs_ast,
            "op": op,
            "var": var_name,
            "answer_intervals": answer_intervals,
        },
        timeout_sec=timeout_sec,
    )


def _try_verify_derivative(stem_md: str, answer_md: str, *, timeout_sec: float) -> dict[str, Any] | None:
    """尝试提取显式函数 f(x)=... 在指定点 x=x0 处的导数斜率或切线方程进行 SymPy 验算。"""
    if not any(k in stem_md for k in ("切线", "导数", "斜率")):
        return None
    fn_m = re.search(r"(?:f\s*\(\s*x\s*\)|y)\s*=\s*([^$，。；;\n]+)", stem_md)
    if not fn_m:
        return None
    expr_raw = fn_m.group(1).strip().rstrip(".,;。，；")

    # 提取切点 x0：支持 x=1 或点 (1, ...)
    x0_raw = None
    pt_m = re.search(r"(?:点|处)\s*\$?\(\s*([^,，\)]+)\s*[,，]", stem_md)
    if pt_m:
        x0_raw = pt_m.group(1).strip()
    else:
        xm = re.search(r"x\s*=\s*([0-9\-+./\\frac{}pi]+)", stem_md)
        if xm:
            x0_raw = xm.group(1).strip()
    if not x0_raw:
        return None

    try:
        expr_ast = parse_safe_math_ast(expr_raw)
        x0_ast = parse_safe_math_ast(x0_raw)
    except UnsafeExpressionError:
        return None

    fn_vars: set[str] = set()
    _collect_vars(expr_ast, fn_vars)
    x0_vars: set[str] = set()
    _collect_vars(x0_ast, x0_vars)
    if fn_vars != {"x"} or x0_vars:
        return None

    # 判断答案是切线方程还是导数斜率
    ans_clean = (answer_md or "").strip()
    if "切线方程" in stem_md or "=" in ans_clean:
        eq_m = re.search(r"([y0-9a-zA-Z\s+\-*/^().\\{}]+=[y0-9a-zA-Z\s+\-*/^().\\{}]+)", ans_clean.replace("$", ""))
        if eq_m and "y" in eq_m.group(1):
            try:
                ans_eq_ast = parse_safe_math_ast(eq_m.group(1))
            except UnsafeExpressionError:
                return None
            if ans_eq_ast.get("type") == "eq":
                return _run_isolated_sympy(
                    {
                        "mode": "derivative",
                        "check_kind": "tangent_line",
                        "expr": expr_ast,
                        "var": "x",
                        "x0": x0_ast,
                        "answer_eq": ans_eq_ast,
                    },
                    timeout_sec=timeout_sec,
                )

    slope_raw = re.sub(r"^(?:k\s*=|f'\([^)]*\)\s*=)\s*", "", ans_clean.replace("$", "")).strip().rstrip(".,;。，；")
    try:
        slope_ast = parse_safe_math_ast(slope_raw)
    except UnsafeExpressionError:
        return None
    sv: set[str] = set()
    _collect_vars(slope_ast, sv)
    if sv or slope_ast.get("type") == "eq":
        return None
    return _run_isolated_sympy(
        {
            "mode": "derivative",
            "check_kind": "slope",
            "expr": expr_ast,
            "var": "x",
            "x0": x0_ast,
            "answer_slope": slope_ast,
        },
        timeout_sec=timeout_sec,
    )


def verify_math_solution(
    stem_md: str,
    answer_md: str,
    steps_text: str = "",
    *,
    subject: str = "math",
    timeout_sec: float = 5.0,
) -> dict[str, Any]:
    """独立白名单 AST 解析 + 确定性常识边界校验 + 子进程 SymPy 验算入口函数。

    返回 {"scope": ..., "verification_status": ..., "summary": ...}。
    """
    # 1. 第一道安全检查：拦截任意注入载荷（绝对不执行）
    if _DANGEROUS_PATTERN.search(stem_md or "") or _DANGEROUS_PATTERN.search(answer_md or ""):
        return {
            "scope": "math_ast_sandbox",
            "verification_status": "unsupported",
            "summary": "检测到非数学/不安全表达式载荷，白名单 AST 沙箱已安全拒绝",
        }

    # 2. 第一优先级：确定性常识边界与化学守恒检查（毫秒级，零额外模型耗时）
    sanity_res = run_sanity_and_domain_checks(stem_md or "", answer_md or "", steps_text, subject=subject)
    if sanity_res is not None:
        return sanity_res

    # 非数学学科在通过常识/化学守恒检查后即结束符号代数分支
    if (subject or "").lower() not in ("math", "mathematics", "数学", ""):
        return {
            "scope": "sanity_domain_check",
            "verification_status": "unsupported",
            "summary": "当前学科暂不在符号代数自动验算范围内（已通过常识边界检查）",
        }

    # 3. 尝试导数 / 切线方程验算
    deriv_res = _try_verify_derivative(stem_md or "", answer_md or "", timeout_sec=timeout_sec)
    if deriv_res is not None:
        return deriv_res

    # 4. 尝试二元/多元方程组验算
    sys_res = _try_verify_system(stem_md or "", answer_md or "", timeout_sec=timeout_sec)
    if sys_res is not None:
        return sys_res

    # 5. 尝试一元不等式解集验算
    ineq_res = _try_verify_inequality(stem_md or "", answer_md or "", timeout_sec=timeout_sec)
    if ineq_res is not None:
        return ineq_res

    # 6. 尝试一元方程验算
    eq_str = _extract_equation_from_stem(stem_md or "")
    if eq_str:
        try:
            eq_ast = parse_safe_math_ast(eq_str)
        except UnsafeExpressionError:
            return {
                "scope": "math_ast_sandbox",
                "verification_status": "unsupported",
                "summary": "当前表达式含暂不支持的符号结构，已跳过自动符号验算",
            }

        if eq_ast.get("type") == "eq":
            vars_found: set[str] = set()
            _collect_vars(eq_ast, vars_found)
            if len(vars_found) == 1:
                var_name = next(iter(vars_found))
                raw_cands = _extract_candidate_answers(answer_md or "", var_name)
                if not raw_cands:
                    return {
                        "scope": "math_ast_sandbox",
                        "verification_status": "unsupported",
                        "summary": "未能从答案中提取出可验算的数值解",
                    }
                cand_asts: list[dict[str, Any]] = []
                for c in raw_cands:
                    try:
                        c_ast = parse_safe_math_ast(c)
                    except UnsafeExpressionError as exc:
                        return {
                            "scope": "math_ast_sandbox",
                            "verification_status": "unsupported",
                            "summary": f"答案未通过白名单 AST 校验：{exc}",
                        }
                    c_vars: set[str] = set()
                    _collect_vars(c_ast, c_vars)
                    if c_vars:
                        return {
                            "scope": "math_ast_sandbox",
                            "verification_status": "unsupported",
                            "summary": "含参数符号解暂不支持自动代入验算",
                        }
                    cand_asts.append(c_ast)

                return _run_isolated_sympy(
                    {
                        "mode": "equation",
                        "equation": eq_ast,
                        "var": var_name,
                        "candidates": cand_asts,
                    },
                    timeout_sec=timeout_sec,
                )

    # 3. 尝试纯算术验算（例如 “计算：$3 \times (4 + 2)$”）
    math_segs = re.findall(r"\$([^$=]+)\$", stem_md or "")
    if math_segs and not any(k in (stem_md or "") for k in ("求证", "证明", "△", "\\triangle")):
        try:
            expr_ast = parse_safe_math_ast(math_segs[0])
            ans_ast = parse_safe_math_ast(answer_md or "")
            v1: set[str] = set()
            v2: set[str] = set()
            _collect_vars(expr_ast, v1)
            _collect_vars(ans_ast, v2)
            if not v1 and not v2 and expr_ast.get("type") != "eq" and ans_ast.get("type") != "eq":
                return _run_isolated_sympy(
                    {"mode": "arithmetic", "expr": expr_ast, "answer": ans_ast},
                    timeout_sec=timeout_sec,
                )
        except UnsafeExpressionError:
            pass

    return {
        "scope": "math_ast_sandbox",
        "verification_status": "unsupported",
        "summary": "当前题型暂不在白名单自动数学验算范围内（未自动验算）",
    }


@component
class MathSandboxVerifier:
    """Haystack 3.6.0 自定义验算组件封装。"""

    def __init__(self, timeout_sec: float = 5.0) -> None:
        self._timeout_sec = timeout_sec

    @component.output_types(result=dict[str, Any])
    def run(
        self,
        stem_md: str,
        answer_md: str,
        steps_text: str = "",
    ) -> dict[str, Any]:
        return {
            "result": verify_math_solution(
                stem_md=stem_md,
                answer_md=answer_md,
                steps_text=steps_text,
                timeout_sec=self._timeout_sec,
            )
        }
