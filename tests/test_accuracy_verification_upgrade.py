"""第一优先级 + 第二优先级准确率防错升级专项测试与对比验证。

覆盖 8 类核心场景：
1. 二元方程组安全 SymPy 代入验算（通过 vs 冲突）
2. 一元一次/一元二次不等式解集精确验算（通过 vs 冲突）
3. 函数导数斜率与切线方程精确验算（通过 vs 冲突）
4. 概率常识边界拦截（超出 [0, 1] 触发 verified_conflict）
5. 几何/物理非负量常识边界拦截（面积/边长为负触发 verified_conflict）
6. 化学方程式原子守恒校验（配平通过 vs 未配平冲突）
7. 公共题库 RAG 原题锚定（exact_match）vs 改数变式题防误锚（variant_fewshot）+ 数据围栏注入
8. 恶意代码注入安全拦截（绝不执行 eval/exec）
"""

from __future__ import annotations

import pytest

from app.haystack_pipes.rag_pipeline import classify_reference_question, extract_key_numbers
from app.haystack_pipes.sandbox_verify import verify_math_solution
from app.schemas.perception import PerceptionResult
from app.services.prompt_compiler import PromptCompilerService


def test_system_of_equations_verification() -> None:
    stem = r"解方程组：$\begin{cases} x + y = 5 \\ 2x - y = 1 \end{cases}$"
    ok_res = verify_math_solution(stem, r"$x = 2, y = 3$")
    assert ok_res["verification_status"] == "verified_pass", ok_res

    cases_ans = verify_math_solution(stem, r"$\begin{cases}x=2\\ y=3\end{cases}$")
    assert cases_ans["verification_status"] == "verified_pass", cases_ans

    bad_res = verify_math_solution(stem, r"$x = 3, y = 2$")
    assert bad_res["verification_status"] == "verified_conflict", bad_res


def test_inequality_verification() -> None:
    # 一元一次不等式
    stem1 = r"解不等式：$2x - 3 > 5$"
    assert verify_math_solution(stem1, r"$x > 4$")["verification_status"] == "verified_pass"
    assert verify_math_solution(stem1, r"$(4, +\infty)$")["verification_status"] == "verified_pass"
    assert verify_math_solution(stem1, r"$x > 2$")["verification_status"] == "verified_conflict"

    # 一元二次不等式
    stem2 = r"解不等式：$x^2 - 5x + 6 \le 0$"
    assert verify_math_solution(stem2, r"$2 \le x \le 3$")["verification_status"] == "verified_pass"
    assert verify_math_solution(stem2, r"$[2, 3]$")["verification_status"] == "verified_pass"
    assert verify_math_solution(stem2, r"$[1, 3]$")["verification_status"] == "verified_conflict"


def test_derivative_and_tangent_line_verification() -> None:
    stem_slope = r"已知函数 $f(x) = x^3 - 3x$，求曲线在 $x = 2$ 处的切线斜率。"
    assert verify_math_solution(stem_slope, r"$9$")["verification_status"] == "verified_pass"
    assert verify_math_solution(stem_slope, r"$6$")["verification_status"] == "verified_conflict"

    stem_line = r"已知函数 $f(x) = x^2 + 1$，求曲线在点 $(1, 2)$ 处的切线方程。"
    assert verify_math_solution(stem_line, r"$y = 2x$")["verification_status"] == "verified_pass"
    assert verify_math_solution(stem_line, r"$y = 2x + 1$")["verification_status"] == "verified_conflict"


def test_sanity_domain_and_chemistry_balance_checks() -> None:
    # 概率越界
    prob_stem = "抛掷两枚均匀骰子，求点数之和大于 9 的概率为多少？"
    prob_bad = verify_math_solution(prob_stem, r"$\frac{5}{4}$", subject="math")
    assert prob_bad["verification_status"] == "verified_conflict", prob_bad

    # 几何面积为负
    area_stem = "已知正方体棱长为 1，求区域 I 的面积最大值。"
    area_bad = verify_math_solution(area_stem, r"$-\frac{3}{4}$", subject="math")
    assert area_bad["verification_status"] == "verified_conflict", area_bad

    # 化学方程式配平 vs 未配平
    chem_ok = verify_math_solution("写出氢气燃烧的化学方程式", r"2H2 + O2 = 2H2O", subject="chemistry")
    assert chem_ok["verification_status"] == "verified_pass", chem_ok

    chem_bad = verify_math_solution("写出铁在氧气中燃烧的化学方程式", r"Fe + O2 = Fe3O4", subject="chemistry")
    assert chem_bad["verification_status"] == "verified_conflict", chem_bad

    # 安全红线：恶意注入拦截
    mal = verify_math_solution("解方程：$__import__('os').system('echo pwn') = 0$", "1")
    assert mal["verification_status"] == "unsupported"


@pytest.mark.asyncio
async def test_rag_exact_match_vs_variant_fewshot_and_prompt_fence() -> None:
    query = "14. 已知正方体棱长为 1，求区域 I 的面积最大值。"
    exact_cand = {
        "stem_md": "已知正方体棱长为 1，求区域 I 的面积最大值。",
        "answer_md": r"$\frac{3}{4}$",
        "solution_md": "建系求截平面交线面积。",
        "score": 0.96,
    }
    variant_cand = {
        "stem_md": "已知正方体棱长为 2，求区域 I 的面积最大值。",
        "answer_md": r"$3$",
        "solution_md": "建系求截平面交线面积。",
        "score": 0.95,
    }
    assert extract_key_numbers(query) == ["1"]
    assert classify_reference_question(query, exact_cand) == "exact_match"
    # 虽然相似度高达 0.95，但棱长由 1 改为 2，必须严格判定为变式题，绝不误锚原题答案！
    assert classify_reference_question(query, variant_cand) == "variant_fewshot"

    compiler = PromptCompilerService()
    perception = PerceptionResult(
        is_question=True,
        subject="math",
        grade="high_school",
        question_type="fill",
        stem_md=query,
        has_diagram=False,
        diagram_required="no",
    )
    messages, _, versions = await compiler.compile_solve_messages(
        None,
        perception=perception,
        reference_questions=[{**variant_cand, "reference_type": "variant_fewshot"}],
        has_image=False,
    )
    system_text = messages[0]["content"]
    user_text = messages[1]["content"]
    assert "textbook_grounded" in versions.get("L5", "")
    assert "逆向代入与边界自检" in system_text
    assert "<reference_questions>" in user_text
    assert "variant_fewshot" in user_text
    # 变式题严禁注入原题参考答案（只注入思路），防止模型照抄错答案
    assert "参考标准答案" not in user_text
