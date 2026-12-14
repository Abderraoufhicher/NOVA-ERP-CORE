import React from "react";
import AccountsReceivableWorkspace from "./AccountsReceivableWorkspace";
import DeveloperModulesPanel from "./DeveloperModulesPanel";

// Sales reuses the live AR customer, invoice, receipt, credit-note and ledger
// APIs while exposing the company's AI-built sales pipeline and activity
// modules through the same tenant-scoped developer-module API.
export default function SalesWorkspace({ company, language = "en", onRequestDevelopment, readOnly = false, accountsReceivableRole = "viewer" }) {
  const title = language === "ar" ? "مسار المبيعات والفرص" : language === "fr" ? "Pipeline commercial" : "Sales Pipeline";
  return (
    <div style={{ display: "grid", gap: 20 }}>
      <DeveloperModulesPanel
        company={company}
        language={language}
        categoryFilter="sales"
        categoryTitle={title}
        onRequestDevelopment={onRequestDevelopment}
        readOnly={readOnly}
      />
      <AccountsReceivableWorkspace company={company} language={language} salesMode userRole={accountsReceivableRole} />
    </div>
  );
}
