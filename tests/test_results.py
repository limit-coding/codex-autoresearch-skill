"""Exercise the results CLI against disposable worktrees."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/autoresearch/scripts/results.py"
HEADER = "commit\tval_bpb\tmemory_gb\tstatus\tdescription\n"


class ResultsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.run_dir = self.root / "worktrees" / "t-1_A"
        self.run_dir.mkdir(parents=True)

    def cli(self, *args, success=True):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=self.root,
            text=True,
            capture_output=True,
            check=False,
            timeout=5,
        )
        self.assertEqual(proc.returncode, 0 if success else 2, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        return proc.stdout

    def log(self, worker, rows):
        path = self.run_dir / worker / "results.tsv"
        path.parent.mkdir()
        path.write_text(HEADER + rows, encoding="utf-8")
        return path

    def test_only_measured_keeps_compete_within_each_worker(self):
        self.log("gpu10", "aabbccd\t0.2\t1\tkeep\tBaseline (copied)\n")
        path = self.log(
            "gpu2",
            (
                "a1b2c3d\t0.1\t1\tkeep\tcopied upstream baseline\n"
                "b2c3d4e\t0.993201\t2\tkeep\traise LR, reduce depth\n"
                "c3d4e5f\t0.8\t3\tdiscard\ttoo complex\n"
                "d4e5f6g\t0\t0\tcrash\tOOM\n"
                "1abc123\t0.999\t2\tkeep\tsimplify\n"
            ),
        )
        before = path.read_bytes()
        lines = self.cli("-C", str(self.root), "t-1_A").splitlines()
        self.assertEqual(
            lines,
            [
                "gpu2 keep=2 discard=1 crash=1 baseline=1 skipped=0 best_val_bpb=0.993201 commit=b2c3d4e",
                "gpu10 keep=0 discard=0 crash=0 baseline=1 skipped=0 best_val_bpb=- commit=-",
            ],
        )
        self.assertEqual(path.read_bytes(), before)

    def test_invalid_rows_do_not_hide_good_rows(self):
        path = self.log(
            "gpu0",
            "".join(
                f"0123456\t{value}\t1\tkeep\tbad metric\n"
                for value in ("0", "-1", "nan", "inf", "invalid")
            ),
        )
        with path.open("ab") as f:
            f.write(b"bogus\t0.1\t1\tkeep\tbad commit\n")
            f.write(b"0123456\t0.1\tNaN\tkeep\tbad memory\n")
            f.write(b"0123456\t0.1\t1\tother\tbad status\n")
            f.write(b"\xff\nabcdef0\t0.9\t1\tkeep\tvalid\npartial\t")
        output = self.cli("t-1_A")
        self.assertIn("keep=1", output)
        self.assertIn("skipped=10 best_val_bpb=0.9 commit=abcdef0", output)

    def test_missing_and_broken_logs(self):
        (self.run_dir / "gpu0").mkdir()
        self.log("gpu1", "").write_text("wrong header\n", encoding="utf-8")
        self.log("gpu2", "")
        (self.run_dir / "gpu2-copy").mkdir()
        lines = self.cli("t-1_A").splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("missing", lines[0])
        self.assertIn("invalid", lines[1])
        self.assertIn("keep=0", lines[2])

    def test_invalid_tags_and_absent_workers(self):
        for tag in ("", "..", "../x", "/tmp", "x.y", "a" * 65, "missing", "t-1_A"):
            with self.subTest(tag=tag):
                self.cli(tag, success=False)

    def test_symlinks_are_never_used(self):
        outside = self.root / "other"
        outside.mkdir()
        secret = outside / "results.tsv"
        secret.write_text(HEADER + "abcdef0\t1\t1\tkeep\texternal\n", encoding="utf-8")
        (self.run_dir / "gpu0").symlink_to(outside, target_is_directory=True)
        (self.run_dir / "gpu1").mkdir()
        (self.run_dir / "gpu1/results.tsv").symlink_to(secret)
        self.assertEqual(self.cli("t-1_A").count("unsafe"), 2)
        (self.run_dir.parent / "linked").symlink_to(
            self.run_dir, target_is_directory=True
        )
        self.cli("linked", success=False)


if __name__ == "__main__":
    unittest.main()
