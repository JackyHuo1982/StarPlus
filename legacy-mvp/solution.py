"""Student-visible solutions. Keep provider metadata and verification inputs private."""
from fractions import Fraction
from math import isqrt
import math_normalize
import json
import re
import unicodedata
from models import SOLUTION_SCHEMA, SOLUTION_FIELDS

from algebra import equation
from math_checks import candidate_values, problem


class IncompleteQuestion(ValueError):
    """A model requested the missing part of a problem instead of guessing."""


def _placeholder(text):
    return re.fullmatch(r"(?:(?:steps?|pitfalls?|idea|answer|步骤|易错点|示例)[ _-]*[0-9一二三四五六七八九十]*|待(?:补充|完善|确认|核实|定|审核)|略|暂无(?:答案|解析)?|见解析|同上|[-—.。…]+)[。 ]*", text,re.I)


def repair_math(text):
    if "\x60" in text:
        blocks=re.split(r"(\x60{3}[\s\S]*?(?:\x60{3}|$)|\x60[^\x60]*\x60)",text)
        return "".join(part if i%2 else _repair_escapes(part) for i,part in enumerate(blocks))
    return _repair_escapes(text)


def _repair_escapes(text):
    text=math_normalize.typography(text)
    # Single backslashes in model JSON may have become valid control escapes.
    text=re.sub(r"(?<!\\)\\n(?![a-zA-Z])","\n",text)
    for char,letter,rest in (("\t","t","ext(?:degree|bf|it|rm)?|riangle|imes|an|heta|o|frac"),
                             ("\f","f","rac|orall"),("\b","b","eta|egin|ar|oxed|ig"),
                             ("\r","r","ight|ho|angle"),("\n","n","eq|abla|u|otin")):
        text=re.sub(r"\\*"+char+"(?=(?:"+rest+r")(?![A-Za-z]))",lambda m:"\\"+letter,text)
    text=text.replace(r"\textdegree",r"\circ").replace(r"^{\text{o}}",r"^{\circ}")
    text=re.sub(r"\\text\{sqrt\}\\frac(\{[^{}]*\}\{[^{}]*\})",r"\\sqrt{\\frac\1}",text)
    text=re.sub(r"\\text\{sqrt\}\(([^()\n]*(?:\([^()\n]*\)[^()\n]*)*)\)",r"\\sqrt{\1}",text)
    # A standalone answer like "B. \dfrac{3\sqrt{13}}{13}" needs delimiters.
    if "$" in text or r"\[" in text or r"\(" in text:
        return text
    return re.sub(r"^([A-H][.、．]?\s*)?(\\(?:[dt]?frac\{[^$\n]+\}|sqrt|boxed)\{[^$\n]+\})([。.]?)$",
                  r"\1$\2$\3",text,flags=re.M)


def visible(text, maximum=6000):
    if not isinstance(text, str):
        raise ValueError("解析字段应为文字。")
    text = re.sub(r"<(think|coord_calc|reasoning)>.*?</\1>", "", text, flags=re.I | re.S)
    # JSON \frac or \triangle may initially decode to a leading form-feed
    # or tab. Repair before strip() erases that part of the command.
    text = repair_math(text).strip()
    if not text or _placeholder(text) or len(text) > maximum or re.search(
            r"<\s*/?\s*(?:script|iframe|foreignobject|think|coord_calc|reasoning|style|object)\b"
            r"|\bon\w+\s*=|\bhref\s*=|javascript:|\x00|[\ud800-\udfff]", text, re.I):
        raise ValueError("解析内容需要复核。")
    return math_normalize.normalize(text)


def parts(value, limit):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not 1 <= len(value) <= limit:
        raise ValueError("解析不完整。")
    return [visible(line) for line in value]


def _unique_pairs(pairs):
    result=dict(pairs)
    if len(result)!=len(pairs):
        raise ValueError("JSON 不能包含重复字段。")
    return result


