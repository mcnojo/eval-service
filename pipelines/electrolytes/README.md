# pipelines/electrolytes

Labeling frontend for doc-trees extracted from sodium-ion battery *ether
electrolyte* literature. Ground truth for downstream OCR + claim-extraction
evals.

## Layout

```
pipelines/electrolytes/
├── server.js             # Express server; serves trees/, pdfs/, static UI
├── package.json          # only dep: express
├── public/               # single-page viewer (pdf.js + katex + marked)
├── trees/<paper_id>/     # tree.json per paper (canonical OCR pipeline output)
├── pdfs/                 # optional: <paper_id>.pdf (casing/spacing tolerant)
├── annotations/          # per-paper JSON — tree/element structural review
├── claims/               # per-paper NDJSON — LLM-extracted claims (one node per line)
└── claim_reviews/        # per-paper JSON — human review of each claim
```

Each pipeline under `pipelines/` is self-contained: nothing outside its own
directory is read or written.

## Run

```bash
cd pipelines/electrolytes
npm install
npm start                 # http://localhost:5173
PORT=3000 npm start       # custom port
?paper=<paper_id>         # jump directly to a paper
```

`/api/papers` lists every `trees/<paper_id>/tree.json` on disk. PDFs are
optional — the UI degrades to tree-only when a paper has no PDF.

## Structural labels (`annotations/<paper>.json`)

Three tri-state (unset / correct / incorrect) judgments per paper:

| scope    | key                       | question                                                     |
|----------|---------------------------|--------------------------------------------------------------|
| element  | `position_correct`        | Does the bbox actually enclose the visual element in the PDF? |
| element  | `qualification_correct`   | Is the element type + OCR content correct?                   |
| node     | `structure_correct`       | Is this node's title / span / nesting correct?               |

Writes are debounced (300 ms) and atomic (`.tmp` → rename):

```json
{
  "paper_id": "<slug>",
  "schema_version": 1,
  "annotated_at": "<ISO-8601>",
  "elements": { "<element_id>": { "position_correct": true|false, "qualification_correct": true|false } },
  "nodes":    { "<node_id>":    { "structure_correct":  true|false } },
  "stats":    { "total_elements": N, "reviewed_position": N, ... }
}
```

Treat `elements` / `nodes` as sparse — a missing id or key means *unreviewed*,
distinct from `false` (reviewed-incorrect).

## Claim extraction (`claims/<paper>.ndjson`)

`eval_service.claims` walks each tree node and asks an LLM for the section's
core scientific claims, each paired with a verbatim quote and any figure/table
element_ids the section names. Single pass, no post-LLM filtering — the
labeler edits/rejects in the UI.

**Schema** — one JSON object per line, one node per line:

```json
{
  "node_id": "<node_id>",
  "claims": [
    { "claim": "<one-sentence assertion>",
      "evidence": "<supporting quote from the section text>",
      "source_ids": ["<figure/table element_id>", "..."] }
  ]
}
```

### Running the extractor (batch, idempotent)

Point the CLI at the pipeline dir. It walks `trees/<paper>/tree.json`, writes
`claims/<paper>.ndjson`, and **skips any paper whose claims file already
exists** — safe to re-run after adding new trees.

```bash
# from repo root, with the [llm] extra installed:
export OPENAI_API_KEY=sk-...
uv pip install -e ".[llm]"

# idempotent batch — new trees only
python -m eval_service.claims pipelines/electrolytes

# re-extract everything (overwrites existing claims files)
python -m eval_service.claims pipelines/electrolytes --force

# restrict to one paper (still idempotent; add --force to overwrite)
python -m eval_service.claims pipelines/electrolytes --paper <paper_id>

# single-file mode (one-off runs / prompt iteration)
python -m eval_service.claims path/to/tree.json -o path/to/claims.ndjson
```

Batch output is per-paper `[run] / [ok] / [skip] / [fail]` lines on stderr,
ending with `— N extracted, N skipped, N failed, N total —`. A paper-level
failure does not abort the batch; the CLI exits non-zero only when at least
one paper failed.

Flags: `--model <litellm id>` (any provider litellm supports — API keys via
env), `--temperature <float|none>` (pass `none` to omit the arg entirely for
providers that reject explicit values equal to their default).

Programmatic entry point: `extract_claims(tree_dict) -> list[NodeClaims]`
(see `src/eval_service/claims.py`).

## Reviewing + editing claims in the UI

`GET /api/claims/:paper` returns the NDJSON flattened — one record per claim
with a synthetic `id = n<node_id>-c<NNN>` derived from order-within-node.
The tree pane groups claims by `node_id` and renders each as a card under
its section:

- header: `source_ids` (clickable → PDF locate) · synthetic `id` · delete (✕)
- editable `claim` text
- editable `evidence` quote
- tri-state review: **claim ok** and **evidence ok** (unset → correct → incorrect)
- **raw** toggle: current JSON for inspection

**Edit contract** — `claim` and `evidence` are `contentEditable`. Every input
mutates the in-memory list and debounce-PUTs the full flat list back to
`/api/claims/:paper`, which re-groups by `node_id` and atomically rewrites
`claims/<paper>.ndjson`. Immutable on the wire: `id`, `node_id`, `source_ids`.

**Delete** — the ✕ button removes a claim (after confirm) and renumbers the
remaining claims in that node so review keys stay aligned.

Approval flags save separately to `claim_reviews/<paper>.json`, keyed by
synthetic claim id:

```json
{
  "paper_id": "<paper_id>",
  "schema_version": 1,
  "annotated_at": "<ISO-8601>",
  "reviews": {
    "<claim_id>": { "claim_correct": true|false, "evidence_ok": true|false }
  }
}
```

Missing key = unreviewed (distinct from `false` = reviewed-incorrect).

## Mock annotations (smoke-test)

`eval_service.mock_annotations` generates all-true annotations + claim reviews
for a pipeline dir, so the downstream eval plumbing can be exercised before
humans label anything. Idempotent — skips existing files unless `--force`.

```bash
python -m eval_service.mock_annotations pipelines/electrolytes
```

## Roadmap

1. **Now** — human labels via this UI.
2. **Next** — LLM pre-labels with human confirm/override; add
   `source: "llm" | "human"` per judgment.
3. **Later** — publish `annotations/*.json` and `claim_reviews/*.json` as
   Arize datasets to gate the OCR + claim-extraction pipelines on regression.
