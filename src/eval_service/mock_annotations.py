"""All-true mock annotations + claim reviews for a pipeline dir — smoke-tests
downstream eval plumbing before humans label anything. File shapes match
pipelines/*/server.js. Idempotent (skips existing unless --force).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Iterator
from datetime import datetime, timezone
from pathlib import Path


def _iter_nodes(nodes: Iterable[dict]) -> Iterator[dict]:
    for n in nodes:
        yield n
        yield from _iter_nodes(n.get("nodes") or [])


def _tree_ids(tree: dict) -> tuple[list[str], list[str]]:
    # preserve tree order for stable JSON across runs
    element_ids: list[str] = []
    node_ids: list[str] = []
    for n in _iter_nodes(tree.get("root_nodes") or []):
        node_ids.append(n["node_id"])
        for ve in n.get("visual_elements") or []:
            element_ids.append(ve["element_id"])
    return element_ids, node_ids


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_annotations(paper_id: str, element_ids: list[str], node_ids: list[str]) -> dict:
    n_el, n_nd = len(element_ids), len(node_ids)
    return {
        "paper_id": paper_id,
        "schema_version": 1,
        "annotated_at": _now(),
        "elements": {
            eid: {"position_correct": True, "qualification_correct": True}
            for eid in element_ids
        },
        "nodes": {nid: {"structure_correct": True} for nid in node_ids},
        "stats": {
            "total_elements": n_el,
            "reviewed_position": n_el,
            "correct_position": n_el,
            "reviewed_qualification": n_el,
            "correct_qualification": n_el,
            "total_nodes": n_nd,
            "reviewed_structure": n_nd,
            "correct_structure": n_nd,
        },
    }


def _make_claim_reviews(paper_id: str, groups: list[dict]) -> dict:
    # synthetic id mirrors server.js: n<node_id>-c<NNN>, 1-based per node
    reviews: dict[str, dict] = {}
    for g in groups:
        nid = g["node_id"]
        for i, _c in enumerate(g.get("claims") or [], start=1):
            reviews[f"n{nid}-c{i:03d}"] = {"claim_correct": True, "evidence_ok": True}
    return {
        "paper_id": paper_id,
        "schema_version": 1,
        "annotated_at": _now(),
        "reviews": reviews,
    }


def _read_ndjson_groups(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _write_json(path: Path, obj: dict) -> None:
    # atomic overwrite via tmp+rename — matches server.js
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False))
    tmp.replace(path)


def _main() -> int:
    ap = argparse.ArgumentParser(
        description="Generate all-true mock annotations + claim reviews for a pipeline dir. "
        "Idempotent — skips existing files unless --force.",
    )
    ap.add_argument("pipeline", type=Path,
                    help="pipeline dir containing trees/ (and claims/, for reviews)")
    ap.add_argument("-f", "--force", action="store_true",
                    help="overwrite existing annotation / claim-review files")
    ap.add_argument("--paper",
                    help="restrict to a single paper_id (dir name under trees/)")
    args = ap.parse_args()

    trees_dir = args.pipeline / "trees"
    claims_dir = args.pipeline / "claims"
    ann_dir = args.pipeline / "annotations"
    rev_dir = args.pipeline / "claim_reviews"
    if not trees_dir.is_dir():
        print(f"no trees/ under {args.pipeline} — expected a pipeline dir", file=sys.stderr)
        return 1

    papers = sorted(
        p.name for p in trees_dir.iterdir()
        if p.is_dir() and (p / "tree.json").exists()
    )
    if args.paper:
        if args.paper not in papers:
            print(f"paper not found under trees/: {args.paper}", file=sys.stderr)
            return 1
        papers = [args.paper]

    ann_written = rev_written = skipped = 0
    for paper in papers:
        tree = json.loads((trees_dir / paper / "tree.json").read_text())
        element_ids, node_ids = _tree_ids(tree)

        ann_path = ann_dir / f"{paper}.json"
        if ann_path.exists() and not args.force:
            print(f"[skip] {paper} annotations (exists; --force to overwrite)", file=sys.stderr)
            skipped += 1
        else:
            _write_json(ann_path, _make_annotations(paper, element_ids, node_ids))
            print(f"[ok  ] {paper} annotations — "
                  f"{len(element_ids)} elements, {len(node_ids)} nodes", file=sys.stderr)
            ann_written += 1

        claims_path = claims_dir / f"{paper}.ndjson"
        if not claims_path.exists():
            print(f"[warn] {paper}: no claims file at {claims_path.relative_to(args.pipeline)} "
                  f"— skipping claim reviews", file=sys.stderr)
            continue
        rev_path = rev_dir / f"{paper}.json"
        if rev_path.exists() and not args.force:
            print(f"[skip] {paper} claim reviews (exists; --force to overwrite)", file=sys.stderr)
            skipped += 1
            continue
        rev = _make_claim_reviews(paper, _read_ndjson_groups(claims_path))
        _write_json(rev_path, rev)
        print(f"[ok  ] {paper} claim reviews — {len(rev['reviews'])} claims", file=sys.stderr)
        rev_written += 1

    print(f"— {ann_written} annotations, {rev_written} claim-review files, "
          f"{skipped} skipped —", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