def read_json(raw):
    try:
        return json.loads(raw,object_pairs_hook=_unique_pairs)
    except json.JSONDecodeError:
        # Some responses escape quotes correctly but leave commands such as
        # \sqrt unescaped. Preserve valid JSON escapes and reject broken objects.
        return json.loads(re.sub(r'\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4})|\\',lambda m:
                                 m[0] if len(m[0])>1 else "\\\\",raw),object_pairs_hook=_unique_pairs)


def parse_solution(reply):
    """Allow only the four public fields, even if the model emits extra keys."""
    raw = reply.strip().strip(chr(96)).removeprefix("json").strip()
    if len(raw) > 32000:
        raise ValueError("解析过长。")
    data = read_json(raw)
    if not isinstance(data, dict):
        raise ValueError("解题结果必须是完整对象。")
    if data.get("missing"):
        raise IncompleteQuestion(visible(data["missing"], 200))
    if [k for k in data if k in SOLUTION_FIELDS]!=list(SOLUTION_FIELDS):
        raise ValueError("解答栏目顺序或内容不完整。")
    if data.get("answer")=="缺少条件":
        raise IncompleteQuestion(visible(data.get("idea"),200))
    if not isinstance(data["steps"],list) or not isinstance(data["pitfalls"],list):
        raise ValueError("步骤和易错点需要分项给出。")
    if type(data.get("answer")) in (float,int):
        data["answer"]=json.dumps(data["answer"],allow_nan=False)
    return dict(idea=visible(data.get("idea")), steps=parts(data.get("steps"), 50),
                answer=visible(data.get("answer")), pitfalls=parts(data.get("pitfalls"), 12))


def _chemistry_issue(stem,steps):
    """Only check complete, exact integer statements. Never evaluate model code."""
    for step in steps:
        plain=step.translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉×−＝","0123456789*-="))
        plain=plain.replace(r"\times","*").replace(r"\cdot","*")
        plain=re.sub(r"\\(?:ce|mathrm)\{([CHOr0-9_]+)\}",r"\1",plain)
        plain=re.sub(r"_\{([0-9]+)\}",r"\1",plain)
        plain=re.sub(r"(?<=[CHO])_(?=[0-9])","",plain)
        # Do not fuse adjacent numerals or split thousands, decimal or unit suffixes.
        if re.search(r"[0-9]\s+[0-9]",plain):
            continue
        standard_mass=not re.search(r"同位素|相对原子质量|原子量|精确质量|氘|氚",stem+step)
        plain=re.sub(r"[ \t$]","",plain)
        for sentence in re.split(r"[。；;\n]",plain):
            if re.search(r"近似|约|≈|取整|舍入|错误|不对|有误|不成立|假设|反例|选项中|若|并非",sentence):
                continue
            # Compare an explicit atom total with the immediately following formula.
            # Neither the image's contours nor an answer choice is evidence of a bond.
            totals=re.search(r"([碳氢氧])原子(?:总数|个数|数目)(?:为|是|=)"
                             r"(?:[0-9+*()\-]{1,60}=)?([0-9]{1,3})"
                             r"[，,](?:(?:分子中)?(?:还有|另有|含有)?[0-9]{1,3}个?[碳氢氧](?:原子)?[，,])?"
                             r"(?:所以|故|因此)?(?:其)?"
                             r"分子式(?:为|是|=)C([1-9][0-9]{0,2})?H([1-9][0-9]{0,2})?"
                             r"O([1-9][0-9]{0,2})?(?![a-zA-Z0-9])",sentence)
            if totals:
                formula_count=totals[{"碳":3,"氢":4,"氧":5}[totals[1]]] or "1"
                if int(totals[2])!=int(formula_count):
                    return "原子计数与分子式不一致。请核对原子计数与分子式。"
            clauses=re.split(r"[，：:]",sentence)
            for i,clause in enumerate(clauses):
                parts=re.fullmatch(r"(?:相对分子质量(?:为|是|=)?|M(?:_?r)?=)?"
                                   r"([0-9]{1,6}(?:[+*-][0-9]{1,6}){1,12})=(-?[0-9]{1,9})",clause)
                if parts:
                    total=0
                    for term in parts[1].replace("-","+-").split("+"):
                        product=1
                        for value in term.split("*"):
                            product*=int(value)
                        total+=product
                    if total!=int(parts[2]):
                        return "整数算式左右不相等。请分别核对乘法、加减法和选项结论，不能为匹配选项改动算术结果。"
                if not i or not standard_mass:
                    continue
                # Only adjacent unambiguous claims about the same C/H/O molecule.
                formula=re.fullmatch(r"分子式(?:为|是|=)C([1-9][0-9]{0,2})?H([1-9][0-9]{0,2})?O([1-9][0-9]{0,2})?",clauses[i-1])
                mass=re.fullmatch(r"(?:其)?相对分子质量(?:为|是|=)([0-9]{1,6})",clause)
                if formula and mass:
                    c,h,o=map(int,formula.groups("1"))
                    if 12*c+h+16*o!=int(mass[1]):
                        return "分子式和相对分子质量不一致。请按实际化学键重新数原子，再按每种原子的数量和相对原子质量求和。"
    return ""


