import subprocess
import unittest
from unittest.mock import patch

from math_checks import local_math


class LocalMathTests(unittest.TestCase):
    def test_correct(self):
        for stem,answer in (
            (r"计算 $\sqrt{12}+\frac{1}{2}$",r"$2\sqrt{3}+\frac{1}{2}$"),
            (r"解方程 $\frac{1}{x-1}=2$",r"$x=\frac{3}{2}$"),
            ("解方程 √(x+1)=x-1","x=3"),
            ("解方程 x²=2",r"$x=\pm\sqrt{2}$"),
            ("解不等式 x²≤4",r"$-2\leq x\leq 2$"),
            ("解不等式 x²>4",r"$x<-2$或$x>2$"),
            ("已知f(x)=x²+1，求f(-2)","5"),
            ("求函数f(x)=2x³+1的导数","f'(x)=6x²"),
            ("计算2+5=（ ）A.4 B.5 C.6 D.7","D"),
            ("求数据1、2、3的方差","2/3"),
            ("化简：(x+1)²-x²","2x+1"),
            (r"求函数 $y=\frac{1}{\sqrt{x-2}}$ 的定义域",r"$(2,+\infty)$"),
        ):
            with self.subTest(stem=stem):
                self.assertEqual(local_math(stem,answer)["result"],"passed")

    def test_errors(self):
        for stem,answer in (
            ("x²=4","x=2"),
            ("(x²-1)/(x-1)=2","x=1"),
            ("√(x+1)=x-1","x=3或x=0"),
            ("x²<4","[-2,2]"),
            ("计算2+5=（ ）A.4 B.5 C.6 D.7","A"),
            ("求数据1、2、3的平均数","1"),
            ("求函数y=√(x+1)的定义域","x>-1"),
        ):
            with self.subTest(stem=stem):
                self.assertEqual(local_math(stem,answer)["result"],"failed")

    def test_declines_ambiguous(self):
        with patch("math_checks.subprocess.run") as run:
            for stem,answer in (("令x=1，求x²","2"),("x²=4","约2"),("x²=4","__import__('xx')"),
                                ("x^200=4","3"),("12/2x=1","2"),("5+1",""),("1 2+1","13")):
                self.assertIn(local_math(stem,answer)["result"],("inconclusive","unsupported"))
            run.assert_not_called()
        with patch("math_checks.subprocess.run",side_effect=subprocess.TimeoutExpired("verify",4)):
            self.assertEqual(local_math("1+2","3")["result"],"timeout")
