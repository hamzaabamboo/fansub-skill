"""Apply exact reviewed field changes to an episode's integration/source.tsv.

usage: python3 apply_source_edits.py <episode_dir> <reviewed_edits.json>
"""
import json
import sys
from pathlib import Path


def apply(episode, edits_path):
    path = episode / "build/integration/source.tsv"
    header, *lines = path.read_text(encoding="utf-8").splitlines()
    fields = header.split("\t")
    rows = [dict(zip(fields, line.split("\t"), strict=True)) for line in lines]
    by_key = {row["key"]: row for row in rows}
    document = json.loads(edits_path.read_text(encoding="utf-8"))
    edits = document if isinstance(document, list) else document["edits"]
    insertions = [] if isinstance(document, list) else document.get("insertions", [])
    original_sources = {source for row in rows for source in row["src"].split("+") if source}
    if len({edit["key"] for edit in edits}) != len(edits):
        raise ValueError("duplicate edit key")
    for edit in edits:
        row = by_key[edit["key"]]
        if not edit["evidence"].strip():
            raise ValueError(f"{edit['key']} missing evidence")
        for field, value in edit["before"].items():
            if row[field] != value:
                raise ValueError(f"{edit['key']} {field} changed since review")
        for field, value in edit["after"].items():
            if field not in fields or field == "key" or any(c in value for c in "\t\r\n"):
                raise ValueError(f"{edit['key']} invalid field update {field}")
            row[field] = value
    for insertion in insertions:
        if set(insertion) != set(fields) or insertion["key"] in by_key:
            raise ValueError("invalid or duplicate inserted row")
        if any(any(c in value for c in "\t\r\n") for value in insertion.values()):
            raise ValueError("inserted row contains field separators")
        rows.append(insertion)
        by_key[insertion["key"]] = insertion
    current_sources = {source for row in rows for source in row["src"].split("+") if source}
    if current_sources != original_sources:
        raise ValueError("source provenance changed")
    rows.sort(key=lambda row: (float(row["start"]), row["key"]))
    path.write_text("\n".join([header, *("\t".join(row[field] for field in fields) for row in rows)]) + "\n", encoding="utf-8")
    print(f"applied {len(edits)} reviewed source edits from {edits_path}")


if __name__ == "__main__":
    apply(Path(sys.argv[1]), Path(sys.argv[2]))