def review_issue(stem,subject,kind,explanation):
    """Detect explicit contradictions in the visible work, never certify correctness."""
    answer=explanation["answer"]
    steps=explanation["steps"]
    work="\n".join(steps)
    if subject=="化学":
        issue=_chemistry_issue(stem,steps)
        if issue:
            return issue
    if (re.search(r"单选题|单项选择",work) and not re.search(r"多选题|多项选择",stem)
            and re.search(r"若按单选|(?:题图|题目|选项|原图).{0,16}(?:设置问题|设置错误|有误|存在问题)",answer)
            and len(set(re.findall(r"(?<![A-Za-z])[A-H](?![A-Za-z])",answer)))>1):
        return "单选题给出了相互冲突的选项。根据清晰可见的原图复核每项，不能靠猜测原题有误来确定答案。"
    uncertain=re.search(r"无法唯一|不能唯一|无法确定|不能确定|不唯一|歧义|信息不足|条件不足|无法判断",answer)
    choice=re.fullmatch(r"(?:选|答案为|故选)?\s*([A-H])[。. ]*",answer)
    if choice and "选择" in kind and not uncertain:
        conclusion=re.search(r"(?:因此|故|所以|综上)[，, ]*(?:(?:正确)?选项为|选|应选|答案为)\s*([A-H])[。. ]*$",work)
        if conclusion and conclusion[1]!=choice[1]:
            return "步骤末尾所选选项与最终答案矛盾。核对题干问法并统一结论。"
    if ("单选" in kind or "单选" in stem or "单项选择" in stem) and "题组" not in kind and not uncertain:
        # A multipart answer can legitimately contain several option letters.
        if not re.search(r"[（(]\s*[12一二]\s*[)）]|第[12一二]问",answer):
            if re.search(r"(?:^|选|为|是)[\s*$]*[A-H]\s*[、，,和与]\s*[A-H](?=[\s。；$*，,、（(]|$)",answer) or re.fullmatch(r"[A-H]{2,4}",answer):
                return "单选题给出了多个互斥选项。逐项重查，确有歧义时说明为何无法唯一确定。"
            negative=bool(re.search(r"错误的是|不正确的是|不符合.{0,8}的是",stem))
            verdict=r"错误|不正确|与[^。，]{1,20}不符" if negative else r"正确|符合题意"
            multiple=r"([A-H])\s*[、，,和与]\s*(?!\1)([A-H])(?:两项|两者|选项|项)?(?:都|均|皆)(?:"+verdict+")"
            if re.search(multiple,work) or re.search(r"若按单选|题(?:目|干|选项).{0,12}(?:有误|瑕疵|矛盾)",answer):
                return "单选结论与分项判断冲突。逐项核算，如无唯一选项，应说明具体歧义。"
    if subject=="数学":
        for step in steps:
            if re.search(r"假设|反例|原来|错误|不成立|分别|若",step):
                continue
            if re.search(r"重新核对|重核后|前式有误|上一步有误",step) and re.search(
                    r"仍推出矛盾|仍然矛盾|再次矛盾|仍不成立",step):
                return "推导保留了互相矛盾的中间结论。请从公共条件重建正确推导，核对每个等式，只保留有效步骤。"
            # Two explicit and different integer areas for the same triangle.
            area=re.search(r"(?:△|\\triangle)\s*[A-Z]{3}\s*\$?\s*的面积为\s*\$?(\d{1,6})\$?[，,；。].{0,100}?"
                           r"(?:得面积|面积为)\s*\$?S?\s*=?[0-9*/×+\-\s=\\a-z{}]{0,60}=(\d{1,6})\$?[。；，]",step)
            if area and int(area[1])!=int(area[2]):
                return "同一三角形的面积前后取值不一致。请核对前后两处面积。"
    return ""


