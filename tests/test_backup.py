"""Start im Image: python -m unittest discover tests"""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent.parent
os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["BACKUP_SUITE_DIR"] = str(ROOT / "backup-suite")
sys.path.insert(0, str(ROOT / "printerservice"))

import runner  # noqa: E402
import store  # noqa: E402
import web  # noqa: E402


def job(id="a", base="/mnt/backup/a", **kw):
    return store.Job(**{"id": id, "name": id, "source": f"/mnt/user/{id}/", "destination": f"{base}/ziel",
                        "snapshot_dir": f"{base}/snapshots", **kw})


class Script(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.src, self.dst, self.snap = (self.dir / n for n in ("quelle", "ziel", "snapshots"))
        self.src.mkdir()
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        self.fake("stat", "echo xfs")  # /tmp ist selbst oft tmpfs
        self.fake("curl", "exit 0")

    def fake(self, name, body):
        path = self.bin / name
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)

    def run_job(self, script="backup.sh", **kw):
        store.ensure_initialized()
        store.save_config(store.AppConfig(jobs=[job(
            source=f"{self.src}/", destination=str(self.dst), snapshot_dir=str(self.snap),
            keep_snapshots=1, **kw)]))
        return subprocess.run(
            ["bash", str(ROOT / "backup-suite" / script), "a"], capture_output=True, text=True,
            env={**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}",
                 "BACKUP_CONFIG": str(store.GENERATED_CONFIG)})

    def test_empty_source_keeps_mirror(self):
        (self.src / "leerer_ordner").mkdir()
        self.dst.mkdir()
        (self.dst / "wichtig").write_text("x")
        result = self.run_job()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("enthält keine Dateien", result.stdout)
        self.assertTrue((self.dst / "wichtig").exists())

    def test_remote_refuses_empty_mirror(self):
        self.dst.mkdir()
        self.fake("ssh", "exit 0")
        self.fake("rsync", f"touch {self.dir}/rsync_lief")
        result = self.run_job("backup_remote.sh", remote_enabled=True, remote_destination="/r")
        self.assertEqual(result.returncode, 1)
        self.assertIn("enthält keine Dateien", result.stdout)
        self.assertFalse((self.dir / "rsync_lief").exists())

    def test_unmounted_disk(self):
        (self.src / "f").write_text("x")
        for fs in ("tmpfs", "ramfs", "overlayfs"):
            self.fake("stat", f"echo {fs}")
            result = self.run_job()
            self.assertEqual(result.returncode, 1)
            self.assertIn("nicht eingehängt", result.stdout)
            self.assertFalse(self.dst.exists())

    def test_older_file_is_copied_and_foreign_dirs_survive(self):
        (self.src / "f").write_text("alt")
        os.utime(self.src / "f", (1, 1))
        self.dst.mkdir()
        (self.dst / "f").write_text("neuer")
        for name in ("2020-01-01_00-00-00", "0_fremd"):
            (self.snap / name).mkdir(parents=True)
        result = self.run_job()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.dst / "f").read_text(), "alt")
        names = sorted(p.name for p in self.snap.iterdir())
        self.assertEqual(len(names), 2)  # neuer Snapshot + fremder Ordner
        self.assertIn("0_fremd", names)
        self.assertNotIn("2020-01-01_00-00-00", names)

    def test_rsync_exit_codes(self):
        (self.src / "f").write_text("x")
        stats = "\n".join(f"echo '{k}: 1'" for k in (
            "Number of files", "Number of created files", "Number of deleted files",
            "Number of regular files transferred", "Total file size", "Total transferred file size"))
        self.fake("ssh", "exit 0")
        for code, expected in ((24, 0), (23, 23)):
            self.fake("rsync", f"{stats}\nexit {code}")
            self.assertEqual(self.run_job().returncode, expected)
            remote = self.run_job("backup_remote.sh", remote_enabled=True, remote_destination="/r")
            # Spiegel ist leer, weil rsync nur nachgestellt ist
            self.assertEqual(remote.returncode, 1)
            (self.dst / "f").write_text("x")
            remote = self.run_job("backup_remote.sh", remote_enabled=True, remote_destination="/r")
            self.assertEqual(remote.returncode, expected)
            (self.dst / "f").unlink()

    def test_only_newest_archives_are_uploaded(self):
        # Nachgestelltes ssh führt den Gegenpart von rsync lokal aus
        self.fake("ssh", 'while [[ $1 == -* ]]; do shift 2; done; shift; eval "$*"')
        self.dst.mkdir()
        names = ["ab_1", "ab_2.zip", "ab [3] *.zip", "ab\\\\4.zip"]
        for age, name in enumerate(names):
            path = self.dst / name
            if age == 0:
                path.mkdir()
                (path / "flash.zip").write_text("x")
            else:
                path.write_text("x")
            os.utime(path, (1000 + age, 1000 + age))
        box = self.dir / "box"
        names_in_box = lambda: sorted(p.name for p in box.iterdir())  # noqa: E731
        kw = {"remote_enabled": True, "remote_destination": str(box)}
        for keep, expected in ((0, names), (2, names[2:]), (4, names), (1, names[3:])):
            result = self.run_job("backup_remote.sh", remote_keep=keep, **kw)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(names_in_box(), sorted(expected))
            if keep == 4:
                self.assertTrue((box / "ab_1" / "flash.zip").exists())
        self.assertEqual(len(list(self.dst.iterdir())), 4)  # lokal bleibt alles


