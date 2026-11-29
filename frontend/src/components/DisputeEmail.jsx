import { useEffect, useState } from "react";

export default function DisputeEmail({ email }) {
  const [text, setText] = useState(email || "");
  const [copied, setCopied] = useState(false);
  useEffect(() => setText(email || ""), [email]);
  if (!email) return <p className="muted">No dispute email: nothing to dispute, or the invoice needs human review first.</p>;
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch {}
  };
  return (
    <div>
      <textarea value={text} onChange={(e) => setText(e.target.value)} />
      <div className="row" style={{ marginTop: 8 }}>
        <button className="secondary" onClick={copy}>{copied ? "Copied" : "Copy email"}</button>
        <span className="muted">Draft only. Review before sending to the vendor.</span>
      </div>
    </div>
  );
}
