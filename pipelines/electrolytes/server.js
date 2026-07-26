const express = require("express");
const path = require("path");
const fs = require("fs");

// pipeline root == this dir — self-contained; siblings under pipelines/*/ don't share state.
const PIPELINE_ROOT = __dirname;
const TREES_DIR = path.join(PIPELINE_ROOT, "trees");
const PDF_DIR = path.join(PIPELINE_ROOT, "pdfs");
const ANNOTATIONS_DIR = path.join(PIPELINE_ROOT, "annotations");
const CLAIMS_DIR = path.join(PIPELINE_ROOT, "claims");
const CLAIM_REVIEWS_DIR = path.join(PIPELINE_ROOT, "claim_reviews");

// bridges tree.paper_id (slugged) to pdfs/*.pdf (possibly original casing/spacing).
const slug = (s) => s.toLowerCase().replace(/[\s_]+/g, "-").replace(/[^a-z0-9.\-]/g, "");

function buildPdfIndex() {
  if (!fs.existsSync(PDF_DIR)) return {};
  const idx = {};
  for (const f of fs.readdirSync(PDF_DIR)) {
    if (!f.toLowerCase().endsWith(".pdf")) continue;
    const key = slug(f.slice(0, -4));
    if (idx[key]) throw new Error(`pdf slug collision: ${f} vs ${idx[key]}`);
    idx[key] = f;
  }
  return idx;
}

const PDF_INDEX = buildPdfIndex();

fs.mkdirSync(ANNOTATIONS_DIR, { recursive: true });
fs.mkdirSync(CLAIM_REVIEWS_DIR, { recursive: true });
fs.mkdirSync(CLAIMS_DIR, { recursive: true });

const app = express();
app.use(express.json({ limit: "2mb" }));
app.use(express.static(path.join(__dirname, "public")));
app.use("/trees", express.static(TREES_DIR));

app.get("/api/papers", (_req, res) => {
  if (!fs.existsSync(TREES_DIR)) return res.json([]);
  const papers = fs
    .readdirSync(TREES_DIR, { withFileTypes: true })
    .filter((d) => d.isDirectory() && fs.existsSync(path.join(TREES_DIR, d.name, "tree.json")))
    .map((d) => d.name)
    .sort();
  res.json(papers);
});

// paper_id -> local PDF via slug-index (tree.json's pdf_path is s3 — ignored).
// 404 is fine; the UI degrades to tree-only.
app.get("/pdf/:paper", (req, res) => {
  const filename = PDF_INDEX[slug(req.params.paper)];
  if (!filename) return res.sendStatus(404);
  res.type("application/pdf").sendFile(path.join(PDF_DIR, filename));
});

// annotations: read-or-null, atomic overwrite (tmp+rename).
const annotationsPath = (paper) => path.join(ANNOTATIONS_DIR, `${slug(paper)}.json`);

app.get("/api/annotations/:paper", (req, res) => {
  const p = annotationsPath(req.params.paper);
  if (!fs.existsSync(p)) return res.json(null);
  res.type("application/json").send(fs.readFileSync(p, "utf8"));
});

app.put("/api/annotations/:paper", (req, res) => {
  const p = annotationsPath(req.params.paper);
  const tmp = p + ".tmp";
  fs.writeFileSync(tmp, JSON.stringify(req.body, null, 2));
  fs.renameSync(tmp, p);
  res.json({ saved: true, path: path.relative(PIPELINE_ROOT, p) });
});

// claims: NDJSON on disk (one node per line: {node_id, claims: [{claim, evidence, source_ids}]}).
// Wire format is FLAT: GET explodes to {id, node_id, claim, evidence, source_ids} with
// synthetic id = n<node_id>-c<NNN> from order-within-node; PUT re-groups by node_id.
const claimsPath = (paper) => path.join(CLAIMS_DIR, `${slug(paper)}.ndjson`);
const pad3 = (n) => String(n).padStart(3, "0");
const claimId = (nodeId, i) => `n${nodeId}-c${pad3(i + 1)}`;

app.get("/api/claims/:paper", (req, res) => {
  const p = claimsPath(req.params.paper);
  if (!fs.existsSync(p)) return res.json([]);
  const groups = fs
    .readFileSync(p, "utf8")
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean)
    .map((l) => JSON.parse(l));
  const flat = groups.flatMap((g) =>
    (g.claims || []).map((c, i) => ({
      id: claimId(g.node_id, i),
      node_id: g.node_id,
      claim: c.claim ?? "",
      evidence: c.evidence ?? "",
      source_ids: Array.isArray(c.source_ids) ? c.source_ids : [],
    })),
  );
  res.json(flat);
});

// Full-list overwrite: re-group flat list by node_id (encounter order) and rewrite NDJSON.
// synthetic `id` is derived, never persisted.
app.put("/api/claims/:paper", (req, res) => {
  if (!Array.isArray(req.body)) return res.status(400).json({ error: "expected array" });
  fs.mkdirSync(CLAIMS_DIR, { recursive: true });
  const byNode = new Map();
  for (const c of req.body) {
    if (!c || typeof c.node_id !== "string") {
      return res.status(400).json({ error: "each claim needs a string node_id" });
    }
    if (!byNode.has(c.node_id)) byNode.set(c.node_id, []);
    byNode.get(c.node_id).push({
      claim: c.claim ?? "",
      evidence: c.evidence ?? "",
      source_ids: Array.isArray(c.source_ids) ? c.source_ids : [],
    });
  }
  const groups = [...byNode.entries()].map(([node_id, claims]) => ({ node_id, claims }));
  const p = claimsPath(req.params.paper);
  const tmp = p + ".tmp";
  const body = groups.map((g) => JSON.stringify(g)).join("\n") + (groups.length ? "\n" : "");
  fs.writeFileSync(tmp, body);
  fs.renameSync(tmp, p);
  res.json({ saved: true, count: req.body.length, path: path.relative(PIPELINE_ROOT, p) });
});

// claim reviews: JSON keyed by synthetic claim id (n<node_id>-c<NNN>) -> {claim_correct, evidence_ok, note}.
const claimReviewsPath = (paper) => path.join(CLAIM_REVIEWS_DIR, `${slug(paper)}.json`);

app.get("/api/claim-reviews/:paper", (req, res) => {
  const p = claimReviewsPath(req.params.paper);
  if (!fs.existsSync(p)) return res.json(null);
  res.type("application/json").send(fs.readFileSync(p, "utf8"));
});

app.put("/api/claim-reviews/:paper", (req, res) => {
  const p = claimReviewsPath(req.params.paper);
  const tmp = p + ".tmp";
  fs.writeFileSync(tmp, JSON.stringify(req.body, null, 2));
  fs.renameSync(tmp, p);
  res.json({ saved: true, path: path.relative(PIPELINE_ROOT, p) });
});

const PORT = process.env.PORT || 5173;
app.listen(PORT, () => console.log(`electrolytes labeling  ->  http://localhost:${PORT}`));
