# Autoresearch for Codex

Run a different research idea on each GPU, then review the branches and measurements side by side. This [Codex skill](skills/autoresearch/SKILL.md) packages a standalone Python launcher inspired by [Andrej Karpathy's spawn.sh](https://github.com/karpathy/autoresearch/blob/2a70301/spawn.sh).

[中文使用说明](README.zh-CN.md) · [Remote hosts and Slurm](skills/autoresearch/references/remote.md) · [MIT license](LICENSE)

> $autoresearch Preview a 30-minute run called trial. Assign Codex on GPU 0 to the optimizer and Opus on GPU 1 to the learning rate. Do not start anything.

## Install

Copy just the skill folder into your personal Codex skills directory. If you already have a skill with this name, inspect it before upgrading.

```bash
git clone https://github.com/limit-coding/codex-autoresearch-skill.git
cd codex-autoresearch-skill
dest="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$dest"
test ! -e "$dest/autoresearch" && cp -R skills/autoresearch "$dest/"
```

Open a new Codex session in your research checkout and invoke `$autoresearch`. This repository contains the launcher and skill. Supply your own trusted training project with a committed `program.md`. For a reproducible starting point, the preview below uses the original autoresearch project at the linked revision.

## Try it without a GPU

The preview needs Bash, Git and Python 3.10+ on macOS or Linux. It reads the target commit and checks names without creating branches, starting agents or probing GPUs.

```bash
git clone https://github.com/karpathy/autoresearch.git research-demo
git -C research-demo switch --detach 2a70301
S="${CODEX_HOME:-$HOME/.codex}/skills/autoresearch/scripts"
R="$PWD/research-demo"
bash "$S/spawn.sh" -C "$R" launch trial codex:0 opus:1 \
  --focus '0=optimizer' --focus '1=learning rate' --seconds 1800 --dry-run
```

| Worker | Branch | Working directory |
| --- | --- | --- |
| Codex | `autoresearch/trial-gpu0` | `worktrees/trial/gpu0` |
| Claude Opus | `autoresearch/trial-gpu1` | `worktrees/trial/gpu1` |

All workers start from the same committed HEAD. Each sees one GPU via its UUID and receives a separate assignment. The project controls the training loop and evaluation. The launcher does not synchronize gradients or merge discoveries.

## Run and inspect

A real launch requires allocated idle NVIDIA GPUs, `nvidia-smi`, recent tmux with `run-shell -C -d` and `respawn-pane -e`, authenticated agent CLIs, a prepared project `.venv` and data. The test environment used tmux 3.8a. Read the committed protocol first. The original asks agents to continue indefinitely and records a pre-existing baseline.

On the execution host, replace `--dry-run` in the example with `--no-watch` to start and return immediately. Each session must have a positive `--seconds` timer or an explicit `--until-stopped`. Omitting `--no-watch` keeps a foreground watcher that nudges an unchanged idle prompt after two samples (120 seconds apart by default). Ctrl-C ends only the watcher.

```bash
bash "$S/spawn.sh" -C "$R" status
tmux attach -t autoresearch-trial
# Detach with Ctrl-b d before running the following commands.
python3 "$S/results.py" -C "$R" trial
bash "$S/spawn.sh" -C "$R" stop trial
```

- **Models.** Use `codex`, `claude`, `opus`, `sonnet` or `haiku` followed by a GPU index. Codex uses its configured model unless `CODEX_MODEL` is set. The plain `claude` alias uses `CLAUDE_MODEL` or `sonnet`. Normal CLI permissions apply.
- **Results.** The reader expects the upstream TSV columns `commit`, `val_bpb`, `memory_gb`, `status`, `description`. It reports the lowest positive finite kept score per worker. Mark copied baselines as `baseline (copied)`. Check logs and protocol before comparing scores.
- **Stopping.** Manual stop retains branches and worktrees containing edits or extra files, even ignored ones. Timer expiry closes the tmux session and retains all worktrees. An absent or mismatched session never triggers cleanup. Choose a fresh tag for a new run.
- **Limits.** Worktrees share the repository, environment and OS account. They are not security boundaries. A timer cannot enforce spending caps or terminate detached descendants. The GPU check is a snapshot. Use scheduler limits when required. Remote access and Slurm submissions are handled by the calling agent following the [remote guide](skills/autoresearch/references/remote.md), outside the launcher.

## Development

```bash
python3 -m unittest discover -s tests -v
```

Tests use temporary Git repositories, private tmux sockets, fake agent commands and synthetic GPU responses. No model account or GPU is required. Install tmux to run all integration tests.
