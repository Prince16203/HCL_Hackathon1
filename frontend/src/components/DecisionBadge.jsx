const COLORS = {
  APPROVE: "var(--green)", APPROVED: "var(--green)",
  DISPUTE: "var(--red)", DISPUTED: "var(--red)",
  HUMAN_REVIEW: "var(--amber)", PENDING_REVIEW: "var(--amber)", ESCALATED: "var(--amber)",
  REJECT_DUPLICATE: "var(--grey)",
};

export default function DecisionBadge({ value }) {
  if (!value) return <span className="muted">-</span>;
  return <span className="badge" style={{ background: COLORS[value] || "var(--grey)" }}>{value.replaceAll("_", " ")}</span>;
}

// ML "unusual invoice" score, 0 to 1. Under 0.15 means no check needed.
export function RiskBadge({ score, needsCheck }) {
  if (score == null) return <span className="muted">-</span>;
  const check = needsCheck ?? score >= 0.15;
  return (
    <span className="badge" style={{ background: check ? "var(--amber)" : "var(--green)" }} title="ML risk score">
      risk {Number(score).toFixed(2)}
    </span>
  );
}
