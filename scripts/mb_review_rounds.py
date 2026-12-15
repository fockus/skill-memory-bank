#!/usr/bin/env python3
"""Full-track review rounds on the Stage 7 evidence record (AGR-124, AGR-125).

  prepare --plan P --item N --requirements-file F [--paths-file T]
      Decide what the next review of item N sees. Prints JSON:
      {"status": "reuse", "report": {...}}  the diff and the requirements are unchanged since a
                                            recorded review: reuse its normalized report;
      {"status": "review", "round": 1, ...} the whole diff (round 1, or requirements changed);
      {"status": "review", "round": K, "diff": ..., "earlier": ...}  round K>1: the changes since
                                            round K-1 and the earlier findings with the code they
                                            touch, as markdown for the payload;
      {"status": "off", "reason": ...}      not a git work tree: review as before.
  record --plan P --item N [--reviewer R] < normalized-report.json
      Store the parsed review (mb-work-review-parse.sh output) as `review-<diff digest>.json`.
  dispute --plan P --item N --file F [--line L] --reason "<why>"
      The implementer answers a finding with a reason instead of a fix; the reason travels with the
      finding to the next round, the lead and the judge.

Common: --dir <repo> --mb <bank>. The record is the fast-track record of mb_evidence_review.py
with `track: "full"`: keyed by the same tree digest, the same evidence grammar. Round limits are
the pipeline's (`loop.max_cycles`, the judge ends the loop); only the fast track asks the owner
before a third round. No diff is ever refused or split by size.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mb_evidence_store as store  # noqa: E402

BLOCKING = ("blocker", "major")
CONTEXT_LINES = 3


def _key(args) -> str:
    return f"{Path(args.plan).resolve()}#{args.item}"


def _ctx(args) -> tuple[str, Path, str] | None:
    top = store.repo_top(args.dir)
    if not top:
        return None
    return top, store.store_dir(top), store.tree_digest(top, args.mb)


def _full_records(st: Path, key: str) -> list[dict]:
    found = (store.read_record(p) for p in st.glob("review-*.json"))
    hits = [r for r in found if r and r.get("track") == "full" and r.get("key") == key]
    return sorted(hits, key=lambda r: r.get("at", ""))


def _issue_lines(issues: list[dict]) -> list[str]:
    lines = []
    for n, issue in enumerate(issues, 1):
        where = f"{issue.get('file', '')}:{issue.get('line', 0)}"
        lines.append(f"{n}. [{issue.get('severity')}] {where} — {issue.get('message', '')}")
        if issue.get("evidence"):
            lines.append(f"   evidence: {issue['evidence']}")
        if issue.get("dispute"):
            lines.append(f"   dispute: {issue['dispute']}")
    return lines


def _code_lines(top: str, issues: list[dict]) -> list[str]:
    lines = []
    for issue in issues:
        rel, line = issue.get("file") or "", issue.get("line") or 0
        path = Path(top) / rel
        if not rel or not isinstance(line, int) or line <= 0 or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace").splitlines()
        lo, hi = max(1, line - CONTEXT_LINES), min(len(text), line + CONTEXT_LINES)
        lines += ["", f"### {rel}:{line}", "", "```"]
        lines += [f"{n:>5}  {text[n - 1]}" for n in range(lo, hi + 1)]
        lines.append("```")
    return lines


def _earlier_md(top: str, prev: dict) -> str:
    issues = (prev.get("report") or {}).get("issues") or []
    out = [f"## Earlier findings (round {prev['round']})", ""]
    out += _issue_lines(issues) or ["(none — the previous round found nothing)"]
    out += ["", "## Code the earlier findings touch"]
    out += _code_lines(top, issues) or ["", "(no finding names a line in a file that still exists)"]
    return "\n".join(out)


def _split(record: dict, issues: list[dict]) -> None:
    """The fast-track record fields, derived from the normalized report."""
    record["blocking"] = [i for i in issues if i.get("severity") in BLOCKING]
    record["unconfirmed"] = []
    record["followups"] = [i for i in issues if i.get("severity") not in BLOCKING]
    record["verdict"] = "blocking" if record["blocking"] else "pass"


def cmd_prepare(args) -> dict:
    ctx = _ctx(args)
    if not ctx:
        return {"status": "off", "reason": f"{args.dir} is not a git work tree"}
    top, st, digest = ctx
    key = _key(args)
    req = hashlib.sha256(Path(args.requirements_file).read_bytes()).hexdigest()
    same = store.read_record(st / f"review-{digest}.json")
    if (
        same
        and same.get("track") == "full"
        and same.get("key") == key
        and same.get("requirements") == req
    ):
        return {
            "status": "reuse",
            "round": same["round"],
            "digest": digest,
            "report": same["report"],
        }
    earlier = [
        r for r in _full_records(st, key) if r.get("requirements") == req and r["digest"] != digest
    ]
    prev = earlier[-1] if earlier else None
    result = {"status": "review", "round": prev["round"] + 1 if prev else 1, "digest": digest}
    if prev:
        paths = []
        if args.paths_file and Path(args.paths_file).is_file():
            paths = [p for p in Path(args.paths_file).read_text(encoding="utf-8").splitlines() if p]
        issues = (prev.get("report") or {}).get("issues") or []
        paths = sorted(set(paths) | {i["file"] for i in issues if i.get("file")})
        spec = ["--", *paths] if paths else []
        result["since"] = prev["digest"]
        result["diff"] = store.git(top, "diff", prev["digest"], digest, *spec, check=False)
        result["earlier"] = _earlier_md(top, prev)
    store.write_record(
        st,
        f"pending-review-full-{digest}.json",
        {
            "kind": "pending",
            "track": "full",
            "key": key,
            "digest": digest,
            "requirements": req,
            "round": result["round"],
            "since": result.get("since") or store.head(top),
            "base": store.head(top),
        },
    )
    return result


def cmd_record(args) -> dict:
    ctx = _ctx(args)
    if not ctx:
        raise store.EvidenceError(f"{args.dir} is not a git work tree: no record can be keyed")
    _, st, digest = ctx
    pending_path = st / f"pending-review-full-{digest}.json"
    pending = store.read_record(pending_path)
    if not pending or pending.get("key") != _key(args):
        raise store.EvidenceError(
            "no review payload for this tree and item: the tree changed after "
            "`mb-review.sh --emit-payload`, or it never ran — emit the payload again"
        )
    report = json.loads(sys.stdin.read())
    issues = report.get("issues") or []
    record = {
        "kind": "review",
        "track": "full",
        "key": pending["key"],
        "digest": digest,
        "requirements": pending["requirements"],
        "base": pending["base"],
        "round": pending["round"],
        "since": pending["since"],
        "reviewer": args.reviewer,
        "report": report,
    }
    _split(record, issues)
    store.write_record(st, f"review-{digest}.json", record)
    pending_path.unlink(missing_ok=True)
    return {k: record[k] for k in ("verdict", "round", "reviewer", "digest")}


def cmd_dispute(args) -> dict:
    top = store.repo_top(args.dir)
    if not top:
        raise store.EvidenceError(f"{args.dir} is not a git work tree")
    st = store.store_dir(top)
    records = _full_records(st, _key(args))
    if not records:
        raise store.EvidenceError("no recorded review for this item")
    record = records[-1]
    hits = [
        i
        for i in (record.get("report") or {}).get("issues") or []
        if i.get("file") == args.file and (args.line is None or i.get("line") == args.line)
    ]
    if not hits:
        raise store.EvidenceError(
            f"no finding at {args.file}:{args.line} in round {record['round']}"
        )
    for issue in hits:
        issue["dispute"] = args.reason
    _split(record, record["report"].get("issues") or [])
    body = {k: v for k, v in record.items() if k not in ("tool", "at", "seal")}
    store.write_record(st, f"review-{record['digest']}.json", body)
    return {"disputed": len(hits), "round": record["round"], "reason": args.reason}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="mb_review_rounds.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    commands = {}
    for name, fn in (("prepare", cmd_prepare), ("record", cmd_record), ("dispute", cmd_dispute)):
        p = sub.add_parser(name)
        p.add_argument("--dir", default=".")
        p.add_argument("--mb", default="")
        p.add_argument("--plan", required=True)
        p.add_argument("--item", required=True)
        commands[name] = (p, fn)
    commands["prepare"][0].add_argument("--requirements-file", required=True)
    commands["prepare"][0].add_argument("--paths-file", default="")
    commands["record"][0].add_argument("--reviewer", default="mb-reviewer")
    commands["dispute"][0].add_argument("--file", required=True)
    commands["dispute"][0].add_argument("--line", type=int, default=None)
    commands["dispute"][0].add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(commands[args.cmd][1](args), ensure_ascii=False))
        return 0
    except (store.EvidenceError, OSError, ValueError) as exc:
        sys.stderr.write(f"[review-rounds] {exc}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
