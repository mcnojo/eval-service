"""One-LLM-call-per-node claim extraction. NDJSON out, one node per line.

Runtime dep: `litellm` (optional [llm] extra); provider chosen via `model=`
and API keys read from env.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

DEFAULT_MODEL = "gpt-5.6-luna"


class Claim(BaseModel):
    claim: str
    evidence: str
    source_ids: list[str] = Field(default_factory=list)


class NodeClaims(BaseModel):
    node_id: str
    claims: list[Claim]


def _iter_nodes(
    nodes: Iterable[dict], path: tuple[str, ...] = ()
) -> Iterator[tuple[dict, tuple[str, ...]]]:
    for n in nodes:
        chain = (*path, n.get("title", ""))
        yield n, chain
        yield from _iter_nodes(n.get("nodes") or [], chain)


def _figure_index_line(ve: dict) -> str:
    cap = (ve.get("caption") or "").strip()
    tag = f"[{ve['element_id']}] p{ve.get('page_index')} {ve.get('element_type')}"
    return f"{tag} — {cap}" if cap else tag


def _node_context(node: dict, paper_id: str, chain: tuple[str, ...]) -> str:
    fig_lines = [_figure_index_line(v) for v in node.get("visual_elements") or []]
    figs = "\n".join(fig_lines) or "(none)"
    return (
        f"paper_id: {paper_id}\n"
        f"node_id: {node['node_id']}\n"
        f"section_path: {' > '.join(t for t in chain if t)}\n"
        f"page_range: {node.get('start_index')}-{node.get('end_index')}\n\n"
        f"— section raw text (the source to quote from) —\n"
        f"{(node.get('raw_text') or '').strip()}\n\n"
        f"— figures/tables referenced in this section (cite only if the text names them) —\n"
        f"{figs}\n"
    )


_EXTRACT_SYSTEM = """\
You are pulling the core scientific claims out of one section of a chemistry
paper (sodium-ion battery ether electrolytes). These claims will be judged
against summaries the paper itself generates — used for summary-alignment
scoring, claim decomposition, support/critical-error judging, and matching
against required gold points.

Work in two steps:
  1. Read the section and identify its core claims — the load-bearing
     assertions this section exists to make. Skip background, motivation,
     restatements of prior work, and speculative interpretation.
  2. Articulate each core claim as one record, grounded in a verbatim quote
     from the section.

What a claim is:
  A specific scientific assertion the section makes — a measurement, a
  mechanism, a comparison, a compositional or structural finding — that
  another lab or dataset could in principle verify.

Return ONLY:
  {
    "node_id": "<the node_id you were given>",
    "claims": [
      {
        "claim":       "<canonical assertion in one sentence>",
        "evidence":    "<supporting quote from the section text>",
        "source_ids":  ["<figure/table element_id>", ...]
      },
      ...
    ]
  }

Shape of each record:
  - One measurement per claim. If a sentence reports several distinct
    numbers (e.g. "ΔG at steps 4, 5, 6 were −16.6, −11.5, −7.7 kcal/mol"),
    split it into one claim per number.
  - `evidence` should quote the section text that supports the claim.
    Prefer the tightest span that carries the assertion; joining two
    non-adjacent fragments with " ... " is fine when it makes the quote
    readable. Draw only from THIS section's text, not other sections.
  - `source_ids` may list figure/table element_ids the section explicitly
    names ("Fig. 2a", "the STEM image", "Table 1"); use only ids that
    appear in the context. `[]` is fine when no figure is cited.

If the section makes no core claims, return {"node_id": "...", "claims": []}.

