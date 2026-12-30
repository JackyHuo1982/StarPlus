"""Bounded local checks on visible evidence. No inference, I/O or extra model calls."""
from collections import Counter
import linear_steps
import dihedral_check
from fractions import Fraction
import re


def _report(scope, result, reason):
    return dict(scope=scope, result=result, reason=reason)


def _compare(scope, ok, good, bad):
    return _report(scope, "passed" if ok else "failed", good if ok else bad)


def _choices(stem):
    return list(re.finditer(r"(?<![A-Za-z0-9])([A-H])[．.、:：](?![a-zA-Z]\.)", stem))


def inspect_stem(stem, kind):
    """Syntactic warning only. No attempt to repair OCR or infer unseen content."""
    warnings = []
    if not stem.strip() or re.search(r"\ufffd|□{3,}|(?:无法辨认|识别不清|图像截断)", stem):
        warnings.append("题干可能缺字，请核对原图。")
    if stem.count("{") != stem.count("}") or len(re.findall(r"(?<!\\)\$", stem)) % 2:
        warnings.append("题干公式定界符可能不完整，请核对原图。")
    if "选" in kind:
        labels = [m[1] for m in _choices(stem)]
        if len(labels) >= 2 and len(set(labels)) == len(labels) and labels != list("ABCDEFGH"[:len(labels)]):
            warnings.append("选项编号不连续，请核对题图中的选项。")
    return [_report("stem_integrity", "inconclusive", reason) for reason in warnings]


def _clean(text):
    text = re.sub(r"\\(?:mathrm|text|mathbf|boxed)\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\[,;! ]|\\quad|\s|\$|\*\*", "", text)
    return text.rstrip("。；;")


def _value(value):
    value = re.sub(r"\\(?:d|t)?frac\{(-?\d{1,12})\}\{(\d{1,12})\}", r"\1/\2", value)
    value = re.sub(r"\\(?:d|t)?frac(\d)(\d)", r"\1/\2", value)
    value = value.replace("−", "-")
    if re.fullmatch(r"[+-]?\d{1,12}(?:/\d{1,12}|\.\d{1,12})?", value):
        try:
            return Fraction(value)
        except ZeroDivisionError:
            return None
    return None


def _choice_checks(stem, steps, answer):
    # Compare explicit, positive end-of-solution claims only. A/B may be point names.
    match = re.fullmatch(r"(?:正确选项为|答案为|故选|选)?([A-H](?:[、,，]?[A-H]){0,7})(?:[，,．.（(](.*))?", answer)
    if not match:
        return
    labels = set(re.findall("[A-H]", match[1]))
    opts = _choices(stem)
    tail = _clean(steps[-1]) if steps else ""
    pick = re.search(r"(?:^|[，,。：:；;])(?:故选|应选|所以选|(?:所以|因此|故)?正确选项为|答案为|对应选项|结果为|对应)([A-H](?:[、,，]?[A-H]){0,7})$", tail)
    if pick:
        selected = set(re.findall("[A-H]", pick[1]))
        yield _compare("choice_consistency", labels == selected, "末步与答案所选字母一致。",
                       "末步所选字母与最终答案不同，请按题意核对选项。")
    if len(labels) != 1:
        return
    # Exact numeric options only, no comparison across differing units or rounding.
    if not 2 <= len(opts) <= 8 or [m[1] for m in opts] != list("ABCDEFGH"[:len(opts)]):
        return
    values = {}
    for i, opt in enumerate(opts):
        end = opts[i+1].start() if i+1 < len(opts) else len(stem)
        value = _value(_clean(stem[opt.end():end]).rstrip("，,"))
        if value is None:
            return
        values[opt[1]] = value
    if len(set(values.values())) != len(values):
        return
    result = _value(re.sub("^(?:结果为|即|答案为)", "", (match[2] or "").rstrip("）)")))
    if result is None and (claim := re.search(r"(?:^|[，,。])(?:故|所以|因此)?(?:最终答案|答案)为(.{1,50})$", tail)):
        result = _value(claim[1])
    if result in values.values() and labels <= values.keys():
        yield _compare("choice_value", values[next(iter(labels))] == result,
                       "所选字母对应的数值与答案一致。", "所选字母对应的数值与给出的答案不同，请重新映射选项。")


