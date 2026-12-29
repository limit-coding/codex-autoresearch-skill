---
name: autoresearch
description: Plan, preview, launch, monitor, summarize or stop Karpathy-style autoresearch experiments with one Codex or Claude worker per NVIDIA GPU in Git worktrees and tmux. Use for spawn.sh groups, parallel train.py exploration, results.tsv comparisons, 多卡自主实验、查看实验进度或停止实验组. Skip ordinary coding and unrelated training jobs.
---

# Autoresearch

Use the user's language. Resolve `S` to the absolute **scripts directory beside this SKILL.md**. Use the bundled launcher even if a checkout has an older `spawn.sh`. Set `R` to the absolute target Git root. Prefer an explicitly named project, then the current compatible project. For the default Karpathy project, check `~/autoresearch` if the current directory has no applicable project. Never substitute another project for a named one.

## Choose the action

- **Plan or preview** runs only a dry run. It needs Git, Python 3.10+ and a committed `program.md`. If GPU indices are illustrative, label them as unverified. Never infer a launch from an example, setup question, status request or missing intent.
- **Inspect** with status and, for a known tag, the results reader. Reconcile the host, tmux server, worktrees, recent logs and scheduler before reporting progress or retrying. A living pane may be awaiting authentication or approval. Do not restart a worker just because output stopped.
- **Launch** only when requested. Determine the project, research objective, host or allocation, worker count, allowed devices and stopping condition. Use existing context. If a necessary choice is missing, give a preview and ask only for the missing decision. Use the user's model choices and assign distinct hypotheses with repeated `--focus` options when relevant.
- **Stop** only the requested group on its original host and tmux socket. Check ownership and report any retained worktrees, branches, and surviving jobs. The launcher intentionally leaves files alone when it cannot identify the session. Do not force-remove leftovers.

## Commands

Replace the example tag, slots, budget and topics with the requested values. Use arguments, never interpolate untrusted text into a shell command. Keep secrets out of prompts and logs.

```bash
bash "$S/spawn.sh" -C "$R" launch trial codex:0 opus:1 --seconds 1800 --focus '0=optimizer' --focus '1=learning rate' --dry-run
bash "$S/spawn.sh" -C "$R" status
python3 "$S/results.py" -C "$R" trial
bash "$S/spawn.sh" -C "$R" stop trial
```

For a real launch, replace `--dry-run` with `--no-watch` so the caller returns. When the user wants nudging, omit `--no-watch` and keep the watcher alive in a managed foreground process. It polls every 120 seconds unless overridden with `--interval N`. Ctrl-C ends only the watcher. The launcher accepts `codex`, `claude`, `sonnet`, `opus` and `haiku`. Respect existing CLI permissions. Do not auto-approve prompts.

## Before consuming compute

1. Check applicable project and machine instructions, including AGENTS.md, host storage roots and GPU rules. For remote or scheduled execution read [remote.md](references/remote.md). Verify the assigned device, free memory and existing jobs. Never use a login node for training.
2. Inspect the committed protocol with `git -C "$R" show HEAD:program.md`, the base SHA, worktree status, input data and evaluation code. Workers start at committed HEAD. Flag relevant uncommitted changes. Never silently commit them. A shared `.venv` must already exist. Verify the agent CLIs and dependencies on the execution host.
3. Run the preview first. Check that the scope covers startup, training and evaluation. Set `--seconds N` to the session budget. This timer closes tmux and retains worktrees. It cannot enforce a token cap or stop detached descendants. Use a scheduler or equivalent limit for hard budgets. Use `--until-stopped` only for an explicitly open-ended run consistent with local rules. Do not silently enlarge a budget.
4. Verify status and actual worker activity after launch. Report host, job ID if any, base commit, tag, assignments, timer, attach and stop commands. If startup is uncertain, inspect before retrying.

## Results

Inspect `worktrees/TAG/gpuN/results.tsv` and branch `autoresearch/TAG-gpuN`. The reader reports the lowest positive finite kept `val_bpb` per worker, separating recognizable baseline rows, crashes and invalid records. It cannot authenticate measurements. Verify the candidate commit, logs, dataset, evaluation protocol and budget before comparing groups. Report negative or missing results. Do not merge, reset, rerun or publish results as part of inspection.
