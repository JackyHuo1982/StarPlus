"""Independent question layout protocol. Page rectangles are not diagram bboxes."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, Literal

PaperMode = Literal["auto", "single", "page"]


def vision_instructions(mode: PaperMode, single_prompt: str) -> str:
    if mode == "single":
        return single_prompt
    paper = (Path(__file__).resolve().parents[1] / "prompts" / "vision_paper.md").read_text(
        encoding="utf-8"
    ).strip()
    if mode == "page":
        return paper + "\n仅执行分题，即使只有一道题也返回其区域。没有可辨认的试题则 questions 为空。"
    return (
        paper
        + "\n只在至少两道独立试题时按上面的分题协议返回，绝不同时转录。"
        + "若只有一道题（包括一题多问）、非试题或无法判断，则仅按以下单题协议返回，不含 questions：\n"
        + single_prompt
        + "\n最终优先检查独立题数量。若有多道独立题，唯一允许的顶层字段是 page_type 和 questions；不要返回单题 JSON。"
    )


def _rectangle(value: Any) -> list[int] | None:
    if not isinstance(value, list) or len(value) != 4:
        return None
    if any(type(n) not in (int, float) or not -50 <= n <= 1050 or not math.isfinite(n) for n in value):
        return None
    # Some providers reuse the single-question diagram convention [0, 1].
    scale = 1000 if all(0 <= n <= 1 for n in value) else 1
    x1, y1, x2, y2 = (min(1000, max(0, round(n * scale))) for n in value)
    if x2 - x1 < 4 or y2 - y1 < 4:
        return None
    return [x1, y1, x2, y2]


_SECTION = re.compile(r"^\s*(?:[一二三四五六七八九十]+[、.．]\s*)?(?:单项选择|多项选择|选择|填空|解答|判断|计算|证明)题")
_NUMBER = re.compile(r"(?m)^[ \t]*(\d{1,3})[．、.](?!\d)[ \t]*[^\s]")

def _transcribed_section(parsed: dict[str, Any]) -> bool:
    """Catch a full transcription of a numbered section, never split nested subquestions."""
    stem = parsed.get("stem_md")
    if not isinstance(stem, str) or not _SECTION.match(stem):
        return False
    numbers = [int(n) for n in _NUMBER.findall(stem)]
    return len(numbers) >= 2 and all(b > a for a, b in zip(numbers, numbers[1:]))


def parse_paper(parsed: dict[str, Any], mode: PaperMode) -> dict[str, Any] | None:
    """None means normal single-question flow. An empty layout still allows manual selection."""
    if mode == "single":
        return None
    candidates = parsed.get("questions")
    flags = parsed.get("quality_flags")
    marked = parsed.get("page_type") == "exam_paper" or (
        isinstance(flags, list) and "multi_question" in flags
    )
    if mode == "auto" and not marked and not candidates and not _transcribed_section(parsed):
        return None
    questions = []
    for item in candidates[:100] if isinstance(candidates, list) else ():
        if not isinstance(item, dict):
            continue
        raw = item.get("regions")
        if not isinstance(raw, list):
            continue
        if len(raw) == 4 and not isinstance(raw[0], list):
            raw = [raw]
        regions = []
        for rect in raw[:16]:
            box = _rectangle(rect)
            if box and box not in regions:
                regions.append(box)
        if not regions or any(q["regions"] == regions for q in questions):
            continue
        index = len(questions) + 1
        number = str(item.get("number") or "").strip()
        if not re.fullmatch(r"[0-9０-９a-zA-Z一二三四五六七八九十百〇零、.（）()①-⑳\-]{1,16}", number):
            number = str(index)
        questions.append({"id": f"q{index}", "number": number, "regions": regions})
    return {"page_type": "exam_paper", "question_count": len(questions), "questions": questions}
