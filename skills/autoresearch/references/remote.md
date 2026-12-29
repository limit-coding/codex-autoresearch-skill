# Remote execution and Slurm

Use host aliases, permitted mounts, cache roots and scheduler rules from the user's environment. Keep them out of shared skill files. The bundled launcher runs on the target host. The calling agent handles SSH and scheduling.

## Remote host

- Resolve the requested alias from trusted SSH configuration. Use the user's established SSH path and verify host identity. Never copy account credentials, CLI session files, private keys or local shell profiles.
- For a preview or status check, use existing resources without uploading files. For an authorized launch, check the destination first. Use an existing compatible project and skill installation, or stage the bundled scripts in a fresh, user-owned directory on the permitted mount. Verify contents before use. Preserve any existing checkout and local changes. If the project must be transferred, confirm that destination and content fall within the user's request.
- Verify the remote Git root and committed SHA, Python, Git, tmux, authenticated agent CLI, dependencies, dataset, writable caches and free space. Check where the training code really stores data. Some versions use `~/.cache/autoresearch` regardless of `XDG_CACHE_HOME`. Resolve storage conflicts before preparing data.
- On bare metal run `nvidia-smi` first, inspect both memory and compute processes and respect existing device restrictions. Only choose allocated idle GPUs. The launcher rechecks availability and exposes each selected GPU by UUID. This is a point-in-time check, not a reservation. Use a common tmux server for groups sharing a host and user.
- Run the commands in SKILL.md on that host with remote absolute paths. Quote arguments across SSH. Keep the host, checkout, tag, base SHA, tmux socket and log locations in the project record for future queries.

## Slurm

Check `squeue -u "$USER"` and `scontrol show res` from the login node as permitted. Check the relevant job with `scontrol show job JOB_ID`. Use an approved allocation or submit within the user's requested scope using the site's partition, reservation, GPU, CPU, memory, storage and wall-time requirements. Never assign a device from the login shell.

Run the launcher inside an active single-node job step. Use a fresh allocation-local tmux server by setting `TMUX_TMPDIR` to a private short directory within the job's allowed storage, outside any existing tmux client. Set this before the first tmux command and reuse it for status and stop. Keep the allocation alive for the entire run. With `--no-watch`, the submission script must wait for the session or its deadline before exiting.

Inside the step verify the scheduler mask against physical GPU UUIDs. If ordinals are remapped or the mask is ambiguous, resolve it with the site tooling before launching. Never unset or expand the allocation. The launcher expects full GPUs and does not support MIG partitions. Keep the session timer below the allocation's remaining time, including teardown.

For inspection after a disconnect, reconcile queue and accounting records with worker logs. An expired tmux session can leave worktrees and detached processes. Stop only the matching group. Cancel a scheduler job only when it belongs exclusively to the requested run and cancellation is within scope.
