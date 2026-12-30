import unittest
from dihedral_check import dot_issue


class DihedralTest(unittest.TestCase):
    def test_dot_conflict(self):
        steps=[r"$\overrightarrow{BC}=(0,1,1)$",r"$\overrightarrow{BX}=(0,0,3)$，且$\overrightarrow{BX}\cdot\overrightarrow{BC}=0$。"]
        self.assertEqual(dot_issue(steps)["result"],"failed")
        self.assertIsNone(dot_issue([steps[0],"若"+steps[1]]))

    def test_affine(self):
        from dihedral_check import affine_issue
        self.assertIsNone(affine_issue([r"$v=(1,0,0)+\frac23(3,-1,0)=(3,-\frac23,0)$。"]))
        self.assertEqual(affine_issue([r"$v=(1,0,0)+\frac23(3,-1,0)=(3,-\frac13,0)$。"])["result"],"failed")
        self.assertIsNone(affine_issue([r"$v=3(1,0,0)+2(3,-1,0)=(9,-2,0)$。"]))