class SolutionStream:
    """Scan only the public JSON prefix. Never send provider frames or an unchecked answer."""
    solution_schema=SOLUTION_SCHEMA
    _headers={
        "idea":re.compile(r'^\s*\{\s*"idea"\s*:\s*"'),
        "steps":re.compile(r'^\s*,\s*"steps"\s*:\s*\[\s*"'),
        "next":re.compile(r'^\s*,\s*"'),
    }

    def __init__(self,callback,check_step=None,*,reasoning_effort=None):
        self.reasoning_effort=reasoning_effort
        self.callback=callback
        self.check_step=check_step
        self.header="idea"
        self.buffer=""
        self.index=0
        self.sent=""
        self.escaped=False
        self.emitted=False
        self.length=0

    def _send(self,event):
        self.emitted=True
        self.callback(event)

    def reset(self):
        if self.emitted:
            self._send({"reset":True})
            self.emitted=False
        self.header="end"

    def _step(self,text,complete):
        if not text.startswith(self.sent):
            self.reset()
            return
        if complete and self.check_step and self.check_step(text):
            self.reset()
            return
        event={"section":"steps","index":self.index,"step_id":f"s{self.index+1}"}
        if not self.sent:
            self._send(dict(event,phase="start"))
        if len(text)>len(self.sent):
            self._send(dict(event,phase="delta",delta=text[len(self.sent):]))
        self.sent=text
        if complete:
            self._send(dict(event,phase="done"))
            self.sent=""
            self.index+=1

    def __call__(self,delta):
        if not self.callback or self.header=="end":
            return
        self.length+=len(delta)
        if self.length>32000:
            self.reset()
            return
        for char in delta:
            state=self.header
            if state in self._headers:
                self.buffer+=char
                if state=="next" and char=="]":
                    self.header="end"
                    return
                if self._headers[state].match(self.buffer):
                    self.header="reading_idea" if state=="idea" else "reading_step"
                    self.buffer=""
                elif len(self.buffer)>128:
                    self.header="end"
                    return
                continue
            if char!='"' or self.escaped:
                self.buffer+=char
                self.escaped=char=="\\" and not self.escaped
                continue
            try:
                text=visible(read_json('"'+self.buffer+'"'))
            except ValueError:
                self.reset()
                return
            self.buffer=""
            if state=="reading_idea":
                self._send(text)
                self.header="steps"
            else:
                self.header="next"
                self._step(text,True)
                if self.header=="end" or self.index>=50:
                    self.header="end"
                    return
        if self.header=="reading_step" and self.buffer and not self.escaped:
            # Hold incomplete escapes, surrogate pairs and markup until they can be
            # checked as one unit. A leading '<' must never leak a hidden draft.
            try:
                decoded=json.loads('"'+self.buffer+'"')
                if re.fullmatch(r"(?:[a-z]{0,10}|步骤?|易错点?)[ _-]*\d*",decoded,re.I):
                    return
                if ("<" in decoded or ">" in decoded or decoded.count("$")%2
                        or ("\\" in decoded and "$" not in decoded)):
                    return
                # Hold the unfinished expression until its boundary. A later
                # radical may turn a plain prefix into a delimited formula.
                stable=math_normalize.stable_prefix(decoded)
                if not stable.strip():return
                text=visible(stable)
            except ValueError:
                return
            self._step(text,False)


