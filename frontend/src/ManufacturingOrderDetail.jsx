import React, { useCallback, useEffect, useState } from "react";
import {
  getProductionOrder, productionOrderAction,
  listMaterialTransactions, createMaterialTransaction,
  productionOperationAction, listProductionTimeEntries,
  createProductionTimeEntry, listFinishedGoodsReceipts,
  createFinishedGoodsReceipt, postProductionAccounting,
} from "./services/api";
import {
  MFG_EXECUTE_ROLES, MFG_COST_VIEW_ROLES,
  MFG_ACCOUNTING_POST_ROLES, EXECUTABLE_ORDER_STATUSES,
  productionOrderActions, operationActions, hasRole, humanize,
} from "./services/operationsPaths";
import {
  commonLabels, Field, Badge, statusTone, DataTable, KeyValues,
  cardStyle, formStyle, fmtDate, fmtDateTime, nameOf,
} from "./OperationsShared";

// Production-order detail (batch M5 over M2): lifecycle actions,
// material requirements/transactions, operations + time entries,
// finished-goods receipts with quality inspection/hold references,
// and costing restricted to production/finance roles. The detail
// payload embeds costing for every manufacturing reader, so cost
// rendering is gated here and never shown to other roles.
const labels = {
  ar: {
    title: "أمر إنتاج", planned: "المخطط", produced: "المنتج",
    accepted: "المقبول", rejected: "المرفوض", scrapped: "التالف",
    remaining: "المتبقي", due: "الاستحقاق", plannedStart: "البدء المخطط",
    actualStart: "البدء الفعلي", completedAt: "اكتمل في",
    requirements: "احتياجات المواد", component: "المكوّن",
    required: "المطلوب", reserved: "المحجوز", issued: "المصروف",
    returned: "المرتجع", consumed: "المستهلك", wip: "قيد التشغيل",
    remainingToIssue: "المتبقي للصرف", materialTxns: "حركات المواد",
    txnType: "نوع الحركة", lot: "رقم الدفعة", recordTxn: "تسجيل حركة",
    operations: "العمليات", sequence: "التسلسل", checkpoint: "فحص جودة",
    plannedMinutes: "دقائق مخططة", actualMinutes: "دقائق فعلية",
    downtime: "توقف", qtyCompleted: "كمية مكتملة", qtyScrapped: "كمية تالفة",
    start: "بدء", pause: "إيقاف مؤقت", completeOp: "إكمال العملية",
    timeEntries: "قيود الوقت", entryType: "النوع", minutes: "الدقائق",
    recordTime: "تسجيل وقت", fgReceipts: "استلامات المنتج التام",
    receiveFg: "استلام منتج تام", inspection: "الفحص", qualityHold: "حجز الجودة",
    qualityNote: "الكمية المرفوضة تُحجز للجودة ولا تُتاح للمبيعات حتى التصرف",
    costing: "التكاليف", estimated: "تقديري", actual: "فعلي",
    material: "مواد", labor: "عمالة", machine: "آلات", overhead: "مصروفات غير مباشرة",
    total: "الإجمالي", unitCost: "تكلفة الوحدة", variance: "الانحراف",
    wipValue: "قيمة قيد التشغيل", fgValue: "قيمة المنتج التام",
    accountingStatus: "حالة المحاسبة", postAccounting: "ترحيل المحاسبة",
    costRestricted: "التكاليف مقيدة لأدوار الإنتاج والمالية",
    shortages: "نواقص المواد", missingCosts: "مكونات بلا تكلفة",
    force: "إكمال قسري (يتطلب سببًا)", actionReason: "سبب الإجراء",
    plan: "تخطيط", approve: "اعتماد", returnToDraft: "إعادة لمسودة",
    release: "إفراج وحجز مواد", startOrder: "بدء الإنتاج",
    notifyDelay: "إشعار بالتأخير", complete: "إكمال", close: "إغلاق",
    cancel: "إلغاء", reopen: "إعادة فتح", overdue: "متأخر",
    warehouse: "المستودع", batch: "رقم التشغيلة",
  },
  en: {
    title: "Production order", planned: "Planned", produced: "Produced",
    accepted: "Accepted", rejected: "Rejected", scrapped: "Scrapped",
    remaining: "Remaining", due: "Due", plannedStart: "Planned start",
    actualStart: "Actual start", completedAt: "Completed at",
    requirements: "Material requirements", component: "Component",
    required: "Required", reserved: "Reserved", issued: "Issued",
    returned: "Returned", consumed: "Consumed", wip: "WIP",
    remainingToIssue: "Remaining to issue",
    materialTxns: "Material transactions", txnType: "Transaction type",
    lot: "Lot number", recordTxn: "Record transaction",
    operations: "Operations", sequence: "Sequence",
    checkpoint: "Quality checkpoint", plannedMinutes: "Planned minutes",
    actualMinutes: "Actual minutes", downtime: "Downtime",
    qtyCompleted: "Qty completed", qtyScrapped: "Qty scrapped",
    start: "Start", pause: "Pause", completeOp: "Complete operation",
    timeEntries: "Time entries", entryType: "Entry type",
    minutes: "Minutes", recordTime: "Record time",
    fgReceipts: "Finished-goods receipts", receiveFg: "Receive finished goods",
    inspection: "Inspection", qualityHold: "Quality hold",
    qualityNote: "Rejected quantity is quality-held and unavailable to sales until disposition",
    costing: "Costing", estimated: "Estimated", actual: "Actual",
    material: "Material", labor: "Labor", machine: "Machine",
    overhead: "Overhead", total: "Total", unitCost: "Unit cost",
    variance: "Variance", wipValue: "WIP value", fgValue: "Finished-goods value",
    accountingStatus: "Accounting status", postAccounting: "Post accounting",
    costRestricted: "Costs are restricted to production/finance roles",
    shortages: "Material shortages", missingCosts: "Components without cost",
    force: "Force complete (reason required)", actionReason: "Action reason",
    plan: "Plan", approve: "Approve", returnToDraft: "Return to draft",
    release: "Release & reserve", startOrder: "Start production",
    notifyDelay: "Notify delay", complete: "Complete", close: "Close",
    cancel: "Cancel", reopen: "Reopen", overdue: "Overdue",
    warehouse: "Warehouse", batch: "Batch number",
  },
  fr: {
    title: "Ordre de production", planned: "Planifié", produced: "Produit",
    accepted: "Accepté", rejected: "Rejeté", scrapped: "Rebut",
    remaining: "Restant", due: "Échéance", plannedStart: "Début planifié",
    actualStart: "Début réel", completedAt: "Terminé le",
    requirements: "Besoins matière", component: "Composant",
    required: "Requis", reserved: "Réservé", issued: "Sorti",
    returned: "Retourné", consumed: "Consommé", wip: "En cours",
    remainingToIssue: "Reste à sortir",
    materialTxns: "Mouvements matière", txnType: "Type de mouvement",
    lot: "N° de lot", recordTxn: "Enregistrer",
    operations: "Opérations", sequence: "Séquence",
    checkpoint: "Contrôle qualité", plannedMinutes: "Minutes planifiées",
    actualMinutes: "Minutes réelles", downtime: "Arrêt",
    qtyCompleted: "Qté terminée", qtyScrapped: "Qté rebutée",
    start: "Démarrer", pause: "Pause", completeOp: "Terminer l'opération",
    timeEntries: "Temps enregistrés", entryType: "Type",
    minutes: "Minutes", recordTime: "Enregistrer le temps",
    fgReceipts: "Réceptions de produits finis",
    receiveFg: "Réceptionner", inspection: "Inspection",
    qualityHold: "Quarantaine qualité",
    qualityNote: "La quantité rejetée est en quarantaine et indisponible à la vente",
    costing: "Coûts", estimated: "Estimé", actual: "Réel",
    material: "Matière", labor: "Main-d'œuvre", machine: "Machine",
    overhead: "Frais généraux", total: "Total", unitCost: "Coût unitaire",
    variance: "Écart", wipValue: "Valeur en cours",
    fgValue: "Valeur produits finis",
    accountingStatus: "Statut comptable",
    postAccounting: "Comptabiliser",
    costRestricted: "Coûts réservés aux rôles production/finance",
    shortages: "Manques matière", missingCosts: "Composants sans coût",
    force: "Terminer de force (motif requis)", actionReason: "Motif",
    plan: "Planifier", approve: "Approuver",
    returnToDraft: "Retour brouillon", release: "Lancer et réserver",
    startOrder: "Démarrer la production", notifyDelay: "Signaler le retard",
    complete: "Terminer", close: "Clôturer", cancel: "Annuler",
    reopen: "Rouvrir", overdue: "En retard", warehouse: "Entrepôt",
    batch: "N° de lot de production",
  },
};

