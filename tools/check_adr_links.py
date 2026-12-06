"""Check the relations, statuses and update sections of the ADRs (docs/architecture/adr).

Every ``NNN-title.md`` of the directory is read for four kinds of fault, all of them reported with the
file name:

* a relation that stands on one side only: ``Amends`` needs the ``Amended by`` of the other ADR,
  ``Supersedes`` needs its ``Superseded by`` (and the other way round);
* a relation that names an ADR that does not exist (or the ADR itself);
* a status that is not Proposed, Accepted, Superseded or Deprecated (a note after it, as in
  ``Accepted (closed ...)`` or ``Superseded by ADR-044``, is fine), or no status at all;
* an ``Update`` section whose heading carries no valid calendar date (``Update (YYYY-MM-DD): title``).

The relation lines are read from the header block under the title (``**Name:** value`` lines, also as
a bullet list, also after a note under the title): every ``ADR-NNN`` in the value counts, except in a note
in round brackets after it. ``Relates to`` is not a relation in this sense and is ignored. Code blocks
are skipped. A relation that cannot be decided from the files is named in ``UNCHECKED`` below, with
its reason. Nothing is changed. Standard library only; exits with 1 when something is found.

    python tools/check_adr_links.py [--dir DIR]
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADR_DIR = ROOT / "docs" / "architecture" / "adr"
STATUSES = ("Proposed", "Accepted", "Superseded", "Deprecated")
# relation -> the line the other ADR must carry
INVERSE = {
    "Amends": "Amended by",
    "Amended by": "Amends",
    "Supersedes": "Superseded by",
    "Superseded by": "Supersedes",
}
# Relations the text does not decide: (ADR, line, other ADR) that are left out of the two-sided check
# because it cannot be told from the files which side is right. Keep it empty or small, each entry with its reason.
UNCHECKED: dict[tuple[int, str, int], str] = {
    # ADR-089 replaces two sections of ADR-086 and amends it; ADR-086 stays Accepted, so it is not "superseded by" ADR-089.
    (89, "Supersedes", 86): "a partial replacement, written on the replacing side only",
    # ADR-114 says ADR-122 amends it (the names of the reference kind `loop`); ADR-122 does not mention ADR-114.
    (114, "Amended by", 122): "ADR-122 does not name ADR-114: it is not clear which side is right",
}

FILE_NAME = re.compile(r"^(\d{3})-.+\.md$")
FIELD = re.compile(r"^(?:[-*]\s+)?\*\*([^*:]+):\*\*\s*(.*)$")
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
ADR_REF = re.compile(r"ADR-(\d+)")
FENCE = re.compile(r"^\s*(```|~~~)")
UPDATE_HEADING = re.compile(r"^#{2,6}\s+Update\b(.*)$")
UPDATE_DATE = re.compile(r"^\s*\(?(\d{4})-(\d{2})-(\d{2})\)?(?:[:\s]|$)")


@dataclass
class Adr:
    number: int
    name: str
    status: str | None = None
    relations: dict[str, set[int]] = field(default_factory=dict)
    faults: list[str] = field(default_factory=list)


def _without_notes(value: str) -> str:
    """The relation value with the text in round brackets removed (a note on a link, not a reference)."""
    text = LINK.sub(r"\1", value)
    out: list[str] = []
    depth = 0
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(char)
    return "".join(out)


def header_fields(lines: list[str]) -> dict[str, str]:
    """The ``**Name:** value`` lines of the first block of them under the title (a continuation line belongs to the line above)."""
    fields: dict[str, str] = {}
    index = 1
    while index < len(lines) and not FIELD.match(lines[index]):
        if lines[index].startswith("## "):
            return fields
        index += 1
    current: str | None = None
    while index < len(lines) and lines[index].strip():
        match = FIELD.match(lines[index])
        if match:
            current = match.group(1).strip()
            fields[current] = match.group(2).strip()
        elif current is not None and lines[index][:1] in (" ", "\t"):
            fields[current] += " " + lines[index].strip()
        else:
            break
        index += 1
    return fields


def read(path: Path) -> Adr:
    match = FILE_NAME.match(path.name)
    assert match is not None
    adr = Adr(int(match.group(1)), path.name)
    lines = path.read_text("utf-8").splitlines()
    fields = header_fields(lines)

    status = fields.get("Status")
    if not status:
        adr.faults.append("no status in the header")
    else:
        word = re.match(r"[A-Za-z]+", status)
        if word is None or word.group(0) not in STATUSES:
            adr.faults.append(f"unknown status {status!r} (one of {', '.join(STATUSES)})")
        else:
            adr.status = word.group(0)

    for relation in INVERSE:
        value = fields.get(relation)
        if value is None:
            continue
        refs = {int(n) for n in ADR_REF.findall(_without_notes(value))}
        if adr.number in refs:
            adr.faults.append(f"{relation} names the ADR itself")
            refs.discard(adr.number)
        adr.relations[relation] = refs

    in_fence = False
    for number, line in enumerate(lines, 1):
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        heading = None if in_fence else UPDATE_HEADING.match(line)
        if heading is None:
            continue
        dated = UPDATE_DATE.match(heading.group(1))
        try:
            if dated is None:
                raise ValueError
            date(int(dated.group(1)), int(dated.group(2)), int(dated.group(3)))
        except ValueError:
            adr.faults.append(
                f"line {number}: the update section has no valid date: {line.strip()!r}"
            )
    return adr


def check(adr_dir: Path = ADR_DIR) -> list[str]:
    adrs = {
        adr.number: adr
        for adr in (read(p) for p in sorted(adr_dir.glob("*.md")) if FILE_NAME.match(p.name))
    }
    problems = [f"{adr.name}: {fault}" for adr in adrs.values() for fault in adr.faults]
    for adr in adrs.values():
        for relation, refs in adr.relations.items():
            for other in sorted(refs):
                if other not in adrs:
                    problems.append(
                        f"{adr.name}: {relation} names ADR-{other:03d}, which does not exist"
                    )
                    continue
                inverse = INVERSE[relation]
                two_sided = adr.number in adrs[other].relations.get(inverse, set())
                if (adr.number, relation, other) in UNCHECKED:
                    if two_sided:
                        problems.append(
                            f"{adr.name}: {relation} ADR-{other:03d} is listed as unchecked, "
                            "but both sides state it now: drop the entry"
                        )
                    continue
                if not two_sided:
                    problems.append(
                        f"{adr.name}: {relation} ADR-{other:03d}, but {adrs[other].name} has no "
                        f"'{inverse}' line naming ADR-{adr.number:03d}"
                    )
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, default=ADR_DIR, help="the directory of the ADRs")
    args = parser.parse_args()
    problems = check(args.dir)
    for problem in problems:
        print(problem)
    if problems:
        print(f"{len(problems)} fault(s) in the ADR relations")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
