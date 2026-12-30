"""公共题库表格批量导入（第 1 期）与公开源 AI 采集（第 2 期）核心服务。

第 1 期职责：
- 生成标准 UTF-8-BOM CSV / Excel (.xlsx) 导入模板（含示例行与字段说明）
- 解析上传的 .csv / .xlsx / .jsonl 文件，支持中文字段别名与值别名自动映射
- 使用 formula_normalizer 规范化题干与解析中的 LaTeX 公式
- 基于 content_hash 执行文件内自去重 + 数据库精确去重
- 支持 dry_run 预检与分块写入草稿箱（同事务写 Question / QuestionVersion / QuestionExamPoint / QuestionImportBatch）
"""

from __future__ import annotations

import asyncio
import csv
import gzip
import hashlib
import html as html_lib
import io
import ipaddress
import json
import re
import socket
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlparse

import httpx
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.security import decrypt_secret
from app.db.models import ExamPoint, Question, QuestionExamPoint, QuestionImportBatch, QuestionVersion
from app.db.session import get_session_factory
from app.services.formula_normalizer import normalize_formula_text
from app.services.model_registry import ModelRegistryService

logger = get_logger(__name__)

TEMPLATE_COLUMNS = [
    "subject",
    "grade_level",
    "grade_detail",
    "question_type",
    "difficulty",
    "stem_md",
    "answer_md",
    "solution_md",
    "exam_point_codes",
    "source_note",
]

TEMPLATE_SAMPLE_ROWS = [
    {
        "subject": "math",
        "grade_level": "junior_high",
        "grade_detail": "七年级",
        "question_type": "equation",
        "difficulty": 2,
        "stem_md": "解一元一次方程：$3(x - 2) = 12$。",
        "answer_md": "$x = 6$",
        "solution_md": "两边同除以 $3$ 得 $x - 2 = 4$，移项得 $x = 6$。",
        "exam_point_codes": "",
        "source_note": "示例模板题-初中数学",
    },
    {
        "subject": "physics",
        "grade_level": "high_school",
        "grade_detail": "高一",
        "question_type": "calculation",
        "difficulty": 3,
        "stem_md": "一物体从静止开始做匀加速直线运动，加速度 $a = 2\\,\\text{m/s}^2$，求第 $4\\,\\text{s}$ 末的速度大小。",
        "answer_md": "$8\\,\\text{m/s}$",
        "solution_md": "由 $v = v_0 + at$，代入 $v_0 = 0$，$a = 2$，$t = 4$，得 $v = 8\\,\\text{m/s}$。",
        "exam_point_codes": "",
        "source_note": "示例模板题-高中物理",
    },
]

SUBJECT_ALIASES = {
    "math": "math",
    "数学": "math",
    "physics": "physics",
    "物理": "physics",
    "chemistry": "chemistry",
    "化学": "chemistry",
    "chinese": "chinese",
    "语文": "chinese",
    "english": "english",
    "英语": "english",
    "biology": "biology",
    "生物": "biology",
    "history": "history",
    "历史": "history",
    "geography": "geography",
    "地理": "geography",
    "politics": "politics",
    "政治": "politics",
    "道法": "politics",
    "思想政治": "politics",
    "道德与法治": "politics",
    "science": "science",
    "科学": "science",
}

GRADE_ALIASES = {
    "primary": "primary",
    "小学": "primary",
    "junior_high": "junior_high",
    "junior": "junior_high",
    "初中": "junior_high",
    "high_school": "high_school",
    "high": "high_school",
    "高中": "high_school",
}

QTYPE_ALIASES = {
    "choice": "choice",
    "single_choice": "choice",
    "选择题": "choice",
    "单选题": "choice",
    "multiple_choice": "multiple_choice",
    "多选题": "multiple_choice",
    "fill": "fill",
    "fill_blank": "fill",
    "填空题": "fill",
    "equation": "equation",
    "方程题": "equation",
    "calculation": "calculation",
    "计算题": "calculation",
    "proof": "proof",
    "证明题": "proof",
    "application": "application",
    "应用题": "application",
    "solution": "solution",
    "解答题": "solution",
    "reading": "reading",
    "阅读题": "reading",
    "short_answer": "short_answer",
    "简答题": "short_answer",
}

HEADER_ALIASES = {
    "subject": "subject",
    "学科": "subject",
    "科目": "subject",
    "grade_level": "grade_level",
    "grade": "grade_level",
    "学段": "grade_level",
    "grade_detail": "grade_detail",
    "年级": "grade_detail",
    "question_type": "question_type",
    "type": "question_type",
    "题型": "question_type",
    "difficulty": "difficulty",
    "难度": "difficulty",
    "bloom": "bloom",
    "认知层级": "bloom",
    "stem_md": "stem_md",
    "stem": "stem_md",
    "题干": "stem_md",
    "题目": "stem_md",
    "answer_md": "answer_md",
    "answer": "answer_md",
    "答案": "answer_md",
    "标准答案": "answer_md",
    "answer_content": "answer_content",
    "答案内容": "answer_content",
    "solution_md": "solution_md",
    "solution": "solution_md",
    "解析": "solution_md",
    "标准解析": "solution_md",
    "exam_point_codes": "exam_point_codes",
    "exam_points": "exam_point_codes",
    "考点编码": "exam_point_codes",
    "topic": "topic",
    "知识点": "topic",
    "source_note": "source_note",
    "source": "source_note",
    "来源": "source_note",
    "option_a": "option_a",
    "选项a": "option_a",
    "选项A": "option_a",
    "option_b": "option_b",
    "选项b": "option_b",
    "选项B": "option_b",
    "option_c": "option_c",
    "选项c": "option_c",
    "选项C": "option_c",
    "option_d": "option_d",
    "选项d": "option_d",
    "选项D": "option_d",
}

DIFFICULTY_ALIASES = {
    "入门": 1,
    "很容易": 1,
    "容易": 2,
    "简单": 2,
    "基础": 2,
    "中等": 3,
    "标准": 3,
    "一般": 3,
    "较难": 4,
    "进阶": 4,
    "提高": 4,
    "难": 5,
    "困难": 5,
    "挑战": 5,
    "压轴": 5,
}

# 布鲁姆认知层级 × StarPlus 难度（1~5）允许范围（借鉴 k12-question-bank 规范）
BLOOM_DIFFICULTY_BOUNDS: dict[str, tuple[int, int]] = {
    "记忆": (1, 2),
    "理解": (1, 3),
    "应用": (2, 4),
    "分析": (3, 5),
    "评价": (3, 5),
    "创造": (3, 5),
}


def parse_difficulty_value(raw_val: Any, default: int = 3) -> int | None:
    """解析整数或中文难度标签（1~5），非法值返回 None。"""
    if raw_val is None:
        return default
    s = str(raw_val).strip()
    if not s:
        return default
    if s in DIFFICULTY_ALIASES:
        return DIFFICULTY_ALIASES[s]
    try:
        val = int(float(s))
    except ValueError:
        return None
    if 1 <= val <= 5:
        return val
    return None


