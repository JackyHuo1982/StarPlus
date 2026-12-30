import unittest
from question_parts import split,focus,leaves,nodes,classify_task

class Tree(unittest.TestCase):
    def test_nested(self):
        p=split("函数。（1）求切线。（2）若存在极值点。①求范围；②证明唯一。")
        tree=p["sub_questions"]
        self.assertEqual([i["id"] for i in nodes(tree)],["q1","q2","q2_1","q2_2"])
        self.assertEqual([i["id"] for i in leaves(tree)],["q1","q2_1","q2_2"])
        self.assertEqual(focus(p,"q2_2"),"函数。\n（2） 若存在极值点。\n② 证明唯一。")
        self.assertNotIn("极值",focus(p,"q1"))
        self.assertIsNone(focus(p,"q2_3"))

    def test_depth(self):
        p=split("材料。(1)求值。(2)条件甲。①求范围。②证明如下两点。(i)条件乙。(a)求值；(b)证明唯一。(ii)求极限。")
        self.assertEqual([x["id"] for x in leaves(p["sub_questions"])],["q1","q2_1","q2_2_1_1","q2_2_1_2","q2_2_2"])
        self.assertIn("条件乙",focus(p,"q2_2_1_1"))
        self.assertNotIn("条件乙",focus(p,"q2_2_2"))

    def test_reuse(self):
        p=split("材料。(1)甲。①求面积②求长度(2)乙。①多选题，选择符合条件的图形②单选题，选择唯一正确的长度",
                [{"number":"①","images":[0]},{"number":"①","images":[1]}],[{},{}])
        self.assertEqual([q["images"] for q in leaves(p["sub_questions"])],[[0],[],[1],[]])

    def test_nested_flat_hints_are_scoped(self):
        p=split("函数。（1）求切线。（2）若存在极值点。①求范围；②证明唯一。",
                [{"number":"(1)","type":"calc","question_subtype":"函数图像"},
                 {"number":"(2)","type":"mixed","question_subtype":"函数与图像分析"},
                 {"number":"①","type":"计算题","question_subtype":"不等式求解"},
                 {"number":"②","type":"proof","question_subtype":"古诗词鉴赏"}])
        seq=nodes(p["sub_questions"])
        self.assertEqual([x["type"] for x in seq],["计算题","综合题","计算题","证明题"])
        self.assertNotIn("question_subtype",str(seq))
        self.assertEqual(classify_task("answer",p["common_stem"],p["sub_questions"]),"mixed")

    def test_roman_and_legacy_hints(self):
        p=split("材料。（1）比较概率。（2）设硬币均匀。（ⅰ）求熵。（ⅱ）求证上界。",
                [{"number":"(2)","type":"mixed","question_subtype":"概率统计"},
                 {"number":"(i)","type":"calc","images":[0,True,2]},
                 {"number":"(ii)","type":"证明题","question_subtype":"概率统计分析"}],[{}])
        self.assertEqual([x["id"] for x in leaves(p["sub_questions"])],["q1","q2_1","q2_2"])
        parent=p["sub_questions"][1]
        self.assertNotIn("question_subtype",parent)
        self.assertEqual(parent["children"][0]["images"],[0])
        self.assertEqual(parent["children"][1]["type"],"证明题")

    def test_sparse_repeated_labels(self):
        p=split("材料。(1)甲。①求面积②求长度(2)乙。①多选题，选择符合条件的图形②单选题，选择唯一正确的长度",
                [{"number":"（2）","type":"mixed"},{"number":"①","type":"multiple_choice","images":[0]},
                 {"number":"②","type":"单选题"}],[{}])
        self.assertEqual([(q["type"],q["images"]) for q in leaves(p["sub_questions"])],
                         [("计算题",[]),("计算题",[]),("多选题",[0]),("单选题",[])])

    def test_writing_requirements_not_tasks(self):
        text="25. 根据要求作文。有人说，一个人真正的意义在于不断地寻找自我。请写一篇文章，谈谈你对此的认识和思考。要求：（1）自拟题目；（2）不少于800字。"
        self.assertEqual(split(text),{})
        self.assertEqual(classify_task("解答题",text),"writing")

    def test_list(self):
        p=split("材料。(1)求值。(2)下列结论中正确的是①若甲则乙②若丙则丁。")
        self.assertEqual(len(leaves(p["sub_questions"])),2)
        self.assertFalse(split("已知条件①若甲则乙②若乙则丙，求证命题。"))
        self.assertFalse(split("求 f(a)+f(b) 的值"))
