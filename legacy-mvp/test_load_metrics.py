"""Isolated admin-only monitor and metric rollover checks."""
import unittest
from unittest.mock import patch
from test_solutions import client
import load_metrics as metrics
import model_limits


class MonitorTests(unittest.TestCase):
    def test_access(self):
        for key in ("", "wrong-code"):
            result = client.get("/api/admin/load", headers={"X-Admin": key})
            self.assertEqual(result.status_code, 401)
        result = client.get("/api/admin/load")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.headers["Cache-Control"], "no-store")
        data = result.json()
        self.assertEqual(set(data["models"]),set(metrics._MODELS))
        self.assertTrue(data["queue"]["capacity"] > 0)
        for row in data["models"].values():
            self.assertEqual(set(row), set(metrics._FIELDS))
            self.assertTrue(all(isinstance(x,int) for x in row.values()))

    def test_private(self):
        with patch.object(model_limits,"snapshot",side_effect=RuntimeError("confidential")):
            result = client.get("/api/admin/load")
            self.assertEqual(result.status_code,503)
            self.assertNotIn("confidential",result.text)

    def test_rollover(self):
        with patch.object(metrics,"_buckets",{}),patch("load_metrics.time.time") as clock:
            clock.return_value = 1000
            metrics.record("started",100)
            metrics.record("started",300)
            metrics.record("failed")
            metrics.record("bad_event")
            clock.return_value = 1059
            row = metrics.minute()
            self.assertEqual(row["mean_wait_ms"],200)
            self.assertEqual(row["failed"],1)
            self.assertNotIn("bad_event",row)
            metrics.record("solved")
            clock.return_value = 1060
            row = metrics.minute()
            self.assertEqual(row["solved"],1)
            self.assertEqual(row["failed"],0)
            self.assertIsNone(row["mean_wait_ms"])
