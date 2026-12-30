"""Bounded parser for rational affine equations. No execution of user expressions."""
from fractions import Fraction as F
import re
import unicodedata


def normal(s):
    s = unicodedata.normalize("NFKC", s).lower().translate(str.maketrans("−–×÷·", "--*/*"))
    if re.search(r"\d\s+\d", s):
        raise ValueError("相邻数字之间缺少运算符。")
    return re.sub(r"\s+", "", s)


class Expression:
    def __init__(self, s):
        self.tokens = re.findall(r"\d{1,8}(?:\.\d{1,6})?|[x()+*/\-]", s)
        if (not self.tokens or "".join(self.tokens) != s or len(self.tokens) > 64
                or re.search(r"\d{9}|\.\d{7}", s)):
            raise ValueError("请输入简短的含 x 算式，小数不超过六位，乘除请用 * 和 /。")
        self.pos = 0

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else ""

    def take(self):
        item = self.peek()
        self.pos += 1
        return item

    def atom(self):
        t = self.take()
        if t in ("+", "-"):
            a, b = self.atom()
            return (a, b) if t == "+" else (-a, -b)
        if t == "(":
            v = self.sum()
            if self.take() != ")":
                raise ValueError("请检查左右括号是否配对。")
            return v
        if t == "x":
            return F(1), F(0)
        if t and t[0].isdigit():
            return F(0), F(t)
        raise ValueError("检查运算符两边是否都有数字或 x。")

    def product(self):
        a, b = self.atom()
        while self.peek() in ("*", "/", "(", "x"):
            op = self.peek()
            if op in ("*", "/"):
                self.take()
            c, d = self.atom()
            if op == "/":
                if c or not d:
                    raise ValueError("分母须为非零常数。")
                a, b = a / d, b / d
            else:
                if a and c:
                    raise ValueError("目前只支持一元一次方程。")
                a, b = a * d + b * c, b * d
        return a, b

    def sum(self):
        a, b = self.product()
        while self.peek() in ("+", "-"):
            sign = 1 if self.take() == "+" else -1
            c, d = self.product()
            a, b = a + sign * c, b + sign * d
        return a, b

    def parse(self):
        value = self.sum()
        if self.peek():
            raise ValueError("有多余括号或缺少运算符。")
        return value


def equation(raw):
    s = normal(raw)
    if len(s) > 160 or s.count("=") != 1 or "x" not in s:
        raise ValueError("请录入一个含 x 和一个等号的一元一次方程。")
    left, right = s.split("=")
    a, b = Expression(left).parse()
    c, d = Expression(right).parse()
    if a == c:
        raise ValueError("化简后 x 被消去了。首版只练习有唯一解的一元一次方程。")
    return s, (d - b) / (a - c), (a, b, c, d)


def next_hint(s, coeff, level):
    a, b, c, d = coeff
    if "(" in s:
        return "去括号", ("先展开括号，逐项检查乘数和正负号。也可以先把两边同时除以相同的非零因数。" if level
                       else "先找出括号外的乘数，它要和括号里的哪几项相乘？")
    if a and c:
        return "合并同类项", ("试着从两边同时减去右侧的含 x 项。注意它的符号。" if level
                         else "等号两边都有 x。怎样让含 x 的项集中到一边？")
    if (a and b) or (c and d):
        const = b if a else d
        return "等式的性质", (f"含 x 的一侧，常数项合起来是 {const}。两边同时减去这个数试试。" if level
                          else "想把含 x 的项单独留下，你会在等号两边同时做什么？")
    if (a or c) == 1:
        return "代入检查", "看看 x 的另一边是多少。算好后，把你的结果代回原题。"
    return "系数化为 1", (f"x 的系数是 {a or c}。等号两边要同时除以什么数？" if level
                        else "现在 x 乘了一个数。怎样让它的系数变成 1？")


def guide(stem, current="", attempt="", level=0):
    original, solution, base = equation(stem)
    s, expected, coeff = equation(current or stem)
    if expected != solution:
        raise ValueError("步骤与题干不一致，请重新确认题目。")
    topic, hint = next_hint(s, coeff, level)
    status, message = "hint", hint
    if attempt.strip():
        value = normal(attempt)
        if "=" not in value and "x" not in value:
            value = "x=" + value
        step, candidate, parts = equation(value)
        if candidate != solution:
            status = "retry"
            message = "这一步改变了原方程的解。"
            if "(" in s and parts[0] == coeff[0] and parts[1] != coeff[1] and parts[2:] == coeff[2:]:
                message += "检查展开括号时，常数项有没有也乘上括号外的数。"
            else:
                message += next_hint(s, coeff, 1)[1]
        elif re.fullmatch(r"(?:x=[^x]+|[^x]+=x)", step):
            s = step
            status = "done"
            topic = "代入检验"
            v = base[0] * candidate + base[1]
            message = f"答对了！把你给出的 x = {candidate} 代回原题，等号两边都是 {v}。"
        elif step == s:
            message = next_hint(s, coeff, 1)[1]
        else:
            status, s = "progress", step
            topic, hint = next_hint(step, parts, 0)
            message = "这一步与原方程等价。" + hint
    return dict(stem=original, current=s, topic=topic, message=message, status=status)


def practice(stem):
    from secrets import randbelow
    s, solution, coeff = equation(stem)
    x = randbelow(8) + 2
    if x == solution:
        x += 1
    m, n = randbelow(4) + 2, randbelow(4) + 1
    if "(" in s:
        return f"{m}(x-{n})={m*(x-n)}"
    if coeff[0] and coeff[2]:
        return f"{m}x+{n}=x+{(m-1)*x+n}"
    if "/" in s:
        return f"x/{m}+{n}={F(x,m)+n}"
    return f"{m}x-{n}={m*x-n}"
