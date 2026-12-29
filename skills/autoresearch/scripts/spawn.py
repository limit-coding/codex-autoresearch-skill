"""Launch one interactive research agent per GPU in a shared tmux session."""

import argparse
import fcntl
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path.cwd()
TREES = ROOT / "worktrees"
PROMPT = (
    "Read program.md and follow its experiment protocol within this assignment. "
    "You are a worker in an existing worktree. Stay on this branch and assigned device. "
    "Do not delegate, launch other agents, change GPU visibility, or detach jobs. "
    "Respect user and scheduler limits even if the protocol requests a perpetual loop."
)
NUDGE = "Keep going only within the assigned scope and remaining budget. Stop at the agreed limit."
AGENTS = ("codex", "claude", "sonnet", "opus", "haiku")


def run(*args, check=True):
    proc = subprocess.run(args, cwd=ROOT, text=True, capture_output=True, check=False)
    if check and proc.returncode:
        raise RuntimeError(proc.stderr.strip() or f"{args[0]} failed ({proc.returncode})")
    return proc.stdout.rstrip("\n")


def git(*args):
    return run("git", *args)


def tmux(*args):
    return run("tmux", *args)


@dataclass(frozen=True)
class Worker:
    tag: str
    agent: str
    gpu: str
    focus: str = ""

    @property
    def path(self):
        return TREES / self.tag / f"gpu{self.gpu}"

    @property
    def branch(self):
        return f"autoresearch/{self.tag}-gpu{self.gpu}"

    def command(self):
        prompt = PROMPT + (f" Assignment: {self.focus}" if self.focus else "")
        if self.agent == "codex":
            model = os.environ.get("CODEX_MODEL")
            return ["codex", *(["--model", model] if model else []), prompt]
        model = os.environ.get("CLAUDE_MODEL", "sonnet") if self.agent == "claude" else self.agent
        return ["claude", "--model", model, prompt]


def workers(tag, specs, assignments):
    focus = {}
    for item in assignments:
        gpu, _, topic = item.partition("=")
        if not topic.strip() or gpu in focus:
            raise ValueError("Use one --focus GPU=TOPIC per assigned device")
        focus[gpu] = topic.strip()
    result = []
    seen = set()
    for spec in specs:
        agent, _, gpu = spec.partition(":")
        if agent not in AGENTS or not re.fullmatch(r"0|[1-9][0-9]*", gpu):
            raise ValueError(f"Invalid worker {spec!r}. Use {'/'.join(AGENTS)}:GPU_INDEX")
        if gpu in seen:
            raise ValueError(f"Duplicate GPU {gpu}")
        seen.add(gpu)
        result.append(Worker(tag, agent, gpu, focus.pop(gpu, "")))
    if focus:
        raise ValueError("Focus given for an unassigned GPU")
    return result


def sessions():
    fmt = "#{session_name}\t#{session_id}\t#{@ar_root}\t#{@ar_gpus}\t#{@ar_name}"
    rows = run("tmux", "list-sessions", "-F", fmt, check=False)
    result = {}
    for line in rows.splitlines():
        name, sid, root, gpus, original = line.split("\t", 4)
        if original or name.startswith("autoresearch-"):
            result[name] = (sid, root, gpus.split(","), original)
    return result


def check_devices(group):
    if not shutil.which("nvidia-smi"):
        raise RuntimeError("Real launches require an NVIDIA host. Use --dry-run to preview.")
    flags = "--format=csv,noheader,nounits"
    rows = run("nvidia-smi", "--query-gpu=index,uuid,utilization.gpu", flags)
    devices = {}
    for row in rows.splitlines():
        index, uuid, utilization = map(str.strip, row.split(","))
        devices[index] = (uuid, utilization)
    busy = run("nvidia-smi", "--query-compute-apps=gpu_uuid", flags).splitlines()
    allowed = os.environ.get("CUDA_VISIBLE_DEVICES")
    selected = {}
    for w in group:
        if w.gpu not in devices:
            raise RuntimeError(f"GPU {w.gpu} not found")
        uuid, utilization = devices[w.gpu]
        if allowed is not None and not {w.gpu, uuid}.intersection(allowed.split(",")):
            raise RuntimeError(f"GPU {w.gpu} outside CUDA_VISIBLE_DEVICES")
        if uuid in busy or utilization != "0":
            raise RuntimeError(f"GPU {w.gpu} busy or utilization unknown")
        selected[w.gpu] = uuid
    return selected


