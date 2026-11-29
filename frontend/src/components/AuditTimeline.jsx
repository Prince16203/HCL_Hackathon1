export default function AuditTimeline({ events }) {
  if (!events?.length) return <p className="muted">No audit events yet.</p>;
  return (
    <div className="timeline">
      {events.map((e, i) => (
        <div className="ev" key={i}>
          <div><span className="step">{e.step}</span> <span className="muted">· {e.actor} · {new Date(e.timestamp).toLocaleString()}</span></div>
          {e.input_summary && <div className="muted">in: {e.input_summary}</div>}
          <div>{e.output_summary}</div>
        </div>
      ))}
    </div>
  );
}
