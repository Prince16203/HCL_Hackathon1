import { useEffect, useState } from "react";
import { session } from "./api/client.js";
import LoginPage from "./pages/LoginPage.jsx";
import UploadPage from "./pages/UploadPage.jsx";
import InvoiceList from "./pages/InvoiceList.jsx";
import InvoiceDetail from "./pages/InvoiceDetail.jsx";

function useHash() {
  const [hash, setHash] = useState(window.location.hash || "#/");
  useEffect(() => {
    const on = () => setHash(window.location.hash || "#/");
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
}

export default function App() {
  const hash = useHash();
  const [user, setUser] = useState(session.token() ? session.user() : null);

  useEffect(() => {
    const out = () => setUser(null);
    window.addEventListener("logged-out", out);
    return () => window.removeEventListener("logged-out", out);
  }, []);

  if (!user) return <LoginPage onLogin={setUser} />;

  const logout = () => { session.clear(); setUser(null); };

  let page = <InvoiceList />;
  if (hash.startsWith("#/upload")) page = <UploadPage />;
  else if (hash.startsWith("#/invoice/")) page = <InvoiceDetail id={decodeURIComponent(hash.slice("#/invoice/".length))} user={user} />;

  return (
    <>
      <header>
        <strong>Invoice Intelligence &amp; Dispute Management</strong>
        <a href="#/" className={hash === "#/" ? "active" : ""}>Dashboard</a>
        <a href="#/upload" className={hash.startsWith("#/upload") ? "active" : ""}>Process invoices</a>
        <span className="who">
          {user.name} <span className="role">{user.role}</span>
          <button className="secondary" onClick={logout}>Log out</button>
        </span>
      </header>
      <main>{page}</main>
    </>
  );
}
