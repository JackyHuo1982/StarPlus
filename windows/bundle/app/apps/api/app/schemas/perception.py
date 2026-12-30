"""阶段一：媒体上传与 LLM 1 极简视觉感知协议 Schema（对齐第 3.3、9.3 节）。"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import DiagramRequired, GradeLevel

_NUMERIC_GRADE_MAP: dict[str, GradeLevel] = {
    "1": "primary",
    "2": "primary",
    "3": "primary",
    "4": "primary",
    "5": "primary",
    "6": "primary",
    "7": "junior_high",
    "8": "junior_high",
    "9": "junior_high",
    "10": "high_school",
    "11": "high_school",
    "12": "high_school",
    "小学": "primary",
    "初中": "junior_high",
    "高中": "high_school",
    "primary": "primary",
    "junior_high": "junior_high",
    "high_school": "high_school",
}


def normalize_grade_level(raw: str | int | None) -> GradeLevel | None:
    """将旧接口数字年级或中文学段显式转换为标准学段枚举，避免同字段混用两套语义。"""
    if raw is None:
        return None
    key = str(raw).strip().lower()
    if not key:
        return None
    return _NUMERIC_GRADE_MAP.get(key)


class AssetUploadResponse(BaseModel):
    """POST /api/v2/assets 响应体（仅返回限时 asset_id 与基本元信息，不暴露长期公开 URL）。"""

    asset_id: uuid.UUID
    sha256_hash: str
    mime_type: str
    width: int = Field(ge=0)
    height: int = Field(ge=0)
    byte_size: int = Field(ge=0)
    expires_at: datetime
    preview_url: str = Field(default="", description="需鉴权的站内私有原图预览路径")


class CroppedDiagramRef(BaseModel):
    """异步裁图/漂白完成后返回的私有签名引用。"""

    asset_id: uuid.UUID
    purpose: str = "crop_bleached"  # crop_bleached | crop_raw
    bbox: list[float] = Field(default_factory=list, description="归一化坐标 [x1, y1, x2, y2]")
    url: str = Field(description="需鉴权的站内私有媒体读取路径")
    bleached: bool = True


class PerceptionResult(BaseModel):
    """LLM 1 极简视觉感知协议输出。

    铁律：
    - stem_md 仅转录题干，严禁混入学生手写答案或解题技巧/易错点。
    - grade 仅表示试题适用学段（primary | junior_high | high_school | None）。
    - boxes 与 features 不得拼入 LLM 2 提示词。
    """

    is_question: bool | None = Field(
        default=True,
        description="true=含清晰试题；false=确认非试题；null=模糊/遮挡无法判定",
    )
    grade: GradeLevel | None = Field(default=None, description="试题适用学段枚举")
    subject: str | None = Field(default=None, description="学科标识，如 math / physics / chemistry")
    question_type: str | None = Field(default=None, description="题型，如 equation / proof / choice / fill")
    stem_md: str = Field(default="", description="转录后的标准 Markdown + LaTeX 题干")
    has_diagram: bool = Field(default=False, description="题面是否包含配图/表格/几何图形")
    diagram_required: DiagramRequired = Field(
        default="unknown",
        description="解题是否必须依赖原图（yes | no | unknown）",
    )
    boxes: list[list[float]] = Field(
        default_factory=list,
        description="旋转校正后的归一化配图框 [[x1, y1, x2, y2], ...]",
    )
    features: list[str] = Field(
        default_factory=list,
        description="视觉特征标记列表（仅服务端路由/渲染使用，严禁拼入 LLM 2 提示词）",
    )
    uncertain_spans: list[str] = Field(
        default_factory=list,
        description="识别存疑片段列表，供前端高亮引导确认",
    )
    student_work_detected: bool = Field(
        default=False,
        description="图中是否检测到学生手写草稿/作答",
    )
    quality_flags: list[str] = Field(
        default_factory=list,
        description="图像质量标记（如 blurry / cropped / shadow / multi_question）",
    )

    @field_validator("grade", mode="before")
    @classmethod
    def _coerce_grade(cls, value: str | int | None) -> GradeLevel | None:
        return normalize_grade_level(value)

    @field_validator("boxes")
    @classmethod
    def _validate_boxes(cls, boxes: list[list[float]]) -> list[list[float]]:
        cleaned: list[list[float]] = []
        for box in boxes:
            if len(box) != 4:
                continue
            x1, y1, x2, y2 = (float(c) for c in box)
            x1 = max(0.0, min(1.0, x1))
            y1 = max(0.0, min(1.0, y1))
            x2 = max(0.0, min(1.0, x2))
            y2 = max(0.0, min(1.0, y2))
            if x2 > x1 and y2 > y1 and (x2 - x1) * (y2 - y1) >= 0.002:
                cleaned.append([round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)])
        return cleaned