def _statements(stem, steps, answer):
    marks = re.findall("[①-⑳]", stem)
    if len(marks) < 2 or len(set(marks)) != len(marks):
        return
    ask = re.search(r"(正确|错误|不正确|不成立|成立)(?:的)?(?:命题|说法|结论|序号|选项)?(?:有|为|是)", stem[stem.rfind(marks[-1]):])
    if not ask or not re.fullmatch("[①-⑳、,，]+", answer):
        return
    positive = ask[1] in ("正确", "成立")
    claims = {}
    for step in steps:
        m = re.match(r"(?:命题|结论)?([①-⑳])[：:]?(为真|为假|正确|错误|成立|不成立|不正确)(?:[，,。：:；;]|$)", _clean(step))
        if m:
            if m[1] in claims:
                return
            claims[m[1]] = m[2] in ("为真", "正确", "成立")
    if set(marks) != set(claims):
        yield _report("statement_consistency", "inconclusive", "未提取到全部命题的明确判断。")
        return
    expected = {k for k, v in claims.items() if v == positive}
    yield _compare("statement_consistency", expected == set(re.findall("[①-⑳]", answer)),
                   "逐条判断与汇总序号一致，未验证证明本身。", "逐条判断与最终序号不一致，请核对题目问的是正确还是错误的命题。")


_DIMENSIONS = {
    "速度": ("m/s", "km/h", "cm/s", "m·s^-1", "米/秒"),
    "加速度": ("m/s^2", "cm/s^2", "m·s^-2", "米/秒^2"),
    "距离": ("m", "km", "cm", "mm", "米"),
    "时间": ("s", "min", "h", "秒"),
    "力": ("N", "kN", "牛"),
    "质量": ("kg", "g", "mg", "t", "千克"),
    "电压": ("V", "mV", "kV", "伏"),
    "电流": ("A", "mA", "μA", "安"),
    "电阻": ("Ω", "kΩ", "欧"),
    "电功率": ("W", "kW", "mW", "瓦"),
    "能量": ("J", "kJ", "N·m", "焦"),
    "压强": ("Pa", "kPa", "MPa", "N/m^2"),
}
_ALIAS = dict(速率="速度", 平均速度="速度", 位移="距离", 路程="距离", 高度="距离",
              重力="力", 拉力="力", 摩擦力="力", 合力="力", 功率="电功率", 功="能量",
              动能="能量", 势能="能量", 机械能="能量", 电能="能量", 热量="能量")
_QUANTITY = "|".join(sorted([*_DIMENSIONS, *_ALIAS], key=len, reverse=True))


def _physics(stem, answer):
    answer = answer.replace("²", "^2").replace("^{-1}", "^-1").replace("^{-2}", "^-2").replace("^{2}", "^2")
    answer = answer.replace(r"\Omega", "Ω").replace(r"\cdot", "·")
    m = re.fullmatch(rf"(?:({_QUANTITY})(?:为|是|=))?[+-]?\d{{1,16}}(?:\.\d{{1,16}})?(.{{1,16}})", answer)
    if not m:
        return
    quantity = m[1]
    if not quantity:
        ask = re.search(rf"(?:^|[，。；,;])(?:求|计算)(?:物体的?)?({_QUANTITY})[。？?]?$", _clean(stem))
        if not ask:
            return
        quantity = ask[1]
    if any(m[2] in units for units in _DIMENSIONS.values()):
        yield _compare("unit_dimension", m[2] in _DIMENSIONS[_ALIAS.get(quantity, quantity)],
                       "所答物理量与单位量纲一致。", f"{quantity}的单位量纲不符，请核对单位与换算。")
    else:
        yield _report("unit_dimension", "unsupported", "未识别该单位，未完成量纲检查。")


_ELEMENTS = set(("H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se "
                 "Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Sm Eu Gd Tb Dy "
                 "Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Th U").split())


def _formula(formula):
    """Parse molecular formula with bounded parentheses. Reject unknown syntax."""
    stack = [Counter()]
    pos = 0
    while pos < len(formula):
        if formula[pos] == "(" and len(stack) < 4:
            stack.append(Counter())
            pos += 1
            continue
        m = re.match(r"([A-Z][a-z]?|\))([1-9]\d{0,2})?", formula[pos:])
        if not m:
            return
        token, count = m[1], int(m[2] or "1")
        if token == ")" and len(stack) > 1 and stack[-1]:
            group = stack.pop()
            for atom, n in group.items():
                stack[-1][atom] += n * count
        elif token in _ELEMENTS:
            stack[-1][token] += count
        else:
            return
        pos += m.end()
    if len(stack) == 1 and stack[0]:
        return stack[0]


