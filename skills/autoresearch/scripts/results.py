#!/usr/bin/env python3
"""Summarize autoresearch worker logs without running code from the repository."""

import argparse
import math
import re
from collections import Counter
from pathlib import Path

HEADER = "commit\tval_bpb\tmemory_gb\tstatus\tdescription"
BASELINE = re.compile(
    r"(?:(?:copied|upstream|reference|known)\s+)*baseline\b", re.IGNORECASE
)


def summarize(path):
    if path.is_symlink() or not path.is_file():
        return "missing or unsafe results.tsv"

    counts = Counter()
    best = None
    with path.open("rb") as log:
        if next(log, b"").rstrip(b"\r\n") != HEADER.encode():
            return "empty or invalid results.tsv header"
        for line in log:
            try:
                fields = line.decode().split("\t")
                commit, value, memory, status, description = map(str.strip, fields)
                status = status.lower()
                if not description or status not in {"keep", "discard", "crash"}:
                    raise ValueError
                if commit.lower() == "baseline" or BASELINE.match(description):
                    counts["baseline"] += 1
                    continue
                score, gb = float(value), float(memory)
                if (
                    not commit
                    or not math.isfinite(gb)
                    or gb < 0
                    or not math.isfinite(score)
                ):
                    raise ValueError
                if status != "crash" and score <= 0:
                    raise ValueError
                if status == "keep" and not re.fullmatch(r"[0-9a-fA-F]{7,64}", commit):
                    raise ValueError
            except ValueError:
                counts["skipped"] += 1
                continue

            counts[status] += 1
            if status == "keep" and (best is None or score < best[0]):
                best = score, commit

    summary = " ".join(
        f"{key}={counts[key]}"
        for key in ("keep", "discard", "crash", "baseline", "skipped")
    )
    score, commit = best if best else ("-", "-")
    return f"{summary} best_val_bpb={score} commit={commit}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-C",
        type=Path,
        default=Path.cwd(),
        metavar="REPO",
        help="repository root (default: current directory)",
    )
    parser.add_argument("tag", metavar="TAG", help="run tag under worktrees/")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", args.tag):
        parser.error(
            "invalid tag (use 1-64 ASCII letters, digits, _ or -, starting with a letter or digit)"
        )

    run = args.C / "worktrees" / args.tag
    if run.parent.is_symlink() or run.is_symlink():
        parser.error("refusing a symlink in the run path")
    try:
        workers = sorted(
            (p for p in run.iterdir() if re.fullmatch(r"gpu(0|[1-9][0-9]*)", p.name)),
            key=lambda p: int(p.name[3:]),
        )
    except OSError as exc:
        parser.error(f"cannot list run directory: {exc.strerror}")
    if not workers:
        parser.error("no gpuN workers found")

    for worker in workers:
        try:
            result = (
                "unsafe worker path"
                if worker.is_symlink()
                else summarize(worker / "results.tsv")
            )
        except OSError as exc:
            result = f"cannot read results.tsv: {exc.strerror}"
        print(f"{worker.name} {result}")


if __name__ == "__main__":
    main()
