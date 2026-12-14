import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  UserPlus,
  Users,
  RefreshCw,
  UserX,
  History,
  AlertCircle,
  CheckCircle2,
  Eye,
  X,
} from "lucide-react";

import { getCurrentUser } from "./services/api";

import {
  getEmployees,
  addEmployee,
  changeEmployeeRole,
  setEmployeeAwardPermission,
  deactivateEmployee,
  getEmployeePermissionAudit,
  setEmployeeModuleAccess,
  setEmployeeModuleAdminDelegation,
} from "./services/employees";

const translations = {
  ar: {
    title: "إدارة الموظفين",
    subtitle: "إدارة أعضاء الشركة وأدوارهم وصلاحيات اعتماد قرارات الترسية.",
    email: "البريد الإلكتروني للموظف",
    role: "الدور الوظيفي",
    add: "إضافة الموظف",
    refresh: "تحديث",
    loading: "جارٍ تحميل الموظفين...",
    empty: "لا يوجد موظفون مسجلون في هذه الشركة.",
    registered: "يجب أن يكون الموظف قد أنشأ حساب NOVA وفعّل بريده الإلكتروني أولاً.",
    roles: {
      company_admin: "مدير الشركة",
      company_admin_limited: "مدير مفوض — يرى جميع أقسام الشركة",
      procurement_manager: "مدير المشتريات",
      procurement_user: "موظف مشتريات",
      requester: "مقدم طلبات",
      viewer: "مشاهد",
      accounts_manager: "مدير الحسابات",
      accounts_clerk: "موظف الحسابات",
      hr_manager: "مدير الموارد البشرية",
    },
    active: "نشط",
    inactive: "غير نشط",
    approval: "صلاحية اعتماد الترسية",
    grant: "مسموح له باعتماد قرارات الترسية",
    deny: "لا يملك صلاحية اعتماد الترسية",
    saveRole: "حفظ الدور",
    deactivate: "تعطيل العضوية",
    audit: "سجل تغييرات الصلاحيات",
    noAudit: "لا توجد تغييرات مسجلة.",
    actor: "بواسطة",
    target: "الموظف",
    granted: "منح صلاحية الاعتماد",
    revoked: "سحب صلاحية الاعتماد",
    roleChanged: "تغيير الدور",
    successAdd: "تمت إضافة الموظف بنجاح.",
    successUpdate: "تم تحديث بيانات الموظف.",
    confirm: "هل تريد تعطيل عضوية هذا الموظف؟",
    error: "تعذر تنفيذ العملية.",
    self: "حسابك الحالي",
    invitation: "لم يتم إرسال بريد دعوة؛ تتم إضافة حساب مسجل ومفعّل فقط.",
    adminOnly: "إدارة الموظفين متاحة لمدير الشركة ومدير المشتريات فقط.",
    delegatedRoleHint: "يمنح هذا الدور رؤية جميع أقسام الشركة، دون صلاحيات مالك المنصة أو تجاوز صلاحيات الخادم.",
    save: "حفظ",
    permissionNote: "يمكن منح هذه الصلاحية لموظف المشتريات فقط.",
    preview: "معاينة",
    details: "تفاصيل الموظف",
    close: "إغلاق",
    status: "حالة العضوية",
    userId: "رقم المستخدم",
    membershipId: "رقم العضوية",
    approvalStatus: "حالة صلاحية الاعتماد",
    yes: "نعم",
    no: "لا",
    createdAt: "تاريخ التسجيل",
    resultCount: "عدد الموظفين",
    permissions: "الصلاحيات",
    account: "بيانات الحساب",
    memberRole: "الدور الحالي",
    unknown: "غير محدد",
    saveChanges: "حفظ التغييرات",
    moduleAccess: "صلاحيات الأقسام", view: "مشاهدة", edit: "تعديل", saveAccess: "حفظ صلاحيات الأقسام", delegateModules: "تخويله بإدارة صلاحيات أقسام الموظفين",
  },

  fr: {
    title: "Gestion des employés",
    subtitle: "Gérez les membres, leurs rôles et les autorisations d'approbation.",
    email: "E-mail de l'employé",
    role: "Rôle",
    add: "Ajouter l'employé",
    refresh: "Actualiser",
    loading: "Chargement des employés...",
    empty: "Aucun employé n'est encore enregistré.",
    registered: "L'employé doit d'abord créer un compte NOVA et vérifier son adresse e-mail.",
    roles: {
      company_admin: "Administrateur",
      company_admin_limited: "Administrateur délégué — accès visuel à tous les modules",
      procurement_manager: "Responsable des achats",
      procurement_user: "Agent des achats",
      requester: "Demandeur",
      viewer: "Lecteur",
      accounts_manager: "Responsable comptable",
      accounts_clerk: "Comptable",
      hr_manager: "Responsable RH",
    },
    active: "Actif",
    inactive: "Inactif",
    approval: "Autorisation d'approbation",
    grant: "Autorisé à approuver les décisions d'attribution",
    deny: "Non autorisé à approuver",
    saveRole: "Enregistrer le rôle",
    deactivate: "Désactiver l'adhésion",
    audit: "Historique des autorisations",
    noAudit: "Aucun changement enregistré.",
    actor: "Par",
    target: "Employé",
    granted: "Autorisation accordée",
    revoked: "Autorisation retirée",
    roleChanged: "Rôle modifié",
    successAdd: "Employé ajouté avec succès.",
    successUpdate: "Informations mises à jour.",
    confirm: "Désactiver l'adhésion de cet employé ?",
    error: "Impossible de terminer l'opération.",
    self: "Votre compte",
    invitation: "Aucun e-mail d'invitation n'est envoyé. Seuls les comptes vérifiés peuvent être ajoutés.",
    adminOnly: "Gestion réservée à l'administrateur et au responsable des achats.",
    delegatedRoleHint: "Ce rôle affiche tous les modules de l’entreprise, sans droits de propriétaire de plateforme ni contournement des contrôles serveur.",
    save: "Enregistrer",
    permissionNote: "Cette autorisation est réservée aux agents des achats.",
    preview: "Aperçu",
    details: "Détails de l'employé",
    close: "Fermer",
    status: "Statut",
    userId: "ID utilisateur",
    membershipId: "ID adhésion",
    approvalStatus: "Autorisation d'approbation",
    yes: "Oui",
    no: "Non",
    createdAt: "Date d'inscription",
    resultCount: "Nombre d'employés",
    permissions: "Autorisations",
    account: "Informations du compte",
    memberRole: "Rôle actuel",
    unknown: "Non défini",
    saveChanges: "Enregistrer les modifications",
    moduleAccess: "Accès aux départements", view: "Lecture", edit: "Modification", saveAccess: "Enregistrer les accès", delegateModules: "Autoriser la gestion des accès des employés",
  },

  en: {
    title: "Employee management",
    subtitle: "Manage company members, roles and award approval permissions.",
    email: "Employee email",
    role: "Role",
    add: "Add employee",
    refresh: "Refresh",
    loading: "Loading employees...",
    empty: "No employees are registered in this company.",
    registered: "The employee must first register a NOVA account and verify their email.",
    roles: {
      company_admin: "Company Admin",
      company_admin_limited: "Delegated Company Admin — all company modules visible",
      procurement_manager: "Procurement Manager",
      procurement_user: "Procurement User",
      requester: "Requester",
      viewer: "Viewer",
      accounts_manager: "Accounts Manager",
      accounts_clerk: "Accounts Clerk",
      hr_manager: "HR Manager",
    },
    active: "Active",
    inactive: "Inactive",
    approval: "Award approval permission",
    grant: "Can approve award decisions",
    deny: "Cannot approve award decisions",
    saveRole: "Save role",
    deactivate: "Deactivate membership",
    audit: "Permission change history",
    noAudit: "No changes recorded.",
    actor: "By",
    target: "Employee",
    granted: "Award approval granted",
    revoked: "Award approval revoked",
    roleChanged: "Role changed",
    successAdd: "Employee added successfully.",
    successUpdate: "Employee information updated.",
    confirm: "Deactivate this employee membership?",
    error: "The operation could not be completed.",
    self: "Your account",
    invitation: "No invitation email is sent. Only registered and verified accounts can be added.",
    adminOnly: "Only company admins and procurement managers can manage employees.",
    delegatedRoleHint: "This role shows every company module, but does not grant platform-owner rights or bypass server authorization.",
    save: "Save",
    permissionNote: "This permission is available only to procurement users.",
    preview: "Preview",
    details: "Employee details",
    close: "Close",
    status: "Membership status",
    userId: "User ID",
    membershipId: "Membership ID",
    approvalStatus: "Award approval permission",
    yes: "Yes",
    no: "No",
    createdAt: "Registration date",
    resultCount: "Employee count",
    permissions: "Permissions",
    account: "Account information",
    memberRole: "Current role",
    unknown: "Not specified",
    saveChanges: "Save changes",
    moduleAccess: "Department access", view: "View", edit: "Edit", saveAccess: "Save access", delegateModules: "May manage employee department access",
  },
};

