"""Search-only terminology. Resolve every gloss against the scoped published catalog."""
import re
from recall_signals import math_terms

# Synonyms are retrieval hints, never output labels or prompt instructions.
_ALIASES = {
    "数学": {
        "样本标准差与均值的递推": r"平均数和标准差|标准差.{0,30}(?:递推|新数据)",
        "一元二次不等式": r"x(?:\^2|²)[0-9x+\-−.()]{0,24}(?:[<>≤≥]|\\[lg]e)",
        "函数的单调性": "单调|增函数|减函数",
        "直线与平面平行的判定": r"求证[^。]{0,28}(?://|∥|\\parallel|平行于?)平面",
        "直径所对的圆周角": "直径的圆|圆的直径|为直径",
        "圆周角定理": "圆周角|直径的圆|为直径的半圆",
        "正方形网格中求锐角的正弦": "网格.*(?:sin|正弦)",
        "锐角三角函数的定义": r"(?:sin|cos|tan)(?:\\angle|∠)",
        "反比例函数的概念": "是反比例函数|为反比例函数",
        "待定系数法求反比例函数解析式": "反比例函数.*(?:解析式|表达式)",
        "反比例函数中 k 的几何意义": "反比例函数.*面积",
        "角平分线的性质": r"角平分线|(?:∠|\\angle)[A-Z]{1,3}的?平分线",
        "坐标系中的轴对称": "轴对称.*坐标|坐标.*轴对称",
    },
    "物理": {
        "平抛运动的规律": "水平(?:方向)?(?:抛出|投出)|平抛运动",
        "斜抛运动": "斜向[上下].{0,6}(?:投|抛)|斜抛",
        "碰撞问题的分析": "碰撞|相撞",
        "万有引力定律": "引力常量|万有引力",
        "人造卫星的运行规律": "卫星.{0,35}(?:绕|轨道|周期)|探测器.{0,20}轨道",
    },
    "化学": {
        "氧化还原反应": "氧化剂|还原剂|氧化还原",
        "原子结构": "同位素|中子数|核电荷数",
        "化学平衡": "平衡常数|达到平衡|平衡转化率",
        "有机化合物的结构特点": "有机物的?结构|手性碳|同分异构",
        "化学反应速率": "活化能|决速|基元反应|过渡态",
        "反应热": r"反应热|焓变|能量变化|\\DeltaH|ΔH",
        "金属的腐蚀与防护": "电化学腐蚀|金属.{0,6}腐蚀|吸氧腐蚀|析氢腐蚀",
        "离子反应": "离子方程式|离子共存",
    },
    "地理": {
        "太阳活动及其对地球的影响": "耀斑|太阳黑子|太阳活动|太阳风暴",
        "大气的垂直分层": "对流层|平流层|大气的?垂直分层",
        "大气受热过程": "大气.{0,9}热源|大气逆辐射",
        "锋面系统": "冷锋|暖锋|锋面|准静止锋",
    },
    "生物": {
        "酶的作用和本质": "酶.{0,14}催化|酶的本质",
        "影响酶活性的条件": "酶活性|酶.{0,15}反应速率",
        "无氧呼吸及细胞呼吸原理的应用": "无氧呼吸|低氧.{0,15}细胞呼吸|酒精发酵",
        "有氧呼吸的过程": "有氧呼吸|细胞呼吸.{0,140}线粒体",
        "影响光合作用的因素及其应用": "光合速率|光合强度",
        "光合作用的原理与过程": "光合速率|光合作用|碳固定|暗反应",
    },
    "语文": {
        "语病辨析与修改": r"语病.{0,28}修改|修改病句|病句辨析",
        "材料作文的审题立意与论证": r"(?:作文|写一篇文章).{0,150}(?:认识和思考|自拟题目|议论文)",
    },
    "道德与法治": {
        "我国社会主要矛盾已经变化": "我国社会主要矛盾",
        "中国特色社会主义进入新时代的意义": "新时代.{0,24}伟大变革",
    },
}


def glossary(stem, subject):
    plain = re.sub(r"\\(?:text|mathrm|operatorname)\s*\{([^{}]*)\}", r"\1", stem)
    if subject=="数学":
        plain = re.split(r"(?:^|\s)A[.．、](?!\s*[BＢ][、,，])",plain,maxsplit=1)[0]
    compact = re.sub(r"[\s{}$]", "", plain)
    terms = math_terms(stem) if subject == "数学" else set()
    if subject=="数学":
        if re.search(r"函数|[fgh]\(x\)|曲线",compact):
            if "极值点" in compact:terms.add("极值的条件")
            if "零点" in compact:terms.add("函数零点")
            if "切线方程" in compact:terms.add("切线方程")
        if "分段函数" in terms and re.search("实根|零点|不同的根",compact):
            terms.add("函数零点")
        if (re.search(r"三角形ABC|△ABC|\\triangleABC",compact)
                and re.search(r"sin[A-C]|cos[A-C]",compact) and re.search(r"[abc]=|=[abc]",compact)):
            terms.update(("正弦定理","余弦定理"))
    for term,pattern in _ALIASES.get(subject, {}).items():
        if re.search(pattern,compact):
            terms.add(term)
    return terms


def title_source(stem):
    lead=re.split(r"(?:^|\s)A[.．、]|【注】",stem,maxsplit=1)[0]
    return re.sub(r"[\s①-⑳]|[（(【\[]\d+[）)】\]]", "", lead)


def title_match(name, source):
    return any(len(t)>=2 and t in source for t in re.findall("《([^》]+)》",name))


def compatible(name, stem, subject):
    if subject=="语文":
        titles = re.findall("《([^》]+)》",name)
        if titles and not title_match(name,title_source(stem)):
            return False
    if name.startswith(("实验：","实验活动")):
        topic=re.sub(r"^实验(?:：|活动\d+\s*)", "", name)
        return topic in stem or ("实验" in stem and any(topic[i:i+4] in stem for i in range(len(topic)-3)))
    return not name.endswith("整理与提升")
