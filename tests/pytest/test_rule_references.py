"""Every rule reference in rules and agent prompts points at something that exists (Stage 9).

Checked: `AGR-N` ids (the bank's agreements log), `<file>.md § <Section>` and `engineering core § N`
section references, the catalog `ref` anchors, and the checker rule ids (`solid/srp`, `tdd/delta`, …).
A reference to a project file the skill does not ship (a project's own `RULES.md §0`, `design.md §7`)
is out of scope.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from _skill_guide_checks import _headings, github_slug

REPO_ROOT = Path(__file__).resolve().parents[2]
SURFACES = sorted(
    [
        *(REPO_ROOT / "rules").glob("*.md"),
        *(REPO_ROOT / "rules" / "phases").glob("*.md"),
        *(REPO_ROOT / "agents").glob("*.md"),
    ]
)
AGREEMENTS = REPO_ROOT / ".memory-bank" / "agreements.md"
CORE = REPO_ROOT / "agents" / "mb-engineering-core.md"
SHIPPED = ("rules/", "references/", "agents/", "commands/", "SKILL.md")
ALIASES = {"~/.claude/RULES.md": "rules/RULES.md"}
FILE_MENTION = re.compile(r"([\w./~-]+\.md)`?")
CHECKER_ID = re.compile(r"`((?:solid|clean_arch|tdd|dry|isp)/[a-z_-]+)`")


def _ids(paths: list[Path]) -> list[tuple[str, str]]:
    return [(str(p.relative_to(REPO_ROOT)), p.read_text(encoding="utf-8")) for p in paths]


def _words(text: str) -> list[str]:
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|[`*]", " ", text.lower())
    return re.findall(r"[a-z0-9/._-]+", text)


def _section_matches(name: str, heading: str) -> bool:
    a, b = _words(name), _words(heading)
    if not a or not b:
        return False
    common = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        common += 1
    return common >= min(2, len(a), len(b))


def _section_refs() -> list[tuple[str, int, str, str]]:
    """(surface, line, target file, section name) for each `<file>.md § <Section>` reference."""
    refs = []
    for rel, text in _ids(SURFACES):
        for n, line in enumerate(text.splitlines(), 1):
            for m in re.finditer(r"§\s*([^\n]+)", line):
                before = line[: m.start()]
                name = re.split(r"[,;)(`]| — | and |\. ", m.group(1))[0].strip().rstrip(".")
                if before.rstrip().endswith("engineering core"):
                    refs.append((rel, n, "agents/mb-engineering-core.md", name))
                    continue
                files = FILE_MENTION.findall(before)
                if not files or name[:1].isdigit():
                    continue
                target = ALIASES.get(files[-1], files[-1])
                if target.startswith(SHIPPED):
                    refs.append((rel, n, target, name))
    return refs


@pytest.mark.parametrize(
    "surface,text",
    _ids([*SURFACES, REPO_ROOT / "rules" / "key-rules.json"]),
    ids=lambda v: v if isinstance(v, str) and len(v) < 80 else "",
)
def test_agreement_ids_exist(surface: str, text: str) -> None:
    known = set(re.findall(r"^- (AGR-\d+) ", AGREEMENTS.read_text(encoding="utf-8"), re.MULTILINE))
    assert sorted(set(re.findall(r"AGR-\d+", text)) - known) == [], surface


def test_section_references_resolve() -> None:
    missing = []
    for surface, line, target, name in _section_refs():
        path = REPO_ROOT / target
        if not path.is_file():
            missing.append(f"{surface}:{line} → {target} (no such file)")
            continue
        heads = [
            h.lstrip("#").strip()
            for h in path.read_text(encoding="utf-8").splitlines()
            if h.startswith("#")
        ]
        if target.endswith("mb-engineering-core.md") and name[:1].isdigit():
            ok = any(h.startswith(f"{name}.") or h.startswith(f"{name} ") for h in heads)
        else:
            ok = any(_section_matches(name, h) for h in heads)
        if not ok:
            missing.append(f"{surface}:{line} → {target} § {name}")
    assert missing == []


def test_section_reference_scan_sees_the_known_references() -> None:
    # Guards the scanner itself: an empty scan would pass every reference silently.
    targets = {(t, n) for _, _, t, n in _section_refs()}
    assert ("rules/RULES.md", "Architecture") in targets
    assert any(t == "agents/mb-engineering-core.md" for t, _ in targets)


def test_catalog_refs_resolve_to_rules_headings() -> None:
    catalog = json.loads((REPO_ROOT / "rules" / "key-rules.json").read_text(encoding="utf-8"))
    slugs = {
        github_slug(h)
        for h in _headings((REPO_ROOT / "rules" / "RULES.md").read_text(encoding="utf-8"))
    }
    assert [r["id"] for r in catalog["rules"] if r["ref"] and r["ref"] not in slugs] == []


def test_checker_rule_ids_are_emitted_somewhere() -> None:
    emitters = "".join(
        p.read_text(encoding="utf-8") for p in (REPO_ROOT / "scripts").glob("mb*rules*check*.sh")
    )
    enforcer = (REPO_ROOT / "agents" / "mb-rules-enforcer.md").read_text(encoding="utf-8")
    unknown = {
        (rel, rid)
        for rel, text in _ids(SURFACES)
        for rid in CHECKER_ID.findall(text)
        if f'"{rid}"' not in emitters and f"emit `{rid}`" not in enforcer.lower()
    }
    assert unknown == set()