def _compose_choice_stem(stem: str, raw: dict[str, Any]) -> str:
    """若行数据包含独立的 选项A~D / options 字段，将其规范拼接到题干末尾。"""
    stem_str = (stem or "").strip()
    if not stem_str:
        return ""
    opts = raw.get("options") or raw.get("choices")
    if isinstance(opts, list) and opts:
        letters = "ABCDEFGH"
        opt_lines = []
        for idx, opt in enumerate(opts):
            s_opt = str(opt).strip()
            if not s_opt:
                continue
            if re.match(r"^[A-H][\.\、\s]", s_opt):
                opt_lines.append(s_opt)
            else:
                prefix = f"{letters[idx]}. " if idx < len(letters) else "- "
                opt_lines.append(f"{prefix}{s_opt}")
        if opt_lines and opt_lines[0] not in stem_str:
            return stem_str + "\n\n" + "\n".join(opt_lines)
        return stem_str

    opt_lines = []
    for letter in ("a", "b", "c", "d"):
        val = (
            raw.get(f"option_{letter}")
            or raw.get(letter)
            or raw.get(f"选项{letter.upper()}")
            or raw.get(f"选项{letter}")
        )
        if val is not None and str(val).strip():
            # 剥离原数据选项值自带的重复字母前缀（如 "A 160元"、"A. 160元"、"A、160元"）
            cleaned_val = re.sub(
                rf"^{letter.upper()}(?:[\.\、\)\）]\s*|\s+)",
                "",
                str(val).strip(),
                flags=re.IGNORECASE,
            ).strip()
            opt_lines.append(f"{letter.upper()}. {cleaned_val or str(val).strip()}")
    if opt_lines and "A. " not in stem_str and "A、" not in stem_str:
        return stem_str + "\n\n" + "\n".join(opt_lines)
    return stem_str


def normalize_for_dedup(text: str) -> str:
    """去空白、去中英文标点、统一小写，用于高召回率指纹与 3-gram 去重。"""
    s = re.sub(r"\s+", "", (text or "").lower())
    s = re.sub(r"[，。！？、；：\"'“”‘’（）()【】\[\].,!?;:·\-\—_$\\`*~#>]", "", s)
    return s


def stem_number_skeleton(text: str) -> str:
    """将题干中的数字归一化为 '#'，用于识别同一母题换数字刷屏的同构变体。"""
    norm = normalize_for_dedup(text)
    return re.sub(r"\d+(?:\.\d+)?", "#", norm)


