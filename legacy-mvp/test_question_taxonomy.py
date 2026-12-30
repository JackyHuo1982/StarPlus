"""Contract checks for general question formats."""
import unittest

from perception_contract import QUESTION_TYPES, is_choice, key_for, type_key
from question_taxonomy import classify


class TestTaxonomy(unittest.TestCase):
    def test_general_keys_round_trip(self):
        self.assertEqual(len(QUESTION_TYPES), 18)
        for key, title in QUESTION_TYPES.items():
            for value in (key.upper(), title):
                self.assertEqual(type_key(value),key)
                self.assertEqual(key_for(value,QUESTION_TYPES),key)
                self.assertEqual(is_choice(value),key.endswith("choice"))

    def test_choice_aliases(self):
        for name, kind in (("单项选择题","single_choice"),("多项选择","multiple_choice"),
                           ("选择题（不定项）","variable_choice"), ("multiple choice","multiple_choice")):
            self.assertTrue(is_choice(name))
            self.assertEqual(type_key(name),kind)
        for invalid in (None, [], "非选择题","选择一项写作","学生选择题库","计算机实验室"):
            self.assertFalse(is_choice(invalid))
            self.assertIsNone(type_key(invalid))

    def test_choice_count_requires_instruction(self):
        for key in ("multiple_choice","single_choice","variable_choice"):
            self.assertEqual(classify(key,"符合条件的是（ ）\nA. 甲\nB. 乙"),"choice")
        self.assertEqual(classify("choice","下列说法正确的一项是"),"single_choice")
        self.assertEqual(classify("choice","找出相同的一项（ ）"),"single_choice")
        self.assertEqual(classify("choice","不定项选择题"),"variable_choice")

    def test_material_is_not_a_task(self):
        self.assertEqual(classify("简答题","他想写一篇作文，后来老师说：“写一篇议论文。”请简述人物心情。"),"short_answer")
        self.assertEqual(classify("解答题","材料中提到了实验和作文，史料证明当地经济发展。"),"answer")
        self.assertEqual(classify("综合题","（1）简述主旨。（2）写一篇文章。"),"mixed")
        self.assertEqual(classify("函数与图像分析"),"mixed")

    def test_standalone_writing(self):
        for value in ("解答题","mixed","discussion","写作题"):
            self.assertEqual(classify(value,"根据要求作文。\n材料内容。\n请写一篇文章，谈谈你的理解。要求：（1）自拟题目；（2）文体不限。"),"writing")
        self.assertEqual(classify("answer","请写一封邀请信。"),"writing")

    def test_vision_contract(self):
        import models
        import json
        for value in (models.GUARDS["vision"],json.dumps(models.VISION_SCHEMA)):
            self.assertNotIn("question_subtype",value)
        self.assertEqual(set(models.VISION_FIELDS["question_type"]["enum"]),set(QUESTION_TYPES)|{None})
        self.assertEqual(set(models.VISION_FIELDS["sub_questions"]["items"]["properties"]),{"type","number","images"})