def remove_clean(w):
    """Only remove the expected checkout, with no user files (even ignored ones)."""
    path = w.path
    if path.resolve() != path or not (path / ".git").is_file():
        return False
    if git("-C", path, "branch", "--show-current") != w.branch:
        return False
    link = path / ".venv"
    own_link = link.is_symlink() and link.readlink() == ROOT / ".venv"
    others = git("-C", path, "ls-files", "--others", "-z").split("\0")
    if any(p and not (own_link and p == ".venv") for p in others):
        return False
    if git("-C", path, "status", "--porcelain", "--untracked-files=no"):
        return False
    if own_link:
        link.unlink()
    try:
        git("worktree", "remove", path)
    except RuntimeError:
        if own_link and path.is_dir() and not os.path.lexists(link):
            link.symlink_to(ROOT / ".venv")
        raise
    return True


def live_panes(name):
    rows = run(
        "tmux",
        "list-panes",
        "-t",
        f"={name}:workers",
        "-F",
        "#{pane_id}\t#{pane_pid}\t#{pane_dead}",
        check=False,
    )
    return {
        pane: pid
        for pane, pid, dead in (row.split("\t") for row in rows.splitlines())
        if dead == "0" and pid
    }


def start(name, group, base, devices, seconds):
    created, panes = [], {}
    sid = None
    launched = False
    try:
        for w in group:
            # A failing post-checkout hook may leave a complete, registered tree.
            created.append(w)
            git("worktree", "add", "-q", "-b", w.branch, w.path, base)
            (w.path / ".venv").symlink_to(ROOT / ".venv")
        # Reserve every pane before starting any agent. IDs survive layout changes.
        sid, first = tmux(
            "new-session",
            "-dP",
            "-F",
            "#{session_id} #{pane_id}",
            "-s",
            name,
            "-n",
            "workers",
            "-x",
            "200",
            "-y",
            "60",
            "-c",
            group[0].path,
            "sleep",
            "3600",
        ).split()
        tmux("set-option", "-t", sid, "@ar_name", name)
        tmux("set-option", "-t", sid, "@ar_root", str(ROOT))
        tmux("set-option", "-t", sid, "@ar_gpus", ",".join(w.gpu for w in group))
        tmux("set-option", "-w", "-t", first, "remain-on-exit", "on")
        panes[first] = group[0]
        for w in group[1:]:
            pane = tmux(
                "split-window", "-dP", "-F", "#{pane_id}", "-t", first, "-c", w.path, "sleep", "3600"
            )
            panes[pane] = w
            tmux("select-layout", "-t", first, "tiled")
        if seconds:
            # Execute inside this server. Session IDs cannot be reused during its lifetime.
            tmux("run-shell", "-b", "-d", str(seconds), "-C", f"kill-session -t '{sid}'")
        # A long-lived tmux server may have inherited different cache locations.
        env = []
        for key in (
            "PATH",
            "TMPDIR",
            "UV_CACHE_DIR",
            "PIP_CACHE_DIR",
            "HF_HOME",
            "TORCH_HOME",
            "WARP_CACHE_PATH",
            "XDG_CACHE_HOME",
            "CUDA_CACHE_PATH",
            "TRITON_CACHE_DIR",
            "TORCHINDUCTOR_CACHE_DIR",
            "LD_LIBRARY_PATH",
        ):
            if key in os.environ:
                env.extend(("-e", f"{key}={os.environ[key]}"))
        for pane, w in panes.items():
            cmd, *args = w.command()
            tmux(
                "respawn-pane",
                "-k",
                "-t",
                pane,
                "-c",
                w.path,
                *env,
                "-e",
                f"CUDA_VISIBLE_DEVICES={devices[w.gpu]}",
                shutil.which(cmd),
                *args,
            )
            launched = True
        time.sleep(0.3)  # Catch immediate exec failures, e.g. an unsupported CLI flag.
        live = live_panes(name)
        for pane, w in panes.items():
            if pane not in live:
                raise RuntimeError(f"{w.agent}:{w.gpu} exited during startup. Check CLI setup.")
        return {p: (w, live[p]) for p, w in panes.items()}
    except (Exception, KeyboardInterrupt):
        if sid:
            run("tmux", "kill-session", "-t", sid, check=False)
        for w in reversed(created):
            try:
                if remove_clean(w) and not launched:
                    # Compare-and-delete only branches still pointing at the initial commit.
                    git("update-ref", "-d", f"refs/heads/{w.branch}", base)
            except RuntimeError as error:
                print(f"Cleanup skipped for {w.path}: {error}", file=sys.stderr)
        raise