_METHODS={
    "三角形全等法":r"三角形全等|全等三角形|全等|≌|\\cong|\b(?:SSS|SAS|ASA|AAS|HL)\b",
    "垂直平分线法":r"垂直平分线|中垂线|到两端点.{0,5}距离相等",
    "相似三角形法":r"三角形相似|相似三角形|相似比",
    "坐标法":r"坐标法|建立.{0,5}坐标系|建系|解析几何法",
    "向量法":r"向量法|数量积|点积",
    "配方法":r"配方|完全平方",
    "因式分解法":r"因式分解|分解因式|提取公因式|十字相乘",
    "求根公式法":r"求根公式|公式法|判别式",
    "代入消元法":r"代入消元|代入法",
    "加减消元法":r"加减消元|加减法消元",
    "逆推法":r"逆推|倒推|逆运算|逆向求解",
    "整体法":r"整体法|看作.{0,5}整体|视为.{0,5}整体",
    "等式变形法":r"等式.{0,3}性质|移项|两边同时|两侧同时",
    "分配律":r"分配律|展开括号|去括号",
    "反证法":r"反证|假设.{0,8}不成立",
    "特值法":r"特殊值|取特值|特值法",
    "排除法":r"排除法|逐项排除",
    "作图法":r"作图法|图解法|线段图",
    "能量守恒法":r"能量守恒|机械能守恒",
    "动量守恒法":r"动量守恒",
}


def public_solution(record):
    return record.get("solution",record)


def method_summary(record):
    entry=public_solution(record)
    idea=entry["idea"]
    lines=[idea,*entry["steps"]]
    for line in lines:
        for name,pattern in _METHODS.items():
            if re.search(pattern,line,re.I):
                return dict(name=name,basis=line[:160],transformation=entry["steps"][0][:160])
    return dict(name= re.split(r"[。；，、\n]",idea)[0][:32] or "分步推导",
                basis=idea[:160],transformation=entry["steps"][0][:160])


def _variation_signature(record):
    """Compare operations, not the final answer, numbering or order of narration."""
    text="".join(public_solution(record)["steps"])
    text=unicodedata.normalize("NFKC",text).lower().translate(str.maketrans("×÷−","*/-"))
    text=re.sub(r"步骤\s*\d+|第[一二三四五六七八九十\d]+步|[\s$]","",text)
    expressions=set(re.findall(r"[a-z0-9()+*/=\-]{4,}",text))
    plain=re.sub(r"[^\w=+*/\-]","",text)
    return expressions,{plain[i:i+3] for i in range(len(plain)-2)}


def repeated_method(current,previous):
    a,b=method_summary(current),method_summary(previous)
    if a["name"]==b["name"] and a["name"] in _METHODS:
        return True
    first,second=public_solution(current),public_solution(previous)
    if sorted(first["steps"])==sorted(second["steps"]):
        return True
    eq1,t1=_variation_signature(first)
    eq2,t2=_variation_signature(second)
    # A shortened proof can retain the same chain of auxiliary derivatives.
    def derivative_chain(entry):
        steps=re.sub(r"[\s$]|\\(?:left|right|quad|[,;!])","", "。".join(entry["steps"]))
        return set(re.findall(r"[A-Z]'{1,3}\([a-z]\)=[^,，。；;<>.\\]{5,}",steps))
    first_chain,second_chain=map(derivative_chain,(first,second))
    if len(first_chain & second_chain)>=3:
        return True
    if len(eq1)>=2 and eq1==eq2:
        return True
    return bool(t1 and t2 and len(t1&t2)/len(t1|t2)>=.72)


def _comparable(answer):
    text=math_stem(answer).strip().rstrip("。.")
    if re.fullmatch(r"[A-H](?:[、,， ]?[A-H])*",text):
        return "options",sorted(re.findall("[A-H]",text))
    try:
        expr=answer_value(text,"quadratic")
        roots=candidate_values(expr,"quadratic")
        if all(root[1]==[0,1] for root in roots):
            return "rational",sorted(roots)
    except (ValueError,ZeroDivisionError):
        pass
    return None,None


def conflicting_answers(current,previous):
    kind,a=_comparable(public_solution(current)["answer"])
    other,b=_comparable(public_solution(previous)["answer"])
    return bool(kind and kind==other and a!=b)


