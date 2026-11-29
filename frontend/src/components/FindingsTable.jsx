import { inr } from "../api/client.js";

export default function FindingsTable({ findings }) {
  if (!findings?.length) return <p className="muted">No issues found against the PO, shipment and contract.</p>;
  return (
    <table>
      <thead>
        <tr><th>Type</th><th>What we found</th><th>Evidence</th><th>Contract clause</th><th>Impact</th><th>Confidence</th></tr>
      </thead>
      <tbody>
        {findings.map((f, i) => {
          const [msg, reasoning] = f.message.split(" | Reasoning: ");
          return (
            <tr key={i}>
              <td><strong>{f.type}</strong><div className="muted">{f.severity}</div></td>
              <td>{msg}{reasoning && <div className="muted" style={{ marginTop: 4 }}>AI reasoning: {reasoning}</div>}</td>
              <td>{f.evidence.map((e, j) => (
                <div key={j}><code>{e.source}.{e.field}</code>: {String(e.value ?? "missing")}</div>
              ))}</td>
              <td className="muted">{f.rule_ref}</td>
              <td>{inr(f.impact_inr)}</td>
              <td style={{ color: f.confidence < 0.7 ? "var(--amber)" : "inherit" }}>{Math.round(f.confidence * 100)}%</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