class BucketedSemanticDeduplicator:
    """借鉴 k12-question-bank quality.py 的按 n-gram 长度分桶语义去重器 + 答案冲突检测。

    数学性质：若 Jaccard(A, B) >= t，则 |A|/|B| 必在 [t, 1/t] 内，
    因此按 len(grams)//bucket_size 分桶后只需比对相邻尺寸桶，避免大库 O(n^2) 扫描。
    """

    def __init__(self, threshold: float = 0.85, bucket_size: int = 8, max_same_skeleton: int = 2) -> None:
        self.threshold = max(0.5, min(0.99, float(threshold)))
        self.bucket_size = max(4, int(bucket_size))
        self.max_same_skeleton = max(1, int(max_same_skeleton))
        # key: (subject, grade_level) -> {bucket_idx: [grams_set, ...]}
        self._buckets: dict[tuple[str, str], dict[int, list[set[str]]]] = {}
        # key: content_hash -> normalized_answer
        self._seen_answers: dict[str, str] = {}
        # key: (subject, grade_level, skeleton) -> count
        self._skeleton_counts: dict[tuple[str, str, str], int] = {}

    def _bucket_range(self, size: int) -> range:
        k = size // self.bucket_size
        lo = max(0, int(k * self.threshold) - 1)
        hi = int(k / self.threshold) + 2
        return range(lo, hi + 1)

    def seed_existing(
        self,
        subject: str,
        grade_level: str,
        stem_plain: str,
        content_hash: str | None = None,
        answer_md: str | None = None,
    ) -> None:
        grams = _trigrams(stem_plain)
        group = self._buckets.setdefault((subject, grade_level), {})
        group.setdefault(len(grams) // self.bucket_size, []).append(grams)
        if content_hash:
            self._seen_answers[content_hash] = normalize_for_dedup(answer_md or "")

    def check_exact_and_conflict(self, content_hash: str, answer_md: str | None) -> tuple[bool, bool]:
        """返回 (is_exact_dup, is_answer_conflict)。"""
        if content_hash not in self._seen_answers:
            return False, False
        prev_ans = self._seen_answers[content_hash]
        cur_ans = normalize_for_dedup(answer_md or "")
        conflict = bool(prev_ans and cur_ans and prev_ans != cur_ans and prev_ans != "略" and cur_ans != "略")
        return True, conflict

    def is_semantic_or_skeleton_dup(
        self,
        subject: str,
        grade_level: str,
        stem_plain: str,
        *,
        check_skeleton: bool = True,
    ) -> tuple[bool, str]:
        """返回 (is_dup, reason)。"""
        grams = _trigrams(stem_plain)
        group = self._buckets.get((subject, grade_level), {})
        for bk in self._bucket_range(len(grams)):
            for exist_grams in group.get(bk, ()):
                if _jaccard_sim(grams, exist_grams) >= self.threshold:
                    return True, "semantic_jaccard"

        if check_skeleton:
            skel = stem_number_skeleton(stem_plain)
            if len(skel) >= 14 and "#" in skel:
                cnt = self._skeleton_counts.get((subject, grade_level, skel), 0)
                if cnt >= self.max_same_skeleton:
                    return True, "isomorphic_variant"
        return False, ""

    def add(self, subject: str, grade_level: str, stem_plain: str, content_hash: str, answer_md: str | None = None) -> None:
        grams = _trigrams(stem_plain)
        group = self._buckets.setdefault((subject, grade_level), {})
        group.setdefault(len(grams) // self.bucket_size, []).append(grams)
        self._seen_answers[content_hash] = normalize_for_dedup(answer_md or "")
        skel = stem_number_skeleton(stem_plain)
        if len(skel) >= 14 and "#" in skel:
            key = (subject, grade_level, skel)
            self._skeleton_counts[key] = self._skeleton_counts.get(key, 0) + 1


# 典型模板占位符 / 未替换变量特征
_PLACEHOLDER_PATTERNS = [
    re.compile(r"\{\{\s*[a-zA-Z0-9_]+\s*\}\}"),
    re.compile(r"__[A-Z0-9_]{2,}__"),
    re.compile(r"\$\{[a-zA-Z0-9_]+\}"),
]
# 已知 k12-question-bank 数学模板泄漏特征：如 g(x)=(c−m)x² 中未定义常数 c
_UNBOUND_FUNC_CONST_RE = re.compile(r"[fg]\s*\(\s*x\s*\)\s*=\s*\(\s*([a-z])\s*[−\-+]\s*([a-z])\s*\)")


def run_question_quality_gate(
    *,
    stem_md: str,
    stem_plain: str,
    question_type: str,
    difficulty: int,
    answer_md: str,
    solution_md: str,
    bloom: str | None = None,
    require_solution: bool = False,
) -> tuple[bool, list[str], int]:
    """题库质量门禁：结构校验 + 选项完整性 + 模板变量泄漏拦截 + Bloom×难度一致性校准。

    返回: (passed, reasons, adjusted_difficulty)
    """
    reasons: list[str] = []
    adj_diff = difficulty

    if len(stem_plain) < 6:
        reasons.append("题干过短（去噪后不足 6 字）")

    for pat in _PLACEHOLDER_PATTERNS:
        if pat.search(stem_md) or pat.search(solution_md or ""):
            reasons.append("检测到未替换的模板占位符")
            break

    # 检测形如 g(x)=(c−m)x² 但题干中未给出 c 定义的漏条件错题
    for m in _UNBOUND_FUNC_CONST_RE.finditer(stem_md):
        var1, var2 = m.group(1), m.group(2)
        for v in (var1, var2):
            if v in ("x", "y"):
                continue
            # 若该字母在题干中只出现 1 次（既未在另一函数出现，也未给出值/说明），判定为漏条件
            occurrences = re.findall(rf"(?<![a-zA-Z]){re.escape(v)}(?![a-zA-Z])", stem_md)
            if len(occurrences) <= 1:
                reasons.append(f"疑似模板漏条件：未定义参数 '{v}' 仅在表达式中孤立出现")
                break
        if reasons:
            break

    # 选择题选项去重与答案合法性检查
    if question_type in ("choice", "multiple_choice"):
        opt_matches = re.findall(r"(?m)^\s*([A-D])[\.\、\s]\s*(.+)$", stem_md)
        if opt_matches:
            opt_letters = [m[0] for m in opt_matches]
            opt_texts = [normalize_for_dedup(m[1]) for m in opt_matches]
            if len(opt_texts) >= 2 and len(set(opt_texts)) != len(opt_texts):
                reasons.append("选择题存在完全重复的选项")
            ans_clean = (answer_md or "").strip().upper()
            if question_type == "choice" and len(ans_clean) == 1 and ans_clean in "ABCD":
                if ans_clean not in opt_letters:
                    reasons.append(f"答案 {ans_clean} 不在题干选项 {opt_letters} 中")

    if require_solution and len(normalize_for_dedup(solution_md or "")) < 6:
        reasons.append("解析过短或为空")

    # Bloom 认知层级 × 难度一致性校验与自动校准
    bloom_clean = (bloom or "").strip()
    if bloom_clean in BLOOM_DIFFICULTY_BOUNDS:
        lo, hi = BLOOM_DIFFICULTY_BOUNDS[bloom_clean]
        if adj_diff < lo:
            adj_diff = lo
        elif adj_diff > hi:
            adj_diff = hi

    return (len(reasons) == 0), reasons, adj_diff


def strip_md_plain(md: str) -> str:
    """将 Markdown/LaTeX 题干去噪为纯文本用于搜索与哈希去重。"""
    text = re.sub(r"[`*_#>~$]", " ", md or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def compute_question_hash(subject: str, grade_level: str, stem_plain: str) -> str:
    """统一口径计算题目 content_hash（与单题导入完全一致）。"""
    return hashlib.sha256(f"{subject}|{grade_level}|{stem_plain}".encode("utf-8")).hexdigest()


def build_csv_template_bytes() -> bytes:
    """生成带 UTF-8-BOM 的标准 CSV 导入模板（Excel 直接双击打开无乱码）。"""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=TEMPLATE_COLUMNS)
    writer.writeheader()
    for row in TEMPLATE_SAMPLE_ROWS:
        writer.writerow(row)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def build_xlsx_template_bytes() -> bytes:
    """生成标准 Excel (.xlsx) 导入模板（含表头高亮、列宽与示例题）。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "题目导入模板"

    header_fill = PatternFill(start_color="1D4ED8", end_color="1D4ED8", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)

    ws.append(TEMPLATE_COLUMNS)
    for col_idx in range(1, len(TEMPLATE_COLUMNS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row in TEMPLATE_SAMPLE_ROWS:
        ws.append([row.get(c, "") for c in TEMPLATE_COLUMNS])

    widths = {
        "A": 12, "B": 14, "C": 12, "D": 14, "E": 10,
        "F": 48, "G": 20, "H": 48, "I": 24, "J": 22,
    }
    for col_letter, width in widths.items():
        ws.column_dimensions[col_letter].width = width

    ws_help = wb.create_sheet(title="字段填写说明")
    ws_help.append(["字段名", "是否必填", "允许值 / 说明"])
    help_rows = [
        ["subject", "必填", "math(数学), physics(物理), chemistry(化学), chinese(语文), english(英语), biology(生物), history(历史), geography(地理), politics(政治/道法), science(科学)；支持直接填中文"],
        ["grade_level", "必填", "primary(小学), junior_high(初中), high_school(高中)；支持直接填中文"],
        ["grade_detail", "选填", "如：七年级、高一、八年级上，长度 ≤ 32"],
        ["question_type", "选填", "choice(选择题), multiple_choice(多选题), fill(填空题), equation(方程题), calculation(计算题), proof(证明题), application(应用题), solution(解答题)，默认 solution"],
        ["difficulty", "选填", "整数 1~5（1入门 2基础 3标准 4进阶 5压轴），默认 3"],
        ["stem_md", "必填", "题干内容，支持 Markdown 与 $...$ LaTeX 公式"],
        ["answer_md", "选填", "标准答案，不填默认「略」"],
        ["solution_md", "选填", "标准解析，不填默认「略」"],
        ["exam_point_codes", "选填", "关联考点编码，多个用英文分号 ; 或逗号分隔（如 EP-CNM_H001;EP-CNM_H002）"],
        ["source_note", "选填", "题目来源说明（如 2024某省模拟卷），最多 256 字"],
    ]
    for r in help_rows:
        ws_help.append(r)
    ws_help.column_dimensions["A"].width = 20
    ws_help.column_dimensions["B"].width = 12
    ws_help.column_dimensions["C"].width = 88

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _normalize_row_dict(raw: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if k is None:
            continue
        key = HEADER_ALIASES.get(str(k).strip().lower(), HEADER_ALIASES.get(str(k).strip(), str(k).strip().lower()))
        out[key] = "" if v is None else str(v).strip()
    return out


def parse_tabular_upload(filename: str, content: bytes) -> tuple[str, list[tuple[int, dict[str, Any]]]]:
    """解析 .csv / .xlsx / .jsonl 上传文件，返回 (source_type, [(行号, 规范化字典), ...])。"""
    lower = (filename or "").lower()
    rows: list[tuple[int, dict[str, Any]]] = []

    if lower.endswith(".json.gz") or lower.endswith(".jsonl.gz") or lower.endswith(".gz"):
        content = gzip.decompress(content)
        lower = lower[:-3]

    if lower.endswith(".xlsx"):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        try:
            headers_raw = next(it)
        except StopIteration:
            return "xlsx", []
        headers = [str(h).strip() if h is not None else "" for h in headers_raw]
        for idx, vals in enumerate(it, start=2):
            if vals is None or all(v is None or str(v).strip() == "" for v in vals):
                continue
            raw_dict = {headers[i]: vals[i] for i in range(min(len(headers), len(vals))) if headers[i]}
            rows.append((idx, _normalize_row_dict(raw_dict)))
        wb.close()
        return "xlsx", rows

    if lower.endswith(".jsonl") or lower.endswith(".json"):
        text = content.decode("utf-8-sig", errors="replace").strip()
        if not text:
            return "jsonl", []
        if text.startswith("["):
            arr = json.loads(text)
            for idx, item in enumerate(arr, start=1):
                if isinstance(item, dict):
                    rows.append((idx, _normalize_row_dict(item)))
        else:
            for idx, line in enumerate(text.splitlines(), start=1):
                line = line.strip()
                if not line:
                    continue
                item = json.loads(line)
                if isinstance(item, dict):
                    rows.append((idx, _normalize_row_dict(item)))
        return "jsonl", rows

    # 默认按 CSV 解析（支持 UTF-8 / UTF-8-BOM / GBK 回退）
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("gb18030", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    for idx, raw_dict in enumerate(reader, start=2):
        if not raw_dict or all(not (v or "").strip() for v in raw_dict.values()):
            continue
        rows.append((idx, _normalize_row_dict(raw_dict)))
    return "csv", rows


def validate_and_normalize_row(row_no: int, raw: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """校验单行题目字段并规范化公式与枚举值。"""
    subj_raw = (raw.get("subject") or "").strip()
    subject = SUBJECT_ALIASES.get(subj_raw.lower()) or SUBJECT_ALIASES.get(subj_raw)
    if not subject:
        return None, f"第 {row_no} 行：无效学科 '{subj_raw or '空'}'"

    grade_raw = (raw.get("grade_level") or "").strip()
    grade_level = GRADE_ALIASES.get(grade_raw.lower()) or GRADE_ALIASES.get(grade_raw)
    if not grade_level:
        return None, f"第 {row_no} 行：无效学段 '{grade_raw or '空'}'（仅支持 primary/junior_high/high_school 或小学/初中/高中）"

    stem_raw = _compose_choice_stem((raw.get("stem_md") or "").strip(), raw)
    if not stem_raw:
        return None, f"第 {row_no} 行：题干 stem_md 不能为空"
    stem_md = normalize_formula_text(stem_raw)
    stem_plain = strip_md_plain(stem_md)
    if not stem_plain:
        return None, f"第 {row_no} 行：题干去噪后为空"

    qtype_raw = (raw.get("question_type") or "").strip()
    question_type = QTYPE_ALIASES.get(qtype_raw.lower()) or QTYPE_ALIASES.get(qtype_raw) or (qtype_raw[:32] if qtype_raw else "solution")

    diff_raw = (raw.get("difficulty") or "").strip()
    difficulty = parse_difficulty_value(diff_raw, default=3)
    if difficulty is None:
        return None, f"第 {row_no} 行：难度 difficulty 必须是 1~5 的整数或中文难度（容易/中等/较难/难），收到 '{diff_raw}'"

    answer_raw = (raw.get("answer_md") or "").strip()
    solution_raw = (raw.get("solution_md") or "").strip()
    answer_md = normalize_formula_text(answer_raw) if answer_raw else "略"
    solution_md = normalize_formula_text(solution_raw) if solution_raw else "略"

    ok_gate, gate_reasons, difficulty = run_question_quality_gate(
        stem_md=stem_md,
        stem_plain=stem_plain,
        question_type=question_type,
        difficulty=difficulty,
        answer_md=answer_md,
        solution_md=solution_md,
        bloom=raw.get("bloom"),
        require_solution=False,
    )
    if not ok_gate:
        return None, f"第 {row_no} 行：质量门禁拦截（{'；'.join(gate_reasons)}）"

    grade_detail = (raw.get("grade_detail") or "").strip()[:32] or None
    source_note = (raw.get("source_note") or "").strip()[:256] or None

    ep_raw = (raw.get("exam_point_codes") or "").strip()
    ep_codes = [c.strip() for c in re.split(r"[;；,，\s]+", ep_raw) if c.strip()]

    content_hash = compute_question_hash(subject, grade_level, stem_plain)
    return {
        "row_no": row_no,
        "subject": subject,
        "grade_level": grade_level,
        "grade_detail": grade_detail,
        "question_type": question_type,
        "difficulty": difficulty,
        "stem_md": stem_md,
        "stem_plain": stem_plain,
        "answer_md": answer_md,
        "solution_md": solution_md,
        "content_hash": content_hash,
        "exam_point_codes": ep_codes,
        "source_note": source_note,
    }, None


async def run_tabular_batch_import(
    session: AsyncSession,
    *,
    filename: str,
    content: bytes,
    dry_run: bool,
    admin_user_id: uuid.UUID | None,
) -> dict[str, Any]:
    """执行表格上传的预检（dry_run=True）或正式批量导入草稿（dry_run=False）。"""
    source_type, parsed_rows = parse_tabular_upload(filename, content)
    total_rows = len(parsed_rows)
    if total_rows == 0:
        return {
            "dry_run": dry_run,
            "batch_id": None,
            "source_type": source_type,
            "total_rows": 0,
            "valid_count": 0,
            "imported_count": 0,
            "duplicate_exact_count": 0,
            "invalid_count": 0,
            "preview_rows": [],
            "errors": ["文件中未检测到有效题目数据行"],
        }

    if total_rows > 5000:
        return {
            "dry_run": dry_run,
            "batch_id": None,
            "source_type": source_type,
            "total_rows": total_rows,
            "valid_count": 0,
            "imported_count": 0,
            "duplicate_exact_count": 0,
            "invalid_count": total_rows,
            "preview_rows": [],
            "errors": [f"单次最多支持导入 5000 行，当前文件包含 {total_rows} 行，请拆分后导入"],
        }

    valid_items: list[dict[str, Any]] = []
    errors: list[str] = []
    seen_hashes: set[str] = set()
    dup_in_file = 0

    for row_no, raw in parsed_rows:
        norm, err = validate_and_normalize_row(row_no, raw)
        if err:
            if len(errors) < 50:
                errors.append(err)
            continue
        assert norm is not None
        h = norm["content_hash"]
        if h in seen_hashes:
            dup_in_file += 1
            continue
        seen_hashes.add(h)
        valid_items.append(norm)

    # 分块查询数据库已存在的 content_hash
    existing_hashes: set[str] = set()
    hash_list = list(seen_hashes)
    for i in range(0, len(hash_list), 500):
        chunk = hash_list[i : i + 500]
        if not chunk:
            continue
        found = (
            await session.execute(
                select(Question.content_hash).where(Question.content_hash.in_(chunk))
            )
        ).scalars().all()
        existing_hashes.update(x for x in found if x)

    to_insert = [it for it in valid_items if it["content_hash"] not in existing_hashes]
    dup_in_db = len(valid_items) - len(to_insert)
    duplicate_exact_count = dup_in_file + dup_in_db
    invalid_count = total_rows - len(valid_items) - dup_in_file

    preview_rows = [
        {
            "row_no": it["row_no"],
            "subject": it["subject"],
            "grade_level": it["grade_level"],
            "question_type": it["question_type"],
            "difficulty": it["difficulty"],
            "stem_preview": it["stem_md"][:100],
            "answer_preview": it["answer_md"][:40],
            "source_note": it["source_note"] or "",
        }
        for it in to_insert[:10]
    ]

    if dry_run:
        return {
            "dry_run": True,
            "batch_id": None,
            "source_type": source_type,
            "total_rows": total_rows,
            "valid_count": len(to_insert),
            "imported_count": 0,
            "duplicate_exact_count": duplicate_exact_count,
            "invalid_count": invalid_count,
            "preview_rows": preview_rows,
            "errors": errors,
        }

    # 预加载所有涉及的考点编码 -> exam_point_id
    all_ep_codes: set[str] = set()
    for it in to_insert:
        all_ep_codes.update(it["exam_point_codes"])
    ep_map: dict[str, uuid.UUID] = {}
    if all_ep_codes:
        ep_rows = (
            await session.execute(
                select(ExamPoint.code, ExamPoint.id).where(ExamPoint.code.in_(list(all_ep_codes)))
            )
        ).all()
        ep_map = {code: eid for code, eid in ep_rows}

    batch = QuestionImportBatch(
        source_type=source_type,
        source_ref=filename or "upload",
        status="completed",
        config_json={"filename": filename},
        total_fetched=total_rows,
        imported_count=len(to_insert),
        duplicate_exact_count=duplicate_exact_count,
        duplicate_semantic_count=0,
        failed_count=invalid_count,
        error_samples_json=errors[:50],
        created_by=admin_user_id,
        finished_at=datetime.now(timezone.utc),
    )
    session.add(batch)
    await session.flush()

    for it in to_insert:
        q = Question(
            subject=it["subject"],
            grade_level=it["grade_level"],
            grade_detail=it["grade_detail"],
            question_type=it["question_type"],
            difficulty=it["difficulty"],
            stem_md=it["stem_md"],
            stem_plain=it["stem_plain"],
            answer_md=it["answer_md"],
            solution_md=it["solution_md"],
            media_keys=[],
            content_hash=it["content_hash"],
            license_scope="internal_only",
            publish_status="draft",
            current_version=1,
            vector_sync_status="pending",
            import_batch_id=batch.id,
            source_note=it["source_note"],
        )
        session.add(q)
        await session.flush()

        session.add(
            QuestionVersion(
                question_id=q.id,
                version_no=1,
                stem_md=q.stem_md,
                stem_plain=q.stem_plain,
                answer_md=q.answer_md,
                solution_md=q.solution_md,
                media_keys=[],
                content_hash=q.content_hash,
                change_note=f"批量表格导入 ({filename})",
                editor_id=admin_user_id,
            )
        )

        seen_ep_ids: set[uuid.UUID] = set()
        for idx, code in enumerate(it["exam_point_codes"], start=1):
            eid = ep_map.get(code)
            if eid and eid not in seen_ep_ids:
                seen_ep_ids.add(eid)
                session.add(
                    QuestionExamPoint(
                        question_id=q.id,
                        question_ver=1,
                        exam_point_id=eid,
                        sort_order=idx,
                        confidence=1.0,
                        tagged_by="human",
                        reviewer_id=admin_user_id,
                    )
                )

    await session.commit()
    return {
        "dry_run": False,
        "batch_id": str(batch.id),
        "source_type": source_type,
        "total_rows": total_rows,
        "valid_count": len(to_insert),
        "imported_count": len(to_insert),
        "duplicate_exact_count": duplicate_exact_count,
        "invalid_count": invalid_count,
        "preview_rows": preview_rows,
        "errors": errors,
    }


# ===========================================================================
# 第 2 期：公开题库 AI 自动采集、清洗、两级去重与异步任务管线
# ===========================================================================

_RUNNING_INGEST_TASKS: dict[str, asyncio.Task[Any]] = {}
_CANCEL_INGEST_EVENTS: dict[str, asyncio.Event] = {}
_MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024  # 单文件最大 20MB


def validate_public_url(url: str) -> str:
    """SSRF 防护：仅允许公网 http/https URL，严禁访问本机/内网/保留地址。"""
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("仅支持 http 或 https 协议的公开链接")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("URL 缺少有效主机名")
    if host in ("localhost", "0.0.0.0") or host.endswith(".local") or host.endswith(".internal"):
        raise ValueError(f"安全拦截：禁止访问本地或内网主机 ({host})")

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"无法解析目标域名 {host}：{exc}") from exc

    for info in infos:
        ip_str = info[4][0]
        ip_obj = ipaddress.ip_address(ip_str)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_reserved
            or ip_obj.is_multicast
            or ip_obj.is_unspecified
        ):
            raise ValueError(f"安全拦截：目标地址 {host} 解析到受限内网/本地 IP ({ip_str})")
    return cleaned


async def _safe_http_get(url: str, *, timeout: float = 25.0) -> tuple[bytes, str]:
    """带 SSRF 重定向逐跳校验、体积上限与反爬状态识别的安全 GET。"""
    current_url = validate_public_url(url)
    headers = {
        "User-Agent": "StarPlus-Admin-Ingestor/1.0 (+public-open-dataset)",
        "Accept": "application/json, text/plain, text/csv, text/html;q=0.8, */*;q=0.5",
    }
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        for _ in range(5):
            resp = await client.get(current_url, headers=headers)
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("location")
                if not loc:
                    break
                if loc.startswith("/"):
                    p = urlparse(current_url)
                    loc = f"{p.scheme}://{p.netloc}{loc}"
                current_url = validate_public_url(loc)
                continue
            if resp.status_code in (401, 403):
                raise RuntimeError(f"目标站返回 HTTP {resp.status_code}（需要登录或禁止公开访问，已自动中止）")
            if resp.status_code == 429:
                raise RuntimeError("目标站返回 HTTP 429（触发频率限制，已自动中止）")
            resp.raise_for_status()
            if len(resp.content) > _MAX_DOWNLOAD_BYTES:
                raise RuntimeError("目标文件超过 20MB 体积限制，已自动中止")
            ctype = (resp.headers.get("content-type") or "").lower()
            # 检测明显验证码/登录拦截页
            if "text/html" in ctype:
                snippet = resp.text[:4000].lower()
                if any(k in snippet for k in ("captcha", "verify you are human", "cloudflare turnstile", "geetest")):
                    raise RuntimeError("目标页面存在验证码或人机验证拦截，系统不绕过验证，已自动中止")
            return resp.content, ctype
    raise RuntimeError("重定向次数过多，已中止拉取")


def _extract_hf_dataset_id(source_url: str) -> str:
    s = (source_url or "").strip()
    if s.startswith("http://") or s.startswith("https://"):
        p = urlparse(s)
        parts = [seg for seg in p.path.split("/") if seg]
        if len(parts) >= 3 and parts[0] == "datasets":
            return f"{parts[1]}/{parts[2]}"
        if len(parts) >= 2 and parts[0] == "datasets":
            return parts[1]
        raise ValueError("无法从链接中识别 HuggingFace 数据集名称，请填写如 https://huggingface.co/datasets/org/repo 或 org/repo")
    return s.strip("/")


async def _fetch_huggingface_rows(source_url: str, max_items: int) -> list[dict[str, Any]]:
    dataset_id = _extract_hf_dataset_id(source_url)
    splits_url = f"https://datasets-server.huggingface.co/splits?dataset={quote(dataset_id, safe='/')}"
    splits_bytes, _ = await _safe_http_get(splits_url, timeout=20.0)
    splits_data = json.loads(splits_bytes.decode("utf-8", errors="replace"))
    splits = splits_data.get("splits") or []
    if not splits:
        raise RuntimeError(f"HuggingFace 数据集 {dataset_id} 未返回可用的 splits")
    first = splits[0]
    config_name = first.get("config", "default")
    split_name = first.get("split", "train")

    rows_out: list[dict[str, Any]] = []
    offset = 0
    while len(rows_out) < max_items:
        length = min(100, max_items - len(rows_out))
        rows_url = (
            f"https://datasets-server.huggingface.co/rows?"
            f"dataset={quote(dataset_id, safe='/')}&config={quote(str(config_name))}"
            f"&split={quote(str(split_name))}&offset={offset}&length={length}"
        )
        raw_bytes, _ = await _safe_http_get(rows_url, timeout=25.0)
        payload = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        batch_rows = payload.get("rows") or []
        if not batch_rows:
            break
        for r in batch_rows:
            row_obj = r.get("row") if isinstance(r, dict) and "row" in r else r
            if isinstance(row_obj, dict):
                rows_out.append(row_obj)
        offset += len(batch_rows)
        if len(batch_rows) < length:
            break
    return rows_out[:max_items]


def _normalize_github_raw_url(url: str) -> str:
    s = (url or "").strip()
    m = re.match(r"^https?://github\.com/([^/]+)/([^/]+)/blob/(.+)$", s)
    if m:
        return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}"
    return s


def _strip_html_to_text(raw_html: str) -> str:
    s = re.sub(r"(?is)<(script|style|noscript|svg|header|footer|nav)[^>]*>.*?</\1>", " ", raw_html)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h[1-6]>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html_lib.unescape(s)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _map_raw_dict_to_candidate(raw: dict[str, Any], default_subject: str, default_grade: str, source_note: str) -> dict[str, Any]:
    """把常见开源数据集字段（question/problem/stem/options/A-D/answer/explanation 等）统一映射为候选结构。"""
    low = {str(k).strip().lower(): v for k, v in raw.items()}
    stem = (
        low.get("stem_md")
        or low.get("stem")
        or low.get("question")
        or low.get("problem")
        or low.get("prompt")
        or low.get("query")
        or low.get("original_text")
        or low.get("题干")
        or low.get("题目")
        or ""
    )
    stem_str = str(stem).strip()

    # 如果存在独立选项字段（options / choices / A-D / 选项A-D），拼接到题干
    stem_str = _compose_choice_stem(stem_str, low)

    answer = (
        low.get("answer_md")
        or low.get("answer")
        or low.get("ans")
        or low.get("gold")
        or low.get("label")
        or low.get("答案")
        or ""
    )
    solution = (
        low.get("solution_md")
        or low.get("solution")
        or low.get("analysis")
        or low.get("explanation")
        or low.get("rationale")
        or low.get("解析")
        or ""
    )
    subj_raw = str(low.get("subject") or low.get("学科") or default_subject or "math").strip()
    subject = SUBJECT_ALIASES.get(subj_raw.lower()) or SUBJECT_ALIASES.get(subj_raw) or (default_subject or "math")
    grade_raw = str(low.get("grade_level") or low.get("grade") or low.get("学段") or default_grade or "high_school").strip()
    grade_level = GRADE_ALIASES.get(grade_raw.lower()) or GRADE_ALIASES.get(grade_raw) or (default_grade or "high_school")
    qtype_raw = str(low.get("question_type") or low.get("type") or low.get("题型") or "").strip()
    question_type = QTYPE_ALIASES.get(qtype_raw.lower()) or QTYPE_ALIASES.get(qtype_raw) or ("choice" if re.search(r"\nA[\.\、\s]", stem_str) else "solution")

    diff_raw = low.get("difficulty") or low.get("难度")
    difficulty = parse_difficulty_value(diff_raw, default=3) or 3
    bloom = str(low.get("bloom") or low.get("认知层级") or "").strip() or None
    topic_kw = str(low.get("topic") or low.get("知识点") or "").strip()

    raw_src = str(low.get("source_note") or low.get("source") or "").strip()
    if "mtvtopcom/k12-question-bank" in (source_note or ""):
        unit_info = str(low.get("单元") or low.get("册") or "").strip()
        note_parts = ["K12 题库工厂 (mtvtopcom/k12-question-bank, CC BY 4.0)"]
        if unit_info:
            note_parts.append(unit_info)
        if topic_kw:
            note_parts.append(topic_kw)
        final_source_note = " · ".join(note_parts)[:256]
    else:
        final_source_note = (raw_src or source_note or "")[:256] or None

    return {
        "subject": subject,
        "grade_level": grade_level,
        "grade_detail": str(low.get("grade_detail") or low.get("年级") or "").strip()[:32] or None,
        "question_type": question_type,
        "difficulty": difficulty,
        "bloom": bloom,
        "topic_keyword": topic_kw or None,
        "stem_md": stem_str,
        "answer_md": str(answer).strip() if answer is not None else "",
        "solution_md": str(solution).strip() if solution is not None else "",
        "source_note": final_source_note,
    }


def _trigrams(text: str) -> set[str]:
    clean = normalize_for_dedup(text)
    if len(clean) < 3:
        return {clean} if clean else set()
    return {clean[i : i + 3] for i in range(len(clean) - 2)}


def _jaccard_sim(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / float(len(a | b))


async def _call_coach_json(
    session: AsyncSession,
    *,
    system_prompt: str,
    user_prompt: str,
) -> dict[str, Any] | list[Any] | None:
    """复用后台已配置的 coach 模型做结构化 JSON 清洗/拆题；Mock 或无 Key 时返回 None 优雅降级。"""
    registry = ModelRegistryService()
    cfg = await registry.get_config(session, "coach")
    if cfg is None or not cfg.enabled or cfg.provider == "mock":
        return None
    api_key = decrypt_secret(cfg.api_key_encrypted) if cfg.api_key_encrypted else ""
    if not api_key or not cfg.base_url:
        return None

    endpoint = cfg.base_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"

    payload: dict[str, Any] = {
        "model": cfg.model_name,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    if cfg.supports_structured_output:
        payload["response_format"] = {"type": "json_object"}

    timeout = float(min(max(cfg.timeout_sec or 45, 15), 90))
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(
            endpoint,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
    content = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
    if not content:
        return None
    txt = content.strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", txt)
    if m:
        txt = m.group(1).strip()
    return json.loads(txt)


async def _extract_questions_from_plaintext(
    session: AsyncSession,
    text: str,
    max_items: int,
    default_subject: str,
    default_grade: str,
) -> list[dict[str, Any]]:
    """从纯文本/网页正文中拆分单题（优先调用 coach LLM，降级为按题号正则分段）。"""
    snippet = text[:16000]
    try:
        res = await _call_coach_json(
            session,
            system_prompt=(
                "你是 K12 题库抽取专家。请从给定公开文本中提取完整试题，输出严格 JSON 对象："
                '{"items": [{"stem_md": "...", "answer_md": "...", "solution_md": "...", '
                '"subject": "math|physics|chemistry|chinese|english|biology|history|geography|politics|science", '
                '"grade_level": "primary|junior_high|high_school", '
                '"question_type": "choice|multiple_choice|fill|equation|calculation|proof|application|solution", '
                '"difficulty": 1-5}]}。'
                f"最多提取 {min(max_items, 30)} 道完整试题，公式统一使用 $...$ LaTeX，严禁编造原文没有的题目。"
            ),
            user_prompt=snippet,
        )
        if isinstance(res, dict) and isinstance(res.get("items"), list) and res["items"]:
            return [x for x in res["items"] if isinstance(x, dict)][:max_items]
    except Exception as exc:
        logger.warning("ai_extract_plaintext_fallback", error=str(exc))

    # 降级：按常见题号（1. / 2、/ （1））分段
    chunks = re.split(r"(?m)(?=^\s*(?:\d{1,3}[\.\、]|第\s*\d+\s*题))", text)
    items: list[dict[str, Any]] = []
    for ch in chunks:
        s = ch.strip()
        if len(s) < 12:
            continue
        items.append({"stem_md": s[:2000], "subject": default_subject, "grade_level": default_grade})
        if len(items) >= max_items:
            break
    return items


async def _fetch_raw_items(
    session: AsyncSession,
    *,
    source_type: str,
    source_url: str,
    max_items: int,
    default_subject: str,
    default_grade: str,
) -> list[dict[str, Any]]:
    if source_type == "huggingface":
        return await _fetch_huggingface_rows(source_url, max_items)

    target_url = _normalize_github_raw_url(source_url) if source_type == "github_raw" else source_url
    content, ctype = await _safe_http_get(target_url, timeout=25.0)
    lower_url = target_url.lower()

    if (
        lower_url.endswith(".xlsx")
        or lower_url.endswith(".csv")
        or lower_url.endswith(".jsonl")
        or lower_url.endswith(".json")
        or lower_url.endswith(".json.gz")
        or lower_url.endswith(".jsonl.gz")
        or "json" in ctype
        or "csv" in ctype
        or "gzip" in ctype
    ):
        fname = target_url.rsplit("/", 1)[-1].split("?")[0] or ("data.json" if "json" in ctype else "data.csv")
        if "json" in ctype and not any(fname.endswith(ext) for ext in (".json", ".jsonl", ".json.gz", ".jsonl.gz")):
            fname = "data.json"
        _, parsed = parse_tabular_upload(fname, content)
        return [raw for _, raw in parsed[:max_items]]

    text = content.decode("utf-8-sig", errors="replace")
    if "html" in ctype or "<html" in text[:500].lower():
        text = _strip_html_to_text(text)
    return await _extract_questions_from_plaintext(session, text, max_items, default_subject, default_grade)


async def _clean_candidate_with_ai(
    session: AsyncSession,
    cand: dict[str, Any],
    *,
    auto_fill_solution: bool,
) -> dict[str, Any]:
    """调用 coach LLM 清洗标准化单题；若不可用则回退为公式规范化直通。"""
    try:
        res = await _call_coach_json(
            session,
            system_prompt=(
                "你是 K12 教研题库清洗专家。请将输入题目清洗为标准 JSON 对象，字段包括："
                "subject (math/physics/chemistry/chinese/english/biology/history/geography/politics/science), "
                "grade_level (primary/junior_high/high_school), grade_detail (如高一/八年级，可空), "
                "question_type (choice/multiple_choice/fill/equation/calculation/proof/application/solution), "
                "difficulty (1-5整数), stem_md (规范Markdown与$...$ LaTeX公式), "
                "answer_md (标准答案), solution_md (简明规范解析), exam_point_keywords (最多2个核心考点词数组)。"
                "务必忠实原题，不篡改已知条件与数值。"
            ),
            user_prompt=json.dumps(
                {
                    "subject": cand["subject"],
                    "grade_level": cand["grade_level"],
                    "question_type": cand["question_type"],
                    "stem_md": cand["stem_md"],
                    "answer_md": cand["answer_md"],
                    "solution_md": cand["solution_md"],
                    "auto_fill_solution": auto_fill_solution,
                },
                ensure_ascii=False,
            ),
        )
        if isinstance(res, dict) and str(res.get("stem_md") or "").strip():
            subj = SUBJECT_ALIASES.get(str(res.get("subject", "")).strip().lower()) or cand["subject"]
            grade = GRADE_ALIASES.get(str(res.get("grade_level", "")).strip().lower()) or cand["grade_level"]
            qtype = QTYPE_ALIASES.get(str(res.get("question_type", "")).strip().lower()) or cand["question_type"]
            try:
                diff = max(1, min(5, int(res.get("difficulty", cand["difficulty"]))))
            except (TypeError, ValueError):
                diff = cand["difficulty"]
            return {
                **cand,
                "subject": subj,
                "grade_level": grade,
                "grade_detail": (str(res.get("grade_detail") or "").strip()[:32] or cand["grade_detail"]),
                "question_type": qtype,
                "difficulty": diff,
                "stem_md": normalize_formula_text(str(res["stem_md"]).strip()),
                "answer_md": normalize_formula_text(str(res.get("answer_md") or cand["answer_md"] or "略").strip()),
                "solution_md": normalize_formula_text(str(res.get("solution_md") or cand["solution_md"] or "略").strip()),
                "exam_point_keywords": [str(x).strip() for x in (res.get("exam_point_keywords") or []) if str(x).strip()][:2],
            }
    except Exception as exc:
        logger.warning("ai_clean_single_fallback", error=str(exc))

    return {
        **cand,
        "stem_md": normalize_formula_text(cand["stem_md"]),
        "answer_md": normalize_formula_text(cand["answer_md"]) if cand["answer_md"] else "略",
        "solution_md": normalize_formula_text(cand["solution_md"]) if cand["solution_md"] else "略",
        "exam_point_keywords": [],
    }


async def _run_ai_ingest_worker(batch_id: uuid.UUID, config: dict[str, Any], admin_user_id: uuid.UUID | None) -> None:
    """第 2 期异步采集主协程：安全拉取 → 精确去重 → AI 清洗 → 语义去重 → 写入草稿箱。"""
    batch_key = str(batch_id)
    cancel_ev = _CANCEL_INGEST_EVENTS.get(batch_key)
    session_factory = get_session_factory()

    source_type = config["source_type"]
    source_url = config["source_url"]
    default_subject = config.get("default_subject") or "math"
    default_grade = config.get("default_grade") or "high_school"
    max_items = int(config.get("max_items") or 50)
    dedup_threshold = float(config.get("dedup_threshold") or 0.94)
    skip_semantic_dup = bool(config.get("skip_semantic_dup", True))
    auto_fill_solution = bool(config.get("auto_fill_solution", True))
    use_ai_clean = bool(config.get("use_ai_clean", True))

    async with session_factory() as session:
        batch = await session.get(QuestionImportBatch, batch_id)
        if batch is None:
            return
        try:
            raw_items = await _fetch_raw_items(
                session,
                source_type=source_type,
                source_url=source_url,
                max_items=max_items,
                default_subject=default_subject,
                default_grade=default_grade,
            )
            batch.total_fetched = len(raw_items)
            await session.commit()

            if not raw_items:
                batch.status = "completed"
                batch.error_samples_json = ["未从该公开来源解析出有效题目"]
                batch.finished_at = datetime.now(timezone.utc)
                await session.commit()
                return

            # 预加载最近同范围题干到按长度分桶的语义去重器 + 答案冲突检测器
            deduper = BucketedSemanticDeduplicator(threshold=dedup_threshold, bucket_size=8, max_same_skeleton=2)
            recent_stmt = (
                select(Question.subject, Question.grade_level, Question.stem_plain, Question.content_hash, Question.answer_md)
                .order_by(desc(Question.updated_at))
                .limit(5000)
            )
            recent_rows = (await session.execute(recent_stmt)).all()
            for r_subj, r_grade, r_plain, r_hash, r_ans in recent_rows:
                deduper.seed_existing(r_subj, r_grade, r_plain, content_hash=r_hash, answer_md=r_ans)

            seen_hashes: set[str] = set()
            errors: list[str] = []
            short_src = source_url[:180]

            for idx, raw in enumerate(raw_items, start=1):
                if cancel_ev and cancel_ev.is_set():
                    batch.status = "cancelled"
                    batch.finished_at = datetime.now(timezone.utc)
                    batch.error_samples_json = errors[:50]
                    await session.commit()
                    return

                cand = _map_raw_dict_to_candidate(raw, default_subject, default_grade, short_src)
                if not cand["stem_md"]:
                    batch.failed_count += 1
                    if len(errors) < 50:
                        errors.append(f"第 {idx} 条：未找到有效题干字段")
                    await session.commit()
                    continue

                # 一级精确去重 + 答案冲突检测（调用 LLM 之前先过滤，0 Token 浪费）
                pre_plain = strip_md_plain(cand["stem_md"])
                pre_hash = compute_question_hash(cand["subject"], cand["grade_level"], pre_plain)
                is_exact, is_conflict = deduper.check_exact_and_conflict(pre_hash, cand["answer_md"])
                if is_exact or pre_hash in seen_hashes:
                    batch.duplicate_exact_count += 1
                    if is_conflict and len(errors) < 50:
                        errors.append(f"第 {idx} 条：精确重复但检测到答案冲突（已跳过，建议复核）")
                    await session.commit()
                    continue
                exists_pre = (
                    await session.execute(select(Question.id, Question.answer_md).where(Question.content_hash == pre_hash).limit(1))
                ).first()
                if exists_pre is not None:
                    seen_hashes.add(pre_hash)
                    deduper.seed_existing(cand["subject"], cand["grade_level"], pre_plain, content_hash=pre_hash, answer_md=exists_pre[1])
                    batch.duplicate_exact_count += 1
                    if normalize_for_dedup(exists_pre[1] or "") and normalize_for_dedup(cand["answer_md"] or "") and normalize_for_dedup(exists_pre[1] or "") != normalize_for_dedup(cand["answer_md"] or ""):
                        if len(errors) < 50:
                            errors.append(f"第 {idx} 条：与库内已有题精确重复但答案不同（已跳过）")
                    await session.commit()
                    continue

                # AI 清洗标准化（或规则降级）
                cleaned = await _clean_candidate_with_ai(session, cand, auto_fill_solution=auto_fill_solution) if use_ai_clean else {
                    **cand,
                    "stem_md": normalize_formula_text(cand["stem_md"]),
                    "answer_md": normalize_formula_text(cand["answer_md"]) if cand["answer_md"] else "略",
                    "solution_md": normalize_formula_text(cand["solution_md"]) if cand["solution_md"] else "略",
                    "exam_point_keywords": [cand["topic_keyword"]] if cand.get("topic_keyword") else [],
                }

                stem_plain = strip_md_plain(cleaned["stem_md"])

                # 质量门禁：结构校验 + 模板变量泄漏拦截 + Bloom×难度一致性校准
                ok_gate, gate_reasons, adj_diff = run_question_quality_gate(
                    stem_md=cleaned["stem_md"],
                    stem_plain=stem_plain,
                    question_type=cleaned["question_type"],
                    difficulty=cleaned["difficulty"],
                    answer_md=cleaned["answer_md"],
                    solution_md=cleaned["solution_md"],
                    bloom=cleaned.get("bloom"),
                    require_solution=False,
                )
                if not ok_gate:
                    batch.failed_count += 1
                    if len(errors) < 50:
                        errors.append(f"第 {idx} 条：质量门禁拦截（{'；'.join(gate_reasons)}）")
                    await session.commit()
                    continue
                cleaned["difficulty"] = adj_diff

                final_hash = compute_question_hash(cleaned["subject"], cleaned["grade_level"], stem_plain)
                is_exact2, is_conflict2 = deduper.check_exact_and_conflict(final_hash, cleaned["answer_md"])
                if is_exact2 or final_hash in seen_hashes:
                    batch.duplicate_exact_count += 1
                    if is_conflict2 and len(errors) < 50:
                        errors.append(f"第 {idx} 条：清洗后与已有题重复且答案冲突（已跳过）")
                    await session.commit()
                    continue
                exists_final = (
                    await session.execute(select(Question.id).where(Question.content_hash == final_hash).limit(1))
                ).scalar_one_or_none()
                if exists_final is not None:
                    seen_hashes.add(final_hash)
                    batch.duplicate_exact_count += 1
                    await session.commit()
                    continue

                # 二级分桶语义去重 + 同构换数变体防刷屏
                is_sem_dup, dup_reason = deduper.is_semantic_or_skeleton_dup(
                    cleaned["subject"],
                    cleaned["grade_level"],
                    stem_plain,
                    check_skeleton=True,
                )
                if is_sem_dup:
                    batch.duplicate_semantic_count += 1
                    if skip_semantic_dup:
                        await session.commit()
                        continue

                seen_hashes.add(final_hash)
                deduper.add(cleaned["subject"], cleaned["grade_level"], stem_plain, final_hash, cleaned["answer_md"])

                q = Question(
                    subject=cleaned["subject"],
                    grade_level=cleaned["grade_level"],
                    grade_detail=cleaned["grade_detail"],
                    question_type=cleaned["question_type"],
                    difficulty=cleaned["difficulty"],
                    stem_md=cleaned["stem_md"],
                    stem_plain=stem_plain,
                    answer_md=cleaned["answer_md"] or "略",
                    solution_md=cleaned["solution_md"] or "略",
                    media_keys=[],
                    content_hash=final_hash,
                    license_scope="internal_only",
                    publish_status="draft",
                    current_version=1,
                    vector_sync_status="pending",
                    import_batch_id=batch.id,
                    source_note=(cleaned.get("source_note") or short_src)[:256],
                )
                session.add(q)
                await session.flush()

                session.add(
                    QuestionVersion(
                        question_id=q.id,
                        version_no=1,
                        stem_md=q.stem_md,
                        stem_plain=q.stem_plain,
                        answer_md=q.answer_md,
                        solution_md=q.solution_md,
                        media_keys=[],
                        content_hash=q.content_hash,
                        change_note=f"AI 公开题库采集 ({source_type})",
                        editor_id=admin_user_id,
                    )
                )

                # 按关键词自动关联最多 2 个站内考点
                ep_kws = cleaned.get("exam_point_keywords") or []
                if ep_kws:
                    ep_ids: list[uuid.UUID] = []
                    for kw in ep_kws:
                        ep_row = (
                            await session.execute(
                                select(ExamPoint.id)
                                .where(ExamPoint.subject == q.subject, ExamPoint.name.ilike(f"%{kw}%"))
                                .limit(1)
                            )
                        ).scalar_one_or_none()
                        if ep_row and ep_row not in ep_ids:
                            ep_ids.append(ep_row)
                    for sort_idx, eid in enumerate(ep_ids, start=1):
                        session.add(
                            QuestionExamPoint(
                                question_id=q.id,
                                question_ver=1,
                                exam_point_id=eid,
                                sort_order=sort_idx,
                                confidence=0.85,
                                tagged_by="haystack_ai",
                                reviewer_id=admin_user_id,
                            )
                        )

                batch.imported_count += 1
                batch.error_samples_json = errors[:50]
                await session.commit()

            batch.status = "completed"
            batch.finished_at = datetime.now(timezone.utc)
            batch.error_samples_json = errors[:50]
            await session.commit()
        except Exception as exc:
            logger.warning("ai_ingest_worker_failed", batch_id=batch_key, error=str(exc))
            batch.status = "failed"
            batch.finished_at = datetime.now(timezone.utc)
            errs = list(batch.error_samples_json or [])
            errs.append(f"采集任务异常中止：{exc}")
            batch.error_samples_json = errs[:50]
            await session.commit()
        finally:
            _RUNNING_INGEST_TASKS.pop(batch_key, None)
            _CANCEL_INGEST_EVENTS.pop(batch_key, None)


async def start_ai_ingest_job(
    session: AsyncSession,
    *,
    source_type: str,
    source_url: str,
    default_subject: str | None,
    default_grade: str | None,
    max_items: int,
    dedup_threshold: float,
    skip_semantic_dup: bool,
    auto_fill_solution: bool,
    use_ai_clean: bool,
    admin_user_id: uuid.UUID | None,
) -> dict[str, Any]:
    """校验公开源 URL 并启动第 2 期后台异步采集任务。"""
    if source_type == "huggingface":
        _extract_hf_dataset_id(source_url)
    else:
        validate_public_url(_normalize_github_raw_url(source_url) if source_type == "github_raw" else source_url)

    config = {
        "source_type": source_type,
        "source_url": source_url.strip(),
        "default_subject": default_subject or "math",
        "default_grade": default_grade or "high_school",
        "max_items": max(1, min(300, int(max_items))),
        "dedup_threshold": max(0.75, min(0.99, float(dedup_threshold))),
        "skip_semantic_dup": bool(skip_semantic_dup),
        "auto_fill_solution": bool(auto_fill_solution),
        "use_ai_clean": bool(use_ai_clean),
    }

    batch = QuestionImportBatch(
        source_type=source_type,
        source_ref=source_url.strip(),
        status="running",
        config_json=config,
        created_by=admin_user_id,
    )
    session.add(batch)
    await session.commit()
    await session.refresh(batch)

    batch_key = str(batch.id)
    _CANCEL_INGEST_EVENTS[batch_key] = asyncio.Event()
    _RUNNING_INGEST_TASKS[batch_key] = asyncio.create_task(
        _run_ai_ingest_worker(batch.id, config, admin_user_id)
    )
    return {
        "batch_id": batch_key,
        "status": batch.status,
        "source_type": batch.source_type,
        "source_ref": batch.source_ref,
    }


async def cancel_ai_ingest_job(session: AsyncSession, batch_id: uuid.UUID) -> dict[str, Any]:
    """向正在运行的 AI 采集任务发出取消信号。"""
    batch_key = str(batch_id)
    ev = _CANCEL_INGEST_EVENTS.get(batch_key)
    if ev is not None:
        ev.set()
    batch = await session.get(QuestionImportBatch, batch_id)
    if batch is None:
        raise ValueError("导入批次不存在")
    if batch.status == "running" and ev is None:
        batch.status = "cancelled"
        batch.finished_at = datetime.now(timezone.utc)
        await session.commit()
    return {"batch_id": batch_key, "status": "cancelling" if ev is not None else batch.status}