def reference(q, points):
    """Reuse only a published, exact question with a real explanation."""
    if q.get("structured_solution"):
        if q["structured_solution"].get("parts"):
            from multi_solution import project
            return project(q["structured_solution"]["parts"],q.get("sub_questions") or q["structured_solution"].get("sub_questions"))
        return {k:q["structured_solution"][k] for k in SOLUTION_FIELDS}
    answer, explanation = q.get("answer", "").strip(), q.get("solution", "").strip()
    if not answer or not explanation or _placeholder(answer) or _placeholder(explanation):
        return None
    tips = [p["tip"] for p in points if p.get("tip")]
    traps = [p["pitfall"] for p in points if p.get("pitfall")]
    # Do not split a math environment or a diagram block in the middle.
    if any(mark in explanation for mark in (chr(96)*3, "$$", r"\[")):
        steps = [explanation]
    else:
        steps = [s.strip() for s in re.split(r"\n+|(?<=。)|(?<=；)", explanation) if s.strip()]
        if len(steps)==1 and "，" in explanation and "$" not in explanation:
            left, right = explanation.split("，",1)
            if left.strip() and right.strip():
                steps = [left.strip()+"。", right.strip()]
    return dict(idea=tips[0] if tips else steps[0], steps=steps, answer=answer,
                pitfalls=traps[:3] or ["注意题目所问与已知条件的区别，核对结论是否覆盖每个小问。"])


def math_stem(stem):
    """Handle ordinary math delimiters from image transcription without evaluating TeX."""
    text = re.sub(r"^(?:(?:[一二三四五六七八九十]{1,3}|1[012]|[1-9])年级|初[一二三]|高[一二三])\s*数学\s*[:：]?\s*",
                  "", stem.strip())
    text = re.sub(r"^(?:解(?:下列)?方程|计算|求值)\s*[:：]?\s*", "", text).rstrip("。?？").strip()
    for left, right in (("$$","$$"), ("$", "$"), (r"\(",r"\)"), (r"\[",r"\]")):
        if text.startswith(left) and text.endswith(right):
            text = text[len(left):-len(right)].strip().rstrip("。?？")
            break
    return (text.replace(r"\times","*").replace(r"\cdot","*").replace(r"\div","/")
            .replace(r"\left(","(").replace(r"\right)",")").replace("^{2}", "^2"))


def answer_value(answer, scope):
    """Check the visible answer itself. Never certify hidden candidate data alone."""
    text = math_stem(answer)
    text = re.sub(r"\\(?:d|t)?frac\{(-?\d+)\}\{(\d+)\}", r"\1/\2", text)
    text = re.sub(r"\\sqrt\{(\d+)\}", r"sqrt(\1)", text)
    text = re.sub(r"[xX]_?\{?[12₁₂]\}?\s*=", "x=", text)
    text = text.replace("或", ",").replace("√(", "sqrt(")
    candidate_values(text, scope)
    return text


def _fraction(value):
    if max(abs(value.numerator), value.denominator).bit_length() > 512:
        raise ValueError("数值超出本地求解范围。")
    return value


def _multiply(left, right):
    a, b, c = left
    d, e, f = right
    if a*d or a*e+b*d:
        raise ValueError()
    return a*f+b*e+c*d, b*f+c*e, c*f


def _evaluate(ops, steps):
    """Exact rational polynomial arithmetic on the existing bounded postfix grammar."""
    zero = Fraction(0)
    stack = []
    for op in ops:
        if isinstance(op, list):
            result = (zero, zero, Fraction(*op))
        elif op == "x":
            result = (zero, Fraction(1), zero)
        elif op == "neg":
            result = tuple(-x for x in stack.pop())
        else:
            right = stack.pop()
            left = right if op == "square" else stack.pop()
            if op in ("+", "-"):
                result = tuple(x+y if op=="+" else x-y for x,y in zip(left,right))
            elif op == "/":
                if any(right[:2]) or not right[2]:
                    raise ValueError()
                result = tuple(x/right[2] for x in left)
            else:
                result = _multiply(left, right)
            if steps is not None:
                symbol = {"*":"×", "/":"÷", "-":"−", "+":"+", "square":"×"}[op]
                steps.append(f"({left[2]}) {symbol} ({right[2]}) = {result[2]}。")
        stack.append(tuple(_fraction(v) for v in result))
    return stack[0]


