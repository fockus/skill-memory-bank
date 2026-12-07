#!/usr/bin/env python3
"""Judge verdict bound to a track's diff: `mb-team.sh verdict`, checked by `team commit`.

Usage (through mb-team.sh, which adds --mb <bank>):
  mb_team_verdict.py verdict --tracks A[,B] --begin | --decision GO|GO_WITH_BACKLOG|NO_GO [--paths a,b]
                     [--evidence OUT] | --check DECISION [--topic T]

Stores {decision, digest, at, paths} (+ tier, policy, attempt of a tiered track) as the track's `verdict`. The digest is sha256 over the
track's commit paths as `commit-check` resolves them (changed vs HEAD plus untracked, owned by the
track) plus the judge's `--paths` (its commit path list; tree-relative); path + content, a deleted file
as deleted, sorted, without `.memory-bank/**` (bank bookkeeping, ticking tasks.md, is the orchestrator's
and happens after the judge). Widening the track with exactly the judged paths (`track set --add-files`)
keeps the digest; any other change to the set or to a file invalidates it. `team commit` refuses a track
with no verdict, a NO_GO verdict or a digest that no longer matches. Only this command writes it.
--begin (the judge's first step) drops the verdict and records the digest the judge reviews; a GO is
recorded only when the diff still has that digest, so a file saved during the judge is never approved.
--begin also draws a fresh attempt id (judge_start.attempt).
--evidence OUT (the verdict review of a `review.verdict` tier, one track): GO/GO_WITH_BACKLOG needs the
run record OUT.run.json the launcher (mb_team_pi_run.py) wrote — this track, role verdict, the CURRENT
attempt, OUT unchanged since (sha256), exit code 0 — and OUT's final answer ending with that VERDICT line
with an empty or "none" ISSUES block.
A tiered track: `--begin --tier T --policy P` must match its current tier and policy revision (stale
workflow args are refused); judge_start keeps them and an allowing decision needs the same pair still.
The verdict keeps tier and policy: `commit` refuses a tiered track whose verdict lacks them or names
another tier or policy revision than the config has now (re-run the verdict).
--check DECISION: exit 0 only when team.json holds that decision for every track and an allowing one still
matches the diff (what the Workflow confirms before it returns a decision).
Exit: 0 ok · 1 GO refused · 2 bad input.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mb_team_ext_usage as ext_usage  # noqa: E402
import mb_team_state as st  # noqa: E402
import mb_team_tiers as tiers_mod  # noqa: E402
from mb_team_state import TeamError  # noqa: E402

ALLOW = ("GO", "GO_WITH_BACKLOG")
DECISIONS = (*ALLOW, "NO_GO")


_MARKUP = r"[\s*_#>`~-]*"  # markdown dressing a header may wear: bold, heading marks, quotes, list dashes
_HEAD = re.compile(rf"^{_MARKUP}(issues|backlog|commit_paths|verdict){_MARKUP}:", re.I)


def _header(line: str) -> tuple[str, str] | None:
    """(header name, the rest of the line) for any line dressed like a result header; None otherwise."""
    m = _HEAD.match(line)
    return (m.group(1).upper(), line[m.end():].strip()) if m else None


def _none(item: str) -> bool:
    return re.sub(r"[\s*_`.~-]", "", item).lower() == "none"


def evidence_refusal(decision: str, text: str, exit_code: int, fmt: str = "json") -> str:
    """Why an external pass's output cannot back an allowing decision; "" when it can. In doubt: refuse.

    The run must have exited 0 and its final answer (mb_team_ext_usage.final_text: never the prompt echoed
    in a Pi event log) hold ONE result: exactly one ISSUES header in any dressing (case, bold, a space before
    the colon) — not inside a code block — whose items, on its line or below it up to the next header, are
    all "none"; and exactly one VERDICT line, the last, equal to the decision. A GO next to a known
    defect, or next to a header the gate cannot place, is never recorded."""
    lines = [x.strip() for x in ext_usage.final_text(text, fmt).splitlines() if x.strip()]
    if exit_code != 0:
        return f"the external pass exited {exit_code}"
    heads, fenced = [], False
    for i, line in enumerate(lines):
        if line.startswith(("```", "~~~")):
            fenced = not fenced
            continue
        h = _header(line)
        if h and h[0] == "ISSUES":
            if fenced:
                return "an ISSUES header sits inside a code block: the result is ambiguous"
            heads.append(i)
    verdicts = [x for x in lines if (_header(x) or ("",))[0] == "VERDICT"]
    if not lines or len(verdicts) != 1 or lines[-1] != f"VERDICT: {decision}":
        return f"the output must hold one VERDICT line, the last, 'VERDICT: {decision}'"
    if len(heads) != 1:
        return "the output must hold exactly one ISSUES block"
    inline = _header(lines[heads[0]])[1]
    items = [inline] if inline else []
    for line in lines[heads[0] + 1:]:
        if _header(line):
            break
        if line.startswith(("```", "~~~")):  # a code block inside ISSUES hides what it lists
            return "the ISSUES block holds a code block: the result is ambiguous"
        items.append(line)
    if not items:
        return "the ISSUES block is empty: it must say none or list the issues"
    issues = [x for x in items if not _none(x)]
    return f"ISSUES lists {len(issues)} item(s)" if issues else ""


BANK_PREFIX = ".memory-bank/"


def _entry(path: Path) -> str:
    """What git commits for path: a symlink's target, else the file mode git keeps and the content."""
    if path.is_symlink():
        return "120000 " + hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()
    if not path.is_file():
        return "deleted"
    mode = "100755" if path.stat().st_mode & stat.S_IXUSR else "100644"
    return f"{mode} {hashlib.sha256(path.read_bytes()).hexdigest()}"