def launch(args, name):
    group = workers(args.tag, args.specs, args.focus)
    base = git("rev-parse", "--verify", "HEAD")
    git("cat-file", "-e", f"{base}:program.md")
    print(f"{name}  base={base[:12]} (committed HEAD only)")
    active = sessions() if shutil.which("tmux") else {}
    if name in active:
        raise ValueError(f"Session {name} already exists")
    branches = set(git("branch", "--format=%(refname:short)", "--list", "autoresearch/*").splitlines())
    for w in group:
        if w.path.parent.resolve() != w.path.parent or os.path.lexists(w.path) or w.branch in branches:
            raise ValueError(f"Existing branch, worktree or unsafe path: {w.branch} / {w.path}")
        for session, (_, _, gpus, _) in active.items():
            if w.gpu in gpus:
                raise ValueError(f"GPU {w.gpu} already assigned to {session}")
        print(f"  {w.branch}  {w.path}\n    GPU {w.gpu} (by UUID)  {shlex.join(w.command())}")
    if args.seconds:
        print(f"Session timer: {args.seconds}s (worktrees retained on expiry)")
    if args.dry_run:
        print("Dry run only. Hardware and dependencies have not been checked.")
        return {}
    if not args.seconds and not args.until_stopped:
        raise ValueError("Set --seconds N for a session timer or explicitly use --until-stopped")
    for cmd in {"tmux", *(w.command()[0] for w in group)}:
        if not shutil.which(cmd):
            raise RuntimeError(f"Missing executable: {cmd}")
    devices = check_devices(group)
    if not (ROOT / ".venv").is_dir():
        raise RuntimeError("Missing .venv. Run uv sync in the repository first.")
    panes = start(name, group, base, devices, args.seconds)
    print(f"Attach: tmux attach -t {name}   Detach: Ctrl-b d   Zoom: Ctrl-b z", flush=True)
    return panes


def idle(screen):
    # Limit the match to the prompt area, not an old prompt in scrollback.
    tail = screen.rstrip().splitlines()[-5:]
    return any(line.strip() in ("❯", "›") for line in tail) and not any(
        re.search(r"esc to (interrupt|cancel)|working…|thinking…", line, re.IGNORECASE) for line in tail
    )


def watch(name, panes, interval):
    previous = {}
    print(f"Watching every {interval}s. Ctrl-C stops only the watcher.", flush=True)
    try:
        while True:
            time.sleep(interval)
            live = live_panes(name)
            # A pane can be respawned as a shell, or its ID reused by a new server.
            current = {p: w for p, (w, pid) in panes.items() if live.get(p) == pid}
            if not current:
                return
            for pane, w in current.items():
                screen = run("tmux", "capture-pane", "-pt", pane, check=False)
                if previous.get(pane) == screen and idle(screen):
                    tmux("send-keys", "-t", pane, "-l", NUDGE)
                    tmux("send-keys", "-t", pane, "Enter")
                    print(f"Nudged {w.agent}:{w.gpu} ({pane})", flush=True)
                    previous.pop(pane)
                else:
                    previous[pane] = screen
    except KeyboardInterrupt:
        print("Watcher stopped. Workers left running.")


