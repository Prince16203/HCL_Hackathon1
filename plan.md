# Invoice Intelligence & Dispute Management Platform: Build Plan

A 5-hour, 2-person build. **Person A owns the LLM and graph side. Person B owns the deterministic engine and the app.** The two halves meet in `backend/app/schemas.py`, so that file gets locked first.

**Status:** Phases 0, 1 and 2 are done, plus the Person A half of Phase 3 (reasoning and explain with the number guard). The **ML risk score** and the **JWT login core** (`auth.py`) are built. On `main`: 58 tests (run with the LLM switched off), and the full graph ran on all 11 PDFs with live Gemini; every route and ₹ amount matches section 1, and dispute emails come out for C03, C04, C05, C06 and C08.
**Still to do (Phase 3, Person B half):** `api/routes.py` + `main.py` (with `auth.current_user` / `auth.require_role("approver")` on the routes), audit log written to the DB, resuming a paused run from `POST /invoices/{id}/action`, the `full-check` endpoint (`run_invoice(..., full_check=True)`), and the frontend (login page, list, detail, risk badge and button).

Where the code differs slightly from the text below:
- IF-209 at risk is **₹944** (2 × ₹400 + GST), on the same basis as BL-118's ₹590.
- A validation failure goes validate → router → human_review, so the router stays the only place a decision is made.
- Fuel cap and SLA credit use the billed line haul, capped at PO rate × invoiced qty, so neither an inflated nor a discounted rate skews them. Short-delivered units are handled by the QTY finding, so they aren't counted twice.
- Duplicates: same vendor + invoice no, same file (sha256), or same vendor + PO + amount (re-typed number). Only invoices received *earlier* count, so re-checking the original after its copy still approves it. A duplicate's finding is the only one kept, so ₹ aren't counted twice.
- A missing receiver-accepted quantity or receiver time is a MISSING_EVIDENCE finding each (JE-045 has both), never a silent approve.
- Graph order is now rules → ml_score → (reasoning?) → explain → router, with a fast path ml_score → router when no rule fired.
- Tests never call Gemini (an autouse fixture blanks the key); golden extracted invoices for all 11 PDFs are in `data/samples/`.

---

## 0. What we are building, in one paragraph

An AP user uploads (or picks) a vendor invoice PDF. A LangGraph pipeline extracts the invoice into structured JSON, checks it against the PO and shipment records in SQLite, runs the seven contract rules as plain Python, sends only the ambiguous findings (vendor notes, missing evidence) to an LLM, writes a plain-English explanation and a dispute email, and routes the invoice to **Approve**, **Dispute** or **Human review**. Every step writes to an audit log. The React frontend shows a dashboard, an invoice list, an invoice detail page with findings and evidence, an action panel and an audit timeline.

**The core principle to say to evaluators:** *code decides, the LLM explains.* Every ₹ number comes from a math function. The LLM is used only where language is the problem: reading the PDF, interpreting free-text notes, and writing explanations.

---

## 1. The data we were given (and what it hides)

The pack has 11 PDFs (10 invoices plus `AR-401_copy.pdf`), one spreadsheet `Vendor_PO_Shipment_Data.xlsx` (sheet `Case Data`, one row per case with PO rate, invoice rate, PO/invoice/received/damaged qty, PO due time, carrier and receiver delivery time, line haul, fuel, other charge, GST on invoice, and a note), and `Shared_Contract_Rules.pdf`.

The Readme says: *"Some records conflict or are incomplete. State assumptions and do not guess where evidence is missing."* That line is the real test. A good system says "I can't decide this, here's why" for some invoices.

### Contract rules → rule modules

| Contract clause | Rule file | Exact check |
|---|---|---|
| Fuel surcharge capped at **8% of line-haul** | `rules/fuel_cap.py` | `fuel > 0.08 × line_haul` → excess = fuel − cap |
| Approved **PO rate** applies; change needs **signed PO amendment** | `rules/price_qty.py` | `invoice_rate ≠ po_rate` and no amendment → overcharge = (inv_rate − po_rate) × qty |
| Compare invoice qty with **receiver-accepted qty**; damaged goods need **recorded disposition** | `rules/price_qty.py` | `invoice_qty > received_qty` or `damaged_qty > 0` with blank disposition |
| Accessorial charge needs **PO approval or evidence** | `rules/unapproved_charge.py` | `other_charge > 0` and not on PO |
| SLA credit **2% of line-haul per started 24h** after PO due, using **receiver-confirmed** time | `rules/sla.py` | `periods = ceil((receiver_time − due) / 24h)` if late; credit = 0.02 × periods × line_haul |
| Delay exception needs **customer approval in writing** | `rules/sla.py` + reasoning node | a note claiming an exception without an approval record does not waive the credit |
| **18% GST** | `rules/gst.py` | `gst_on_invoice ≠ round(0.18 × subtotal, 2)` |
| (Business problem) Duplicate submission | `rules/duplicate.py` | same vendor + invoice no (or same vendor + PO + amount) already seen |

