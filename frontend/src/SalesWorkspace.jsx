import React from "react";
import AccountsReceivableWorkspace from "./AccountsReceivableWorkspace";

// Sales reuses the company-scoped customer, invoice, receipt, credit-note,
// aging and statement workflows already backed by the receivables API.
export default function SalesWorkspace({ company, language = "en" }) {
  return <AccountsReceivableWorkspace company={company} language={language} salesMode />;
}