def stop(tag, name):
    active = sessions()
    if name not in active:
        print(f"No session {name} on this tmux server. Worktrees left untouched.")
        return
    sid, owner, gpus, original = active[name]
    if owner != str(ROOT) or original != name or not all(g.isdigit() for g in gpus):
        raise ValueError(f"Session {name} does not belong to this repository and tag")
    tmux("kill-session", "-t", sid)
    print(f"Stopped {name}")
    for gpu in gpus:
        w = Worker(tag, "", gpu)
        print("Removed" if remove_clean(w) else "Preserved", w.path)
    print(f"Branches kept: git branch --list 'autoresearch/{tag}-gpu*'")


def main():
    global ROOT, TREES
    parser = argparse.ArgumentParser(prog="spawn.sh", description=__doc__)
    parser.add_argument("-C", "--repo", type=Path, default=Path.cwd(), help="target Git checkout")
    cmds = parser.add_subparsers(dest="command", required=True)
    start_cmd = cmds.add_parser("launch")
    start_cmd.add_argument("tag")
    start_cmd.add_argument("specs", nargs="+", metavar="agent:gpu")
    start_cmd.add_argument(
        "--focus",
        action="append",
        default=[],
        metavar="GPU=TOPIC",
        help="per-device instructions, repeat for more workers",
    )
    budget = start_cmd.add_mutually_exclusive_group()
    budget.add_argument("--seconds", type=int, help="terminate this tmux session after N seconds")
    budget.add_argument(
        "--until-stopped", action="store_true", help="explicitly opt out of a session timer"
    )
    start_cmd.add_argument("--dry-run", action="store_true", help="preview without making changes")
    start_cmd.add_argument("--no-watch", action="store_true", help="return after starting the agents")
    start_cmd.add_argument(
        "--interval", type=int, default=120, help="watcher polling interval in seconds"
    )
    cmds.add_parser("stop").add_argument("tag")
    cmds.add_parser("status")
    args = parser.parse_args()
    ROOT = Path(git("-C", args.repo.resolve(), "rev-parse", "--show-toplevel")).resolve()
    TREES = ROOT / "worktrees"
    if args.command == "status":
        print("Sessions:")
        if not shutil.which("tmux"):
            print("  tmux unavailable, session state unknown")
            active = {}
        else:
            active = sessions()
            if not active:
                print("  (none on the current tmux server)")
        for name, (sid, owner, gpus, _) in active.items():
            print(f"  {name}  GPUs={','.join(gpus)}  {owner}")
            print(
                run(
                    "tmux",
                    "list-panes",
                    "-s",
                    "-t",
                    sid,
                    "-F",
                    "    #{pane_id} #{?pane_dead,exited (#{pane_dead_status}),running} #{pane_current_path}",
                    check=False,
                )
            )
        print("Worktrees:")
        print(git("worktree", "list"))
        print("Branches:")
        print(git("branch", "--list", "autoresearch/*") or "  (none)")
        return
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", args.tag):
        parser.error(
            "Use a tag of 1–64 letters, digits, dashes or underscores, starting with a letter or digit."
        )
    name = "autoresearch-" + args.tag
    if args.command == "launch":
        if args.seconds is not None and args.seconds < 1:
            parser.error("--seconds must be positive")
        if args.interval < 1:
            parser.error("--interval must be positive")
        if args.dry_run:
            launch(args, name)
            return
    with (ROOT / git("rev-parse", "--git-path", "spawn.lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.command == "stop":
            stop(args.tag, name)
            return
        panes = launch(args, name)
    if not args.no_watch:
        watch(name, panes, args.interval)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError) as error:
        sys.exit(f"ERROR: {error}")
