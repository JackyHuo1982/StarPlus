"""五层声明式 Prompt 编译器与单步原地讲解模板编译服务。

严格遵循架构文档第 4.2、5.1–5.5、8.2、13.1 节：
1. 仅基于当前题面编译，严禁混入账号年级、个人画像或前端默认学科。
2. 强制排除 perception.features 与 perception.boxes 不进出站载荷（T03）。
3. 纯文字题且满足 4 项条件时走 text_only；有图/空间引用/存疑/需图题一律走 multimodal 并附“识别草稿”标注。
4. 防提示注入（T12）：题干、追问、参考考点全部放入 user 消息的数据围栏（<untrusted_data>），绝不拼入 system 层。
5. 支持 direct 与 socratic 预留开关，支持数据库已发布 PromptPlugin / StepExplainTemplate 覆盖默认外置插件。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import PromptPlugin, StepExplainTemplate
from app.schemas.perception import PerceptionResult

_PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"

# 第 4.2 节：题干出现以下空间引用语义时，严禁自动降级为纯文本路径
_SPATIAL_REF_PATTERN = re.compile(
    r"(如图|见下图|见上图|见右图|见左图|如图所示|见图|读表|如表|如右图|图示|如下图|下表中|根据下表|根据图|左图所|右图所|阴影部分|根据表格|读图|下图中|右图中|左图中|图中)"
)

_FRONTMATTER_RE = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---\s*\r?\n", re.DOTALL)
_SAFE_PLUGIN_SEGMENT_RE = re.compile(r"^[a-z0-9_]{1,48}$")


def _sanitize_plugin_segment(raw: str | None) -> str:
    """严格白名单清洗 Prompt 插件路径片段，防止目录穿越。"""
    cleaned = (raw or "").strip().lower()
    if not cleaned or not _SAFE_PLUGIN_SEGMENT_RE.match(cleaned):
        return ""
    return cleaned


def _parse_markdown_plugin(path: Path) -> tuple[dict[str, str], str]:
    """解析外置 Markdown 插件文件的 frontmatter 与正文。"""
    if not path.exists():
        return {}, ""
    raw = path.read_text(encoding="utf-8")
    meta: dict[str, str] = {}
    body = raw
    m = _FRONTMATTER_RE.match(raw)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = raw[m.end() :]
    return meta, body.strip()


_LATER_PART = re.compile(r"^\s*(?:[（(](?:[2-9]\d*|[1-9]\d+|II|III|IV|V|VI{1,3}|IX|X|[Ⅱ-Ⅻ]|[二三四五六七八九十])[)）]|[②-⑳]|第(?:[2-9]|[二三四五六七八九十])问)", re.I)


def _partial_context(perception: PerceptionResult) -> bool:
    return perception.student_work_detected and (
        perception.diagram_required == "unknown" or bool(_LATER_PART.match(perception.stem_md))
    )


def decide_modality(
    perception: PerceptionResult,
    *,
    has_image: bool = True,
    allow_text_only: bool = True,
) -> tuple[str, str]:
    """第 4.2 节模态路由决策树。返回 (modality, target_role)。"""
    if not has_image:
        return "text_only", "coach"
    if not allow_text_only:
        return "multimodal", "diagram"

    # 四项条件全部同时满足才允许降级纯文本
    cond1 = (not perception.has_diagram) and (perception.diagram_required == "no")
    cond2 = not bool(_SPATIAL_REF_PATTERN.search(perception.stem_md or ""))
    cond3 = len(perception.uncertain_spans) == 0
    if cond1 and cond2 and cond3 and not perception.boxes and not _partial_context(perception):
        return "text_only", "coach"
    return "multimodal", "diagram"


class PromptCompilerService:
    """五层 Prompt 编译器 + 单步讲解双模板编译器。"""

    def __init__(self, prompts_dir: Path | None = None) -> None:
        self._prompts_dir = prompts_dir or _PROMPTS_DIR

    def _load_file_plugin(self, filename: str, default_key: str) -> tuple[str, str]:
        """从外置文件加载默认插件（含目录穿越防护），返回 (content_md, version_tag)。"""
        root = self._prompts_dir.resolve()
        target = (root / filename).resolve()
        if root not in target.parents:
            return "", ""
        meta, body = _parse_markdown_plugin(target)
        ver = meta.get("version", "1")
        key = meta.get("plugin_key", default_key)
        return body, f"{key}:v{ver}"

    async def _load_active_db_plugins(
        self,
        session: AsyncSession | None,
    ) -> dict[tuple[str, str], tuple[str, str]]:
        """批量读取数据库已发布且激活的 PromptPlugin 覆盖项。"""
        if session is None:
            return {}
        stmt = select(PromptPlugin).where(
            PromptPlugin.status == "published",
            PromptPlugin.is_active.is_(True),
        )
        rows = (await session.execute(stmt)).scalars().all()
        mapping: dict[tuple[str, str], tuple[str, str]] = {}
        for row in rows:
            mapping[(row.layer, row.plugin_key)] = (
                row.content_md.strip(),
                f"{row.plugin_key}:db_v{row.version}",
            )
        return mapping

    def _resolve_plugin(
        self,
        db_map: dict[tuple[str, str], tuple[str, str]],
        layer: str,
        plugin_key: str,
        fallback_filename: str,
    ) -> tuple[str, str]:
        if (layer, plugin_key) in db_map:
            return db_map[(layer, plugin_key)]
        return self._load_file_plugin(fallback_filename, plugin_key)

    async def compile_solve_messages(
        self,
        session: AsyncSession | None,
        *,
        perception: PerceptionResult,
        mode: str = "direct",
        action: str = "solve",
        previous_methods: list[str] | None = None,
        followup_question: str | None = None,
        reference_exam_points: list[dict[str, Any]] | None = None,
        reference_questions: list[dict[str, Any]] | None = None,
        has_image: bool = True,
        allow_text_only: bool = True,
    ) -> tuple[list[dict[str, Any]], str, dict[str, str]]:
        """编译主解题消息列表。

        返回 (messages, modality, prompt_versions)。
        强制排除 perception.features 与 perception.boxes；不可信题干与用户输入一律置于 user 数据围栏。
        """
        db_map = await self._load_active_db_plugins(session)
        modality, _ = decide_modality(
            perception,
            has_image=has_image,
            allow_text_only=allow_text_only,
        )

        system_sections: list[str] = []
        versions: dict[str, str] = {}

        # L1: 基础底座（direct 或 socratic 预留开关）
        l1_key = "socratic" if mode == "socratic" else "base"
        l1_file = "L1_socratic.md" if mode == "socratic" else "L1_base.md"
        l1_body, l1_ver = self._resolve_plugin(db_map, "L1", l1_key, l1_file)
        if l1_body:
            system_sections.append(l1_body)
            versions["L1"] = l1_ver

        # L2: 学段防超纲约束（仅来自当前题面 perception.grade，绝不来自账号）
        grade_key = _sanitize_plugin_segment(perception.grade) or "general"
        l2_file = f"L2_grade_{grade_key}.md"
        l2_body, l2_ver = self._resolve_plugin(db_map, "L2", grade_key, l2_file)
        if l2_body:
            system_sections.append(l2_body)
            versions["L2"] = l2_ver

        # L3: 学科与题型（先查组合键 subject_question_type，再回退学科与题型）
        subject = _sanitize_plugin_segment(perception.subject)
        qtype = _sanitize_plugin_segment(perception.question_type)
        l3_parts: list[str] = []
        l3_vers: list[str] = []

        combo_hit = False
        if subject and qtype:
            combo_key = f"{subject}_{qtype}"
            combo_body, combo_ver = self._resolve_plugin(
                db_map, "L3", combo_key, f"L3_combo_{combo_key}.md"
            )
            if combo_body:
                l3_parts.append(combo_body)
                l3_vers.append(combo_ver)
                combo_hit = True

        if subject:
            subj_body, subj_ver = self._resolve_plugin(
                db_map, "L3", subject, f"L3_subject_{subject}.md"
            )
            if subj_body:
                l3_parts.append(subj_body)
                l3_vers.append(subj_ver)

        if qtype and not combo_hit:
            type_key = f"type_{qtype}"
            type_body, type_ver = self._resolve_plugin(
                db_map, "L3", type_key, f"L3_{type_key}.md"
            )
            if type_body:
                l3_parts.append(type_body)
                l3_vers.append(type_ver)

        if l3_parts:
            system_sections.append("\n\n".join(l3_parts))
            versions["L3"] = "+".join(l3_vers)

        # L4: 模态与防呆指令
        l4_file = "L4_modality_multimodal.md" if modality == "multimodal" else "L4_modality_text_only.md"
        l4_body, l4_ver = self._resolve_plugin(db_map, "L4", modality, l4_file)
        if l4_body:
            system_sections.append(l4_body)
            versions["L4"] = l4_ver

        if modality == "multimodal" and _partial_context(perception):
            extra, version = self._resolve_plugin(
                db_map, "L4", "partial_context", "L4_modality_partial_context.md"
            )
            if extra:
                system_sections.append(extra)
                versions["L4"] = "+".join(filter(None, (versions.get("L4"), version)))

        # L5: 动态上下文（换解法 / 追问 / 可选教材依据模式）
        l5_parts: list[str] = []
        l5_vers: list[str] = []
        if action == "retry_method" or previous_methods:
            b, v = self._resolve_plugin(db_map, "L5", "retry_method", "L5_context_retry_method.md")
            if b:
                l5_parts.append(b)
                l5_vers.append(v)
        if action == "followup" or followup_question:
            b, v = self._resolve_plugin(db_map, "L5", "followup", "L5_context_followup.md")
            if b:
                l5_parts.append(b)
                l5_vers.append(v)
        if reference_exam_points or reference_questions:
            b, v = self._resolve_plugin(
                db_map, "L5", "textbook_grounded", "L5_context_textbook_grounded.md"
            )
            if b:
                l5_parts.append(b)
                l5_vers.append(v)
        if l5_parts:
            system_sections.append("\n\n".join(l5_parts))
            versions["L5"] = "+".join(l5_vers)

        system_content = "\n\n".join(system_sections)

        # 构造不可信数据围栏（user 消息），严禁包含 perception.features 与 perception.boxes
        user_blocks: list[str] = []
        if modality == "multimodal":
            user_blocks.append("【识别草稿，图文冲突以原图为准】")
        user_blocks.append(f"<untrusted_question>\n{perception.stem_md}\n</untrusted_question>")

        if previous_methods:
            methods_text = "\n".join(f"- {m}" for m in previous_methods if m)
            if methods_text:
                user_blocks.append(
                    f"<exclude_methods>\n以下方法已使用，请换用实质不同的新解法：\n{methods_text}\n</exclude_methods>"
                )

        if followup_question:
            user_blocks.append(
                f"<untrusted_followup>\n{followup_question.strip()}\n</untrusted_followup>"
            )

        if reference_exam_points:
            ep_lines = []
            for ep in reference_exam_points[:3]:
                code = ep.get("code", "")
                name = ep.get("name", "")
                tips = "；".join(ep.get("general_tips") or [])
                ep_lines.append(f"- [{code}] {name}" + (f"（策略：{tips}）" if tips else ""))
            if ep_lines:
                user_blocks.append(
                    "<reference_exam_points>\n" + "\n".join(ep_lines) + "\n</reference_exam_points>"
                )

        if reference_questions:
            q_lines = []
            for idx, rq in enumerate(reference_questions[:2], start=1):
                rtype = rq.get("reference_type", "variant_fewshot")
                tag = "exact_match（原题锚定：关键数字完全一致）" if rtype == "exact_match" else "variant_fewshot（变式题参考：数字已变，仅借鉴思路，严禁照抄答案）"
                rq_stem = str(rq.get("stem_md") or "").strip()[:400]
                rq_ans = str(rq.get("answer_md") or "").strip()[:240]
                rq_sol = str(rq.get("solution_md") or "").strip()[:400]
                block = f"[{idx}] 类型：{tag}\n题干：{rq_stem}"
                if rtype == "exact_match" and rq_ans:
                    block += f"\n参考标准答案：{rq_ans}"
                if rq_sol:
                    block += f"\n参考思路：{rq_sol}"
                q_lines.append(block)
            if q_lines:
                user_blocks.append(
                    "<reference_questions>\n" + "\n\n".join(q_lines) + "\n</reference_questions>"
                )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_content},
            {"role": "user", "content": "\n\n".join(user_blocks)},
        ]
        return messages, modality, versions

    async def compile_step_explain_messages(
        self,
        session: AsyncSession | None,
        *,
        stem_md: str,
        step_id: str,
        step_body: str,
        level: str,
        subject: str,
        grade_level: str,
    ) -> tuple[list[dict[str, Any]], str]:
        """编译单步原地讲解消息（deep_breakdown ≤250字 / key_hint ≤150字）。

        返回 (messages, template_version)。
        """
        if level not in ("completely_lost", "slightly_confused"):
            raise ValueError(f"单步讲解仅支持 completely_lost / slightly_confused，收到: {level}")

        system_prompt = ""
        user_template = ""
        template_version = ""

        # 优先读取后台已发布的 StepExplainTemplate
        if session is not None:
            stmt = (
                select(StepExplainTemplate)
                .where(
                    StepExplainTemplate.level == level,
                    StepExplainTemplate.status == "published",
                    StepExplainTemplate.is_active.is_(True),
                )
                .order_by(StepExplainTemplate.updated_at.desc())
                .limit(1)
            )
            tpl = (await session.execute(stmt)).scalar_one_or_none()
            if tpl is not None:
                system_prompt = tpl.system_prompt_md.strip()
                user_template = tpl.user_prompt_template.strip()
                template_version = tpl.template_version

        if not system_prompt:
            filename = (
                "step_explain/deep_breakdown.md"
                if level == "completely_lost"
                else "step_explain/key_hint.md"
            )
            meta, body = _parse_markdown_plugin(self._prompts_dir / filename)
            system_prompt = body
            template_version = meta.get(
                "template_version",
                "deep_breakdown_v1" if level == "completely_lost" else "key_hint_v1",
            )

        # 不可信题干与步骤正文一律置于 user 数据围栏
        if user_template:
            user_content = (
                user_template.replace("{{stem_md}}", stem_md)
                .replace("{{step_id}}", step_id)
                .replace("{{step_body}}", step_body)
                .replace("{{subject}}", subject or "general")
                .replace("{{grade_level}}", grade_level or "general")
            )
        else:
            user_content = (
                f"学科：{subject or 'general'} | 学段：{grade_level or 'general'} | 目标步骤：{step_id}\n"
                f"<untrusted_question>\n{stem_md}\n</untrusted_question>\n\n"
                f"<target_step id=\"{step_id}\">\n{step_body}\n</target_step>\n\n"
                f"请仅针对上述目标步骤（{step_id}）进行讲解。"
            )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]
        return messages, template_version