Output raw JSON only. No prose, no code fences.
"""


def _call_llm(
    model: str, system: str, user: str, *, temperature: float | None = 1.0
) -> str:
    # Anthropic gets ephemeral cache on the system prompt so per-node calls reuse it.
    # temperature=None omits the arg — some providers reject an explicit default value.
    import litellm  # optional [llm] extra; lazy-imported

    is_anthropic = model.startswith("anthropic/") or model.startswith("claude-")
    if is_anthropic:
        messages = [
            {
                "role": "system",
                "content": [
                    {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
                ],
            },
            {"role": "user", "content": user},
        ]
    else:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
    kwargs: dict = {"model": model, "messages": messages}
    if temperature is not None:
        kwargs["temperature"] = temperature
    resp = litellm.completion(**kwargs)
    return resp.choices[0].message.content or ""


_JSON_OBJECT = re.compile(r"\{[\s\S]*\}", re.MULTILINE)


def _parse_json_object(text: str) -> dict:
    # outermost {...} of a possibly-wrapped LLM response
    m = _JSON_OBJECT.search(text)
    if not m:
        raise ValueError(f"no JSON object in LLM output: {text[:200]}...")
    return json.loads(m.group(0))


def extract_claims(
    tree: dict,
    *,
    model: str = DEFAULT_MODEL,
    temperature: float | None = 1.0,
    on_drop: "callable[[str, str], None] | None" = None,
) -> list[NodeClaims]:
    """One LLM call per node; LLM output accepted as-is (no substring/id checks).

    `on_drop(label, reason)` fires on LLM/parse/schema failures only.
    `temperature=None` omits the arg (needed for providers that reject their default).
    Returns one NodeClaims per node with ≥1 returned claim.
    """
    paper_id = tree["paper_id"]

    out: list[NodeClaims] = []
    for node, chain in _iter_nodes(tree.get("root_nodes") or []):
        nid = node["node_id"]
        if not node.get("raw_text"):
            continue

        try:
            payload = _parse_json_object(
                _call_llm(
                    model,
                    _EXTRACT_SYSTEM,
                    _node_context(node, paper_id, chain),
                    temperature=temperature,
                )
            )
        except (ValueError, json.JSONDecodeError) as e:
            if on_drop:
                on_drop(f"n{nid}", f"parse error: {e}")
            continue

        payload["node_id"] = nid  # don't trust the model to echo it
        try:
            group = NodeClaims.model_validate(payload)
        except ValidationError as e:
            if on_drop:
                errs = "; ".join(
                    f"{'.'.join(str(x) for x in err['loc'])}={err['type']}"
                    for err in e.errors()[:4]
                )
                on_drop(f"n{nid}", f"schema: {errs}")
            continue

        if group.claims:
            out.append(group)
    return out


def write_ndjson(groups: list[NodeClaims], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for g in groups:
            f.write(g.model_dump_json())
            f.write("\n")


def read_ndjson(path: Path) -> list[NodeClaims]:
    with path.open(encoding="utf-8") as f:
        return [NodeClaims.model_validate_json(line) for line in f if line.strip()]


def _main() -> int:
    # pipeline dir -> idempotent batch (writes claims/<paper>.ndjson, skips existing).
    # single tree.json path -> one-off extraction (to -o or stdout).
    import argparse
    import sys

    ap = argparse.ArgumentParser(
        description="Extract claims from doc-trees. Idempotent batch by default; "
        "single-file mode when given a tree.json path.",
    )
    ap.add_argument("target", type=Path,
                    help="pipeline dir containing trees/ (batch mode), OR a tree.json path (single mode)")
    ap.add_argument("-o", "--out", type=Path,
                    help="[single mode] NDJSON output path (default: stdout)")
    ap.add_argument("-f", "--force", action="store_true",
                    help="[batch mode] re-extract even when claims/<paper>.ndjson already exists")
    ap.add_argument("--paper", help="[batch mode] restrict to a single paper_id (dir name under trees/)")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="litellm model id")
    ap.add_argument("--temperature", default="1",
                    help="completion temperature; pass 'none' to omit the arg "
                         "(some providers reject an explicit value even when it "
                         "equals their default)")
    args = ap.parse_args()

    temperature: float | None = None if args.temperature.lower() == "none" else float(args.temperature)

    def _log_drop(label: str, reason: str) -> None:
        print(f"[drop] {label}: {reason}", file=sys.stderr)

    def _count(groups: list[NodeClaims]) -> int:
        return sum(len(g.claims) for g in groups)

    if args.target.is_file():  # single-tree mode
        tree = json.loads(args.target.read_text())
        groups = extract_claims(tree, model=args.model, temperature=temperature, on_drop=_log_drop)
        if args.out:
            write_ndjson(groups, args.out)
            print(f"wrote {_count(groups)} claims across {len(groups)} nodes -> {args.out}",
                  file=sys.stderr)
        else:
            for g in groups:
                sys.stdout.write(g.model_dump_json() + "\n")
        return 0

    if not args.target.is_dir():  # batch mode from here
        print(f"target not found: {args.target}", file=sys.stderr)
        return 1
    trees_dir = args.target / "trees"
    claims_dir = args.target / "claims"
    if not trees_dir.is_dir():
        print(f"no trees/ under {args.target} — expected a pipeline dir", file=sys.stderr)
        return 1
    claims_dir.mkdir(parents=True, exist_ok=True)

    papers = sorted(
        p.name for p in trees_dir.iterdir()
        if p.is_dir() and (p / "tree.json").exists()
    )
    if args.paper:
        if args.paper not in papers:
            print(f"paper not found under trees/: {args.paper}", file=sys.stderr)
            return 1
        papers = [args.paper]

    done = skipped = failed = 0
    for paper in papers:
        out = claims_dir / f"{paper}.ndjson"
        if out.exists() and not args.force:
            print(f"[skip] {paper} (claims file exists; --force to overwrite)", file=sys.stderr)
            skipped += 1
            continue
        try:
            tree = json.loads((trees_dir / paper / "tree.json").read_text())
            print(f"[run ] {paper}", file=sys.stderr)
            groups = extract_claims(tree, model=args.model, temperature=temperature, on_drop=_log_drop)
            write_ndjson(groups, out)
            print(f"[ok  ] {paper}: {_count(groups)} claims across {len(groups)} nodes "
                  f"-> claims/{paper}.ndjson", file=sys.stderr)
            done += 1
        except Exception as e:  # single-paper failure must not abort the batch
            print(f"[fail] {paper}: {type(e).__name__}: {e}", file=sys.stderr)
            failed += 1

    print(f"— {done} extracted, {skipped} skipped, {failed} failed, {len(papers)} total —",
          file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(_main())