def digest(team: dict, track: dict, changed: list[str], paths: tuple[str, ...] | list[str] = ()) -> str:
    h = hashlib.sha256()
    owned = {p for p in changed if st.owns(track, p)}
    for p in sorted(p for p in owned | set(paths) if not p.startswith(BANK_PREFIX)):
        h.update(f"{p}\0{_entry(Path(team['tree']) / p)}\0".encode())
    return h.hexdigest()


def problems(team: dict, ids: list[str], changed: list[str], cfg: dict | None = None) -> list[str]:
    """One refusal line per selected track whose verdict does not allow the commit. cfg: the team config
    (st.configs()[2]); a tiered track's verdict must name its current tier and policy revision."""
    out = []
    for t in (t for t in team["tracks"] if t["id"] in ids):
        v = t.get("verdict")
        if v and t.get("tier") and cfg is not None and v.get("decision") in ALLOW:
            now = (t["tier"], tiers_mod.policy(cfg, t["tier"]))
            if (v.get("tier"), v.get("policy")) != now:
                out.append(f"{t['id']}: verdict given under tier {v.get('tier')} / policy {v.get('policy')}, "
                           f"the config now says {now[0]} / {now[1]}: re-run the verdict (start: judge)")
                continue
        v = t.get("verdict")
        if not v:
            out.append(f"{t['id']}: no judge verdict: run the judge (start: judge)")
        elif v.get("decision") == "NO_GO":
            out.append(f"{t['id']}: judge verdict is NO_GO")
        elif v.get("decision") not in ALLOW:
            out.append(f"{t['id']}: judge verdict {v.get('decision')} is not GO or GO_WITH_BACKLOG")
        elif v.get("digest") != digest(team, t, changed, v.get("paths") or ()):
            out.append(f"{t['id']}: diff changed after the judge: re-run the judge (start: judge)")
    return out


def _judged_paths(csv: str) -> list[str]:
    """The judge's --paths: tree-relative, normalized, sorted; an absolute or escaping path is bad input."""
    out = set()
    for raw in csv.split(","):
        p = os.path.normpath(raw.strip()) if raw.strip() else ""
        if p.startswith("/") or p == ".." or p.startswith("../"):
            raise TeamError(f"--paths: {raw.strip()!r} is not a path inside the tree", 2)
        if p:
            out.add(p)
    return sorted(out)


