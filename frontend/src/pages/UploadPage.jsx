import { useEffect, useState } from "react";
import { api, go } from "../api/client.js";

export default function UploadPage() {
  const [samples, setSamples] = useState([]);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [file, setFile] = useState(null);

  useEffect(() => { api.samples().then(setSamples).catch((e) => setErr(e.message)); }, []);

  const run = async (label, fn, after) => {
    setBusy(label); setErr("");
    try { const r = await fn(); after(r); } catch (e) { setErr(e.message); } finally { setBusy(""); }
  };

  return (
    <>
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Process all sample invoices</h3>
        <p className="muted">Runs every PDF in data/invoices through the pipeline: extract, validate, match, rules, ML risk score, reasoning, explain, router. This clears earlier results.</p>
        <button disabled={!!busy} onClick={() => run("all", api.runAll, () => go("/"))}>
          {busy === "all" ? "Processing... (about 10 to 60 s)" : `Process all ${samples.length} invoices`}
        </button>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Upload an invoice PDF</h3>
        <div className="row">
          <input type="file" accept="application/pdf" onChange={(e) => setFile(e.target.files[0] || null)} />
          <button disabled={!file || !!busy} onClick={() => run("upload", () => api.upload(file), (d) => go(`/invoice/${d.id}`))}>
            {busy === "upload" ? "Processing..." : "Upload and analyse"}
          </button>
        </div>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Run one sample</h3>
        <div className="row">
          {samples.map((s) => (
            <button key={s} className="secondary" disabled={!!busy} onClick={() => run(s, () => api.runFile(s), (d) => go(`/invoice/${d.id}`))}>
              {busy === s ? "..." : s}
            </button>
          ))}
        </div>
      </div>
      {err && <p className="err">{err}</p>}
    </>
  );
}