class Config(unittest.TestCase):
    def test_snapshot_conflict(self):
        a, ok = job(), job("b", "/mnt/backup/b")
        same = job("b", "/mnt/backup/b", snapshot_dir="/mnt/backup/a/snapshots/")
        inside = job("b", "/mnt/backup/b", snapshot_dir="/mnt/backup/a/ziel/snap")
        self.assertIsNone(store.snapshot_conflict(ok, [a, ok]))
        self.assertIsNotNone(store.snapshot_conflict(same, [a, same]))
        self.assertIsNotNone(store.snapshot_conflict(inside, [a, inside]))

    def test_existing_conflict_loads_and_stops_cleanup(self):
        store.save_config(store.AppConfig(jobs=[job(), job("b")]))
        self.assertEqual(len(store.load_config().jobs), 2)
        self.assertIn("SNAPSHOT_CLEANUP=false", (store.GENERATED_JOBS / "a.conf").read_text())


class Schedule(unittest.TestCase):
    def test_missed(self):
        at = lambda d, h: datetime(2027, 1, d, h, tzinfo=runner.TZ)  # noqa: E731
        last = {"started": at(1, 1).isoformat()}
        self.assertFalse(runner.missed("0 1 * * *", last, at(1, 20)))
        self.assertTrue(runner.missed("0 1 * * *", last, at(2, 8)))
        self.assertFalse(runner.missed("0 1 * * *", None, at(2, 8)))

    def test_describe_cron(self):
        for expr, text in {
            "": "Nur manuell", "0 1 * * *": "Täglich um 01:00", "5 2 * * 0": "Sonntags um 02:05",
            "0 1 */5 * *": "Alle 5 Tage um 01:00", "0 3 1 * *": "Am 1. jedes Monats um 03:00",
            "*/10 * * * *": "Nach eigenem Zeitplan", "0 1 1 * 1": "Nach eigenem Zeitplan",
        }.items():
            self.assertEqual(web._describe_cron(expr), text)

    def test_mbit(self):
        self.assertEqual(web._to_mbit(5000), "41")
        self.assertEqual(web._from_mbit("40"), 4883)
        self.assertEqual(web._from_mbit("2,5"), 305)
        self.assertEqual((web._from_mbit("0"), web._from_mbit(""), web._from_mbit("0.001")), (0, None, 1))
        for kib in (0, 1, 5, 100, 4883, 12207):  # erneutes Speichern ändert die Anzeige nicht
            shown = web._to_mbit(kib)
            self.assertEqual(web._to_mbit(web._from_mbit(shown)), shown)
        for bad in ("-1", "abc", "nan", "inf"):
            self.assertRaises(ValueError, web._from_mbit, bad)

    def test_second_step_only_after_success(self):
        store.ensure_initialized()
        runner.init_db()
        store.save_config(store.AppConfig(jobs=[job("k", remote_enabled=True, remote_destination="/r")]))
        original = runner.SUITE_DIR
        self.addCleanup(setattr, runner, "SUITE_DIR", original)
        for code, modes in ((0, ["remote", "local"]), (1, ["local"])):
            runner.SUITE_DIR = Path(tempfile.mkdtemp())
            for script in runner.SCRIPTS.values():
                (runner.SUITE_DIR / script).write_text(f"exit {code}")
            before = len(runner.list_runs("k"))
            runner.start_run("k", "local", then="remote")
            time.sleep(1)
            runs = runner.list_runs("k")
            self.assertEqual([r["mode"] for r in runs[:len(runs) - before]], modes)


if __name__ == "__main__":
    unittest.main()
