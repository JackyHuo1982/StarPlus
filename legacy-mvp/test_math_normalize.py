import unittest,json
import solution

class Normalize(unittest.TestCase):
    def test_cases(self):
        for raw,expected in [
            ("所以AB=√(3²+2²)=√13。",r"所以$AB=\sqrt{3^{2}+2^{2}}=\sqrt{13}$。"),
            ("3√13/13",r"$\frac{3\sqrt{13}}{13}$"),
            (r"函数 f(x)=x\cos x。",r"函数 $f(x)=x\cos x$。"),
            ("x₁+x₂",r"$x_{1}+x_{2}$"),
            ("AB⊥CD",r"$AB\perp CD$"),
            ("sin∠BAD",r"$\sin\angle BAD$"),
            ("△ABC∽△DEF",r"$\triangle ABC\sim \triangle DEF$"),
            (r"$\sqrt{x}$ 和 \ce{CO2}",r"$\sqrt{x}$ 和 \ce{CO2}"),
            ("H₂O","H₂O"),("2025/7/1","2025/7/1"),
            ("CO₂、Ca²⁺、SO₄²⁻","CO₂、Ca²⁺、SO₄²⁻"),
            (r"\sqrt",r"\sqrt"),(r"\frac{x}",r"\frac{x}"),
            (r"\sqrt 2",r"$\sqrt 2$"),
            ("√(x−1","√(x−1"),
            (r"√(√(x+1)+2)",r"$\sqrt{\sqrt{x+1}+2}$"),
            (r"$x$√2+$y$",r"$x$ $\sqrt{2}+$ $y$"),
            (r"函数 f(x)=x\sin x。",r"函数 $f(x)=x\sin x$。"),
            ("AB=√(3²+2²)=√13；",r"$AB=\sqrt{3^{2}+2^{2}}=\sqrt{13}$；"),
            ("v∥′=tan53°",r"$v_{\parallel}'=\tan 53^{\circ}$"),
            ("+4e^-",r"$+4e^{-}$"),
            (r"即 \frac35。",r"即 $\frac{3}{5}$。"),
            (r"用 \tfrac12",r"用 $\tfrac{1}{2}$"),
            ]:
            self.assertEqual(solution.visible(raw),expected)
            self.assertEqual(solution.visible(expected),expected)

    def test_stream(self):
        step="所以AB=√(3²+2²)=√13。"
        raw=json.dumps(dict(idea="研究",steps=[step],answer="A",pitfalls=["定义"]),ensure_ascii=False)
        frames=[]
        scanner=solution.SolutionStream(frames.append)
        for token in raw: scanner(token)
        self.assertNotIn("reset",str(frames))
        self.assertEqual("".join(p.get('delta','') for p in frames if isinstance(p,dict)),
                         solution.parse_solution(raw)['steps'][0])

    def test_review_keeps_area_contradiction(self):
        step=solution.visible("△XYZ 的面积为 4；也可取底和高，得面积 S=1/2×4×4=8。")
        self.assertTrue(solution.review_issue("求面积","数学","填空题",{"steps":[step],"answer":"8"}))

    def test_json_controls_at_start_and_fenced_code(self):
        self.assertEqual(solution.repair_math("沣头<sup>①</sup>送蒋侯"),"沣头①送蒋侯")
        self.assertEqual(solution.visible("求x<sup>2</sup>。"),"求$x^{2}$。")
        self.assertEqual(solution.repair_math("CO<sub>2</sub>"),"CO₂")
        self.assertEqual(solution.repair_math("<sup>任意文本</sup>"),"<sup>任意文本</sup>")
        raw=r'{"idea":"用分数表示","steps":["\frac{1}{2}"],"answer":"\frac{1}{2}","pitfalls":["注意约分"]}'
        self.assertEqual(solution.parse_solution(raw)['answer'],r"$\frac{1}{2}$")
        code="\x60\x60\x60plot\n"+r"\sqrt{13}"+"\n\x60\x60\x60"
        self.assertEqual(solution.visible(code),code)
        block="\\[\n"+r"\boxed{v=\frac43\sqrt{v_0^2-2g(h_2-h_1)}}"+"\n\\]"
        self.assertEqual(solution.visible(block),block)