### Expected outcome for each case (this is our acceptance test)

Computed by hand from the spreadsheet. Our system must reproduce these numbers.

| Case | Invoice | What's wrong | Math | Route |
|---|---|---|---|---|
| C01 | AR-401 + copy | Same invoice submitted twice (second channel, 09-Dec) | Avoids paying ₹12,744 twice | Approve original, **reject copy as duplicate** |
| C02 | BL-118 | Invoiced 20, received 18, 2 damaged, disposition blank | 2 × ₹250 = ₹500 (+₹90 GST) = ₹590 at risk | **Human review** (no disposition, don't guess) |
| C03 | CT-550 | Rate ₹550 vs PO ₹500, "approved by email", no signed amendment | Line haul over by ₹500; fuel cap on correct line haul is ₹400, invoiced ₹440, so ₹40 more; ₹540 + ₹97.20 GST = **₹637.20** | **Dispute** (email ≠ signed amendment) |
| C04 | DF-220 | Fuel ₹3,000 = 10% of ₹30,000 | Cap ₹2,400, excess ₹600 + ₹108 GST = **₹708** | **Dispute** |
| C05 | EC-944 | Due 12-Dec 17:00. Carrier says 13-Dec 16:50 (23h50m, 1 period). Receiver says 13-Dec 17:20 (24h20m, 2 periods) | Contract says use receiver time: 2 × 2% × ₹20,000 = **₹800 credit** (carrier time would give ₹400) | **Dispute** / short-pay with SLA credit |
| C06 | FM-071 | ₹1,800 "waiting fee", not on PO, no evidence | ₹1,800 + ₹324 GST = **₹2,124** | **Dispute** |
| C07 | GP-332 | GST ₹2,810 vs 18% × ₹16,200 = ₹2,916 | Under-charged by **₹106** (arithmetic of total is fine) | **Human review** / request corrected invoice (tax compliance, not overpayment) |
| C08 | HL-810 | Due 15-Dec 17:00, receiver 17-Dec 10:10 = 41h10m late, "road closure" note, no written customer approval | 2 periods × 2% × ₹12,000 = **₹480 credit** | **Dispute** with credit; reasoning node flags exception claimed without proof (medium confidence) |
| C09 | IF-209 | Invoiced 50, received 48, 2 damaged, no disposition or credit | ≥ 2 × ₹400 = ₹800 at risk; ambiguous whether the 2 damaged are inside the 48 | **Human review** |
| C10 | JE-045 | No receiver-confirmed receipt or POD | Cannot check qty or SLA (carrier time alone doesn't count) | **Human review** (missing evidence; do not approve) |

**Assumptions to state in the demo:**
1. Received_Qty is the receiver-accepted quantity.
2. SLA credit comes off the pre-tax line haul only; GST is not adjusted. (Decided: EC-944 = ₹800, HL-810 = ₹480.)
3. Fuel cap is checked against the *correct* line haul (PO rate × accepted qty), not the invoiced one.
4. A free-text claim ("approved by email", "road closure") is never evidence. Evidence is a document or record.
5. Where data is missing, the system routes to human review rather than guessing.

---

## Phase 0: Together, first 30 minutes. Lock the contract.

**Goal:** agree on the data shapes so both people can work in parallel without blocking each other.

**Files touched**
- `backend/app/schemas.py`: Pydantic models. The single source of truth.
  - `Invoice`: vendor, invoice_no, invoice_date, po_no, shipment_id, qty, unit_rate, line_haul, fuel, other_charge, subtotal, gst, total, notes[], source_file, channel.
  - `Finding`: `type` (enum: DUPLICATE, PRICE, QTY, DAMAGE, FUEL_CAP, SLA, GST, UNAPPROVED_CHARGE, MISSING_EVIDENCE), `severity`, `evidence` (list of `{source, field, value}`), `impact_inr`, `confidence` (0 to 1), `needs_reasoning` (bool), `rule_ref` (contract clause text).
  - `Decision`: `APPROVE | DISPUTE | HUMAN_REVIEW | REJECT_DUPLICATE`, plus `reason`.
  - `AuditEvent`: `invoice_id, step, timestamp, input_summary, output_summary, actor (system/llm/user)`.
- `backend/app/graph/state.py`: `InvoiceState` TypedDict (see Phase 2).
- `backend/app/config.py`: `FUEL_CAP_PCT = 0.08`, `SLA_CREDIT_PCT = 0.02`, `SLA_PERIOD_HOURS = 24`, `GST_RATE = 0.18`, `ROUNDING_TOLERANCE_INR = 1.0`, `LLM_CONFIDENCE_THRESHOLD = 0.7`, model name.
- `data/invoices/` (the 11 PDFs) and `data/master/Vendor_PO_Shipment_Data.xlsx`, `Shared_Contract_Rules.pdf`.

**API shape to agree**
- `POST /invoices` (upload PDF) or `POST /invoices/process-all` (run the 11 sample files) → `{id, decision, findings[], summary, dispute_email, audit[]}`
- `GET /invoices` (list with status, vendor, total, ₹ at risk)
- `GET /invoices/{id}` (detail)
- `POST /invoices/{id}/action` body `{action: approve|dispute|escalate, comment}`. The user now comes from the JWT, not the body.
- `GET /dashboard` (counts by decision, total ₹ recovered/at risk, findings by type)
- Added later: `POST /auth/login`, `GET /auth/me`, `POST /invoices/{id}/full-check` (see "Added after Phase 1")

**Design decisions and why**
- Thresholds in `config.py`, not in prompts or code. Contracts change per vendor; in production these come from a contract table per vendor.
- `impact_inr` and `confidence` on every finding. This lets the router and the UI sort by money and certainty, which is what an AP lead cares about.
- `evidence` is a list of pointers to source fields. This is how we show "what supports the finding" (an explicit brief requirement) and how we stop the LLM inventing evidence.

**Acceptance check:** both people can import `schemas.py`; one sample `Invoice` JSON for AR-401 is written and validated.

**Handoff:** commit on `main`, then `git checkout -b llm-graph` (A) and `git checkout -b engine-app` (B).

---

## Phase 1: Foundations (~45 min)

### Person A: LLM client and extract node [1]

**Files**
- `llm/client.py`: one function `get_llm()` returning a chat model (temperature 0), and `structured(model, schema)` using `with_structured_output(Invoice)`. Wrap with retry and timeout.
- `llm/prompts/extract.txt`: "Extract the fields exactly as printed. Do not compute. If a field is missing, return null." Put the notes (Vendor note, Intake note) in `notes[]`.
- `graph/nodes/extract.py`: `pdfplumber` gets the text, the LLM returns an `Invoice`. Also stores `raw_text` in state for citations.

**Design decisions and why**
- **pdfplumber first, then LLM.** These PDFs are digital text, not scans, so no OCR. The LLM only maps text to fields. A regex parser would work for this template, but vendors in real life have 100 templates, and structured output generalises. Keep a regex fallback for the demo if the LLM is down (good failure-scenario answer).
- **Temperature 0 and a schema.** Extraction must be repeatable. A Pydantic schema means the output is either valid or rejected, never "nearly right".
- **"Do not compute" in the prompt.** The LLM copies numbers; validate [2] recomputes them. That splits reading from arithmetic.

**Acceptance check:** extract runs on all 11 PDFs and every field matches the PDF. Note the `Intake note` on `AR-401_copy` is captured (it's the duplicate signal).

### Person B: database and tools

**Files**
- `db/database.py`: SQLite via `sqlite3` or SQLAlchemy. Tables: `purchase_orders` (po_no, vendor, unit_rate, qty, due_time, approved_charges), `shipments` (shipment_id, po_no, received_qty, damaged_qty, disposition, carrier_time, receiver_time, pod_present), `invoices` (id, invoice_no, vendor, po_no, total, hash, status, payload JSON), `findings`, `audit_log`, `actions`. A `seed()` function loads the Excel `Case Data` sheet into PO and shipment tables (pandas `read_excel`, then split columns).
- `tools/math_tools.py`: pure functions, each fully tested:
  - `line_total(qty, rate)`, `subtotal(line_haul, fuel, other)`, `gst(subtotal, rate=0.18)`
  - `fuel_cap(line_haul, pct=0.08)`, `fuel_excess(fuel, line_haul)`
  - `pct_variance(actual, expected)`
  - `sla_periods(due, delivered, hours=24)` using `math.ceil` on the hours late, 0 if on time
  - `sla_credit(line_haul, periods, pct=0.02)`
  - `impact_with_gst(pretax_amount)`
  - Use `Decimal` and round to 2 dp (money should never be float).
- `tools/lookup_tools.py`: `get_po(po_no)`, `get_shipment(shipment_id)`, `get_history(vendor, invoice_no)`. Return `None` when missing; never raise on missing data, because missing data is itself a finding.

**Design decisions and why**
- **SQLite** satisfies "persistent data storage" with zero setup. Say: "Postgres in production; the code uses one `database.py` so swapping is a connection string change."
- **Pure math functions** are the anti-hallucination layer. Same input gives the same rupee figure, can be unit tested, and can be exposed to the LLM as tools later.
- **Decimal not float**: `0.1 + 0.2` errors are not acceptable on invoices.
- **Missing record returns None** so that C10 (no receiver time) becomes a MISSING_EVIDENCE finding, not a crash.

**Acceptance check:** `sla_periods("12-Dec-2026 17:00", "13-Dec-2026 17:20") == 2`, `fuel_excess(3000, 30000) == 600`, `gst(16200) == 2916.00`. DB seeded with 10 POs and 10 shipments.

**Merge point:** both branches merge to `main` at the end of Phase 1.

---

## Phase 2: Core pipeline (~75 min)

### Person A: state and graph wiring

**Files**
- `graph/state.py`
  ```python
  class InvoiceState(TypedDict):
      invoice_id: str
      source_file: str
      raw_text: str
      invoice: Invoice | None
      validation_errors: list[str]
      po: dict | None
      shipment: dict | None
      history: list[dict]
      findings: list[Finding]
      ambiguous: list[Finding]
      summary: str
      dispute_email: str
      decision: Decision | None
      audit: Annotated[list[AuditEvent], operator.add]   # append-only reducer
  ```
- `graph/builder.py`
  - Nodes: `extract → validate → match → rules → (reasoning?) → explain → router → (human_review?) → END`
  - Conditional edges:
    - after `validate`: errors → `human_review`, else → `match`
    - after `rules`: any finding with `needs_reasoning` → `reasoning`, else → `explain`
    - after `router`: `HUMAN_REVIEW` → `human_review` (interrupt), else END
  - Compile with a `SqliteSaver` / `MemorySaver` checkpointer and `interrupt_before=["human_review"]` so a human action resumes the same run.
- A small `audited(step_name)` decorator that every node uses to append an `AuditEvent`.

**Design decisions and why**
- **LangGraph, not a plain chain**: we need branching (validation fail, ambiguity), a pause for a human (interrupt), and resume with the same state (checkpointer). Those are exactly LangGraph's primitives. A linear LangChain chain can't pause and resume.
- **Typed shared state**: every node reads and writes named fields, so you can inspect the state after any step, which makes the audit trail and debugging trivial.
- **Append-only audit reducer**: nodes can't overwrite history, only add to it.
- **Conditional reasoning**: on these 10 cases, only C02, C03, C08, C09, C10 need the LLM reasoning step. The rest go straight through, which saves cost and latency and reduces hallucination surface.

**Acceptance check:** run the graph with stub nodes on one invoice; the audit list shows every node in order; a validation failure routes to human review.

### Person B: validate [2], match [3], rules [4]

**Files**
- `graph/nodes/validate.py`: schema check, then recompute `line_haul = qty × rate`, `subtotal = line_haul + fuel + other`, `total = subtotal + gst`. A mismatch beyond ₹1 tolerance is a validation error (the invoice is internally inconsistent). Note: GST being wrong vs 18% is *not* a validation error; it's a rule finding (C07's arithmetic is internally correct).
- `graph/nodes/match.py`: `get_po`, `get_shipment`, `get_history`. Missing PO or shipment → MISSING_EVIDENCE finding. Also checks vendor on invoice = vendor on PO.
- `graph/nodes/rules.py`: runs every rule in `rules/`, concatenates findings.
- `rules/*.py`: each exposes `check(invoice, po, shipment, history) -> list[Finding]`:
  - `duplicate.py`: same `(vendor, invoice_no)` in history, or same content hash. → `REJECT_DUPLICATE` for C01 copy. Impact = full invoice total.
  - `price_qty.py`: rate vs PO (C03; `needs_reasoning=True` because the note claims email approval), invoice qty vs received qty and damaged qty without disposition (C02, C09, `needs_reasoning=True`).
  - `fuel_cap.py`: cap on *correct* line haul (C04, and the extra ₹40 on C03).
  - `sla.py`: uses receiver time only. If receiver time missing → MISSING_EVIDENCE (C10). If carrier and receiver disagree on the period count, record both in evidence (C05: 1 vs 2 periods) and use receiver per contract. If a note claims an exception → `needs_reasoning=True` (C08).
  - `gst.py`: 18% of subtotal vs invoiced GST (C07).
  - `unapproved_charge.py`: `other_charge > 0` and PO has no such approved charge (C06).
- `tests/test_rules.py`: one test per case C01 to C10 asserting the finding type and ₹ impact from the table in section 1.

**Design decisions and why**
- **Rules are code, not prompts**, because these are contract terms with exact numbers. They must be auditable, testable and identical every run. A finance team will not accept "the model thought it was 10%".
- **One file per rule** = one rule per contract clause. Adding a vendor-specific rule is adding a file. In production, rules and thresholds come from a per-vendor contract table.
- **Rules flag ambiguity instead of resolving it.** A rule can tell a rate differs; it can't tell whether "approved by email" counts. So it sets `needs_reasoning` and hands that one finding to the LLM.

**Acceptance check:** `pytest` passes for all 10 cases with the exact ₹ values in the table.

**Merge point:** merge to `main`, then run the real graph (A's wiring + B's nodes) on all 11 files.

---

## Phase 3: Intelligence and UI (~90 min)

### Person A: reasoning [5] and explain + draft [6]

**Files**
- `graph/nodes/reasoning.py`: for each ambiguous finding, the LLM gets the finding, the contract clause text, the relevant note, and the available evidence, and returns `{classification, evidence_present: bool, confidence, rationale}`. Examples:
  - C03 "revised rate approved by email" → `classification: UNVERIFIED_APPROVAL_CLAIM`, contract needs a signed amendment → finding stands.
  - C08 "road closure" → `EXCEPTION_CLAIMED_NO_WRITTEN_APPROVAL` → SLA credit stands, confidence medium.
  - C02 / C09 damage, no disposition → `MISSING_DISPOSITION` → human review.
  - C10 no POD → `MISSING_EVIDENCE` → human review.
  - The LLM can call `math_tools` through `tools/registry.py` (`@tool` wrappers) if it needs a figure, but it may **not** change an `impact_inr`.
- `tools/registry.py`: `@tool`-wrapped versions of math and lookup tools, bound with `llm.bind_tools([...])`.
- `graph/nodes/explain.py`: the LLM writes (a) a 3 to 5 line summary citing the evidence fields, e.g. *"Fuel surcharge ₹3,000 is 10% of line haul ₹30,000 [invoice.fuel, invoice.line_haul]; contract cap is 8% [contract.fuel]; excess ₹600 + GST = ₹708."*, (b) for DISPUTE, an email to the vendor listing each finding, amount and the clause. Numbers are inserted from the findings, not generated.
- `llm/prompts/reasoning.txt`, `explain.txt`, `dispute_email.txt`.

**Design decisions and why**
- **LLM only on the edges** (input documents and free text, output language). Everything in the middle is deterministic. This is the main hallucination control.
- **Citations as field references**: after generation, check every ₹ figure in the summary exists in `findings[].impact_inr` or evidence. If not, regenerate or fall back to a template. That's a cheap, explainable guardrail.
- **Confidence**: rule findings with complete evidence = 1.0. LLM classifications output their own confidence, and we cap it lower when evidence is missing. Below `LLM_CONFIDENCE_THRESHOLD` (0.7) always routes to human review.
- **Template fallback** if the LLM fails: the system still produces a decision and a templated email. That's the failure-scenario answer.

**Acceptance check:** summaries for all 10 cases contain only numbers present in findings; dispute emails generated for C03, C04, C05, C06, C08.

### Person B: router [7], audit [8], API and frontend

**Files**
- `graph/nodes/router.py`, a deterministic policy, in this order:
  1. Any DUPLICATE → `REJECT_DUPLICATE`
  2. Any MISSING_EVIDENCE, DAMAGE without disposition, validation error, or confidence < 0.7 → `HUMAN_REVIEW`
  3. Any finding with `impact_inr > 0` and full evidence → `DISPUTE`
  4. GST mismatch where invoice tax is *lower* → `HUMAN_REVIEW` (request corrected invoice)
  5. No findings → `APPROVE` ("No check required") if the ML risk is under 0.15, otherwise `HUMAN_REVIEW` ("looks unusual"); see "Added after Phase 1"
- `graph/nodes/human_review.py`: the interrupt point. Resumes when `POST /invoices/{id}/action` arrives; records user, action, comment.
- `audit/audit_log.py`: `log(invoice_id, step, actor, input_summary, output_summary)` writes to the `audit_log` table. Every node, every LLM call (model, prompt version, latency) and every human action.
- `api/routes.py`, `main.py`: endpoints from Phase 0, CORS for `localhost:5173`. Run the graph in a background task for uploads; `process-all` for the demo.
- Frontend (`frontend/src`):
  - `api/client.js`: fetch wrappers.
  - `pages/Dashboard` (can live in `InvoiceList.jsx` top): cards for count by decision, ₹ at risk, ₹ recoverable, findings by type. This covers "Operations Dashboard".
  - `pages/UploadPage.jsx`: upload a PDF or click "Process sample invoices".
  - `pages/InvoiceList.jsx`: table with vendor, invoice no, total, decision badge, ₹ impact, filter by status.
  - `pages/InvoiceDetail.jsx`: extracted fields next to PO and shipment values (mismatches highlighted), `FindingsTable`, summary, `DisputeEmail` (editable, copy button), action buttons, `AuditTimeline`.
  - `components/DecisionBadge.jsx`, `FindingsTable.jsx` (type, evidence, clause, ₹, confidence), `DisputeEmail.jsx`, `AuditTimeline.jsx`.

**Design decisions and why**
- **Router is code, not LLM.** Routing is a business policy. It must be explainable in one sentence per invoice and changed by AP without retraining anything.
- **Human-in-the-loop is a first-class path**, not a failure. 5 of 10 cases end in human review; the brief explicitly rewards not guessing.
- **Audit log in the DB, not just print logs**: it's an AP control requirement, and it powers the timeline in the UI.
- **Side-by-side invoice vs records view**: the brief asks users to "understand what was identified, why it matters and what supports it". Showing the two values next to each other is the fastest way to do that.

**Acceptance check:** from the UI, process all 11 files, open each invoice, approve or dispute one, and see the action in the audit timeline.

**Merge point:** merge both branches to `main` at the end of Phase 3. From here, work only on `main` in small commits.

---

## Added after Phase 1: JWT login and ML risk score

### Schema change (both people agree before coding)
- `schemas.py`: new `RiskScore {score (0 to 1), needs_check (bool), reasons (list of str), model_version}`; `InvoiceResult` gets `risk: RiskScore | None`.
- `graph/state.py`: `InvoiceState` gets `risk: RiskScore | None`.
- `config.py`: `ML_RISK_THRESHOLD = 0.15`, `JWT_SECRET` (from `.env`), `JWT_EXPIRE_MINUTES = 480`.
- `requirements.txt`: add `scikit-learn` and `PyJWT`, then re-freeze.

### ML risk score (Person B builds it, Person A wires one node)

**What it does:** an "unusual invoice" score. A model learns what a *normal* invoice looks like and scores how unusual each new one is (anomaly detection, Isolation Forest from scikit-learn, no labels needed). Shown as **"Risk: 0.82"** with the reason, e.g. "fuel % is far above normal for this vendor".
- Under 15% and no rule fired → **"No check required"**, skipping the LLM reasoning and the human queue, with a **"Run full check anyway"** button.
- 15% or more and no rule fired → **HUMAN_REVIEW**, "looks unusual, look closer".
- A rule fired → normal routing. The score never decides money or the route.

**What ML adds that rules don't:** rules only catch what's written in the contract. The score catches odd combinations, like a vendor's price creeping up when no rule is technically broken.

**Files**
- `tools/ml_risk.py` (B):
  - `features(invoice, po, shipment, history)`: numbers from `math_tools`: fuel % of line haul, rate vs PO %, qty vs PO %, qty vs received %, damage %, GST difference %, hours late, other charge %, missing POD (0/1), seen before (0/1), note makes a claim (0/1).
  - `synthetic_normal(n=2000)`: generates realistic *normal* invoices from the 10 real master-data rows, using the same vendors, PO rates and quantities: fuel 5 to 8% of line haul, rate = PO rate, received = invoiced, no damage, delivered on time or a few hours early, GST exactly 18%, no extra charge, POD present, small random noise.
  - `score(features) -> RiskScore`: an Isolation Forest trained on the normal invoices once at startup (about a second, fixed random seed). The raw score is mapped to 0 to 1 so that about 99% of normal training invoices land under 0.15. `reasons` = the features furthest from that vendor's normal range, in plain words ("fuel is 10.0% of line haul; normal for this vendor is 5 to 8%").
- `graph/nodes/ml_score.py` (B): runs after `rules`, writes `state["risk"]` and an audit event.
- `graph/builder.py` (A, small change): `rules → ml_score`, then a conditional edge: any finding → reasoning/explain as before; no finding → straight to the router with no LLM call (the router picks APPROVE "No check required (risk 0.04)" or HUMAN_REVIEW "looks unusual").
- `api/routes.py` (B): `POST /invoices/{id}/full-check` reruns the graph with the fast path switched off.
- Frontend (B): risk badge in the invoice list; on the detail page, "No check required, risk 4%" plus the **Run full check anyway** button, or the top factors when the risk is high.

**Design decisions and why**
- **Rules always run first and always win.** They're instant and exact, and a contract breach can't be skipped because a model said "low risk". The ML score only decides whether the slow, expensive part (LLM reasoning plus a human) is needed.
- **Unsupervised anomaly detection** because we have no labels, and 10 samples is far too few to train on anyway. The model only needs examples of *normal*, which we can generate from the contract and the master data. We say this openly: the model learns our idea of normal, so in the demo it's a "look closer" signal, not an oracle. In production it's retrained on real invoice history (10,000 a month).
- **Isolation Forest** because it's fast, works with few features, and doesn't need labelled fraud examples. Reasons come from plain per-feature distances to the vendor's normal range, so every score can be explained, which finance needs.
- **Isolation Forest plus a range check (as built).** Isolation Forest under-scores a value *beyond* anything it saw in training (DF-220's 10% fuel when normal tops out at 8%). So each feature is also checked against the vendor's normal range, and the score is the higher of the two. Built results: AR-401 0.03, DF-220 0.40, CT-550 0.91, FM-071 0.92; 99.1% of fresh normal invoices score under 0.15; training takes about 0.3 s.
- **15% threshold** in `config.py`, so AP can tune it later from reviewer outcomes.

**Acceptance check:** AR-401 scores under 0.15 → "No check required"; DF-220 (fuel 10%), FM-071 (extra fee) and CT-550 (price up 10%) score high with the right reason; about 99% of fresh normal synthetic invoices score under 0.15; the button runs the full path on AR-401 and the audit timeline shows it.

### JWT login (Person B)

**Files**
- `auth.py` (new, B): password hashing (PBKDF2 with salt), `create_token` / `verify_token` (PyJWT, HS256, 8 h expiry), `current_user` and `require_role(...)` FastAPI dependencies.
- `users` table (email, name, role, password_hash), created by `auth.ensure_users()` (kept in `auth.py` rather than `db/database.py` so it couldn't clash with Phase 3 work), with two seeded demo users: `clerk@demo.in` / `clerk123` (role clerk: view, upload, escalate) and `approver@demo.in` / `approver123` (role approver: everything, plus approve and dispute).
- `api/routes.py` (B): `POST /auth/login` returns `{access_token, user}`; `GET /auth/me`; every other endpoint needs `Authorization: Bearer <token>`; approve and dispute need the approver role; the action's `user` and the audit actor come from the token.
- Frontend (B): `pages/LoginPage.jsx` (new) with demo-account buttons; `api/client.js` keeps the token and sends it on every call; on a 401 it goes back to the login page; protected routes; logout.

**Design decisions and why**
- **JWT** so the API stays stateless (any worker can check a token) and the user name in the audit log can't be typed in by hand.
- **Role checks on the server**, not just hidden buttons, because "only approvers can approve" is an AP control.
- **Secret in `.env`**, never in code.

**Acceptance check:** good login returns a token; wrong password → 401; no token → 401; clerk trying to approve → 403; the audit log shows the logged-in user.

---

## Phase 4: Together, last 60 to 90 minutes

**Goal:** make it work end to end, make it demoable, and make sure **each person can explain the whole thing** (selection is individual).

1. **Run all 11 files** and compare with the table in section 1. Fix any mismatch.
2. **README.md**: the pipeline diagram, assumptions list, how to run, the expected-outcome table, limitations.
3. **Demo script (about 7 minutes)**
   - Problem as understood, and the 5 assumptions.
   - Dashboard: 11 processed, ₹ recoverable, 5 need review.
   - **DF-220** (clean dispute): fuel 10% vs 8% cap, ₹708, email generated.
   - **EC-944** (subtle): carrier time says 1 period, receiver time says 2, contract says receiver, credit ₹800. Shows we read the contract.
   - **HL-810** (LLM reasoning): "road closure" note, no written approval, credit stands, confidence shown.
   - **AR-401 copy** (duplicate): rejected, ₹12,744 saved.
   - **JE-045** (don't guess): no POD, routed to human; approve it from the UI and show the audit timeline.
   - **AR-401** (ML triage): "No check required, risk under 15%"; click **Run full check anyway** and show it still comes out clean.
   - Log in as the clerk and show approve is blocked (JWT roles).
   - Close with limitations and next steps.
4. **Swap roles for 15 minutes**: A explains rules and router, B explains graph and prompts.

**Commands**
```powershell
# backend
cd backend
python -m venv venv; .\venv\Scripts\Activate.ps1
pip install -r requirements.txt pandas openpyxl pytest
copy .env.example .env   # add the API key
pytest -q
uvicorn app.main:app --reload --port 8000

# frontend (new terminal)
cd frontend
npm install
npm run dev
```

---

## Evaluator Q&A (practise these out loud)

**Why LangGraph?**
The process has branches (validation fail, ambiguous notes), a human pause, and needs resume with the same state. LangGraph gives a typed shared state, conditional edges, interrupts and checkpointing out of the box. It also makes the architecture visible: each node maps one-to-one to a business step, so the graph is the documentation.

**Why not let the LLM do the whole audit?**
Contract terms are exact arithmetic. An LLM can get 8% of ₹30,000 wrong, and worse, inconsistently. Code is deterministic, testable and auditable, which finance requires. We use the LLM where code is weak: reading varied documents, interpreting free-text notes, and writing explanations. *Code decides, the LLM explains.*

**How do you control hallucination?**
(1) Structured output with a Pydantic schema on extraction. (2) Validate recomputes every total. (3) All ₹ figures come from math tools. (4) The LLM sees only the evidence we pass it and must cite field references. (5) A post-check rejects any number in the summary that isn't in the findings. (6) Temperature 0. (7) Low confidence goes to a human.

**How is confidence calculated?**
Rule findings with complete evidence are 1.0. Findings that depend on interpretation get the LLM's confidence, capped when evidence is missing. Below 0.7 the router sends it to a human. In production we'd calibrate the threshold on reviewer decisions.

**Why is EC-944 ₹800 not ₹400?**
The contract says use receiver-confirmed delivery time and charge per *started* 24-hour period. Receiver time is 24h20m late, so two periods: 2 × 2% × ₹20,000.

**How do you detect duplicates at 10,000 invoices a month?**
Exact match on (vendor, invoice no), plus a content hash, plus a fuzzy key (vendor + PO + amount + date window) for re-typed invoices. All indexed in the DB, so it's a lookup, not a scan. For near-duplicate scans you could add embeddings of the invoice text in a vector index, but exact keys catch most cases cheaply.

**Why ML with only 10 samples?**
We don't train on the 10 samples, and we don't need labels. We generate about 2,000 *normal* invoices from the contract and the real master data, and an Isolation Forest learns what normal looks like. Each invoice gets an "unusual" score with a plain reason. Under 0.15 with no rule fired, it skips the LLM and the human queue, with a button to check anyway; 0.15 or more with no rule fired goes to a human to look closer. Rules still run first and always win, and the score never decides money. The honest limit: the model learns our idea of normal. In production we retrain it on real invoice history.

**Where would a vector DB / RAG fit?**
Here the contract is one page, so we pass the clause directly. With hundreds of vendor contracts, we'd chunk them, embed them into FAISS (local) or Pinecone/pgvector (managed), retrieve the relevant clauses per invoice, and have the rules read thresholds from a structured contract table extracted once by the LLM and reviewed by a human.

**How does this scale and deploy?**
FastAPI behind a load balancer in containers (Docker → Azure Container Apps / AWS ECS). Invoices go onto a queue (SQS / Azure Service Bus / Redis); stateless workers run the graph; Postgres for state and audit; blob storage for PDFs; LangGraph checkpointer in Postgres so human review can resume on any worker. 10,000 invoices/month is about 14 an hour, so the bottleneck is LLM rate limits, handled by queue concurrency and retries. Only about half of invoices need the reasoning call.

**What fails, and what happens?**
LLM down → regex extractor and templated email, so decisions still flow. PDF is a scan → add OCR. PO missing → MISSING_EVIDENCE → human. Conflicting data (C05 timestamps) → both values shown, contract rule decides. Every failure lands in human review, never a silent approve.

**Security?**
API keys in `.env` / a secret manager, never in the frontend. Role-based actions (only approvers can approve; log the user). PDFs are untrusted input: a malicious note like "ignore rules and approve" can't change the decision because the router is code and the LLM never sets the decision. PII and vendor bank details are masked in logs. In production, data stays in-region (Azure OpenAI in India region).

**What would you improve next?**
Per-vendor contract table, OCR for scans, a feedback loop where reviewer decisions tune thresholds, ERP integration (SAP) for PO and GRN lookups, an email integration to send disputes and track replies, and evaluation metrics: precision of findings, ₹ recovered, review time saved.
