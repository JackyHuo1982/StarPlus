"""Text-only contracts. No external model or production database access."""
import unittest
from test_solutions import client
from media import separate_fragment, incomplete_tail,content_concerns
from question_parts import split, leaves
import models

class Boundaries(unittest.TestCase):
    def test_upper_and_lower_roman(self):
        for a,b in [('ⅰ','ⅱ'),('i','ii'),('Ⅰ','Ⅱ'),('I','II')]:
            tree=split(f'条件。（1）求值。（2）设有以下限制。\n（{a}）计算。\n（{b}）求证。')
            self.assertEqual([q['id'] for q in leaves(tree['sub_questions'])],['q1','q2_1','q2_2'])
    def test_editorial_notes(self):
        self.assertFalse(content_concerns(['疑似文字错误，原文如此转录']))
        self.assertTrue(content_concerns(['模糊字迹疑似文字错误，原文如此转录']))
    def test_independent_prefix(self):
        stem='（4）请结合上文说明。\n7. 阅读材料，回答问题。\n（1）概括。\n（2）分析。'
        self.assertTrue(separate_fragment(stem,['上一题残片'])[0].startswith('7.'))
        self.assertEqual(separate_fragment(stem,['上一题残片','第1问不清'])[0],stem)
        self.assertEqual(separate_fragment(stem,['题干上方第(1)问缺失'])[0],stem)
    def test_missing_scope(self):
        stem='（1）求值。\n（2）选出正确项\nA. 甲\nB. 乙\nC. 结果是'
        self.assertTrue(incomplete_tail(stem,['第 (2) 问选项 C 内容不完整']))
        self.assertFalse(incomplete_tail(stem,['第 (2) 问选项 C 内容不完整','第1问不清']))
    def test_only_general_question_types_are_published(self):
        state=client.get('/api/admin/state').raise_for_status().json()
        self.assertEqual(len(state["question_types"]),18)
        self.assertNotIn("subtype",str(state))
        self.assertIn("rule:math_proof",state["composite_scopes"])
        preview=client.post('/api/admin/rules/preview',json=dict(
            subject="数学",question_type="综合题",school_stage="high_school",
            stem="材料。（1）求值。（2）若满足条件。①求范围。②证明唯一。",
            question_subtype="旧版标签")).raise_for_status().json()
        self.assertIn("q2_2 证明题",preview["prompt"])
        self.assertNotIn("旧版标签",str(preview))
        self.assertNotIn("subtype",str(preview))

    def test_admin_budget(self):
        state=client.get('/api/admin/state').raise_for_status().json()
        self.assertEqual(state['text_solve_default_tokens'],12288)
        for field in [{},{'max_tokens':4096},{'max_tokens':2048}]:
            cfg=dict(name='offline',model='custom',url='https://example.org/v1',**field)
            mid=client.post('/api/admin/models/0',json=cfg).raise_for_status().json()['id']
            row=next(m for m in client.get('/api/admin/state').json()['models'] if m['id']==mid)
            self.assertEqual(row.get('max_tokens'),field.get('max_tokens'))
            self.assertEqual(models.for_solution_role(models.Model(**row),'coach').max_tokens,field.get('max_tokens',12288))

    def test_vector_expansion(self):
        from linear_steps import check
        self.assertIsNone(check([r"$(a-2,b)\cdot(2,3)=0$，即 $2a+3b=4$"]))
        self.assertIsNotNone(check([r"$(a-2,b)\cdot(2,3)=0$，即 $2a-3b=4$"]))
        self.assertIsNone(check([r"$(a-2,b)\cdot(a,3)=0$，即 $2a-3b=4$"]))

    def test_independent_backward_reference(self):
        main='9. 阅读以下内容。\n(1) 解释。\n(2) 评价。'
        prefix='(4) 请比较上述两段文字。\n'
        note=['题干第(4)问提及的“上述两段文字”在图中未显示。']
        self.assertEqual(separate_fragment(prefix+main,note),(main,[]))
        for stem in (main,prefix+main+'上述两段文字',prefix.replace('(4)','(2)')+main):
            self.assertEqual(separate_fragment(stem,note),(stem,note))
        self.assertTrue(incomplete_tail('(1)求值。\n(2)选择。\nA. 甲\nB. 其结果是',['第(2)题选项B末尾文字被截断，无法辨认完整内容']))

    def test_named_vector(self):
        from dihedral_check import dot_issue
        row=r"有 $\overrightarrow{AB}=(1,0,0)$，由 $\boldsymbol u_2\cdot\overrightarrow{AB}=0$ 且 $\boldsymbol u_2=(2,1,0)$。"
        self.assertIsNotNone(dot_issue([row]))
        self.assertIsNone(dot_issue([row.replace('(2,1,0)','(0,1,0)')]))
        self.assertIsNone(dot_issue([row.replace('由 $','由 $0')]))
        self.assertIsNone(dot_issue([row,row.replace('(2,1,0)','(0,1,0)')]))

    def test_scope_and_equivalence(self):
        from linear_steps import check
        self.assertIsNotNone(check([r"$3+s-t=2$，整理为 $t=s-1$。"]))
        self.assertIsNone(check([r"$3+s-t=2$，整理为 $t=s+1$。"]))
        note=['第(4)题“花期”字迹模糊。']
        main='5. 阅读材料。\n(1) 解释。\n(2) 分析。'
        stem='(4) 请描述花期。\n'+main
        self.assertEqual(separate_fragment(stem,note),(main,[]))
        self.assertEqual(separate_fragment(stem+'花期',note)[1],note)

    def test_vector_definition_before_rearrangement(self):
        from linear_steps import check
        self.assertIsNotNone(check([r"有 $\vec{AB}=(t,2)$，由 $2t-s=4$，解得 $s=2t+4$。"]))
        self.assertIsNone(check([r"有 $s=0$，由 $2t-s=4$，解得 $s=2t+4$。"]))