const ACTION_LABELS = {
  plan: "plan", approve: "approve", "return-to-draft": "returnToDraft",
  release: "release", start: "startOrder", "notify-delay": "notifyDelay",
  complete: "complete", close: "close", cancel: "cancel", reopen: "reopen",
};

export default function ManufacturingOrderDetail({
  company, language = "en", userRole, orderId, items, warehouses,
  onChanged, onClose,
}) {
  const t = { ...commonLabels.en, ...(commonLabels[language] || {}),
    ...labels.en, ...(labels[language] || {}) };
  const [order, setOrder] = useState(null);
  const [txns, setTxns] = useState([]);
  const [timeEntries, setTimeEntries] = useState([]);
  const [receipts, setReceipts] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [reason, setReason] = useState("");
  const [force, setForce] = useState(false);
  const [txnForm, setTxnForm] = useState({
    requirement_id: "", transaction_type: "issue", quantity: "1",
    lot_number: "",
  });
  const [fgForm, setFgForm] = useState({
    accepted_quantity: "0", rejected_quantity: "0",
    scrapped_quantity: "0", lot_number: "",
  });
  const [opQty, setOpQty] = useState({});
  const [timeForm, setTimeForm] = useState({
    operation_id: "", entry_type: "labor", minutes: "30",
  });
  const canExecute = hasRole(MFG_EXECUTE_ROLES, userRole);
  const canViewCost = hasRole(MFG_COST_VIEW_ROLES, userRole);
  const canPostAccounting = hasRole(MFG_ACCOUNTING_POST_ROLES, userRole);

  const load = useCallback(async () => {
    if (!company?.id || !orderId) return;
    setBusy(true); setError("");
    try {
      const [detail, txnRows, timeRows, receiptRows] = await Promise.all([
        getProductionOrder(company.id, orderId),
        listMaterialTransactions(company.id, orderId).catch(() => []),
        listProductionTimeEntries(company.id, orderId).catch(() => []),
        listFinishedGoodsReceipts(company.id, orderId).catch(() => []),
      ]);
      setOrder(detail); setTxns(txnRows || []);
      setTimeEntries(timeRows || []); setReceipts(receiptRows || []);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }, [company?.id, orderId]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load(); }, [load]);

  async function run(action) {
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await action();
      if (result?.shortages?.length) {
        setNotice(`${t.shortages}: ${result.shortages.map(
          (s) => `${nameOf(items, s.component_item_id,
            (i) => i.sku)} ${s.shortage_quantity ?? s.quantity ?? ""}`).join(", ")}`);
      } else if (result?.missing_cost_items?.length && canViewCost) {
        setNotice(`${t.missingCosts}: ${result.missing_cost_items.map(
          (id) => nameOf(items, id, (i) => i.sku)).join(", ")}`);
      } else {
        setNotice(t.saved);
      }
      setReason(""); setForce(false);
      await load();
      onChanged?.();
      return result;
    } catch (err) {
      setError(err.message || t.error);
      return null;
    } finally {
      setBusy(false);
    }
  }

  if (!order) {
    return (
      <div style={cardStyle}>
        {error ? <div role="alert">{error}</div>
          : <p role="status">{t.loading}</p>}
        <button type="button" onClick={onClose}>{t.close}</button>
      </div>
    );
  }

  const actions = productionOrderActions(order.status, userRole);
  const executable = EXECUTABLE_ORDER_STATUSES.includes(order.status);
  const itemName = (id) => nameOf(items, id, (i) => `${i.sku} — ${i.name}`);
  const costing = canViewCost ? order.costing : null;

  return (
    <div style={{ ...cardStyle, gap: 16 }}>
      <header style={{
        display: "flex", justifyContent: "space-between",
        flexWrap: "wrap", gap: 8,
      }}>
        <h3 style={{ margin: 0 }}>
          {t.title} {order.order_number}{" "}
          <Badge value={order.status} tone={statusTone(order.status)} />
          {order.is_overdue && <> <Badge value={t.overdue} tone="danger" /></>}
        </h3>
        <button type="button" onClick={onClose}>{t.close}</button>
      </header>
      {error && <div role="alert">{error}</div>}
      {notice && <div role="status">{notice}</div>}
      <KeyValues entries={[
        [t.item, itemName(order.item_id)],
        [t.planned, `${order.planned_quantity} ${order.unit || ""}`],
        [t.produced, order.produced_quantity],
        [t.accepted, order.accepted_quantity],
        [t.rejected, order.rejected_quantity],
        [t.scrapped, order.scrapped_quantity],
        [t.remaining, order.remaining_quantity],
        [t.plannedStart, fmtDate(order.planned_start_date)],
        [t.due, fmtDate(order.due_date)],
        [t.actualStart, fmtDateTime(order.actual_start_at)],
        [t.completedAt, fmtDateTime(order.completed_at)],
        [t.warehouse, nameOf(warehouses, order.destination_warehouse_id
          || order.source_warehouse_id,
        (w) => `${w.warehouse_code} — ${w.name}`)],
        [t.batch, order.batch_number],
        [t.priority, order.priority],
      ]} />

      {actions.length > 0 && (
        <div style={formStyle}>
          <Field label={t.actionReason}>
            <input value={reason}
              onChange={(e) => setReason(e.target.value)} />
          </Field>
          {actions.some((a) => a.force) && (
            <label>
              <input type="checkbox" checked={force}
                onChange={(e) => setForce(e.target.checked)} /> {t.force}
            </label>)}
          {actions.map(({ action, reason: reasonNeed }) => (
            <button key={action} type="button"
              disabled={busy || (reasonNeed === "required" && !reason.trim())}
              onClick={() => run(() => productionOrderAction(
                company.id, order.id, action,
                { reason: reason || null, force }))}>
              {t[ACTION_LABELS[action]] || humanize(action)}
            </button>
          ))}
        </div>
      )}

      <div>
        <h4 style={{ margin: "0 0 8px" }}>{t.requirements}</h4>
        <DataTable t={t} rows={order.requirements || []} pageSize={20}
          columns={[
            { key: "component", label: t.component,
              render: (r) => itemName(r.component_item_id) },
            { key: "required", label: t.required,
              render: (r) => `${r.required_quantity} ${r.unit}` },
            { key: "reserved", label: t.reserved,
              render: (r) => r.reserved_quantity },
            { key: "issued", label: t.issued,
              render: (r) => r.issued_quantity },
            { key: "returned", label: t.returned,
              render: (r) => r.returned_quantity },
            { key: "consumed", label: t.consumed,
              render: (r) => r.consumed_quantity },
            { key: "wip", label: t.wip, render: (r) => r.wip_quantity },
            { key: "remaining", label: t.remainingToIssue,
              render: (r) => r.remaining_to_issue },
            ...(canViewCost ? [{
              key: "cost", label: t.total,
              render: (r) => r.estimated_total_cost,
            }] : []),
          ]} />
        {canExecute && executable && (order.requirements || []).length > 0 && (
          <form style={{ ...formStyle, marginTop: 8 }} onSubmit={(e) => {
            e.preventDefault();
            run(() => createMaterialTransaction(company.id, order.id, {
              requirement_id: txnForm.requirement_id
                || order.requirements[0].id,
              transaction_type: txnForm.transaction_type,
              quantity: txnForm.quantity,
              lot_number: txnForm.lot_number || null,
            }));
          }}>
            <Field label={t.component}>
              <select value={txnForm.requirement_id}
                onChange={(e) => setTxnForm({
                  ...txnForm, requirement_id: e.target.value })}>
                <option value="">{t.choose}</option>
                {(order.requirements || []).map((r) => (
                  <option key={r.id} value={r.id}>
                    {itemName(r.component_item_id)}</option>))}
              </select>
            </Field>
            <Field label={t.txnType}>
              <select value={txnForm.transaction_type}
                onChange={(e) => setTxnForm({
                  ...txnForm, transaction_type: e.target.value })}>
                {["reserve", "release", "issue", "return", "consume",
                  "scrap"].map((s) => (
                  <option key={s} value={s}>{humanize(s)}</option>))}
              </select>
            </Field>
            <Field label={t.quantity}>
              <input type="number" step="any" min="0" required
                value={txnForm.quantity}
                onChange={(e) => setTxnForm({
                  ...txnForm, quantity: e.target.value })} />
            </Field>
            <Field label={t.lot}>
              <input value={txnForm.lot_number}
                onChange={(e) => setTxnForm({
                  ...txnForm, lot_number: e.target.value })} />
            </Field>
            <button type="submit" disabled={busy}>{t.recordTxn}</button>
          </form>
        )}
        {txns.length > 0 && (
          <>
            <h4 style={{ margin: "12px 0 8px" }}>{t.materialTxns}</h4>
            <DataTable t={t} rows={txns}
              searchKeys={["transaction_type", "lot_number"]}
              columns={[
                { key: "type", label: t.txnType,
                  render: (r) => humanize(r.transaction_type) },
                { key: "quantity", label: t.quantity },
                { key: "lot", label: t.lot, render: (r) => r.lot_number },
                { key: "date", label: t.date,
                  render: (r) => fmtDateTime(r.created_at) },
                ...(canViewCost ? [{
                  key: "cost", label: t.total,
                  render: (r) => r.total_cost,
                }] : []),
              ]} />
          </>
        )}
      </div>

      <div>
        <h4 style={{ margin: "0 0 8px" }}>{t.operations}</h4>
        <DataTable t={t} rows={order.operations || []} pageSize={20}
          columns={[
            { key: "sequence", label: t.sequence },
            { key: "name", label: t.name, render: (op) => (
              <>{op.name}{op.is_quality_checkpoint
                && <> <Badge value={t.checkpoint} tone="warn" /></>}</>) },
            { key: "status", label: t.status, render: (op) => (
              <Badge value={op.status} tone={statusTone(op.status)} />) },
            { key: "planned", label: t.plannedMinutes, render: (op) => (
              Number(op.planned_setup_minutes || 0)
              + Number(op.planned_run_minutes || 0)) },
            { key: "actual", label: t.actualMinutes, render: (op) => (
              Number(op.actual_labor_minutes || 0)
              + Number(op.actual_machine_minutes || 0)) },
            { key: "downtime", label: t.downtime,
              render: (op) => op.downtime_minutes },
            { key: "completed", label: t.qtyCompleted,
              render: (op) => op.quantity_completed },
            { key: "actions", label: t.actions, render: (op) => (
              <span style={{ display: "flex", gap: 6, flexWrap: "wrap",
                alignItems: "end" }}>
                {operationActions(order.status, op.status, userRole)
                  .map((action) => (
                    <span key={action} style={{ display: "flex", gap: 4 }}>
                      {action === "complete" && (
                        <input type="number" step="any" min="0"
                          aria-label={t.qtyCompleted}
                          style={{ width: 80 }}
                          value={opQty[op.id] || ""}
                          onChange={(e) => setOpQty({
                            ...opQty, [op.id]: e.target.value })} />)}
                      <button type="button" disabled={busy}
                        onClick={() => run(() => productionOperationAction(
                          company.id, order.id, op.id, action,
                          action === "complete" ? {
                            quantity_completed: opQty[op.id] || null,
                          } : {}))}>
                        {action === "start" ? t.start
                          : action === "pause" ? t.pause : t.completeOp}
                      </button>
                    </span>))}
              </span>) },
          ]} />
        {canExecute && (order.operations || []).length > 0
          && [...EXECUTABLE_ORDER_STATUSES, "completed"].includes(order.status) && (
          <form style={{ ...formStyle, marginTop: 8 }} onSubmit={(e) => {
            e.preventDefault();
            run(() => createProductionTimeEntry(
              company.id, order.id,
              timeForm.operation_id || order.operations[0].id,
              { entry_type: timeForm.entry_type,
                minutes: timeForm.minutes }));
          }}>
            <Field label={t.operations}>
              <select value={timeForm.operation_id}
                onChange={(e) => setTimeForm({
                  ...timeForm, operation_id: e.target.value })}>
                <option value="">{t.choose}</option>
                {(order.operations || []).map((op) => (
                  <option key={op.id} value={op.id}>
                    {op.sequence}. {op.name}</option>))}
              </select>
            </Field>
            <Field label={t.entryType}>
              <select value={timeForm.entry_type}
                onChange={(e) => setTimeForm({
                  ...timeForm, entry_type: e.target.value })}>
                {["labor", "machine", "downtime"].map((s) => (
                  <option key={s} value={s}>{humanize(s)}</option>))}
              </select>
            </Field>
            <Field label={t.minutes}>
              <input type="number" step="any" min="0" required
                value={timeForm.minutes}
                onChange={(e) => setTimeForm({
                  ...timeForm, minutes: e.target.value })} />
            </Field>
            <button type="submit" disabled={busy}>{t.recordTime}</button>
          </form>
        )}
        {timeEntries.length > 0 && (
          <>
            <h4 style={{ margin: "12px 0 8px" }}>{t.timeEntries}</h4>
            <DataTable t={t} rows={timeEntries}
              columns={[
                { key: "type", label: t.entryType,
                  render: (r) => humanize(r.entry_type) },
                { key: "minutes", label: t.minutes },
                { key: "date", label: t.date,
                  render: (r) => fmtDateTime(r.created_at) },
                ...(canViewCost ? [{
                  key: "cost", label: t.total, render: (r) => r.cost,
                }] : []),
              ]} />
          </>
        )}
      </div>

      <div>
        <h4 style={{ margin: "0 0 8px" }}>{t.fgReceipts}</h4>
        <p style={{ margin: "0 0 8px", opacity: 0.75 }}>{t.qualityNote}</p>
        {canExecute && executable && (
          <form style={formStyle} onSubmit={(e) => {
            e.preventDefault();
            run(() => createFinishedGoodsReceipt(company.id, order.id, {
              accepted_quantity: fgForm.accepted_quantity || "0",
              rejected_quantity: fgForm.rejected_quantity || "0",
              scrapped_quantity: fgForm.scrapped_quantity || "0",
              lot_number: fgForm.lot_number || null,
            }));
          }}>
            {[["accepted_quantity", t.accepted],
              ["rejected_quantity", t.rejected],
              ["scrapped_quantity", t.scrapped]].map(([key, label]) => (
              <Field key={key} label={label}>
                <input type="number" step="any" min="0" value={fgForm[key]}
                  onChange={(e) => setFgForm({ ...fgForm, [key]: e.target.value })} />
              </Field>))}
            <Field label={t.lot}>
              <input value={fgForm.lot_number}
                onChange={(e) => setFgForm({
                  ...fgForm, lot_number: e.target.value })} />
            </Field>
            <button type="submit" disabled={busy}>{t.receiveFg}</button>
          </form>
        )}
        <DataTable t={t} rows={receipts}
          columns={[
            { key: "accepted", label: t.accepted,
              render: (r) => r.accepted_quantity },
            { key: "rejected", label: t.rejected,
              render: (r) => r.rejected_quantity },
            { key: "scrapped", label: t.scrapped,
              render: (r) => r.scrapped_quantity },
            { key: "lot", label: t.lot, render: (r) => r.lot_number },
            { key: "inspection", label: t.inspection,
              render: (r) => (r.inspection_id
                ? String(r.inspection_id).slice(0, 8) : "—") },
            { key: "hold", label: t.qualityHold, render: (r) => (
              r.quality_hold_id
                ? <Badge value={t.qualityHold} tone="warn" /> : "—") },
            { key: "date", label: t.date,
              render: (r) => fmtDateTime(r.created_at) },
            ...(canViewCost ? [{
              key: "value", label: t.fgValue, render: (r) => r.total_value,
            }] : []),
          ]} />
      </div>

      <div>
        <h4 style={{ margin: "0 0 8px" }}>{t.costing}</h4>
        {costing ? (
          <div style={{ display: "grid", gap: 8 }}>
            <DataTable t={t} pageSize={5}
              rows={["material", "labor", "machine", "overhead", "total"]
                .map((key) => ({ id: key, key }))}
              columns={[
                { key: "key", label: t.costing,
                  render: (r) => t[r.key] || humanize(r.key) },
                { key: "estimated", label: t.estimated,
                  render: (r) => costing.estimated?.[r.key] },
                { key: "actual", label: t.actual,
                  render: (r) => costing.actual?.[r.key] },
              ]} />
            <KeyValues entries={[
              [t.unitCost, costing.actual?.unit_cost_per_produced],
              [t.variance, costing.variance_total],
              [t.wipValue, costing.wip_value],
              [t.fgValue, costing.finished_goods_value],
              [t.accountingStatus, humanize(costing.accounting_status)],
            ]} />
            {canPostAccounting && (
              <div>
                <button type="button" disabled={busy}
                  onClick={() => run(() => postProductionAccounting(
                    company.id, order.id))}>{t.postAccounting}</button>
              </div>)}
          </div>
        ) : <p style={{ margin: 0, opacity: 0.75 }}>{t.costRestricted}</p>}
      </div>
    </div>
  );
}