def _polynomial(a, b, c):
    terms = []
    for value, suffix in ((a, "x²"), (b, "x"), (c, "")):
        if not value:
            continue
        sign = (" − " if terms else "−") if value < 0 else (" + " if terms else "")
        coeff = "" if suffix and abs(value)==1 else str(abs(value))
        terms.append(sign + coeff + suffix)
    return "".join(terms) or "0"


def _quadratic(a, b, c):
    disc = b*b - 4*a*c
    steps = [f"移项、合并同类项，得到 {_polynomial(a,b,c)} = 0。",
             f"判别式 Δ = ({b})² − 4 × ({a}) × ({c}) = {disc}。"]
    if disc < 0:
        steps.append("Δ 小于 0，所以方程在实数范围内没有解。")
        answer = "无实根"
    else:
        steps.append(f"利用求根公式，代入得 x = ({-b} ± √({disc})) ÷ ({2*a})。")
        mid = -b/(2*a)
        rad = disc.numerator * disc.denominator
        factor = 1/(2*abs(a)*disc.denominator)
        if isqrt(rad)**2 == rad:
            offset = isqrt(rad)*factor
            roots = [str(mid-offset), str(mid+offset)] if offset else [str(mid)]
        else:
            if rad > 9999999:
                raise ValueError()
            # Remove square factors before displaying the two exact roots.
            for divisor in range(isqrt(rad),1,-1):
                if rad % (divisor*divisor)==0:
                    factor *= divisor
                    rad //= divisor*divisor
                    break
            prefix = str(mid) if mid else ""
            term = ("" if factor==1 else str(factor)+"×")+f"√({rad})"
            roots = [prefix+"-"+term, prefix+("+" if mid else "")+term]
        answer = "，".join("x="+r for r in roots)
        steps.append("化简得到 "+answer+"。")
    return dict(idea="整理为一元二次方程的一般式，用判别式确定实根个数，再用求根公式。",
                steps=steps, answer=answer, pitfalls=["代入求根公式时分母是整个 2a，Δ 大于 0 时别遗漏另一个根。"])


def exact_solution(stem):
    scope, ops = problem(stem)
    steps = []
    a, b, c = _evaluate(ops, steps if scope=="arithmetic" else None)
    if scope=="arithmetic":
        return dict(idea="先算括号内的部分，按先乘除后加减的顺序计算。",
                    steps=steps or [f"整理正负号得到 {c}。"], answer=str(c),
                    pitfalls=["同一级运算从左到右进行，减去负数时注意符号。"])
    if scope=="quadratic":
        if not a:
            raise ValueError()
        return _quadratic(a,b,c)
    if not b:
        raise ValueError()
    value = -c/b
    try:
        _, _, (left,constant,right,total) = equation(stem)
    except ValueError:
        steps.append(f"移项并合并同类项，得 {_polynomial(a,b,c)} = 0。")
        left,constant,right,total = b,c,0,0
    else:
        operation = "展开括号并合并同类项" if "(" in stem else "整理等式两边"
        steps.append(f"{operation}，得 {_polynomial(0,left,constant)} = {_polynomial(0,right,total)}。")
    if right:
        steps.append(f"两边同时减去 {_polynomial(0,right,0)}，得 {_polynomial(0,b,constant)} = {total}。")
    if constant:
        change = "减去" if constant>0 else "加上"
        steps.append(f"两边同时{change} {abs(constant)}，得 {_polynomial(0,b,0)} = {-c}。")
    if b!=1:
        steps.append(f"两边同时除以 {b}，得 x={value}。")
    steps.append(f"代入检验，x={value} 时等式两边都等于 {left*value+constant}。")
    return dict(idea="利用等式的性质，将含 x 的项和常数项分到等号两侧，再求出 x。",
                steps=steps, answer=f"x={value}",
                pitfalls=["括号外的因数要乘到每一项。" if "(" in stem else "移项时要改变该项的符号。"])
