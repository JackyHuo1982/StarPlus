"""Normalize the general answer format from the task wording."""
import re
from perception_contract import type_key, is_choice


# Restrict inference to task clauses, not terms in quoted material or options.
_PREFIX = r"(?:^|[\n。！？;；,，（(])\s*(?:[一二三四五六七八九十\d]+[、.]\s*)?(?:请|试)?"
_TASK = (
    ("writing",r"(?:根据(?:上述|所给)?材料作文|作文题|写作题)(?=[。:：\s]|$)|(?:根据要求|按要求)作文|作文[:：]|写一篇|写一封|写一[则份](?:通知|倡议书|申请书)|以[^。！？\n]{1,50}为(?:题|话题)[，,]|看图写话|读后续写|write (?:a|an)\b"),
    ("variable_choice",r"不定项选择|有一项或多项符合"),
    ("multiple_choice",r"多(?:项选择|选)题|有多[个项].{0,8}符合题意"),
    ("single_choice",r"单(?:项选择|选)题|只有一[个项].{0,8}符合题意|下列[^。！？\n]{0,45}的一项是"),
    ("true_false",r"判断(?:下列|以下|各|正误|对错|题)|辨别正误"),
    ("matching",r"连线题|匹配题|配对题|将[^。！？\n]{1,30}(?:配对|连线|匹配)"),
    ("ordering",r"排序题|按[^。！？\n]{1,25}(?:排序|排列)|将[^。！？\n]{1,30}排序"),
    ("translation",r"翻译(?:题|下列|下面|以下|文中|画线|划线)|把[^。！？\n]{1,30}译成|Translate\b"),
    ("proof",r"求证|证明(?:[:：]|下列|以下|题)|prove\s+that\b"),
    ("drawing",r"作图题|用尺规作|画出(?:下列|图中|该|物体|光路|函数|电路)"),
    ("experiment",r"实验题|设计(?:一个|一组)?实验"),
    ("calc",r"计算(?:题|下列|以下|[:：])|口算|列竖式|脱式计算|先化简[，,]?再求值|解方程|解不等式"),
    ("fill",r"填空题|填空[:：]|补写出"),
    ("discussion",r"论述题|论述下列|谈谈你对"),
    ("short_answer",r"简答题|简述|简要回答"),
)
_TASKS = [(kind, re.compile(_PREFIX + "(?:" + pattern + ")", re.I)) for kind,pattern in _TASK]


def classify(kind, stem=""):
    """Only return general keys from the perception contract."""
    base = type_key(kind)
    text = stem if isinstance(stem, str) else ""
    text = re.sub(r'“[^“”]*”|「[^「」]*」|《[^《》]*》|"[^"]*"', lambda m: "___" if "__" in m[0] else "…", text)
    explicit = next((name for name, pattern in _TASKS if pattern.search(text)), None)
    # Cardinality comes from the task directions, never the number of plausible answers.
    if text.strip() and is_choice(base):
        instructions = re.split(r"(?:^|[\s。])A[.、．]",text,maxsplit=1)[0]
        quantity = next((key for key,pattern in (
            ("variable_choice",r"不定项|一项或多项|一项或几项"),
            ("multiple_choice",r"多项选择|多选题|选出(?:两|三|[23])项|有多项符合"),
            ("single_choice",r"单项选择|单选题|只有一[个项]|的一项(?:是|[（(。？：:]|$)|的一个是|选出一项|唯一正确"))
            if re.search(pattern,instructions)),None)
        base=quantity or "choice"
        explicit=quantity
    body = re.split(r"(?:写作)?要求[：:]",text,maxsplit=1)[0] if explicit == "writing" else text
    if re.search(r"(?:[（(]1[)）]|①)[\s\S]+(?:[（(]2[)）]|②)", body):
        return base or "mixed"
    if base == "mixed" and explicit != "writing":
        return base
    if base in ("answer","short_answer","fill",None) and re.search(r"_{2,}|＿{2,}|\\underline\{",text) and explicit not in ("writing","translation","proof"):
        explicit = "fill"
    if explicit and (not is_choice(base) or is_choice(explicit)) and not (
            base in ("multiple_choice", "variable_choice") and explicit == "single_choice"
            and not re.search(r"单项选择题|单选题|只有一(?:项|个)", text)):
        base = explicit
    return base or "mixed"
