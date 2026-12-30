"""Typed vocabulary shared by image perception and the solution compiler."""
import re
import unicodedata

SUBJECTS = {
    "math":"数学", "physics":"物理", "chemistry":"化学", "biology":"生物",
    "chinese":"语文", "english":"英语", "geography":"地理", "history":"历史",
    "civics":"道德与法治",
}
QUESTION_TYPES = {
    "choice":"选择题", "fill":"填空题", "proof":"证明题", "calc":"计算题",
    "drawing":"作图题", "experiment":"实验题", "answer":"解答题", "mixed":"综合题",
    "single_choice":"单选题", "multiple_choice":"多选题", "variable_choice":"不定项选择题",
    "true_false":"判断题", "matching":"匹配题", "ordering":"排序题", "short_answer":"简答题",
    "discussion":"论述题", "writing":"写作题", "translation":"翻译题",
}
CHOICE_TYPES = frozenset(("choice", "single_choice", "multiple_choice", "variable_choice"))
_TYPE_NAMES = {name:key for key, label in QUESTION_TYPES.items() for name in (key,label,label[:-1])}
_TYPE_NAMES.update({
    "单项选择":"single_choice", "单项选择题":"single_choice",
    "多项选择":"multiple_choice", "多项选择题":"multiple_choice",
    "不定项":"variable_choice", "不定项题":"variable_choice", "不定项选":"variable_choice",
    "是非题":"true_false", "正误判断题":"true_false", "判断正误":"true_false",
    "连线题":"matching", "配对题":"matching", "连线":"matching", "配对":"matching",
    "排列题":"ordering", "排序填空":"ordering", "问答题":"short_answer",
    "论述分析题":"discussion", "论说题":"discussion", "作文":"writing", "作文题":"writing",
    "书面表达":"writing", "英译汉":"translation", "汉译英":"translation", "翻译句子":"translation",
    "填空式":"fill", "画图题":"drawing", "实验探究题":"experiment", "综合应用题":"mixed",
    "简答与分析":"short_answer", "开放性论述":"discussion", "读后续写":"writing",
    "英汉互译":"translation", "文言文翻译":"translation", "主观题":"answer",
    "材料作文":"writing", "话题作文":"writing", "命题作文":"writing", "半命题作文":"writing",
    "混合题":"mixed", "综合解答题":"mixed", "多小问":"mixed",
    "single":"single_choice", "multi_choice":"multiple_choice", "multiple":"multiple_choice",
    "true_or_false":"true_false", "true/false":"true_false", "fill_in_the_blank":"fill",
    "calculation":"calc", "essay":"writing", "composition":"writing", "translate":"translation",
})
STAGES = {"primary":"小学", "junior_high":"初中", "high_school":"高中"}
FEATURES = tuple(f"{area}_{kind}" for area in ("math","physics","chemistry","geometry")
                 for kind in ("symbol","diagram"))


def key_for(value, names):
    if not isinstance(value,str):
        return None
    label=value.strip().lower()
    if names is SUBJECTS and label in {"政治","思想政治","道法","道德与法制","politics","political_science"}:
        return "civics"
    if names is QUESTION_TYPES:
        return type_key(label)
    return next((key for key,title in names.items() if label in (title,key)),None)


def type_key(value):
    if not isinstance(value,str):
        return None
    label=unicodedata.normalize("NFKC",value).strip().lower()
    mode=re.fullmatch(r"选择题?\((单选|多选|不定项)题?\)", label)
    return _TYPE_NAMES.get(mode[1] if mode else re.sub(r"[\s-]+","_",label))


def is_choice(value):
    return type_key(value) in CHOICE_TYPES


def stage_for(value):
    """Only the legacy adapter translates an exact year to a school stage."""
    if type(value) is int and 1<=value<=12:
        return "primary" if value<=6 else "junior_high" if value<=9 else "high_school"
    return key_for(value,STAGES)


def perception_boxes(boxes):
    if not isinstance(boxes,list):
        return []
    if len(boxes)==4 and all(type(n) in (float,int) for n in boxes):
        boxes=[boxes]
    result=[]
    for item in boxes[:4]:
        box=item.get("bbox") if isinstance(item,dict) else item
        if not isinstance(box,list) or len(box)!=4 or not all(
                type(n) in (int,float) and 0<=n<=1000 for n in box):
            continue
        if max(box)>1:
            if max(box)<10 or not all(float(n).is_integer() for n in box):
                continue
            box=[n/1000 for n in box]
        left,top,right,bottom=box
        if min(right-left,bottom-top)>=.03:
            result.append(box)
    return result
