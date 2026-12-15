import React from "react";
import ReactDOM from "react-dom/client";
import "./index.css";
import "./workspace-polish.css";
import "./nova-redesign.css";
import "./nova-core-ui.css";
import "./nova-calm-ai.css";
import "./nova-visual-refresh.css";
import "./nova-operations-ui.css";
import "./nova-mobile-entry-fix.css";
import "./nova-workspace-theme.css";
import "./design-system/index.css";

function StartupPanel({ title, message, detail }) {
  return (
    <main dir="rtl" style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24, background: "#f3f6fb", color: "#17233b", fontFamily: "Cairo, sans-serif" }}>
      <section style={{ width: "min(100%, 620px)", padding: 28, borderRadius: 16, background: "#fff", border: "1px solid #dbe3ef", textAlign: "center", boxShadow: "0 16px 50px rgba(20,40,80,.08)" }}>
        <div style={{ fontSize: 30, fontWeight: 900, letterSpacing: 3, color: "#2563eb" }}>NOVA</div>
        <h1 style={{ marginTop: 12 }}>{title}</h1>
        <p>{message}</p>
        {detail ? <pre dir="ltr" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", textAlign: "left", padding: 12, borderRadius: 8, background: "#f5f7fb", color: "#9b2434", fontSize: 12 }}>{detail}</pre> : null}
        <button type="button" onClick={() => window.location.reload()} style={{ minHeight: 44, padding: "0 22px", border: 0, borderRadius: 9, background: "#2563eb", color: "#fff", font: "inherit", cursor: "pointer" }}>إعادة تحميل الصفحة</button>
      </section>
    </main>
  );
}

class NovaStartupBoundary extends React.Component {
  constructor(props) { super(props); this.state = { error: null }; }
  static getDerivedStateFromError(error) { return { error }; }
  componentDidCatch(error) { console.error("NOVA render startup failed:", error); }
  render() {
    if (this.state.error) return <StartupPanel title="تعذر تشغيل واجهة NOVA" message="تم إيقاف جزء من الواجهة بسبب خطأ برمجي. تفاصيل الخطأ أدناه لتحديد موضع الإصلاح." detail={this.state.error?.stack || this.state.error?.message || String(this.state.error)} />;
    return this.props.children;
  }
}

const rootElement = document.getElementById("root");
if (!rootElement) {
  document.body.textContent = "NOVA startup error: root element not found.";
} else {
  const root = ReactDOM.createRoot(rootElement);
  root.render(<StartupPanel title="جارٍ تشغيل NOVA" message="يتم تحميل مكونات المنصة..." />);
  // Load the application after the root is mounted so import-time failures cannot leave a blank page.
  import("./App.jsx")
    .then(({ default: App }) => {
      root.render(<NovaStartupBoundary><App /></NovaStartupBoundary>);
    })
    .catch((error) => {
      console.error("NOVA module startup failed:", error);
      root.render(<StartupPanel title="تعذر تحميل مكونات NOVA" message="فشل تحميل أحد ملفات الواجهة. أرسل تفاصيل الخطأ الظاهرة أدناه لفريق التطوير." detail={error?.stack || error?.message || String(error)} />);
    });
}
