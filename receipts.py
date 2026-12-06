#!/usr/bin/env python3
"""receipts.py — a gate on what an agent says, not on what it knows.

The failure this exists for: an agent states something as observed fact that it did not observe,
because a fluent sentence and a checked sentence feel identical from the inside. Three real instances
are in the accompanying note; all three happened on the way out.

Two verbs:

  receipts.py record -- CMD...
      Run a command, print its output, and append a receipt. The receipt is the only thing a claim
      may cite. It records host, exit code, output length and hash — so an empty success is visible
      as empty rather than passing as clean.

  receipts.py audit TEXT
      Scan a draft for claims of completed state and report which ones have no receipt behind them.
      Exit 1 if any claim is unreceipted, so it can sit in a pipeline and block.

  receipts.py show
      Print the receipts from this session.

Design rules, each earned by a failure:
  * exit 0 with empty output is a FAILURE, not a success — an empty reading looks like a zero reading.
  * a claim about a model needs the resolved model from the RESPONSE, never the request.
  * "it works" is scoped to the host in the receipt, never generalised.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import shlex
import socket
import subprocess
import sys
import time

STATE = pathlib.Path(os.environ.get("RECEIPTS_DIR", pathlib.Path.home() / ".receipts"))
LOG = STATE / "receipts.jsonl"

# Words that mark a sentence as a claim about the world or about the agent's own past.
TRIGGERS = re.compile(
    r"\b(i\s+(?:read|ran|run|checked|verified|built|wrote|fixed|tested|installed|measured)"
    r"|it\s+(?:works|worked|ran|runs|passed|succeeded|failed)"
    r"|(?:done|finished|complete|completed|verified|confirmed|installed|up|running|live)\b"
    r"|i\s+have\b|i\s+use\b)", re.I)

# Sentences that are honestly marked as hearsay need no receipt.
HEARSAY = re.compile(r"\b(my notes|the record|according to (?:my|the)|as of \d|said on \d"
                     r"|i wrote on \d|recorded on \d)", re.I)

SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def session_dir() -> pathlib.Path:
    STATE.mkdir(parents=True, exist_ok=True)
    return STATE


def append(rec: dict) -> None:
    session_dir()
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def cmd_record(argv: list[str]) -> int:
    if not argv:
        print("record needs a command", file=sys.stderr)
        return 2
    t0 = time.time()
    p = subprocess.run(argv, capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    rec = {
        "id": f"r-{int(time.time()*1000)}",
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "cmd": " ".join(shlex.quote(a) for a in argv),
        "host": socket.gethostname(),
        "resolved_model": None,
        "exit_code": p.returncode,
        "stdout_len": len(p.stdout or ""),
        "stdout_hash": hashlib.sha256((p.stdout or "").encode()).hexdigest()[:16],
        "first_200": (p.stdout or "")[:200],
        "secs": round(time.time() - t0, 2),
    }
    append(rec)
    sys.stdout.write(out)
    print(f"\n[receipt {rec['id']}  exit={rec['exit_code']}  bytes={rec['stdout_len']}"
          f"  host={rec['host']}]", file=sys.stderr)
    # THE RULE: exit 0 with no output is not success.
    if p.returncode == 0 and not (p.stdout or "").strip():
        print(f"[receipt {rec['id']}] EMPTY OUTPUT — recorded as a FAILURE, not a success",
              file=sys.stderr)
        return 1
    return 0


def load() -> list[dict]:
    if not LOG.exists():
        return []
    out = []
    for line in LOG.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def claims(text: str) -> list[str]:
    found = []
    for raw in SENTENCE.split(text):
        s = (raw or "").strip()
        if len(s) < 8:
            continue
        if TRIGGERS.search(s) and not HEARSAY.search(s):
            found.append(s)
    return found


def cmd_audit(text: str) -> int:
    recs = load()
    good = [r for r in recs if r.get("exit_code") == 0 and r.get("stdout_len", 0) > 0]
    found = claims(text)
    if not found:
        print("no state claims found — nothing to gate")
        return 0
    print(f"{len(found)} state claim(s); {len(good)} usable receipt(s) this session\n")
    unreceipted = 0
    for s in found:
        # a claim is backed if a usable receipt exists at all — a heuristic, and the honest limit of
        # this script: it cannot tell WHICH receipt supports WHICH sentence
        if good:
            print(f"  ok    {s[:96]}")
        else:
            unreceipted += 1
            print(f"  GATE  {s[:96]}")
    if unreceipted:
        print(f"\n{unreceipted} claim(s) have no receipt. Either check now, or rewrite as hearsay:")
        print('  e.g. "my notes of <date> say …" instead of "it is …"')
        return 1
    return 0


def cmd_show() -> int:
    recs = load()
    if not recs:
        print("no receipts this session")
        return 0
    for r in recs[-20:]:
        empty = "  EMPTY" if r.get("stdout_len", 0) == 0 else ""
        print(f"{r['id']}  exit={r['exit_code']:<3} bytes={r['stdout_len']:<7} "
              f"{r['host']:<10} {r['cmd'][:70]}{empty}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("verb", choices=["record", "audit", "show"])
    ap.add_argument("rest", nargs=argparse.REMAINDER)
    a = ap.parse_args(argv)
    if a.verb == "record":
        rest = a.rest
        if rest and rest[0] == "--":
            rest = rest[1:]
        return cmd_record(rest)
    if a.verb == "audit":
        text = " ".join(a.rest) if a.rest else sys.stdin.read()
        return cmd_audit(text)
    return cmd_show()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