def tier_problems(team_cfg: dict, t: dict, decision: str, begun: tuple[str, str], evidence) -> list[str]:
    """A tiered track's verdict binds to its tier and policy revision (workflow-args `policy`): a judge
    begun from stale args, or a verdict of the wrong kind for the tier, is refused."""
    tier = t.get("tier")
    if not tier:
        return []
    now = (tier, tiers_mod.policy(team_cfg, tier))
    if not decision:
        return [] if begun == now else [
            f"{t['id']}: judge begun for tier {begun[0] or '<none>'} (policy {begun[1] or '<none>'}) but the track is "
            f"tier {now[0]} (policy {now[1]}): relaunch workflow-args"]
    if decision not in ALLOW:
        return []
    start = t.get("judge_start") or {}
    out = [] if (start.get("tier"), start.get("policy")) == now else [
        f"{t['id']}: the judge began under tier {start.get('tier')} / policy {start.get('policy')}, "
        f"the track is now {now[0]} / {now[1]}: re-run the judge"]
    if tiers_mod.combined(team_cfg["tiers"], tier) and not evidence:
        out.append(f"{t['id']}: tier {tier} gives its verdict by review: it needs --evidence")
    if not tiers_mod.combined(team_cfg["tiers"], tier) and evidence:
        out.append(f"{t['id']}: tier {tier} has a judge: --evidence belongs to a verdict review")
    return out


