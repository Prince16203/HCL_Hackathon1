import { useEffect, useState } from "react";
import { api, go, inr } from "../api/client.js";
import DecisionBadge, { RiskBadge } from "../components/DecisionBadge.jsx";

function Stat({ label, value }) {
  return <div className="card stat"><div className="v">{value}</div><div className="l">{label}</div></div>;
}

export default function InvoiceList() {
  const [stats, setStats] = useState(null);
  const [rows, setRows] = useState([]);
  const [filter, setFilter] = useState("ALL");
  const [err, setErr] = useState("");

  const load = () => Promise.all([api.stats(), api.list()]).then(([s, l]) => { setStats(s); setRows(l); setErr(""); }).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);

  const shown = filter === "ALL" ? rows : rows.filter((r) => r.decision === filter || r.status === filter);
  const c = stats?.counts || {};

  return (
    <>
      {err && <p className="err">{err}. Is the backend running on port 8000?</p>}
      <div className="grid">
        <Stat label="Invoices processed" value={stats?.total_invoices ?? 0} />
        <Stat label="Approve" value={c.APPROVE ?? 0} />
        <Stat label="Dispute" value={c.DISPUTE ?? 0} />
        <Stat label="Needs human review" value={c.HUMAN_REVIEW ?? 0} />
        <Stat label="Duplicates blocked" value={c.REJECT_DUPLICATE ?? 0} />
        <Stat label="Recoverable (disputes)" value={inr(stats?.recoverable_inr)} />
        <Stat label="At risk (review + duplicates)" value={inr(stats?.at_risk_inr)} />
      </div>

      {stats?.findings_by_type && Object.keys(stats.findings_by_type).length > 0 && (
        <div className="card">
          <strong>Findings by type</strong>
          <div className="row" style={{ marginTop: 8 }}>
            {Object.entries(stats.findings_by_type).map(([k, v]) => <span key={k} className="badge" style={{ background: "#5b6b8c" }}>{k}: {v}</span>)}
          </div>
        </div>
      )}

      <div className="card">
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
          <strong>Invoices</strong>
          <div className="row">
            <select value={filter} onChange={(e) => setFilter(e.target.value)}>
              {["ALL", "APPROVE", "DISPUTE", "HUMAN_REVIEW", "REJECT_DUPLICATE", "PENDING_REVIEW", "APPROVED", "DISPUTED", "ESCALATED"].map((f) => <option key={f}>{f}</option>)}
            </select>
            <button className="secondary" onClick={load}>Refresh</button>
          </div>
        </div>
        {rows.length === 0 ? (
          <p className="muted">No invoices yet. Go to <a href="#/upload">Process invoices</a>.</p>
        ) : (
          <table>
            <thead><tr><th>File</th><th>Vendor</th><th>Invoice no</th><th>Total</th><th>Decision</th><th>Status</th><th>Risk</th><th>₹ impact</th><th>Issues</th></tr></thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.id} className="click" onClick={() => go(`/invoice/${r.id}`)}>
                  <td>{r.id}</td><td>{r.vendor}</td><td>{r.invoice_no}</td><td>{inr(r.total)}</td>
                  <td><DecisionBadge value={r.decision} /></td><td><DecisionBadge value={r.status} /></td>
                  <td><RiskBadge score={r.risk_score} /></td>
                  <td>{inr(r.at_risk_inr)}</td><td className="muted">{r.finding_types.join(", ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
