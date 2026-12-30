import unittest

from linear_steps import check


class AffineTests(unittest.TestCase):
    def test_mismatch(self):
        for step in (r"计算：$\overrightarrow{MN}\cdot\boldsymbol a=-(2-x)+(s-y)+\frac13=0$，整理得 $s=y-x+\frac23$。",
                     r"$3x-4y=5$ 移项得 $3x=4y-5$",
                     r"$2(x-1)=3$，解得$x=3$",
                     r"$$-x+2t=4$$化简得$$t=2-x/2$$"):
            with self.subTest(step=step):
                self.assertEqual(check([step])["result"],"failed")

    def test_equivalent_or_ambiguous(self):
        for step in (r"$2x-4y=3$，整理得$x=2y+\frac{3}{2}$",
                     r"$x/3=1$解得$x=3$",
                     r"$-(1-x)+(s-y)+\frac12=0$，化简得$s=y-x+\frac12$",
                     r"$x+y=3$，代入条件后解得$x=4$",
                     r"已知$x=1$，$x+y=4$，解得$y=3$",
                     r"$2xy=6$，解得$xy=3$",
                     r"$x=3$，整理得$x^2=9$",
                     r"$x=3$，整理得$x=__import__('sys')$",
                     r"$x=1/0$，整理得$x=5$",
                     r"$x=3$，由题意知$x=8$"):
            self.assertIsNone(check([step]),step)

    def test_completed_substitution(self):
        self.assertIsNotNone(check(["代入得 $x+3t=5$，整理为 $x=3t+5$。"]))
        self.assertIsNone(check(["代入得 $x+3t=5$，整理为 $x=5-3t$。"]))
        self.assertIsNone(check(["代入 $t=1$，由 $x+3t=5$，解得 $x=2$。"]))