const roleValues = [
  "company_admin_limited",
  "procurement_manager",
  "procurement_user",
  "requester",
  "viewer",
  "accounts_manager",
  "accounts_clerk",
  "hr_manager",
];

const styles = `
.nova-employees {
  color: var(--text-primary, inherit);
  font-size: 12px;
  line-height: 1.5;
}
.nova-employees * {
  box-sizing: border-box;
}
.nova-emp-module-access { margin-top: 10px; padding: 10px; border: 1px solid var(--border, #ddd); border-radius: 8px; display: grid; gap: 7px; min-width: 220px; }
.nova-emp-module-row { display: grid; grid-template-columns: minmax(90px,1fr) auto auto; align-items: center; gap: 8px; }
.nova-emp-module-row label { display: inline-flex; align-items: center; gap: 3px; }
.nova-emp-panel {
  border: 1px solid var(--border-color, rgba(130,130,150,.22));
  background: var(--card-bg, rgba(120,120,140,.05));
  border-radius: 12px;
  padding: 14px;
  margin: 12px 0;
}
.nova-emp-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.nova-emp-head h2 {
  margin: 0 0 4px;
  font-size: 15px;
  font-weight: 700;
}
.nova-emp-head p,
.nova-emp-muted {
  opacity: .7;
  line-height: 1.55;
  margin: 0;
  font-size: 11px;
}
.nova-emp-count {
  font-size: 10px;
  opacity: .65;
  margin-top: 5px;
}
.nova-emp-form {
  display: grid;
  grid-template-columns: minmax(0,1fr) minmax(160px,.45fr) auto;
  gap: 9px;
  align-items: end;
  margin-top: 15px;
}
.nova-emp-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}
.nova-emp-field label {
  font-size: 11px;
  font-weight: 650;
}
.nova-employees input,
.nova-employees select {
  font: inherit;
}
.nova-emp-field input,
.nova-emp-field select,
.nova-emp-select {
  min-height: 34px;
  width: 100%;
  border: 1px solid var(--border-color, rgba(130,130,150,.3));
  border-radius: 7px;
  background: var(--input-bg, transparent);
  color: inherit;
  padding: 6px 9px;
  font-size: 11px;
}
.nova-emp-btn {
  min-height: 31px;
  border: 1px solid var(--border-color, rgba(130,130,150,.3));
  border-radius: 7px;
  padding: 6px 9px;
  background: var(--card-bg, rgba(120,120,140,.1));
  color: inherit;
  font-size: 11px;
  font-weight: 650;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  cursor: pointer;
  white-space: nowrap;
}
.nova-emp-btn.primary {
  background: #6752d5;
  border-color: #6752d5;
  color: white;
}
.nova-emp-btn.danger {
  color: #dc6666;
}
.nova-emp-btn:disabled {
  opacity: .5;
  cursor: not-allowed;
}
.nova-emp-list {
  margin-top: 15px;
  border-top: 1px solid var(--border-color, rgba(130,130,150,.16));
}
.nova-emp-row {
  display: grid;
  grid-template-columns: minmax(160px,1fr) minmax(145px,.7fr) minmax(190px,1fr) auto;
  gap: 11px;
  align-items: center;
  padding: 11px 0;
  border-bottom: 1px solid var(--border-color, rgba(130,130,150,.13));
}
.nova-emp-name {
  font-size: 12px;
  font-weight: 700;
  overflow-wrap: anywhere;
}
.nova-emp-small {
  font-size: 10px;
  opacity: .68;
  margin-top: 3px;
  overflow-wrap: anywhere;
}
.nova-emp-permission {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  font-size: 11px;
  line-height: 1.45;
}
.nova-emp-permission input {
  margin-top: 3px;
  accent-color: #6752d5;
}
.nova-emp-status {
  font-size: 10px;
  border-radius: 20px;
  padding: 3px 7px;
  background: rgba(40,160,110,.12);
  color: #28a06e;
  display: inline-block;
  margin-inline-start: 5px;
  white-space: nowrap;
}
.nova-emp-status.off {
  background: rgba(210,90,90,.12);
  color: #d65c5c;
}
.nova-emp-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
}
.nova-emp-alert {
  padding: 8px 10px;
  border-radius: 8px;
  margin: 10px 0;
  font-size: 11px;
  display: flex;
  gap: 7px;
  align-items: flex-start;
}
.nova-emp-alert.error {
  background: rgba(220,65,65,.1);
  color: #dc6666;
}
.nova-emp-alert.success {
  background: rgba(35,165,110,.1);
  color: #28a06e;
}
.nova-emp-audit {
  font-size: 11px;
  display: grid;
  grid-template-columns: minmax(130px,.8fr) minmax(160px,1fr) minmax(160px,1fr);
  gap: 9px;
  padding: 9px 0;
  border-top: 1px solid var(--border-color, rgba(130,130,150,.13));
}
.nova-emp-modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 9999;
  background: rgba(10,12,20,.68);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 15px;
}
.nova-emp-modal {
  width: min(620px,100%);
  max-height: 88vh;
  overflow: auto;
  background: var(--card-bg, #171923);
  color: var(--text-primary, inherit);
  border: 1px solid var(--border-color, rgba(140,140,160,.25));
  border-radius: 12px;
  box-shadow: 0 18px 60px rgba(0,0,0,.3);
}
.nova-emp-modal-head {
  position: sticky;
  top: 0;
  z-index: 1;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-color, rgba(140,140,160,.2));
  background: var(--card-bg, #171923);
}
.nova-emp-modal-head h3 {
  margin: 0;
  font-size: 14px;
}
.nova-emp-modal-close {
  width: 28px;
  height: 28px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--border-color, rgba(140,140,160,.25));
  border-radius: 7px;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.nova-emp-modal-body {
  padding: 13px;
}
.nova-emp-preview-grid {
  display: grid;
  grid-template-columns: repeat(2,minmax(0,1fr));
  gap: 8px;
}
.nova-emp-preview-field {
  min-width: 0;
  padding: 9px;
  border: 1px solid var(--border-color, rgba(140,140,160,.16));
  border-radius: 8px;
  background: rgba(130,130,150,.035);
}
.nova-emp-preview-field.full {
  grid-column: 1 / -1;
}
.nova-emp-preview-label {
  display: block;
  margin-bottom: 4px;
  font-size: 10px;
  opacity: .65;
}
.nova-emp-preview-value {
  display: block;
  font-size: 11px;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.nova-emp-modal-footer {
  display: flex;
  justify-content: flex-end;
  padding: 0 13px 13px;
}
@media(max-width:760px) {
  .nova-emp-form,
  .nova-emp-row,
  .nova-emp-audit {
    grid-template-columns: 1fr;
  }
  .nova-emp-actions {
    justify-content: flex-start;
  }
}
@media(max-width:480px) {
  .nova-emp-preview-grid {
    grid-template-columns: 1fr;
  }
  .nova-emp-preview-field.full {
    grid-column: auto;
  }
}
`;

