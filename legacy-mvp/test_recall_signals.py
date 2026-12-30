"""Offline checks: no student data, service, external model, or vector writes."""
import unittest
from unittest.mock import patch
import recall_signals as signals
import retrieval
import recall_glossary


class SignalTests(unittest.TestCase):
    def test_nested_function_focus(self):
        shared="已知函数 f(x) 在正半轴存在极值点。"
        self.assertEqual(recall_glossary.glossary(shared+"求参数范围。","数学"),{"极值的条件"})
        self.assertEqual(recall_glossary.glossary(shared+"证明唯一零点。","数学"),{"极值的条件","函数零点"})
        self.assertIn("切线方程",recall_glossary.glossary("求曲线的切线方程。","数学"))

    def test_title_without_footnotes(self):
        point=dict(code="p",name="古诗《送友人》",tip="用典",pitfall="")
        hits=dict(source="lexical",questions=[],points=[],published={"p":point})
        with patch("retrieval.search",return_value=hits):
            self.assertEqual(retrieval.for_solution("送①友人\n[唐]李白","语文",10)[0][0]["code"],"p")
            self.assertFalse(retrieval.for_solution("送别\n[唐]王维","语文",10)[0])
            self.assertFalse(retrieval.for_solution("送别\nA. 与《送友人》相同","语文",10)[0])

    def test_glosses_resolve_only_in_scope_and_never_invent_codes(self):
        p=dict(name="交集",code="P",tip="",pitfall="")
        hits=dict(source="lexical",questions=[],points=[],published={"P":p})
        with patch("retrieval.search",return_value=hits):
            self.assertEqual(retrieval.for_solution("求 A∩B","数学",10)[0][0]["code"],"P")
            for stem,subject,grade in (("求 A∪B","数学",10),("求 A∩B","数学",None),
                                       ("求 A∩B","英语",10)):
                self.assertFalse(retrieval.for_solution(stem,subject,grade)[0])

    def test_distractors(self):
        terms=recall_glossary.glossary
        self.assertIn("一元二次不等式",terms(r"x^2+3x-4<0","数学"))
        self.assertNotIn("一元二次不等式",terms(r"x^2+3x, & x\le 1","数学"))
        self.assertIn("平抛运动的规律",terms("从高处水平抛出","物理"))
        self.assertIn("直线与平面平行的判定",terms(r"求证：$AB // \text{平面} CDE$","数学"))
        self.assertIn("角平分线的性质",terms(r"点 $A$、$B$，$\angle ABC$的平分线","数学"))
        self.assertNotIn("平抛运动的规律",terms("测量水平位移","物理"))
        self.assertFalse(recall_glossary.compatible("古诗《春望》","阅读《登高》","语文"))
        self.assertTrue(recall_glossary.compatible("古诗《春望》","阅读《春望》","语文"))
        self.assertFalse(recall_glossary.compatible("实验：验证机械能守恒定律","滑雪运动","物理"))

    def test_warmup_never_submits_content_or_credentials(self):
        from types import SimpleNamespace
        import httpx
        received=[]
        def handle(req):
            received.append(req)
            return httpx.Response(405,headers={"Set-Cookie":"external=1"})
        cfg=SimpleNamespace(url="https://example.org/v1",key="secret")
        with (httpx.Client(transport=httpx.MockTransport(handle),cookies={"existing":"1"}) as client,
              patch.object(retrieval,"db"),patch.object(retrieval,"_encoder",return_value=("e",cfg)),
              patch.object(retrieval,"_stopping") as shutdown,
              patch.object(retrieval,"_embedding_client",return_value=client)):
            shutdown.is_set.return_value=False
            retrieval.warm_embedding_connection()
            with self.assertRaises(ValueError):
                retrieval._embedding_http(cfg.url,b"{}",{"Authorization":"Bearer test"},2)
        self.assertEqual([q.method for q in received],["HEAD","POST"])
        self.assertFalse(received[0].content)
        self.assertNotIn("authorization",received[0].headers)
        self.assertFalse(any("cookie" in q.headers for q in received))

    def test_math_terms(self):
        for stem, term in (
            (r"求 $A\cap B$", "交集"), (r"求 $A\cup B$", "并集"),
            ("求 A∩B", "交集"), ("求 ∁UA", "补集"),
            (r"f(x)=\left\{\begin{cases}x,x>0\\0,x\le0\end{cases}", "分段函数"),
            (r"f(x)=\begin{cases}x,x>0\\0,x\le0\end{cases}", "分段函数"),
            ("f(−x) = - f(x)", "奇函数"), ("g(-x)=g(x)", "偶函数"),
            (r"b^{2}-4ac", "根的判别式"), ("x²+mx+1=0有两个不相等的实根", "判别式"),
            (r"\frac{a}{\sin A}=\frac{b}{\sin B}", "正弦定理"),
            (r"a^2+b^2-2ab\cos C", "余弦定理"),
            ("△ABC中，a=3,b=5,C=60°", "余弦定理"),
            (r"\triangle ABC中，a=3,b=5,A=30°", "正弦定理"),
        ):
            with self.subTest(stem=stem):
                self.assertIn(term, signals.math_terms(stem))

    def test_no_weak_math_terms(self):
        for stem in ("判断整数的奇偶性", r"求 $\cos A+\sin B$", r"\begin{cases}x+y=3\\x-y=1\end{cases}",
                     "f(-x)=f(x)+1", "△ABC中AB=3,BC=4", "A B C a b c", r"下列正确的是 A. 奇函数 B. 偶函数"):
            with self.subTest(stem=stem):
                self.assertEqual(signals.math_terms(stem), set())

    def test_glosses(self):
        stem=r"$\angle ABO$ 的平分线、$\triangle ABC$、$x^2$"
        query=signals.enrich(stem,"数学")
        self.assertTrue(query.startswith(stem))
        for term in ("角平分线","三角形","平方"):
            self.assertIn(term,query)
        self.assertIn("亚铁离子",signals.enrich(r"\ce{Fe^{2+}}","化学"))
        self.assertEqual(signals.enrich(stem,"语文"),stem)
        self.assertNotIn("角平分线",signals.enrich(r"$\angle ABC$","数学"))

    def test_constrained_votes(self):
        point=dict(subject="物理",school_stage="high_school",code="P",tip="行星的匀速圆周运动",
                   name="万有引力",pitfall="半径")
        qs=[dict(id=str(i),stem=f"行星的轨道{i}",codes=["P","retired"],lexical_score=.31,
                 subject="物理",school_stage="high_school") for i in range(3)]
        hits=dict(source="lexical",questions=qs,points=[],published={"P":point})
        def select(text="卫星绕行星做匀速圆周运动"):
            with patch("retrieval.search",return_value=hits):
                return [p["code"] for p in retrieval.for_solution(text,"物理",10)[0]]
        self.assertEqual(select(),["P"])
        self.assertEqual(select("无关问题"),[])
        for change in (dict(subject="历史"),dict(school_stage="junior_high"),
                       dict(stem="行星的轨道1"),dict(lexical_score=.1),dict(codes=["retired"])):
            with patch.dict(qs[0],change):
                self.assertEqual(select(),[])

    def test_votes_rank_only_published_and_distinct(self):
        pts=[dict(code=code,name=code,tip="",pitfall="",vector_score=.6+i*.02,
                  lexical_score=.15,school_stage="junior_high",subject="数学")
             for i,code in enumerate(("A","B","C","D","unknown"))]
        qs=[dict(id=str(i),stem=f"题目{i}",codes=["A","A"],vector_score=.78,
                 subject="数学",school_stage="junior_high") for i in range(2)]
        hits=dict(source="haystack-pgvector-embedding",questions=qs,points=pts,
                  published={p["code"]:p for p in pts[:4]})
        with patch("retrieval.search",return_value=hits):
            result,_=retrieval.for_solution("问题","数学",7)
        self.assertEqual([p["code"] for p in result],["A","D","C"])
