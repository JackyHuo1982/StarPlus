"""No production install, configured models or network needed."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "windows"
BUNDLE = ROOT / "bundle"
sys.path.insert(0, str(BUNDLE / "launcher"))
import seed_check


class Packaging(unittest.TestCase):
    def test_release(self):
        version = (BUNDLE / "VERSION").read_text().strip()
        self.assertEqual(version, "1.1.0")
        for page in ("admin.html", "index.html"):
            self.assertIn("StarPlus V" + version, (BUNDLE / "app/apps/web" / page).read_text(encoding="utf8"))
        for name in ("mobile.iss", "update13.iss"):
            script = (ROOT / name).read_text(encoding="utf-8-sig")
            self.assertIn('FileOpen("bundle\\VERSION")', script)
            self.assertIn("AppVersion={#ReleaseVersion}", script)
        self.assertFalse((ROOT / "family-overlay/launcher/starplus_launcher.py").exists())

    def test_structured_textbook_locations_match_android(self):
        data = ROOT.parent / "data"
        catalog = json.loads((data / "textbooks.json").read_bytes())
        books = {row[0]:row for row in catalog["books"]}
        self.assertEqual(len(books), len(catalog["books"]))
        nodes = json.loads((data / "extra.json").read_bytes())["nodes"]
        expected = [(k, label) for k, node in nodes.items() for label in node["books"]]
        actual = []
        for k, book_id, chapter, page, method, score in catalog["refs"]:
            self.assertIn(k, nodes)
            self.assertIn(method, {"exact", "contains", "token", "chapter_prefix"})
            self.assertTrue(0 <= score <= 1)
            book = books[book_id]
            fields = (book[7], book[5], book[6], chapter, page)
            if book[8]=="K12-KGraph 章节索引":
                self.assertIsNone(page)
                self.assertEqual((method,score),("exact",1.0))
                self.assertEqual(book[5]==0, book[2]=="high_school")
                grade = "一二三四五六七八九"[book[5]-1]+"年级" if book[5] else ""
                fields = ("K12-KGraph", book[7], grade+("" if book[6]=="全一册" else book[6]), chapter)
            actual.append((k, " ".join(str(x) for x in fields if x)))
        self.assertTrue(actual)
        self.assertCountEqual(expected, actual)

    def test_update_allowlist(self):
        script = (ROOT / "update13.iss").read_text(encoding="utf-8-sig")
        files = script.split("[Files]")[1].split("[Code]")[0]
        self.assertNotIn("*", files)
        for name in ("profile", "seed\\", "runtime", "pgdata", ".env", "admin_code"):
            self.assertNotIn(name, files)
        for line in files.strip().splitlines():
            path = line.split('"')[1].replace("\\", "/")
            self.assertTrue((ROOT / path).is_file(), path)
        self.assertIn("CheckForMutexes", script)
        self.assertIn("1.0.12", script)

    def test_empty_or_mismatched_seed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            seed = root / "seed"
            seed.mkdir()
            with self.assertRaises(RuntimeError):
                seed_check.files(root, root, False)
            dump = seed / "starplus_seed.dump"
            dump.write_bytes(b"original")
            recorded = seed_check.files(root, root, False)
            manifest = seed / "manifest.json"
            manifest.write_text(json.dumps({"files": recorded, "profile_media": {}}))
            self.assertEqual(seed_check.verify_seed(root, root, False), seed_check.digest(manifest))
            dump.write_bytes(b"modified")
            with self.assertRaises(RuntimeError):
                seed_check.verify_seed(root, root, False)

    def test_empty_table_wrong_dimension_and_missing_model(self):
        for invalid in ('"questions"', 'vector_dims', 'role_key'):
            def sql(query):
                if "vector_dims" in query:
                    return "1" if invalid in query else "0"
                return "0" if invalid in query else "1"
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                seed_check.inspect_tables(sql, True)


@unittest.skipUnless(sys.platform == "win32", "Win32 launcher")
class Launcher(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        with patch.dict(os.environ, STARPLUS_DATA_ROOT=tmp.name):
            import starplus_launcher as launch
        self.launch = launch
        self.pg = self.root / "pgdata"
        self.pg.mkdir()
        override = patch.multiple(launch, DATA_ROOT=self.root, PG_DATA_DIR=self.pg,
                                  ENV_FILE=self.root / ".env", LOGS_DIR=self.root / "logs",
                                  RUNTIME_STATE_FILE=self.root / "state.json",
                                  LAUNCHER_LOG=self.root / "log", SEED_DUMP=self.root / "seed.dump",
                                  INSTALL_ROOT=self.root, SEED_MEDIA_DIR=self.root / "media")
        override.start()
        self.addCleanup(override.stop)
        self.service = launch.StarPlusService()

    def test_nonempty_directory_is_preserved(self):
        original = self.pg / "base"
        original.write_bytes(b"preserve")
        with patch.object(self.launch, "run_hidden") as runner, self.assertRaises(RuntimeError):
            self.service._init_and_seed_postgres()
        runner.assert_not_called()
        self.assertEqual(original.read_bytes(), b"preserve")

    def test_port_reuse_and_invalid_pid(self):
        pid = self.pg / "postmaster.pid"
        with patch.object(self.service, "_pg_is_running", return_value=True):
            pid.write_bytes(b"pid\npath\nstarted\n57500\n")
            self.service._start_postgres_process()
            self.assertEqual(self.service.pg_port, 57500)
            pid.write_bytes(b"pid\npath\nstarted\n99999\n")
            with self.assertRaises(RuntimeError):
                self.service._start_postgres_process()

    def test_migration_failure_and_reentrant_stop(self):
        with patch.object(self.launch, "run_hidden", return_value=subprocess.CompletedProcess([], 1)):
            with self.assertRaises(RuntimeError):
                self.service._run_migrations({})
        with self.service._lock:
            self.assertTrue(self.service._lock.acquire(blocking=False))
            self.service._lock.release()
            self.service.stop()

    def test_missing_pair_keeps_home_marker(self):
        (self.root/"HomeEdition.json").write_text("{}")
        marker = self.root / "pg-bootstrap.pending"
        marker.write_text("empty")
        with self.assertRaisesRegex(RuntimeError, "安装文件不完整"):
            self.service._initialize_catalog({})
        self.assertTrue(marker.exists())

    def test_catalog_marker_and_budget(self):
        launcher = self.root / "launcher"
        catalog = launcher / "catalog"
        catalog.mkdir(parents=True)
        marker = self.root / "pg-bootstrap.pending"
        with patch.object(self.launch, "run_hidden") as run:
            self.service._initialize_catalog({})
            run.assert_not_called()
            marker.write_text("empty")
            with self.assertRaisesRegex(RuntimeError, "安装文件不完整"):
                self.service._initialize_catalog({})
            self.assertTrue(marker.exists())
            (launcher / "import_examples.py").touch()
            (catalog / "pv").write_bytes(bytes(262144))
            run.side_effect = [subprocess.TimeoutExpired("import", 902),
                               subprocess.CompletedProcess([], 1),
                               subprocess.CompletedProcess([], 0, stdout="verified")]
            for message in ("超时", "核验失败"):
                with self.assertRaisesRegex(RuntimeError, message):
                    self.service._initialize_catalog({})
                self.assertTrue(marker.exists())
                self.assertEqual(run.call_args.kwargs["timeout"], 902)
            self.service._initialize_catalog({})
            self.assertFalse(marker.exists())
            self.service._initialize_catalog({})
            self.assertEqual(run.call_count, 3)

    def test_plain_clean_and_family_do_not_import_catalog(self):
        marker = self.root / "pg-bootstrap.pending"
        with patch.object(self.launch, "run_hidden") as run:
            for state in ("empty", "family-seed-digest"):
                marker.write_text(state)
                self.service._initialize_catalog({})
                self.assertFalse(marker.exists())
            run.assert_not_called()

    def test_resume_interrupted_restore(self):
        (self.pg / "PG_VERSION").write_text("16")
        pending = self.root / "pg-bootstrap.pending"
        pending.write_text("id")
        self.launch.SEED_DUMP.write_bytes(b"seed")
        commands = []

        def run(args, **kwargs):
            commands.append(args)
            is_restore = "pg_restore.exe" in args[0]
            return subprocess.CompletedProcess(args, int(is_restore), stdout="0")
        with patch.object(seed_check, "verify_seed", return_value="id"), \
             patch.object(self.service, "_start_postgres_process"), \
             patch.object(self.launch, "run_hidden", side_effect=run):
            with self.assertRaises(RuntimeError):
                self.service._init_and_seed_postgres()
        self.assertIn("--single-transaction", commands[-1])
        self.assertIn("--exit-on-error", commands[-1])
        self.assertTrue(pending.exists())


if __name__ == "__main__":
    unittest.main()