def _evidence_refusal(track: dict, decision: str, out: str) -> str:
    """Why OUT cannot back this allowing decision: its launcher run record must belong to this track and
    the current --begin attempt, OUT unchanged since the run; then the answer itself (evidence_refusal)."""
    path = Path(out)
    try:
        rec = json.loads(Path(f"{out}.run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"{out}: no run record (.run.json): the verdict review runs through mb_team_pi_run.py"
    data = path.read_bytes() if path.is_file() else b""
    attempt = (track.get("judge_start") or {}).get("attempt")
    if not isinstance(rec, dict) or rec.get("track") != track["id"] or rec.get("role") != "verdict":
        return "the output belongs to another track or role"
    if not attempt or rec.get("attempt") != attempt:
        return "the output is not from the current --begin attempt"
    if rec.get("sha256") != hashlib.sha256(data).hexdigest():
        return "the output changed after the run"
    code = rec.get("exit_code")
    return evidence_refusal(decision, data.decode("utf-8", errors="replace"),
                            code if isinstance(code, int) else -1, rec.get("format") or "json")


def cmd_check(bank: str, topic: str, ids: list[str], decision: str) -> int:
    """Exit 0 only when team.json holds `decision` for every track and an allowing one still holds."""
    team = st.load(bank, topic)
    by_id = {t["id"]: t for t in team["tracks"]}
    wrong = [f"{tid}: recorded {(by_id.get(tid) or {}).get('verdict', {}).get('decision') or 'nothing'}"
             for tid in ids if ((by_id.get(tid) or {}).get("verdict") or {}).get("decision") != decision]
    if not wrong and decision in ALLOW:
        tiered = any(by_id[tid].get("tier") for tid in ids)
        wrong = problems(team, ids, st.changed(team), st.configs(bank)[2] if tiered else None)
    if wrong:
        print("[team] verdict check failed:\n  " + "\n  ".join(wrong), file=sys.stderr)
        return 1
    print(f"verdict {','.join(ids)}: {decision} recorded")
    return 0


def cmd_verdict(bank: str, topic: str, ids: list[str], decision: str, paths: list[str] = (),
                evidence: str = "", begun: tuple[str, str] = ("", "")) -> int:
    """decision "" = --begin. Raises before anything is written, so team.json changes all or nothing.
    evidence: the output file of the verdict review; an allowing decision must agree with it."""
    if evidence and len(ids) != 1:
        raise TeamError("--evidence backs the verdict of one track", 2)
    with st.locked(bank, topic) as team:
        by_id = {t["id"]: t for t in team["tracks"]}
        unknown = [i for i in ids if i not in by_id]
        if unknown or not ids:
            raise TeamError(f"--tracks: unknown {unknown or 'empty'}; tracks {list(by_id)}")
        stopped = [tid for tid in ids if by_id[tid].get("adapt") and decision != "NO_GO"]
        if stopped:
            raise TeamError(f"verdict refused: {stopped} stopped for ADaPT; `adapt split` or `adapt clear` first", 1)
        tiered = [by_id[tid] for tid in ids if by_id[tid].get("tier")]
        team_cfg = st.configs(bank)[2] if tiered else {}
        wrong = [x for t in tiered for x in tier_problems(team_cfg, t, decision, begun, evidence)]
        if wrong:
            raise TeamError("verdict refused:\n  " + "\n  ".join(wrong), 1)
        if evidence and decision in ALLOW:
            why = _evidence_refusal(by_id[ids[0]], decision, evidence)
            if why:
                raise TeamError(f"verdict refused: {why}; record NO_GO", 1)
        changed = st.changed(team)
        now = {tid: digest(team, by_id[tid], changed) for tid in ids}  # what the judge started on: no --paths
        final = {tid: digest(team, by_id[tid], changed, paths) for tid in ids}
        if decision in ALLOW:
            refused = [
                f"{tid}: no judge start: run `verdict --tracks {tid} --begin` when the judge starts"
                if not by_id[tid].get("judge_start")
                else f"{tid}: diff changed during the judge: re-run the judge (start: judge)"
                for tid in ids
                if by_id[tid].get("judge_start", {}).get("digest") != now[tid]
            ]
            if refused:
                raise TeamError("verdict refused:\n  " + "\n  ".join(refused), 1)
        for tid in ids:
            t = by_id[tid]
            t.pop("verdict", None)
            if not decision:
                t["judge_start"] = {"digest": now[tid], "at": st.now(), "attempt": secrets.token_hex(8)}
                if t.get("tier"):
                    t["judge_start"].update(tier=t["tier"], policy=begun[1])
                print(f"judge start {tid}: {now[tid][:12]}")
                continue
            start = t.pop("judge_start", None) or {}
            t["verdict"] = {"decision": decision, "digest": final[tid], "at": st.now(), "paths": list(paths)}
            if t.get("tier"):  # commit re-checks them against the config of that moment
                t["verdict"].update(tier=t["tier"], policy=tiers_mod.policy(team_cfg, t["tier"]),
                                    attempt=start.get("attempt"))
            print(f"verdict {tid}: {decision} {final[tid][:12]}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mb_team_verdict.py")
    parser.add_argument("cmd", choices=("verdict",))
    parser.add_argument("--mb", required=True)
    parser.add_argument("--topic", default="")
    parser.add_argument("--tracks", required=True)
    step = parser.add_mutually_exclusive_group(required=True)
    step.add_argument("--begin", action="store_true")
    step.add_argument("--decision", choices=DECISIONS)
    step.add_argument("--check", choices=DECISIONS, help="confirm the decision team.json holds")
    parser.add_argument("--paths", default="", help="the judge's commit path list, csv (with --decision)")
    parser.add_argument("--evidence", default="", help="output of the verdict review run (with --decision)")
    parser.add_argument("--tier", default="", help="the tier the judge runs under (with --begin; workflow-args)")
    parser.add_argument("--policy", default="", help="that tier's policy revision (with --begin; workflow-args)")
    args = parser.parse_args(argv)
    bank = os.path.abspath(args.mb)
    try:
        ids = [x.strip() for x in args.tracks.split(",") if x.strip()]
        if (args.paths or args.evidence) and not args.decision:
            raise TeamError("--paths and --evidence go with --decision", 2)
        topic = st.find_topic(bank, args.topic, closed_too=True)
        if args.check:
            return cmd_check(bank, topic, ids, args.check)
        return cmd_verdict(bank, topic, ids, args.decision or "", _judged_paths(args.paths), args.evidence,
                           (args.tier, args.policy))
    except TeamError as exc:
        print(f"[team] {exc}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
