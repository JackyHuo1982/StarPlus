"""No model calls or application data. Exercise bounded worker, prompt routing and stream filters."""
import asyncio
import subprocess
import unittest
from unittest.mock import patch

import math_checks as checks
import tutoring as t


class Tutoring(unittest.TestCase):
    def test_no_defaults_or_practice_action(self):
        b=t.Turn()
        self.assertFalse(b.subject)
        self.assertIsNone(b.grade)
        self.assertEqual(b.action,"solve")

    def test_text_similarity_is_not_an_identity(self):
        b=t.Turn(stem="D",subject="物理",grade=9)
        with patch("catalog.lookup",side_effect=AssertionError),patch("tutoring.db",side_effect=AssertionError):
            self.assertIsNone(t.lookup(b))

    def test_only_initial_original_can_be_reused(self):
        b=t.Turn(stem="D",subject="物理",grade=9,has_diagram=True)
        b._original=b"fingerprint-placeholder"
        with patch("media.published_original") as match:
            match.return_value={"stem":"D"}
            self.assertEqual(t.lookup(b), match.return_value)
            match.assert_called_once_with(b._original,b.subject)
            for intent in ("edit","followup","alternative"):
                b.intent=intent
                self.assertIsNone(t.lookup(b))
            self.assertEqual(match.call_count,1)

    def test_worker(self):
        for stem,candidate,ok in [
            ("3(x-2)=12",None,True),("3(x-2)=12","x=8",False),
            ("计算：3.5÷(1+1)×2","7/2",True),("-3²+2","-7",True),
            ("(x+2)(x-3)=0","x=3,x=-2",True),("x²-4=0","2",False),
            ("x^2=4","2,2",False),("x^2=2","sqrt(2),-sqrt(2)",True),
            ("x^2-x-1=0","1/2+1/2*sqrt(5),1/2-1/2*sqrt(5)",True),
            ("x^2-6x+9=0","3",True),("x²+1=0","无实根",True)
        ]:
            with self.subTest(stem=stem,candidate=candidate):
                self.assertIs(checks.check_sync(stem,candidate),ok)
        self.assertIsNone(checks.check_sync("1/0","1"))

    def test_rejected_grammar(self):
        with patch("math_checks.subprocess.run") as invoke:
            for text in ("2**1000","x^9=0","x/(x-1)=2","(x^2)^2=2","x*x*x=1",
                         "1 2+1","from os import system","9"*200,"x+1=1=1","x=0;print(1)"):
                self.assertFalse(checks.check_sync(text,"2"),text)
            for value in ("eval(1)","1,2,3","1e123456","__import__('sys')","sqrt(-1)","1/0",{},True):
                self.assertFalse(checks.check_sync("x²=4",value),value)
            invoke.assert_not_called()

    def test_worker_timeout(self):
        with patch("math_checks.subprocess.run",side_effect=subprocess.TimeoutExpired("worker",7)) as invoke:
            self.assertIsNone(checks.check_sync("2+3","5"))
            self.assertEqual(invoke.call_args.kwargs["timeout"],7)
            self.assertNotIn("STARPLUS_DATABASE_URL",invoke.call_args.kwargs["env"])
            self.assertNotIn(b"2+3",invoke.call_args.kwargs["input"])
            self.assertIn("-I",invoke.call_args.args[0])
        with patch("math_checks._LIMIT") as semaphore,patch("math_checks.subprocess.run") as run:
            semaphore.acquire.return_value=False
            self.assertIsNone(checks.check_sync("2+3","5"))
            run.assert_not_called()

    def test_haystack_if_installed(self):
        try:
            import verification
        except ModuleNotFoundError as exc:
            if exc.name=="haystack":
                self.skipTest("optional Haystack dependency")
            raise
        self.assertTrue(asyncio.run(verification.check("2x-6=0")))
        self.assertTrue(verification.verify_candidate("2+3","5"))
        self.assertFalse(verification.verify_candidate("2+3","7"))


if __name__=="__main__":
    unittest.main(verbosity=2)
