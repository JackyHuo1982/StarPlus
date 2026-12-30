"""Synthetic examples only, no backend, user data or network required."""
import unittest

from local_rules import check, inspect_stem


class LocalRules(unittest.TestCase):
    def run_check(self, answer, *steps, stem="", kind="计算题", subject="数学"):
        return {r["scope"]:r["result"] for r in check(stem, subject, kind,
                                                       {"answer":answer, "steps":list(steps)})}

    def test_stem_advisory(self):
        for stem in ["A. 1 C. 2", r"$\sqrt{x$", "", "无法辨认"]:
            reports = inspect_stem(stem, "选择题")
            self.assertTrue(reports)
            self.assertTrue(all(r["result"] == "inconclusive" for r in reports))
        self.assertFalse(inspect_stem("A. -2 B. 3", "选择题"))

    def test_multi_choice(self):
        for subject in ["生物", "英语", "物理", "历史", "地理", "语文", "道德与法治", "数学", "化学"]:
            for choice, result in [("CA", "passed"), ("AD", "failed")]:
                reports = self.run_check(choice, "因此，故选 A、C。", kind="多选题", subject=subject)
                self.assertEqual(reports, {"choice_consistency":result})
        self.assertFalse(self.run_check("A. 选项有歧义。", "故选C。", kind="选择题"))
        self.assertFalse(self.run_check("A", "假如故选C。", kind="选择题"))

    def test_choice_value(self):
        opts = r"A. $-\frac{1}{2}$ B. $\frac12$ C. 0"
        self.assertEqual(self.run_check(r"B，$0.5$。", stem=opts, kind="选择题"), {"choice_value":"passed"})
        self.assertEqual(self.run_check("A", "答案为0.5", stem=opts, kind="选择题"), {"choice_value":"failed"})
        self.assertFalse(self.run_check("A，0.4", stem=opts, kind="选择题"))
        self.assertFalse(self.run_check("A，1", stem="A. 10 cm B. 1 m", kind="选择题"))

    def test_statements(self):
        stem="①甲；②乙；③丙。下列不正确的是"
        steps=["①为真。", "②错误。", "③成立。"]
        for ans, result in [("②", "passed"), ("①③", "failed")]:
            self.assertEqual(self.run_check(ans, *steps, stem=stem), {"statement_consistency":result})
        self.assertEqual(self.run_check("①③", *steps, stem=stem.replace("不正确","正确")),
                         {"statement_consistency":"passed"})
        self.assertEqual(self.run_check("①③", *steps[:1], stem=stem),
                         {"statement_consistency":"inconclusive"})

    def test_final_step(self):
        self.assertEqual(self.run_check("$0.5$", r"答案为 $\frac{1}{2}$。"), {"numeric_consistency":"passed"})
        self.assertEqual(self.run_check("$0.5$", "所以答案为0.6。"), {"numeric_consistency":"failed"})
        self.assertFalse(self.run_check("$0.5$", "第一小问答案为0.6。"))

    def test_dimension(self):
        for ans, result in [(r"加速度为 $10\,\mathrm{m/s^2}$", "passed"), ("速度为2m/s²","failed"),
                            ("3m/s","passed"), ("2km/h","passed"), ("2m/s²","failed"),
                            ("1.2ft/s","unsupported")]:
            self.assertEqual(self.run_check(ans, stem="求物体的速度。", subject="物理"), {"unit_dimension":result})
        self.assertFalse(self.run_check("2m/s", subject="物理", stem="加速度是否恒定？"))
        self.assertFalse(self.run_check("2m/s²", subject="物理", stem="求速度和加速度"))

    def test_atom_balance(self):
        for ans, result in [(r"$\ce{H2 + O2 -> H2O}$", "failed"), ("2H₂ + O₂ → 2H₂O", "passed"),
                            (r"\ce{Ca(OH)2 + 2HCl -> CaCl2 + 2H2O}", "passed"),
                            (r"$2H_{2}+O_2 \rightarrow 2H_2O$", "passed")]:
            self.assertEqual(self.run_check(ans, stem="配平", subject="化学"), {"atom_balance":result})
        self.assertFalse(self.run_check("H2+O2=H2O", stem="写出错误的方程式", subject="化学"))
        self.assertEqual(self.run_check("A + O2 -> B", stem="写出方程式", subject="化学"),
                         {"conservation":"unsupported"})

    def test_embedded_reaction(self):
        self.assertEqual(self.run_check(r"通入$\ce{CO2}$，反应为 $\ce{CaO + CO2 -> CaCO3}$。",subject="化学",stem="写出反应式"),{"atom_balance":"passed"})
        self.assertEqual(self.run_check(r"$\ce{NaHCO3 -> Na+ + HCO3-}$",subject="化学",stem="写出电离方程式"),{"atom_balance":"passed","charge_balance":"passed"})
        self.assertEqual(self.run_check(r"$\ce{Fe3+ + 3OH- -> Fe(OH)3}$",subject="化学",stem="写出反应式"),{"conservation":"unsupported"})

    def test_charge(self):
        for ans, result in [(r"\ce{Ag^+ + Cl^- -> AgCl}", "passed"), (r"Fe^{2+}+3OH^{-} -> Fe(OH)3","failed")]:
            self.assertEqual(self.run_check(ans, subject="化学", stem="写出离子方程式"),
                             {"atom_balance":"passed","charge_balance":result})


if __name__ == "__main__":
    unittest.main()
