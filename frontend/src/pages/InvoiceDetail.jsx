import { useEffect, useState } from "react";
import { api, inr } from "../api/client.js";
import DecisionBadge, { RiskBadge } from "../components/DecisionBadge.jsx";
import FindingsTable from "../components/FindingsTable.jsx";
import DisputeEmail from "../components/DisputeEmail.jsx";
import AuditTimeline from "../components/AuditTimeline.jsx";

const COMPARE = [
  ["unit_rate", "po", "unit_rate", "Unit rate"],
  ["qty", "po", "qty", "Quantity (PO)"],
  ["qty", "shipment", "received_qty", "Quantity (received)"],
  [null, "shipment", "damaged_qty", "Damaged qty"],
  [null, "po", "due_time", "PO due time"],
  [null, "shipment", "carrier_time", "Carrier delivery"],
  [null, "shipment", "receiver_time", "Receiver delivery"],
];

export default function InvoiceDetail({ id, user }) {
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState("");

  useEffect(() => { api.get(id).then(setD).catch((e) => setErr(e.message)); }, [id]);

  const call = async (label, fn) => {
    setBusy(label); setErr("");
    try { setD(await fn()); setComment(""); } catch (e) { setErr(e.message); } finally { setBusy(""); }
  };
  const act = (action) => call(action, () => api.action(id, action, comment));

  if (err && !d) return <p className="err">{err}</p>;
  if (!d) return <p className="muted">Loading...</p>;
  const inv = d.invoice || {};
  const records = { po: d.po || {}, shipment: d.shipment || {} };
  const risk = d.risk;
  const approver = user?.role === "approver";

  return (
    <>
      <p><a href="#/">← Back to dashboard</a></p>
      <div className="card">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <div>
            <h2 style={{ margin: 0 }}>{inv.invoice_no || d.id} · {inv.vendor}</h2>
            <div className="muted">File {d.source_file} · PO {inv.po_no} · Shipment {inv.shipment_id} · Total {inr(inv.total)}</div>
          </div>
          <div className="row"><DecisionBadge value={d.decision?.outcome} /><span className="muted">status</span><DecisionBadge value={d.status} /></div>
        </div>
        <p style={{ marginBottom: 0 }}><strong>Why:</strong> {d.decision?.reason}</p>
        {d.validation_errors?.length > 0 && (
          <ul className="err" style={{ marginBottom: 0 }}>{d.validation_errors.map((e, i) => <li key={i}>{e}</li>)}</ul>
        )}
      </div>

      {risk && (
        <div className="card">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <div className="row">
              <strong>ML risk score</strong>
              <RiskBadge score={risk.score} needsCheck={risk.needs_check} />
              <span className="muted">{risk.needs_check ? "Looks unusual for this vendor" : "Looks normal for this vendor"}</span>
            </div>
            {d.findings.length === 0 && (
              <button className="secondary" disabled={!!busy} onClick={() => call("full", () => api.fullCheck(id))}>
                {busy === "full" ? "Checking..." : d.full_check ? "Run full check again" : "Run full check anyway"}
              </button>
            )}
          </div>
          {risk.reasons?.length > 0 && <ul style={{ marginBottom: 0 }}>{risk.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>}
          {d.findings.length === 0 && !risk.needs_check && (
            <p className="muted" style={{ marginBottom: 0 }}>
              {d.full_check ? "Full check done: every step ran and it still came out clean." : "No check required. The full check is optional."}
            </p>
          )}
        </div>
      )}

      <div className="card">
        <strong>Summary</strong>
        <pre style={{ marginTop: 8 }}>{d.summary}</pre>
      </div>

      <div className="card">
        <strong>Findings</strong>
        <div style={{ marginTop: 8 }}><FindingsTable findings={d.findings} /></div>
      </div>

      <div className="grid" style={{ gridTemplateColumns: "1fr 1fr" }}>
        <div className="card">
          <strong>Invoice</strong>
          <table style={{ marginTop: 8 }}><tbody>
            {["qty", "unit_rate", "line_haul", "fuel", "other_charge", "subtotal", "gst", "total"].map((k) => (
              <tr key={k}><td className="muted">{k}</td><td>{k === "qty" ? inv[k] : inr(inv[k])}</td></tr>
            ))}
            {(inv.notes || []).map((n, i) => <tr key={i}><td className="muted">note</td><td>{n}</td></tr>)}
          </tbody></table>
        </div>
        <div className="card">
          <strong>Invoice vs records</strong>
          <table style={{ marginTop: 8 }}>
            <thead><tr><th>Check</th><th>Invoice</th><th>Record</th></tr></thead>
            <tbody>
              {COMPARE.map(([ik, src, rk, label]) => {
                const iv = ik ? inv[ik] : null;
                const rv = records[src][rk];
                const bad = ik && rv != null && iv != null && Number(iv) !== Number(rv);
                return (
                  <tr key={label} className={bad ? "mismatch" : ""}>
                    <td className="muted">{label}</td><td>{iv ?? ""}</td><td>{rv ?? <span className="err">not recorded</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <strong>Dispute email</strong>
        <div style={{ marginTop: 8 }}><DisputeEmail email={d.dispute_email} /></div>
      </div>

      <div className="card">
        <strong>Action</strong>
        <div className="row" style={{ marginTop: 8 }}>
          <input style={{ flex: 1 }} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Comment (reason for the decision)" />
          <button disabled={!!busy || !approver} title={approver ? "" : "Only an approver can approve"} style={{ background: "var(--green)" }} onClick={() => act("approve")}>Approve</button>
          <button disabled={!!busy || !approver} title={approver ? "" : "Only an approver can dispute"} style={{ background: "var(--red)" }} onClick={() => act("dispute")}>Dispute</button>
          <button disabled={!!busy} style={{ background: "var(--amber)" }} onClick={() => act("escalate")}>Escalate</button>
        </div>
        {!approver && <p className="muted" style={{ marginBottom: 0 }}>Signed in as a clerk: you can escalate. Approve and dispute need an approver.</p>}
        {d.actions?.length > 0 && (
          <div style={{ marginTop: 8 }} className="muted">
            {d.actions.map((a, i) => <div key={i}>{a.timestamp}: {a.user} chose {a.action}{a.comment ? `: "${a.comment}"` : ""}</div>)}
          </div>
        )}
        {err && <p className="err">{err}</p>}
      </div>

      <div className="card">
        <strong>Audit trail</strong>
        <div style={{ marginTop: 8 }}><AuditTimeline events={d.audit} /></div>
      </div>
    </>
  );
}