def _inventory(side):
    # Only explicit superscript ionic charges, to avoid guessing e.g. Fe3+.
    total = Counter()
    side = re.sub(r"\^([1-9]?)([+-])", lambda m: "^"+m[1]+("p" if m[2]=="+" else "n"), side)
    for part in side.split("+"):
        m = re.fullmatch(r"([1-9]\d{0,2})?([A-Za-z0-9()]+)(?:\^([1-9]?)([pn]))?", part)
        if not m:
            return
        atoms = _formula(m[2])
        if not atoms:
            return
        coefficient = int(m[1] or "1")
        for element, count in atoms.items():
            total[element] += coefficient * count
        if m[4]:
            total["charge"] += coefficient * int(m[3] or "1") * (1 if m[4] == "p" else -1)
    return total


def _chemistry(stem, answer):
    if len(answer) > 500 or not re.search("配平|写出|方程式|反应式|完成反应", stem):
        return
    if re.search("错误|不正确|不守恒|未配平|不合理|不成立|不符合", stem):
        return
    text = re.sub(r"^(?:(?:化学|离子)?方程式(?:为|是|[:：])|配平后[:：]?)", "", answer)
    # When a prose answer mentions a reagent separately, use only the
    # single complete reaction. Never mix two different equations.
    reactions=[v for v in re.findall(r"\\ce\{([^{}]{1,360})\}",text)
               if re.search(r"->|→|=",v)]
    if len(reactions)==1 and text.endswith("\\ce{"+reactions[0]+"}"):
        text=reactions[0]
    elif text.startswith("\\ce{") and text.endswith("}"):
        text=text[4:-1]
    text = re.sub(r"_\{(\d{1,3})\}|_(\d)", lambda m:m[1] or m[2], text)
    text = re.sub(r"\^\{(\d?[+-])\}", r"^\1", text)
    text = text.translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789"))
    sides = re.split(r"->|→|=|\\rightarrow|\\to", text)
    if len(sides) != 2:
        return
    # mhchem accepts Na+ + HCO3-. A digit on a lone element could be
    # charge magnitude (Fe3+) rather than stoichiometry, so decline it.
    if r"\ce{" in answer:
        if any(re.search(r"(?:^|\+)\d*[A-Z][a-z]?\d+[+-](?=\+|$)",s) for s in sides):
            yield _report("conservation","unsupported","无法区分下标与离子电荷。")
            return
        sides=[re.sub(r"(?<=[A-Za-z0-9)])([+-])(?=\+|$)",r"^\1",s) for s in sides]
    left, right = map(_inventory, sides)
    if not left or not right:
        yield _report("conservation", "unsupported", "反应式含未支持的记法，未完成守恒检查。")
        return
    diff = sorted(k for k in set(left) | set(right) if k != "charge" and left[k] != right[k])
    yield _compare("atom_balance", not diff, "反应式两侧各元素原子数一致。",
                   "反应式两侧的"+ "、".join(diff)+"原子数不同，请重新配平。")
    if "charge" in left or "charge" in right:
        yield _compare("charge_balance", left["charge"] == right["charge"],
                       "反应式两侧总电荷相等。", "离子反应式两侧总电荷不相等，请核对电荷和系数。")


def check(stem, subject, kind, explanation):
    """Return scope-specific evidence. Only explicit contradictions warrant a retry."""
    answer = _clean(explanation.get("answer", ""))
    steps = explanation.get("steps", [])
    reports = []
    if not answer or len(answer) > 2048 or re.search("无法确定|不唯一|条件不足|有歧义", answer):
        return reports
    if "选" in kind:
        reports.extend(_choice_checks(stem, steps, answer))
    if subject == "数学":
        reports.extend(_statements(stem, steps, answer))
        if vector:=dihedral_check.affine_issue(steps):
            reports.append(vector)
        if dot:=dihedral_check.dot_issue(steps):
            reports.append(dot)
        if change:=linear_steps.check(steps):
            reports.append(change)
        if steps and (value := _value(answer)) is not None:
            claim = re.search(r"(?:^|[，,。])(?:所以|故|因此)?(?:最终答案|答案)为(.{1,50})$", _clean(steps[-1]))
            if claim and (last := _value(claim[1])) is not None:
                reports.append(_compare("numeric_consistency", last == value, "末步与最终数值相同。",
                                        "最后一步明确给出的数值与答案不一致，请复算。"))
    if subject == "语文" and re.search("作文|写一篇文章",stem):
        limit=re.search(r"不少于\s*([1-9]\d{2,3})\s*字",stem)
        if limit and "\n" in explanation["answer"]:
            count=len(re.sub(r"\s","",explanation["answer"]))
            reports.append(_compare("word_count",count>=int(limit[1]),
                "作文字数达到最低要求，未评价文章质量。","成文字数不足，请按原题字数要求完成正文。"))
    if subject == "物理":
        reports.extend(_physics(stem, answer))
    if subject == "化学" and "选" not in kind:
        reports.extend(_chemistry(stem, answer))
    return reports