function formatDate(value, language) {
  if (!value) return "—";

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) return String(value);

  return date.toLocaleString(
    language === "ar" ? "ar" : language === "fr" ? "fr-FR" : "en-GB"
  );
}

export default function EmployeeManagement({
  company,
  language = "ar",
}) {
  const t = { ...translations.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(translations[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);

  const [members, setMembers] = useState([]);
  const [audit, setAudit] = useState([]);
  const [currentUser, setCurrentUser] = useState(null);

  const [email, setEmail] = useState("");
  const [newRole, setNewRole] = useState("procurement_user");

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [draftRoles, setDraftRoles] = useState({});
  const [previewMember, setPreviewMember] = useState(null);
  const [moduleDrafts, setModuleDrafts] = useState({});

  const companyId = company?.id;

  const ownMembership = useMemo(
    () =>
      members.find(
        (member) =>
          String(member.user_id) === String(currentUser?.id)
      ),
    [members, currentUser]
  );

  const isAdmin = ownMembership?.role === "company_admin";

  const canManageModuleAssignments =
    isAdmin ||
    (ownMembership?.role === "company_admin_limited" && ownMembership?.can_manage_member_modules);

  const canManageMembers = isAdmin || ownMembership?.role === "procurement_manager";
  const canManage = canManageMembers || canManageModuleAssignments;

  const canDelegateModuleManagement = isAdmin;

  const load = useCallback(async () => {
    if (!companyId) return;

    setLoading(true);
    setError("");

    try {
      const [memberRows, user] = await Promise.all([
        getEmployees(companyId),
        getCurrentUser(),
      ]);

      setMembers(Array.isArray(memberRows) ? memberRows : []);
      setCurrentUser(user);

      try {
        const rows = await getEmployeePermissionAudit(companyId);
        setAudit(Array.isArray(rows) ? rows : []);
      } catch {
        setAudit([]);
      }
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }, [companyId, t.error]);

  useEffect(() => {
    load();
  }, [load]);

  async function handleAdd(event) {
    event.preventDefault();

    setError("");
    setNotice("");

    if (!email.trim()) return;

    setSaving(true);

    try {
      await addEmployee(companyId, {
        email: email.trim().toLowerCase(),
        role: newRole,
        can_approve_awards: false,
      });

      setEmail("");
      setNotice(t.successAdd);

      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function handleRoleSave(member) {
    const role = draftRoles[member.id];

    if (!role || role === member.role) return;

    setError("");
    setNotice("");
    setSaving(true);

    try {
      await changeEmployeeRole(companyId, member.id, role);

      setNotice(t.successUpdate);

      setDraftRoles((old) => {
        const next = { ...old };
        delete next[member.id];
        return next;
      });

      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function handlePermission(member, value) {
    setError("");
    setNotice("");
    setSaving(true);

    try {
      await setEmployeeAwardPermission(
        companyId,
        member.id,
        value
      );

      setNotice(t.successUpdate);
      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function handleDeactivate(member) {
    if (!window.confirm(t.confirm)) return;

    setError("");
    setNotice("");
    setSaving(true);

    try {
      await deactivateEmployee(companyId, member.id);

      setNotice(t.successUpdate);
      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }


  const moduleOptions = [
    ["procurement", language === "ar" ? "المشتريات" : language === "fr" ? "Achats" : "Procurement"],
    ["purchase_orders", language === "ar" ? "أوامر الشراء" : language === "fr" ? "Commandes" : "Purchase orders"],
    ["accounts", language === "ar" ? "الحسابات" : language === "fr" ? "Comptabilité" : "Accounts"],
    ["general_ledger", language === "ar" ? "دفتر الأستاذ" : language === "fr" ? "Grand livre" : "General ledger"],
    ["accounts_receivable", language === "ar" ? "الذمم المدينة" : language === "fr" ? "Créances" : "Receivables"],
    ["banking", language === "ar" ? "البنوك" : language === "fr" ? "Banque" : "Banking"],
    ["payroll", language === "ar" ? "الرواتب" : language === "fr" ? "Paie" : "Payroll"],
    ["opening_balances", language === "ar" ? "الأرصدة الافتتاحية" : language === "fr" ? "Soldes d'ouverture" : "Opening balances"],
    ["tax", language === "ar" ? "الضرائب" : language === "fr" ? "Fiscalité" : "Tax"],
    ["inventory", language === "ar" ? "المخزون" : language === "fr" ? "Stocks" : "Inventory"],
    ["items", language === "ar" ? "دليل المواد" : language === "fr" ? "Catalogue des articles" : "Item catalog"],
    ["hr", language === "ar" ? "الموارد البشرية" : language === "fr" ? "Ressources humaines" : "Human resources"],
    ["email", language === "ar" ? "إعدادات البريد" : language === "fr" ? "E-mail" : "Email settings"],
    ["agents", language === "ar" ? "الوكلاء" : language === "fr" ? "Agents" : "Agents"],
    ["copilot", "Copilot"],
    ["developer", language === "ar" ? "المطور" : language === "fr" ? "Développeur" : "Developer"],
    ["dashboard", language === "ar" ? "لوحة التحكم" : language === "fr" ? "Tableau de bord" : "Dashboard"],
    ["employees", language === "ar" ? "الموظفون" : language === "fr" ? "Employés" : "Employees"],
    ["vendors", language === "ar" ? "الموردون" : language === "fr" ? "Fournisseurs" : "Vendors"],
    ["supplier_quotations", language === "ar" ? "عروض الموردين" : language === "fr" ? "Offres fournisseurs" : "Supplier quotations"],
    ["company_modules", language === "ar" ? "وحدات الشركة والإنتاج والمبيعات والجودة وخدمة العملاء" : language === "fr" ? "Modules, production, ventes, qualité et service client" : "Company modules, production, sales, quality and customer service"],
    ["procurement_reports", language === "ar" ? "تقارير المشتريات" : language === "fr" ? "Rapports d’achats" : "Procurement reports"],
    ["payment_terms", language === "ar" ? "شروط الدفع" : language === "fr" ? "Conditions de paiement" : "Payment terms"],
    ["financial_close", language === "ar" ? "الإقفال المالي" : language === "fr" ? "Clôture financière" : "Financial close"],
    ["cheque_requests", language === "ar" ? "طلبات الشيكات" : language === "fr" ? "Demandes de chèques" : "Cheque requests"],
    ["company_administration", language === "ar" ? "إدارة الشركة" : language === "fr" ? "Administration de l’entreprise" : "Company administration"],
    ["infrastructure", language === "ar" ? "البنية التحتية" : language === "fr" ? "Infrastructure" : "Infrastructure"],
  ];

  function moduleDraft(member) {
    return moduleDrafts[member.id] || {
      visible: member.visible_modules || [],
      editable: member.editable_modules || [],
    };
  }

  function changeModuleDraft(member, moduleKey, permission, checked) {
    setModuleDrafts((current) => {
      const existing = current[member.id] || {
        visible: member.visible_modules || [],
        editable: member.editable_modules || [],
      };
      let visible = [...existing.visible];
      let editable = [...existing.editable];
      if (permission === "visible") {
        visible = checked ? [...new Set([...visible, moduleKey])] : visible.filter((key) => key !== moduleKey);
        if (!checked) editable = editable.filter((key) => key !== moduleKey);
      } else {
        editable = checked ? [...new Set([...editable, moduleKey])] : editable.filter((key) => key !== moduleKey);
        if (checked && !visible.includes(moduleKey)) visible.push(moduleKey);
      }
      return { ...current, [member.id]: { visible, editable } };
    });
  }

  async function handleModuleAccessSave(member) {
    const draft = moduleDraft(member);
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await setEmployeeModuleAccess(companyId, member.id, draft.visible, draft.editable);
      setNotice(t.successUpdate);
      setModuleDrafts((current) => {
        const next = { ...current };
        delete next[member.id];
        return next;
      });
      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  async function handleModuleAdminDelegation(member, enabled) {
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await setEmployeeModuleAdminDelegation(companyId, member.id, enabled);
      setNotice(t.successUpdate);
      await load();
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  function roleLabel(role) {
    return t.roles[role] || role || t.unknown;
  }

  function openMemberPreview(member) {
    setPreviewMember(member);
  }

  function renderMemberPreview() {
    if (!previewMember) return null;

    const member = previewMember;
    const isSelf =
      String(member.user_id) === String(currentUser?.id);

    const fields = [
      {
        label: t.email,
        value: member.email,
        full: true,
      },
      {
        label: t.userId,
        value: member.user_id,
      },
      {
        label: t.membershipId,
        value: member.id,
      },
      {
        label: t.memberRole,
        value: roleLabel(member.role),
      },
      {
        label: t.status,
        value: member.is_active ? t.active : t.inactive,
      },
      {
        label: t.approvalStatus,
        value: member.can_approve_awards ? t.yes : t.no,
      },
      {
        label: t.account,
        value: member.full_name || t.unknown,
      },
      {
        label: t.self,
        value: isSelf ? t.yes : t.no,
      },
      {
        label: t.createdAt,
        value: formatDate(member.created_at, language),
      },
    ];

    return (
      <div
        className="nova-emp-modal-backdrop"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget) {
            setPreviewMember(null);
          }
        }}
      >
        <div
          className="nova-emp-modal"
          role="dialog"
          aria-modal="true"
          aria-label={t.details}
          dir={rtl ? "rtl" : "ltr"}
        >
          <div className="nova-emp-modal-head">
            <h3>{t.details}</h3>

            <button
              type="button"
              className="nova-emp-modal-close"
              onClick={() => setPreviewMember(null)}
              aria-label={t.close}
            >
              <X size={15} />
            </button>
          </div>

          <div className="nova-emp-modal-body">
            <div className="nova-emp-preview-grid">
              {fields.map((field, index) => (
                <div
                  className={`nova-emp-preview-field ${
                    field.full ? "full" : ""
                  }`}
                  key={`${field.label}-${index}`}
                >
                  <span className="nova-emp-preview-label">
                    {field.label}
                  </span>

                  <span className="nova-emp-preview-value">
                    {field.value ?? "—"}
                  </span>
                </div>
              ))}
            </div>
          </div>

          <div className="nova-emp-modal-footer">
            <button
              type="button"
              className="nova-emp-btn"
              onClick={() => setPreviewMember(null)}
            >
              {t.close}
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (!companyId) return null;

  return (
    <section
      className="nova-employees"
      dir={rtl ? "rtl" : "ltr"}
    >
      <style>{styles}</style>

      <div className="nova-emp-panel">
        <div className="nova-emp-head">
          <div>
            <h2>
              <Users
                size={17}
                style={{
                  verticalAlign: "middle",
                  marginInlineEnd: 7,
                }}
              />
              {(NOVA_MODULE_TITLES[language]?.employees || t.title)}
            </h2>

            <p>{t.subtitle}</p>

            <div className="nova-emp-count">
              {members.length} · {t.resultCount}
            </div>
          </div>

          <button
            className="nova-emp-btn"
            type="button"
            onClick={load}
            disabled={loading}
          >
            <RefreshCw size={13} />
            {t.refresh}
          </button>
        </div>

        {error && (
          <div className="nova-emp-alert error">
            <AlertCircle size={14} />
            {error}
          </div>
        )}

        {notice && (
          <div className="nova-emp-alert success">
            <CheckCircle2 size={14} />
            {notice}
          </div>
        )}

        {loading ? (
          <p className="nova-emp-muted" style={{ marginTop: 12 }}>
            {t.loading}
          </p>
        ) : !canManage ? (
          <p className="nova-emp-muted" style={{ marginTop: 12 }}>
            {t.adminOnly}
          </p>
        ) : (
          <>
            {canManageMembers && (
              <>
                <form
                  className="nova-emp-form"
                  onSubmit={handleAdd}
                >
              <div className="nova-emp-field">
                <label htmlFor="nova-employee-email">
                  {t.email}
                </label>

                <input
                  id="nova-employee-email"
                  type="email"
                  required
                  value={email}
                  onChange={(event) =>
                    setEmail(event.target.value)
                  }
                  placeholder="employee@company.com"
                />
              </div>

              <div className="nova-emp-field">
                <label htmlFor="nova-employee-role">
                  {t.role}
                </label>

                <select
                  id="nova-employee-role"
                  value={newRole}
                  onChange={(event) =>
                    setNewRole(event.target.value)
                  }
                >
                  {roleValues
                    .filter(
                      (role) =>
                        isAdmin ||
                        !["procurement_manager", "company_admin_limited"].includes(role)
                    )
                    .map((role) => (
                      <option key={role} value={role}>
                        {roleLabel(role)}
                      </option>
                    ))}
                </select>
                {newRole === "company_admin_limited" && (
                  <span className="nova-emp-small">{t.delegatedRoleHint}</span>
                )}
              </div>

              <button
                className="nova-emp-btn primary"
                type="submit"
                disabled={saving}
              >
                <UserPlus size={14} />
                {saving ? t.loading : t.add}
              </button>
            </form>

                <p
                  className="nova-emp-muted"
                  style={{ marginTop: 8 }}
                >
                  {t.registered} {t.invitation}
                </p>
              </>
            )}

            <div className="nova-emp-list">
              {members.length === 0 ? (
                <p
                  className="nova-emp-muted"
                  style={{ padding: "18px 0" }}
                >
                  {t.empty}
                </p>
              ) : (
                members.map((member) => {
                  const isSelf =
                    String(member.user_id) ===
                    String(currentUser?.id);

                  const canEdit =
                    !isSelf &&
                    member.is_active &&
                    (isAdmin || ownMembership?.role === "procurement_manager");

                  const selectedRole =
                    draftRoles[member.id] || member.role;

                  const canToggleApproval =
                    isAdmin ||
                    ownMembership?.role ===
                      "procurement_manager";

                  return (
                    <div
                      className="nova-emp-row"
                      key={member.id}
                    >
                      <div>
                        <div className="nova-emp-name">
                          {member.full_name ||
                            member.email ||
                            `User #${member.user_id}`}

                          {isSelf && (
                            <span className="nova-emp-status">
                              {t.self}
                            </span>
                          )}
                        </div>

                        <div className="nova-emp-small">
                          {member.email}
                        </div>

                        <span
                          className={
                            member.is_active
                              ? "nova-emp-status"
                              : "nova-emp-status off"
                          }
                        >
                          {member.is_active
                            ? t.active
                            : t.inactive}
                        </span>
                      </div>

                      <div className="nova-emp-field">
                        <label>{t.role}</label>

                        <select
                          className="nova-emp-select"
                          value={selectedRole}
                          disabled={!canEdit || saving}
                          onChange={(event) =>
                            setDraftRoles((old) => ({
                              ...old,
                              [member.id]: event.target.value,
                            }))
                          }
                        >
                          {[
                            ...new Set([
                              member.role,
                              ...roleValues.filter(
                                (role) =>
                                  isAdmin ||
                                  !["procurement_manager", "company_admin_limited"].includes(role)
                              ),
                            ]),
                          ]
                            .filter(Boolean)
                            .map((role) => (
                              <option key={role} value={role}>
                                {roleLabel(role)}
                              </option>
                            ))}
                        </select>
                        {selectedRole === "company_admin_limited" && (
                          <span className="nova-emp-small">{t.delegatedRoleHint}</span>
                        )}

                        {selectedRole !== member.role && (
                          <button
                            className="nova-emp-btn"
                            type="button"
                            disabled={saving}
                            onClick={() =>
                              handleRoleSave(member)
                            }
                          >
                            {t.saveRole}
                          </button>
                        )}
                      </div>

                      {canDelegateModuleManagement && member.role === "company_admin_limited" && (
                        <label className="nova-emp-permission">
                          <input
                            type="checkbox"
                            checked={!!member.can_manage_member_modules}
                            disabled={!member.is_active || saving}
                            onChange={(event) => handleModuleAdminDelegation(member, event.target.checked)}
                          />
                          <span>{t.delegateModules}</span>
                        </label>
                      )}

                      {canManageModuleAssignments && !isSelf && member.role !== "company_admin" && member.is_active && (
                        <div className="nova-emp-module-access">
                          <strong>{t.moduleAccess}</strong>
                          {member.visible_modules === null && (
                            <span className="nova-emp-small">Legacy role-based access — choose modules to set explicit access.</span>
                          )}
                          {moduleOptions.map(([key, label]) => {
                            const draft = moduleDraft(member);
                            return (
                              <div className="nova-emp-module-row" key={key}>
                                <span>{label}</span>
                                <label>
                                  <input type="checkbox" checked={draft.visible.includes(key)} disabled={saving}
                                    onChange={(event) => changeModuleDraft(member, key, "visible", event.target.checked)} />
                                  {t.view}
                                </label>
                                <label>
                                  <input type="checkbox" checked={draft.editable.includes(key)} disabled={saving}
                                    onChange={(event) => changeModuleDraft(member, key, "editable", event.target.checked)} />
                                  {t.edit}
                                </label>
                              </div>
                            );
                          })}
                          {!isAdmin && !(ownMembership?.editable_modules || []).length && (
                            <span className="nova-emp-small">{t.noAssignableModules}</span>
                          )}
                          <button className="nova-emp-btn" type="button" disabled={saving || (!isAdmin && !(ownMembership?.editable_modules || []).length)}
                            onClick={() => handleModuleAccessSave(member)}>{t.saveAccess}</button>
                        </div>
                      )}

                      <div>
                        <label className="nova-emp-permission">
                          <input
                            type="checkbox"
                            checked={!!member.can_approve_awards}
                            disabled={
                              !canEdit ||
                              member.role !== "procurement_user" ||
                              !canToggleApproval ||
                              saving
                            }
                            onChange={(event) =>
                              handlePermission(
                                member,
                                event.target.checked
                              )
                            }
                          />

                          <span>
                            {t.approval}
                            <br />
                            <span className="nova-emp-small">
                              {member.can_approve_awards
                                ? t.grant
                                : t.deny}
                            </span>
                          </span>
                        </label>

                        <div className="nova-emp-small">
                          {t.permissionNote}
                        </div>
                      </div>

                      <div className="nova-emp-actions">
                        <button
                          className="nova-emp-btn"
                          type="button"
                          onClick={() =>
                            openMemberPreview(member)
                          }
                        >
                          <Eye size={13} />
                          {t.preview}
                        </button>

                        {!isSelf &&
                          member.is_active &&
                          isAdmin && (
                            <button
                              className="nova-emp-btn danger"
                              type="button"
                              disabled={saving}
                              onClick={() =>
                                handleDeactivate(member)
                              }
                            >
                              <UserX size={13} />
                              {t.deactivate}
                            </button>
                          )}
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </>
        )}
      </div>

      {canManage && (
        <div className="nova-emp-panel">
          <div className="nova-emp-head">
            <h2>
              <History
                size={15}
                style={{
                  verticalAlign: "middle",
                  marginInlineEnd: 6,
                }}
              />
              {t.audit}
            </h2>
          </div>

          {audit.length === 0 ? (
            <p
              className="nova-emp-muted"
              style={{ marginTop: 10 }}
            >
              {t.noAudit}
            </p>
          ) : (
            audit.map((item) => {
              const action = String(item.action || "");

              let actionLabel = action;

              if (action === "award_approval_granted") {
                actionLabel = t.granted;
              } else if (
                action.startsWith("award_approval_revoked")
              ) {
                actionLabel = t.revoked;
              } else if (action.includes("role")) {
                actionLabel = t.roleChanged;
              }

              return (
                <div
                  className="nova-emp-audit"
                  key={item.id}
                >
                  <span>
                    {formatDate(item.created_at, language)}
                  </span>

                  <span>{actionLabel}</span>

                  <span>
                    {t.target}: #{item.target_user_id}
                    {" · "}
                    {t.actor}: #{item.actor_id}
                  </span>
                </div>
              );
            })
          )}
        </div>
      )}

      {renderMemberPreview()}
    </section>
  );
}
