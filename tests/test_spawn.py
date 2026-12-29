"""Run with python3 -m unittest discover -s tests. No GPU or agent account needed."""

import json
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "skills" / "autoresearch" / "scripts"
TMUX = shutil.which("tmux")
FAKE_SMI = """#!/bin/sh
case "$1" in
    --query-gpu=index,uuid,utilization.gpu)
        for i in 0 1 2 3 4 5 6 7; do echo "$i, GPU-fake$i, 0"; done ;;
    --query-compute-apps=gpu_uuid)
        if test -f "$HOME/busy"; then cat "$HOME/busy"; fi ;;
    *) exit 1 ;;
esac
"""
FAKE_AGENT = """#!/usr/bin/env python3
import json, os, signal, sys
from pathlib import Path
gpu = os.environ["CUDA_VISIBLE_DEVICES"]
assert gpu.startswith("GPU-fake")
gpu = gpu[8:]
record = Path.home() / (gpu + ".json")
tmp = record.with_suffix(".tmp")
tmp.write_text(json.dumps([os.getcwd(), Path(sys.argv[0]).name, sys.argv[1:]]))
tmp.replace(record)
signal.pause()
"""


class SpawnTest(unittest.TestCase):
    def setUp(self):
        # Keep the tmux socket path short, even on macOS. Never use a user's
        # tmux server, credentials, agent executables, or global Git config.
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "test repo"
        self.repo.mkdir()
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        self.env = {
            "HOME": str(self.home),
            "TMUX_TMPDIR": str(self.home),
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "SHELL": "/bin/sh",
            "LANG": "en_US.UTF-8",
            "TERM": "xterm-256color",
        }
        (bin_dir / "python3").symlink_to(sys.executable)
        for agent in ("claude", "codex", "nvidia-smi"):
            exe = bin_dir / agent
            exe.write_text(FAKE_SMI if agent == "nvidia-smi" else FAKE_AGENT)
            exe.chmod(0o755)
        if TMUX:
            (bin_dir / "tmux.real").symlink_to(TMUX)
            wrapper = bin_dir / "tmux"
            wrapper.write_text(
                '#!/bin/sh\nexec "$HOME/bin/tmux.real" -S "$HOME/socket" -f /dev/null "$@"\n'
            )
            wrapper.chmod(0o755)
            self.addCleanup(self.command, "tmux", "kill-server", check=False)

        (self.repo / "program.md").write_text("Fixture only. No training.")
        (self.repo / ".gitignore").write_text(".venv\nworktrees/\nresults/\n")
        (self.repo / ".venv").mkdir()
        self.command("git", "init", "-b", "feature")
        self.command("git", "config", "user.email", "test@example.org")
        self.command("git", "config", "user.name", "Test")
        self.command("git", "add", ".")
        self.command("git", "commit", "-m", "fixture")

    def command(self, *args, check=True):
        result = subprocess.run(
            args,
            env=self.env,
            cwd=self.repo,
            timeout=15,
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        if check:
            self.assertEqual(result.returncode, 0, result.stdout)
        return result

    def spawn(self, *args, reject=False):
        if args[0] == "launch" and not {"--seconds", "--dry-run", "--until-stopped"}.intersection(args):
            args = (*args, "--seconds", "600")
        result = self.command("bash", ROOT / "spawn.sh", "-C", self.repo, *args, check=not reject)
        if reject:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result.stdout

    def test_preflight_leaves_no_state(self):
        plan = self.spawn("launch", "demo", "codex:0", "opus:1", "--dry-run")
        self.assertIn("codex", plan)
        self.assertIn("opus", plan)
        for tag, spec in (
            ("../escape", "opus:1"),
            ("demo", "codex:0"),
            ("demo", "other:1"),
            ("demo", "opus:x"),
            ("demo", "opus"),
        ):
            with self.subTest(tag=tag, spec=spec):
                self.spawn("launch", tag, "codex:0", spec, "--no-watch", reject=True)
        (self.home / "busy").write_text("GPU-fake1\n")
        self.spawn("launch", "demo", "codex:0", "opus:1", "--no-watch", reject=True)
        self.assertFalse((self.repo / "worktrees").exists())
        self.assertEqual(self.command("git", "branch", "--list", "autoresearch/*").stdout, "")
        self.assertEqual(list(self.home.glob("*.json")), [])

    def worker(self, tag, gpu, expected_agent):
        record = self.home / f"{gpu}.json"
        deadline = time.monotonic() + 5
        while not record.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(record.exists(), f"Agent on GPU {gpu} failed to start")
        cwd, agent, args = json.loads(record.read_text())
        path = self.repo / "worktrees" / tag / f"gpu{gpu}"
        self.assertEqual(Path(cwd), path)
        self.assertEqual(agent, expected_agent)
        self.assertIn("program.md", " ".join(args))
        self.assertTrue((path / ".venv").samefile(self.repo / ".venv"))
        branch = self.command("git", "-C", path, "branch", "--show-current").stdout.strip()
        self.assertEqual(branch, f"autoresearch/{tag}-gpu{gpu}")
        self.assertEqual(
            self.command("git", "rev-parse", branch).stdout,
            self.command("git", "rev-parse", "HEAD").stdout,
        )
        return path, args

    @unittest.skipUnless(TMUX, "requires tmux")
    def test_launch_and_selective_stop(self):
        (self.repo / "program.md").write_text("uncommitted main checkout edit")
        self.spawn("launch", "day", "codex:0", "opus:1", "--no-watch")
        clean, _ = self.worker("day", 0, "codex")
        dirty, args = self.worker("day", 1, "claude")
        self.assertIn("opus", args)
        self.assertEqual(self.command("git", "branch", "--show-current").stdout.strip(), "feature")
        self.assertEqual((self.repo / "program.md").read_text(), "uncommitted main checkout edit")
        (dirty / "results.tsv").write_text("keep me")
        self.spawn("launch", "day2", "claude:2", "--no-watch")
        other, _ = self.worker("day2", 2, "claude")
        self.assertIn("autoresearch-day2", self.spawn("status"))
        self.spawn("launch", "day", "codex:3", "--no-watch", reject=True)
        self.command("tmux", "has-session", "-t", "=autoresearch-day")
        self.spawn("stop", "day")
        self.assertFalse(clean.exists())
        self.assertEqual((dirty / "results.tsv").read_text(), "keep me")
        self.command("git", "show-ref", "--verify", "refs/heads/autoresearch/day-gpu0")
        self.spawn("launch", "day", "codex:0", "--no-watch", reject=True)
        # Repeated stop must not prefix-match the unrelated day2 session.
        self.spawn("stop", "day")
        self.command("tmux", "has-session", "-t", "=autoresearch-day2")
        self.assertTrue(other.exists())
        self.spawn("stop", "day2")
        self.assertFalse(other.exists())

    @unittest.skipUnless(TMUX, "requires tmux")
    def test_watch_and_interrupt(self):
        stub = self.home / "bin" / "codex"
        stub.write_text("""#!/usr/bin/env python3
from pathlib import Path
import os, signal
gpu = os.environ["CUDA_VISIBLE_DEVICES"]
assert gpu.startswith("GPU-fake")
gpu = gpu[8:]
if gpu == "1":
    print("Working… (esc to interrupt)")
print("›", flush=True)
Path.home().joinpath("message" + gpu).write_text(input())
signal.pause()
""")
        with subprocess.Popen(
            [
                "bash",
                ROOT / "spawn.sh",
                "launch",
                "watch",
                "codex:0",
                "codex:1",
                "--interval",
                "1",
                "--seconds",
                "600",
            ],
            cwd=self.repo,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        ) as proc:
            try:
                record = self.home / "message0"
                deadline = time.monotonic() + 7
                while not record.exists() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                output, _ = proc.communicate(timeout=4)
                self.assertEqual(proc.returncode, 0, output)
                self.assertTrue(record.exists(), output)
                self.assertIn("Keep going", record.read_text())
                self.assertFalse((self.home / "message1").exists())
                self.command("tmux", "has-session", "-t", "=autoresearch-watch")
            finally:
                if proc.poll() is None:
                    proc.kill()
        self.spawn("stop", "watch")

    @unittest.skipUnless(TMUX, "requires tmux")
    def test_failure_before_agents_rolls_back(self):
        wrapper = self.home / "bin" / "tmux"
        wrapper.write_text(
            wrapper.read_text().replace("exec ", 'test "$1" != split-window || exit 1\nexec ')
        )
        self.spawn("launch", "oops", "codex:0", "haiku:1", "--no-watch", reject=True)
        self.assertFalse(list((self.repo / "worktrees").glob("oops/gpu*")))
        self.assertEqual(self.command("git", "branch", "--list", "autoresearch/*").stdout, "")
        self.assertFalse(list(self.home.glob("*.json")))
        self.assertNotEqual(
            self.command("tmux", "has-session", "-t", "=autoresearch-oops", check=False).returncode, 0
        )

    @unittest.skipUnless(TMUX, "requires tmux")
    def test_ignored_files_and_foreign_session(self):
        self.command("tmux", "new-session", "-d", "-s", "autoresearch-foreign", "sleep", "60")
        self.spawn("stop", "foreign", reject=True)
        self.command("tmux", "has-session", "-t", "=autoresearch-foreign")
        self.spawn("launch", "data", "haiku:2", "--no-watch")
        path, _ = self.worker("data", 2, "claude")
        self.spawn("launch", "another", "codex:2", "--no-watch", reject=True)
        (path / "results").mkdir()
        result = path / "results" / "baseline"
        result.write_text("valuable")
        self.spawn("stop", "data")
        self.assertEqual(result.read_text(), "valuable")

    @unittest.skipUnless(TMUX, "requires tmux")
    def test_renamed_session_preserves_checkout(self):
        self.spawn("launch", "one", "codex:0", "--no-watch")
        path, _ = self.worker("one", 0, "codex")
        self.command("tmux", "rename-session", "-t", "=autoresearch-one", "other")
        self.spawn("stop", "one")
        self.assertTrue(path.is_dir())
        self.spawn("launch", "two", "codex:0", "--no-watch", reject=True)
        self.command("tmux", "rename-session", "-t", "=other", "autoresearch-one")
        self.spawn("stop", "one")
        self.assertFalse(path.exists())

    @unittest.skipUnless(TMUX, "requires tmux")
    def test_checkout_hook_and_agent_failure(self):
        hook = self.repo / ".git" / "hooks" / "post-checkout"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.spawn("launch", "hook", "codex:0", "--no-watch", reject=True)
        self.assertFalse((self.repo / "worktrees/hook/gpu0").exists())
        self.assertEqual(self.command("git", "branch", "--list", "autoresearch/*").stdout, "")
        hook.unlink()
        (self.home / "bin" / "codex").write_text("#!/bin/sh\nexit 42\n")
        output = self.spawn("launch", "exit", "codex:0", "--no-watch", reject=True)
        self.assertIn("exited during startup", output)

    @unittest.skipUnless(TMUX, "requires tmux")
    def test_cache_and_device_mask(self):
        self.env["HF_HOME"] = str(self.home / "stale")
        self.command("tmux", "new-session", "-d", "-s", "old", "sleep", "60")
        self.env["CUDA_VISIBLE_DEVICES"] = "1"
        self.env["HF_HOME"] = str(self.home / "cache")
        self.spawn("launch", "mask", "codex:0", "--no-watch", reject=True)
        agent = self.home / "bin" / "codex"
        agent.write_text(
            agent.read_text().replace(
                "signal.pause()",
                'Path.home().joinpath("cache-env").write_text(os.environ["HF_HOME"])\nsignal.pause()',
            )
        )
        self.spawn("launch", "mask", "codex:1", "--no-watch")
        self.worker("mask", 1, "codex")
        self.assertEqual((self.home / "cache-env").read_text(), self.env["HF_HOME"])
        self.spawn("stop", "mask")

    def test_portable_preview_and_budget(self):
        result = subprocess.run(
            [
                "bash",
                ROOT / "spawn.sh",
                "-C",
                self.repo,
                "launch",
                "preview",
                "codex:0",
                "--focus",
                "0=learning rate",
                "--dry-run",
            ],
            cwd=self.home,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("learning rate", result.stdout)
        self.assertFalse((self.repo / "worktrees").exists())
        for args in ([], ["--seconds", "0"], ["--focus", "1=oops", "--dry-run"]):
            proc = self.command(
                "bash", ROOT / "spawn.sh", "launch", "bad", "codex:0", *args, check=False
            )
            self.assertNotEqual(proc.returncode, 0)
        self.assertFalse((self.repo / "worktrees").exists())

    @unittest.skipUnless(TMUX, "requires tmux")
    def test_timer_and_distinct_focus(self):
        self.command("tmux", "new-session", "-d", "-s", "unrelated", "sleep", "60")
        self.spawn(
            "launch",
            "short",
            "codex:0",
            "opus:1",
            "--seconds",
            "2",
            "--no-watch",
            "--focus",
            "0=optimizer",
            "--focus",
            "1=learning rate",
        )
        path, a = self.worker("short", 0, "codex")
        _, b = self.worker("short", 1, "claude")
        self.assertIn("optimizer", a[-1])
        self.assertNotIn("optimizer", b[-1])
        self.assertIn("learning rate", b[-1])
        (path / "results.tsv").write_text("retained")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self.command("tmux", "has-session", "-t", "=autoresearch-short", check=False).returncode:
                break
            time.sleep(0.1)
        else:
            self.fail("Timer did not stop the session")
        self.command("tmux", "has-session", "-t", "=unrelated")
        self.assertEqual((path / "results.tsv").read_text(), "retained")

    def test_status_without_tmux(self):
        standalone = self.home / "standalone"
        standalone.mkdir()
        for command in ("git", "python3", "dirname"):
            (standalone / command).symlink_to(shutil.which(command))
        env = {**self.env, "PATH": str(standalone)}
        proc = subprocess.run(
            [shutil.which("bash"), ROOT / "spawn.sh", "-C", self.repo, "status"],
            cwd=self.home,
            env=env,
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertIn("session state unknown", proc.stdout)
        self.assertIn("[feature]", proc.stdout)
        self.assertIn("Branches:", proc.stdout)
