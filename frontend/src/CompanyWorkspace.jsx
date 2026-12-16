
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import {
  Building2,
  BookOpen,
  Plus,
  RefreshCw,
  CheckCircle2,
  AlertCircle,
  FileText,
  FileSpreadsheet,
  Users,
  Boxes,
  MoreHorizontal,
  X,
  FileCheck,
  Calculator,
  Scale,
  CalendarCheck,
  Banknote,
  Code2,
  ShieldCheck,
  Mail,
  Bot,
  LayoutDashboard,
  BarChart3,
  FolderKanban,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Minus,
  Maximize2,
  Minimize2,
  Star,
  Factory,
  LifeBuoy,
} from "lucide-react";

import { getCompanies, createCompany, getFavorites, addFavorite, removeFavorite } from "./services/api";
const EmployeeManagement = lazy(() => import("./EmployeeManagement"));
const CompanyAdministration = lazy(() => import("./CompanyAdministration"));
const PlatformAdministration = lazy(() => import("./PlatformAdministration"));
const InventoryWorkspace = lazy(() => import("./InventoryWorkspace"));
const PurchaseOrdersDirectory = lazy(() => import("./PurchaseOrdersDirectory"));
const AccountsWorkspace = lazy(() => import("./AccountsWorkspace"));
const GeneralLedgerWorkspace = lazy(() => import("./GeneralLedgerWorkspace"));
const AccountsReceivableWorkspace = lazy(() => import("./AccountsReceivableWorkspace"));
const SalesWorkspace = lazy(() => import("./SalesWorkspace"));
const ProjectsWorkspace = lazy(() => import("./ProjectsWorkspace"));
const FixedAssetsWorkspace = lazy(() => import("./FixedAssetsWorkspace"));
const QualityWorkspace = lazy(() => import("./QualityWorkspace"));
const ManufacturingWorkspace = lazy(() => import("./ManufacturingWorkspace"));
const CustomerServiceWorkspace = lazy(() => import("./CustomerServiceWorkspace"));
const OperationsExtrasWorkspace = lazy(() => import("./OperationsExtrasWorkspace"));
const PlatformWorkspace = lazy(() => import("./PlatformWorkspace"));
const BankingWorkspace = lazy(() => import("./BankingWorkspace"));
const PayrollExpensesWorkspace = lazy(() => import("./PayrollExpensesWorkspace"));
const OpeningBalancesWorkspace = lazy(() => import("./OpeningBalancesWorkspace"));
const FinanceControlsWorkspace = lazy(() => import("./FinanceControlsWorkspace"));
const TaxConfigurationWorkspace = lazy(() => import("./TaxConfigurationWorkspace"));
const VendorsDirectory = lazy(() => import("./VendorsDirectory"));
const EmailSendersWorkspace = lazy(() => import("./EmailSendersWorkspace"));
const AgentControlCenter = lazy(() => import("./AgentControlCenter"));
const AgentReportsWorkspace = lazy(() => import("./AgentReportsWorkspace"));
const DeveloperWorkspace = lazy(() => import("./DeveloperWorkspace"));
const CopilotWorkspace = lazy(() => import("./CopilotWorkspace"));
const DeveloperModulesPanel = lazy(() => import("./DeveloperModulesPanel"));
const EmployeeRequestsPanel = lazy(() => import("./EmployeeRequestsPanel"));
const DashboardOverview = lazy(() => import("./DashboardOverview"));
const ItemsManagement = lazy(() => import("./ItemsManagement"));
const ChequeRequestsWorkspace = lazy(() => import("./ChequeRequestsWorkspace"));
const PaymentTermsWorkspace = lazy(() => import("./PaymentTermsWorkspace"));
const ProcurementReports = lazy(() => import("./ProcurementReports"));
const SupplierQuotationsDirectory = lazy(() => import("./SupplierQuotationsDirectory"));
import { NOVA_COMMON_TRANSLATIONS, NOVA_WORKSPACE_TITLES } from "./i18n/common";

const translations = {
  ar: {
    title: "مساحة العمل",
    subtitle: "إدارة عمليات الشركة من مكان واحد",
    create: "إنشاء شركة جديدة",
    companyName: "اسم الشركة",
    legalName: "الاسم القانوني (اختياري)",
    country: "الدولة",
    currency: "العملة",
    createButton: "إنشاء مساحة الشركة",
    loading: "جارٍ تحميل الشركات...",
    saving: "جارٍ إنشاء الشركة...",
    empty: "لا توجد شركة مرتبطة بحسابك حتى الآن",
    emptyHint: "أنشئ مساحة شركتك للبدء في إدارة المشتريات والمخزون.",
    choose: "اختيار الشركة",
    refresh: "تحديث البيانات",
    required: "يرجى إدخال اسم الشركة.",
    success: "تم إنشاء الشركة وتجهيز أدوار الوكلاء الستة المشتركة. أضف الموردين والمواد والموظفين لبدء التشغيل.",
    error: "تعذر تنفيذ العملية. حاول مرة أخرى.",
    procurement: "المشتريات",
    purchaseOrders: "أوامر الشراء",
    supplierQuotations: "عروض أسعار الموردين",
    vendors: "الموردون",
    accounts: "الحسابات",
    generalLedger: "دفتر الأستاذ العام",
    receivables: "العملاء والذمم المدينة",
    sales: "المبيعات",
    projects: "المشاريع وضبط التكاليف",
    fixedAssets: "الأصول الثابتة والذمم",
    quality: "إدارة الجودة",
    manufacturing: "التصنيع",
    customerService: "خدمة العملاء",
    operationsExtras: "عمليات إضافية",
    supportPlatform: "الدعم والمنصة",
    banking: "الحسابات البنكية والتسوية",
    payrollExpenses: "الرواتب ومصروفات الموظفين",
    openingBalances: "الأرصدة الافتتاحية",
    financialClose: "إقفال السنة والضرائب",
    taxConfiguration: "إعدادات الضرائب",
    chequeRequests: "طلبات الشيكات",
    email: "إعدادات البريد الإلكتروني",
    agents: "مركز التحكم بالوكلاء",
    copilot: "مساعد الشركة الذكي",
    developer: "مطور الشركة الذكي",
    companyAdministration: "إدارة الشركة",
    platformAdministration: "إدارة المنصة",
    agentReports: "تقارير الوكلاء",
    dashboard: "لوحة التحكم",
    employees: "الموظفون",
    humanResources: "الموارد البشرية",
    inventory: "المخزون",
    items: "المواد",
    procurementReports: "تقارير المشتريات",
    paymentTerms: "شروط الدفع",
    paymentTerm: "شرط الدفع",
    more: "المزيد",
    close: "إغلاق",
    modules: "وحدات النظام",
    countries: [
      ["AE", "الإمارات العربية المتحدة"],
      ["DZ", "الجزائر"],
      ["SA", "المملكة العربية السعودية"],
      ["QA", "قطر"],
      ["OM", "عُمان"],
      ["KW", "الكويت"],
      ["BH", "البحرين"],
      ["EG", "مصر"],
      ["FR", "فرنسا"],
      ["GB", "المملكة المتحدة"],
      ["US", "الولايات المتحدة"],
      ["OT", "دولة أخرى"],
    ],
  },

  fr: {
    title: "Espace de travail",
    subtitle: "Gérez les opérations de votre entreprise au même endroit",
    create: "Créer une entreprise",
    companyName: "Nom de l'entreprise",
    legalName: "Raison sociale (facultatif)",
    country: "Pays",
    currency: "Devise",
    createButton: "Créer l'espace entreprise",
    loading: "Chargement des entreprises...",
    saving: "Création en cours...",
    empty: "Aucune entreprise n'est associée à votre compte",
    emptyHint: "Créez votre espace pour commencer à gérer les achats et les stocks.",
    choose: "Sélectionner une entreprise",
    refresh: "Actualiser les données",
    required: "Veuillez saisir le nom de l'entreprise.",
    success: "Entreprise créée et six rôles d’agents NOVA provisionnés. Ajoutez vos fournisseurs, articles et employés pour commencer.",
    error: "Impossible de terminer l'opération. Réessayez.",
    procurement: "Achats",
    purchaseOrders: "Bons de commande",
    supplierQuotations: "Offres des fournisseurs",
    vendors: "Fournisseurs",
    accounts: "Comptabilité",
    generalLedger: "Grand livre général",
    receivables: "Clients et comptes clients",
    sales: "Ventes",
    projects: "Projets et coûts",
    fixedAssets: "Immobilisations et dettes",
    quality: "Gestion de la qualité",
    manufacturing: "Fabrication",
    customerService: "Service client",
    operationsExtras: "Opérations complémentaires",
    supportPlatform: "Support et plateforme",
    banking: "Banques et rapprochement",
    payrollExpenses: "Paie et frais des employés",
    openingBalances: "Soldes d’ouverture",
    financialClose: "Clôture annuelle et taxes",
    taxConfiguration: "Configuration fiscale",
    chequeRequests: "Demandes de chèques",
    email: "Paramètres e-mail",
    agents: "Centre de contrôle des agents",
    copilot: "Copilot de l’entreprise",
    developer: "Développeur IA de l’entreprise",
    companyAdministration: "Administration de l’entreprise",
    platformAdministration: "Administration de la plateforme",
    agentReports: "Rapports des agents",
    dashboard: "Tableau de bord",
    employees: "Employés",
    humanResources: "Ressources humaines",
    inventory: "Stocks",
    items: "Articles",
    procurementReports: "Rapports des achats",
    paymentTerms: "Conditions de paiement",
    paymentTerm: "Condition de paiement",
    more: "Plus",
    close: "Fermer",
    modules: "Modules",
    countries: [
      ["AE", "Émirats arabes unis"],
      ["DZ", "Algérie"],
      ["SA", "Arabie saoudite"],
      ["QA", "Qatar"],
      ["OM", "Oman"],
      ["KW", "Koweït"],
      ["BH", "Bahreïn"],
      ["EG", "Égypte"],
      ["FR", "France"],
      ["GB", "Royaume-Uni"],
      ["US", "États-Unis"],
      ["OT", "Autre pays"],
    ],
  },

  en: {
    title: "Workspace",
    subtitle: "Manage your company operations in one place",
    create: "Create a new company",
    companyName: "Company name",
    legalName: "Legal name (optional)",
    country: "Country",
    currency: "Currency",
    createButton: "Create company workspace",
    loading: "Loading companies...",
    saving: "Creating company...",
    empty: "No company is linked to your account yet",
    emptyHint: "Create your workspace to start managing procurement and inventory.",
    choose: "Select company",
    refresh: "Refresh data",
    required: "Please enter the company name.",
    success: "Company created and the six shared NOVA agent roles provisioned. Add suppliers, items and employees to start using the workflows.",
    error: "The operation could not be completed. Please try again.",
    procurement: "Procurement",
    purchaseOrders: "Purchase Orders",
    supplierQuotations: "Supplier Quotations",
    vendors: "Vendors",
    accounts: "Accounts",
    generalLedger: "General Ledger",
    receivables: "Customers & Receivables",
    sales: "Sales",
    projects: "Projects & Cost Control",
    fixedAssets: "Fixed Assets & Payables",
    quality: "Quality Management",
    manufacturing: "Manufacturing",
    customerService: "Customer Service",
    operationsExtras: "Operations Extras",
    supportPlatform: "Support & Platform",
    banking: "Banking & Reconciliation",
    payrollExpenses: "Payroll & Employee Expenses",
    openingBalances: "Opening Balances",
    financialClose: "Year-End Close & Tax",
    taxConfiguration: "Tax Configuration",
    chequeRequests: "Cheque Requests",
    email: "Email Settings",
    agents: "Agent Control Center",
    copilot: "Company Copilot",
    developer: "Company AI Developer",
    companyAdministration: "Company Administration",
    platformAdministration: "Platform Administration",
    agentReports: "Agent Report",
    dashboard: "Dashboard",
    employees: "Employees",
    humanResources: "Human Resources",
    inventory: "Inventory",
    items: "Items",
    procurementReports: "Procurement Reports",
    paymentTerms: "Payment Terms",
    paymentTerm: "Payment Term",
    more: "More",
    close: "Close",
    modules: "Modules",
    countries: [
      ["AE", "United Arab Emirates"],
      ["DZ", "Algeria"],
      ["SA", "Saudi Arabia"],
      ["QA", "Qatar"],
      ["OM", "Oman"],
      ["KW", "Kuwait"],
      ["BH", "Bahrain"],
      ["EG", "Egypt"],
      ["FR", "France"],
      ["GB", "United Kingdom"],
      ["US", "United States"],
      ["OT", "Other country"],
    ],
  },
};


const primaryWorkspaceTranslations = {
es:{title:"Espacio de trabajo",subtitle:"Gestione las operaciones de su empresa en un solo lugar",create:"Crear una empresa",companyName:"Nombre de la empresa",legalName:"Nombre legal (opcional)",country:"País",currency:"Moneda",createButton:"Crear espacio de empresa",loading:"Cargando empresas...",saving:"Creando empresa...",empty:"Aún no hay ninguna empresa vinculada a su cuenta",emptyHint:"Cree su espacio para gestionar compras e inventario.",choose:"Seleccionar empresa",refresh:"Actualizar datos",required:"Introduzca el nombre de la empresa.",success:"Empresa creada. Añada proveedores, artículos y empleados para comenzar.",error:"No se pudo completar la operación. Inténtelo de nuevo.",procurement:"Compras",purchaseOrders:"Órdenes de compra",supplierQuotations:"Cotizaciones de proveedores",vendors:"Proveedores",accounts:"Cuentas",banking:"Bancos y conciliación",payrollExpenses:"Nóminas y gastos",openingBalances:"Saldos iniciales",financialClose:"Cierre anual e impuestos",chequeRequests:"Solicitudes de cheques",email:"Configuración de correo",agents:"Centro de control de agentes",copilot:"Copiloto de la empresa",developer:"Desarrollador IA de la empresa",agentReports:"Informes de agentes",dashboard:"Panel",employees:"Empleados",humanResources:"Recursos humanos",inventory:"Inventario",items:"Artículos",procurementReports:"Informes de compras",paymentTerms:"Condiciones de pago",paymentTerm:"Condición de pago",more:"Más",close:"Cerrar",modules:"Módulos"},
zh:{title:"工作区",subtitle:"在一个地方管理公司运营",create:"创建公司",companyName:"公司名称",legalName:"法定名称（可选）",country:"国家/地区",currency:"货币",createButton:"创建公司工作区",loading:"正在加载公司...",saving:"正在创建公司...",empty:"您的账户尚未关联公司",emptyHint:"创建工作区以开始管理采购和库存。",choose:"选择公司",refresh:"刷新数据",required:"请输入公司名称。",success:"公司已创建。请添加供应商、物料和员工以开始使用。",error:"操作无法完成，请重试。",procurement:"采购",purchaseOrders:"采购订单",supplierQuotations:"供应商报价",vendors:"供应商",accounts:"账户",banking:"工资与员工费用",payrollExpenses:"工资与员工费用",openingBalances:"期初余额",financialClose:"年终结账与税务",chequeRequests:"支票申请",email:"电子邮件设置",agents:"智能代理控制中心",copilot:"公司智能助手",developer:"公司 AI 开发者",agentReports:"代理报告",dashboard:"仪表板",employees:"员工",humanResources:"人力资源",inventory:"库存",items:"物料",procurementReports:"采购报告",paymentTerms:"付款条件",paymentTerm:"付款条件",more:"更多",close:"关闭",modules:"模块"},
hi:{title:"कार्यस्थल",subtitle:"अपनी कंपनी के संचालन को एक ही स्थान पर प्रबंधित करें",create:"नई कंपनी बनाएँ",companyName:"कंपनी का नाम",legalName:"कानूनी नाम (वैकल्पिक)",country:"देश",currency:"मुद्रा",createButton:"कंपनी कार्यस्थल बनाएँ",loading:"कंपनियाँ लोड हो रही हैं...",saving:"कंपनी बनाई जा रही है...",empty:"अभी तक आपके खाते से कोई कंपनी जुड़ी नहीं है",emptyHint:"खरीद और इन्वेंटरी प्रबंधित करने के लिए कार्यस्थल बनाएँ।",choose:"कंपनी चुनें",refresh:"डेटा रीफ़्रेश करें",required:"कंपनी का नाम दर्ज करें।",success:"कंपनी बन गई। शुरू करने के लिए आपूर्तिकर्ता, आइटम और कर्मचारी जोड़ें।",error:"कार्य पूरा नहीं हो सका। पुनः प्रयास करें।",procurement:"खरीद",purchaseOrders:"खरीद आदेश",supplierQuotations:"आपूर्तिकर्ता कोटेशन",vendors:"आपूर्तिकर्ता",accounts:"खाते",chequeRequests:"चेक अनुरोध",email:"ईमेल सेटिंग",agents:"एजेंट नियंत्रण केंद्र",copilot:"कंपनी Copilot",developer:"कंपनी AI डेवलपर",agentReports:"एजेंट रिपोर्ट",dashboard:"डैशबोर्ड",employees:"कर्मचारी",humanResources:"मानव संसाधन",inventory:"इन्वेंटरी",items:"आइटम",procurementReports:"खरीद रिपोर्ट",paymentTerms:"भुगतान शर्तें",paymentTerm:"भुगतान शर्त",more:"अधिक",close:"बंद करें",modules:"मॉड्यूल"},
pt:{title:"Espaço de trabalho",subtitle:"Gerencie as operações da empresa em um só lugar",create:"Criar empresa",companyName:"Nome da empresa",legalName:"Nome legal (opcional)",country:"País",currency:"Moeda",createButton:"Criar espaço da empresa",loading:"Carregando empresas...",saving:"Criando empresa...",empty:"Nenhuma empresa está vinculada à sua conta",emptyHint:"Crie seu espaço para gerenciar compras e estoque.",choose:"Selecionar empresa",refresh:"Atualizar dados",required:"Informe o nome da empresa.",success:"Empresa criada. Adicione fornecedores, itens e funcionários para começar.",error:"Não foi possível concluir a operação. Tente novamente.",procurement:"Compras",purchaseOrders:"Pedidos de compra",supplierQuotations:"Cotações de fornecedores",vendors:"Fornecedores",accounts:"Contas",chequeRequests:"Solicitações de cheque",email:"Configurações de e-mail",agents:"Central de agentes",copilot:"Copiloto da empresa",developer:"Desenvolvedor IA da empresa",agentReports:"Relatórios dos agentes",dashboard:"Painel",employees:"Funcionários",humanResources:"Recursos humanos",inventory:"Estoque",items:"Itens",procurementReports:"Relatórios de compras",paymentTerms:"Condições de pagamento",paymentTerm:"Condição de pagamento",more:"Mais",close:"Fechar",modules:"Módulos"},
ru:{title:"Рабочее пространство",subtitle:"Управляйте операциями компании в одном месте",create:"Создать компанию",companyName:"Название компании",legalName:"Юридическое название (необязательно)",country:"Страна",currency:"Валюта",createButton:"Создать пространство компании",loading:"Загрузка компаний...",saving:"Создание компании...",empty:"К вашему аккаунту пока не привязана компания",emptyHint:"Создайте пространство для управления закупками и запасами.",choose:"Выбрать компанию",refresh:"Обновить данные",required:"Введите название компании.",success:"Компания создана. Добавьте поставщиков, товары и сотрудников.",error:"Не удалось выполнить операцию. Повторите попытку.",procurement:"Закупки",purchaseOrders:"Заказы на закупку",supplierQuotations:"Предложения поставщиков",vendors:"Поставщики",accounts:"Счета",chequeRequests:"Запросы чеков",email:"Настройки почты",agents:"Центр управления агентами",copilot:"Корпоративный Copilot",developer:"ИИ-разработчик компании",agentReports:"Отчёты агентов",dashboard:"Панель управления",employees:"Сотрудники",humanResources:"Кадры",inventory:"Запасы",items:"Товары",procurementReports:"Отчёты о закупках",paymentTerms:"Условия оплаты",paymentTerm:"Условие оплаты",more:"Ещё",close:"Закрыть",modules:"Модули"},
de:{title:"Arbeitsbereich",subtitle:"Verwalten Sie Ihre Unternehmensabläufe an einem Ort",create:"Unternehmen erstellen",companyName:"Unternehmensname",legalName:"Rechtlicher Name (optional)",country:"Land",currency:"Währung",createButton:"Unternehmensbereich erstellen",loading:"Unternehmen werden geladen...",saving:"Unternehmen wird erstellt...",empty:"Ihrem Konto ist noch kein Unternehmen zugeordnet",emptyHint:"Erstellen Sie Ihren Bereich für Einkauf und Lagerverwaltung.",choose:"Unternehmen auswählen",refresh:"Daten aktualisieren",required:"Bitte geben Sie den Unternehmensnamen ein.",success:"Unternehmen erstellt. Fügen Sie Lieferanten, Artikel und Mitarbeitende hinzu.",error:"Der Vorgang konnte nicht abgeschlossen werden. Bitte erneut versuchen.",procurement:"Beschaffung",purchaseOrders:"Bestellungen",supplierQuotations:"Lieferantenangebote",vendors:"Lieferanten",accounts:"Konten",chequeRequests:"Scheckanfragen",email:"E-Mail-Einstellungen",agents:"Agenten-Kontrollzentrum",copilot:"Unternehmens-Copilot",developer:"Unternehmens-KI-Entwickler",agentReports:"Agentenberichte",dashboard:"Dashboard",employees:"Mitarbeitende",humanResources:"Personalwesen",inventory:"Lagerbestand",items:"Artikel",procurementReports:"Einkaufsberichte",paymentTerms:"Zahlungsbedingungen",paymentTerm:"Zahlungsbedingung",more:"Mehr",close:"Schließen",modules:"Module"},
ja:{title:"ワークスペース",subtitle:"会社の業務を一か所で管理",create:"会社を作成",companyName:"会社名",legalName:"正式名称（任意）",country:"国",currency:"通貨",createButton:"会社ワークスペースを作成",loading:"会社を読み込み中...",saving:"会社を作成中...",empty:"アカウントに紐づく会社はまだありません",emptyHint:"ワークスペースを作成して調達と在庫の管理を開始してください。",choose:"会社を選択",refresh:"データを更新",required:"会社名を入力してください。",success:"会社を作成しました。仕入先、品目、従業員を追加してください。",error:"操作を完了できませんでした。もう一度お試しください。",procurement:"調達",purchaseOrders:"発注書",supplierQuotations:"仕入先見積",vendors:"仕入先",accounts:"会計",chequeRequests:"小切手依頼",email:"メール設定",agents:"エージェント管理",copilot:"会社Copilot",developer:"会社AI開発者",agentReports:"エージェントレポート",dashboard:"ダッシュボード",employees:"従業員",humanResources:"人事",inventory:"在庫",items:"品目",procurementReports:"調達レポート",paymentTerms:"支払条件",paymentTerm:"支払条件",more:"その他",close:"閉じる",modules:"モジュール"},
ko:{title:"작업 공간",subtitle:"한 곳에서 회사 운영 관리",create:"회사 만들기",companyName:"회사명",legalName:"법인명(선택)",country:"국가",currency:"통화",createButton:"회사 작업 공간 만들기",loading:"회사 불러오는 중...",saving:"회사 생성 중...",empty:"계정에 연결된 회사가 아직 없습니다",emptyHint:"구매 및 재고 관리를 시작하려면 작업 공간을 만드세요.",choose:"회사 선택",refresh:"데이터 새로고침",required:"회사명을 입력하세요.",success:"회사가 생성되었습니다. 공급업체, 품목 및 직원을 추가하세요.",error:"작업을 완료할 수 없습니다. 다시 시도하세요.",procurement:"구매",purchaseOrders:"구매 주문",supplierQuotations:"공급업체 견적",vendors:"공급업체",accounts:"계정",chequeRequests:"수표 요청",email:"이메일 설정",agents:"에이전트 제어 센터",copilot:"회사 Copilot",developer:"회사 AI 개발자",agentReports:"에이전트 보고서",dashboard:"대시보드",employees:"직원",humanResources:"인사",inventory:"재고",items:"품목",procurementReports:"구매 보고서",paymentTerms:"결제 조건",paymentTerm:"결제 조건",more:"더 보기",close:"닫기",modules:"모듈"},
it:{title:"Area di lavoro",subtitle:"Gestisci le operazioni aziendali in un unico posto",create:"Crea azienda",companyName:"Nome azienda",legalName:"Ragione sociale (facoltativa)",country:"Paese",currency:"Valuta",createButton:"Crea spazio aziendale",loading:"Caricamento aziende...",saving:"Creazione azienda...",empty:"Nessuna azienda è ancora collegata al tuo account",emptyHint:"Crea il tuo spazio per gestire acquisti e inventario.",choose:"Seleziona azienda",refresh:"Aggiorna dati",required:"Inserisci il nome dell'azienda.",success:"Azienda creata. Aggiungi fornitori, articoli e dipendenti per iniziare.",error:"Operazione non riuscita. Riprova.",procurement:"Acquisti",purchaseOrders:"Ordini di acquisto",supplierQuotations:"Preventivi fornitori",vendors:"Fornitori",accounts:"Conti",chequeRequests:"Richieste assegni",email:"Impostazioni email",agents:"Centro di controllo agenti",copilot:"Copilota aziendale",developer:"Sviluppatore IA aziendale",agentReports:"Rapporti agenti",dashboard:"Dashboard",employees:"Dipendenti",humanResources:"Risorse umane",inventory:"Magazzino",items:"Articoli",procurementReports:"Rapporti acquisti",paymentTerms:"Termini di pagamento",paymentTerm:"Termine di pagamento",more:"Altro",close:"Chiudi",modules:"Moduli"},
tr:{title:"Çalışma alanı",subtitle:"Şirket operasyonlarınızı tek yerden yönetin",create:"Yeni şirket oluştur",companyName:"Şirket adı",legalName:"Yasal ad (isteğe bağlı)",country:"Ülke",currency:"Para birimi",createButton:"Şirket çalışma alanı oluştur",loading:"Şirketler yükleniyor...",saving:"Şirket oluşturuluyor...",empty:"Hesabınıza henüz bir şirket bağlı değil",emptyHint:"Satın alma ve envanteri yönetmek için çalışma alanı oluşturun.",choose:"Şirket seç",refresh:"Verileri yenile",required:"Şirket adını girin.",success:"Şirket oluşturuldu. Başlamak için tedarikçi, ürün ve çalışan ekleyin.",error:"İşlem tamamlanamadı. Tekrar deneyin.",procurement:"Satın alma",purchaseOrders:"Satın alma siparişleri",supplierQuotations:"Tedarikçi teklifleri",vendors:"Tedarikçiler",accounts:"Hesaplar",chequeRequests:"Çek talepleri",email:"E-posta ayarları",agents:"Ajan kontrol merkezi",copilot:"Şirket Copilot",developer:"Şirket AI geliştiricisi",agentReports:"Ajan raporları",dashboard:"Kontrol paneli",employees:"Çalışanlar",humanResources:"İnsan kaynakları",inventory:"Stok",items:"Ürünler",procurementReports:"Satın alma raporları",paymentTerms:"Ödeme koşulları",paymentTerm:"Ödeme koşulu",more:"Daha fazla",close:"Kapat",modules:"Modüller"},
id:{title:"Ruang kerja",subtitle:"Kelola operasi perusahaan dalam satu tempat",create:"Buat perusahaan",companyName:"Nama perusahaan",legalName:"Nama resmi (opsional)",country:"Negara",currency:"Mata uang",createButton:"Buat ruang kerja perusahaan",loading:"Memuat perusahaan...",saving:"Membuat perusahaan...",empty:"Belum ada perusahaan yang terhubung ke akun Anda",emptyHint:"Buat ruang kerja untuk mengelola pengadaan dan inventaris.",choose:"Pilih perusahaan",refresh:"Perbarui data",required:"Masukkan nama perusahaan.",success:"Perusahaan dibuat. Tambahkan pemasok, barang, dan karyawan untuk memulai.",error:"Operasi tidak dapat diselesaikan. Coba lagi.",procurement:"Pengadaan",purchaseOrders:"Pesanan pembelian",supplierQuotations:"Penawaran pemasok",vendors:"Pemasok",accounts:"Akun",chequeRequests:"Permintaan cek",email:"Pengaturan email",agents:"Pusat kendali agen",copilot:"Copilot perusahaan",developer:"Pengembang AI perusahaan",agentReports:"Laporan agen",dashboard:"Dasbor",employees:"Karyawan",humanResources:"Sumber daya manusia",inventory:"Inventaris",items:"Barang",procurementReports:"Laporan pengadaan",paymentTerms:"Ketentuan pembayaran",paymentTerm:"Ketentuan pembayaran",more:"Lainnya",close:"Tutup",modules:"Modul"},
ur:{title:"ورک اسپیس",subtitle:"اپنی کمپنی کے تمام امور ایک جگہ سے منظم کریں",create:"نئی کمپنی بنائیں",companyName:"کمپنی کا نام",legalName:"قانونی نام (اختیاری)",country:"ملک",currency:"کرنسی",createButton:"کمپنی ورک اسپیس بنائیں",loading:"کمپنیاں لوڈ ہو رہی ہیں...",saving:"کمپنی بنائی جا رہی ہے...",empty:"ابھی آپ کے اکاؤنٹ سے کوئی کمپنی منسلک نہیں",emptyHint:"خریداری اور اسٹاک کے انتظام کے لیے ورک اسپیس بنائیں۔",choose:"کمپنی منتخب کریں",refresh:"ڈیٹا تازہ کریں",required:"کمپنی کا نام درج کریں۔",success:"کمپنی بن گئی۔ آغاز کے لیے سپلائرز، اشیا اور ملازمین شامل کریں۔",error:"عمل مکمل نہیں ہو سکا۔ دوبارہ کوشش کریں۔",procurement:"خریداری",purchaseOrders:"خریداری کے آرڈرز",supplierQuotations:"سپلائر کے نرخ",vendors:"سپلائرز",accounts:"اکاؤنٹس",chequeRequests:"چیک کی درخواستیں",email:"ای میل کی ترتیبات",agents:"ایجنٹ کنٹرول سینٹر",copilot:"کمپنی Copilot",developer:"کمپنی AI ڈویلپر",agentReports:"ایجنٹ رپورٹس",dashboard:"ڈیش بورڈ",employees:"ملازمین",humanResources:"انسانی وسائل",inventory:"اسٹاک",items:"اشیا",procurementReports:"خریداری رپورٹس",paymentTerms:"ادائیگی کی شرائط",paymentTerm:"ادائیگی کی شرط",more:"مزید",close:"بند کریں",modules:"ماڈیولز"},
fa:{title:"فضای کاری",subtitle:"مدیریت عملیات شرکت در یک مکان",create:"ایجاد شرکت",companyName:"نام شرکت",legalName:"نام قانونی (اختیاری)",country:"کشور",currency:"ارز",createButton:"ایجاد فضای شرکت",loading:"در حال بارگذاری شرکت‌ها...",saving:"در حال ایجاد شرکت...",empty:"هنوز شرکتی به حساب شما متصل نیست",emptyHint:"برای مدیریت خرید و موجودی فضای کاری ایجاد کنید.",choose:"انتخاب شرکت",refresh:"به‌روزرسانی داده‌ها",required:"نام شرکت را وارد کنید.",success:"شرکت ایجاد شد. برای شروع تأمین‌کنندگان، کالاها و کارکنان را اضافه کنید.",error:"عملیات انجام نشد. دوباره تلاش کنید.",procurement:"تدارکات",purchaseOrders:"سفارش‌های خرید",supplierQuotations:"پیشنهادهای تأمین‌کنندگان",vendors:"تأمین‌کنندگان",accounts:"حساب‌ها",chequeRequests:"درخواست چک",email:"تنظیمات ایمیل",agents:"مرکز کنترل عامل‌ها",copilot:"دستیار هوشمند شرکت",developer:"توسعه‌دهنده هوش مصنوعی شرکت",agentReports:"گزارش عامل‌ها",dashboard:"داشبورد",employees:"کارکنان",humanResources:"منابع انسانی",inventory:"موجودی",items:"اقلام",procurementReports:"گزارش‌های خرید",paymentTerms:"شرایط پرداخت",paymentTerm:"شرط پرداخت",more:"بیشتر",close:"بستن",modules:"ماژول‌ها"},
fil:{title:"Workspace",subtitle:"Pamahalaan ang operasyon ng kumpanya sa iisang lugar",create:"Gumawa ng kumpanya",companyName:"Pangalan ng kumpanya",legalName:"Legal na pangalan (opsyonal)",country:"Bansa",currency:"Pera",createButton:"Gumawa ng company workspace",loading:"Nilo-load ang mga kumpanya...",saving:"Ginagawa ang kumpanya...",empty:"Wala pang kumpanyang nakakonekta sa iyong account",emptyHint:"Gumawa ng workspace upang pamahalaan ang procurement at inventory.",choose:"Pumili ng kumpanya",refresh:"I-refresh ang data",required:"Ilagay ang pangalan ng kumpanya.",success:"Nagawa ang kumpanya. Magdagdag ng supplier, item at empleyado upang magsimula.",error:"Hindi nakumpleto ang operasyon. Subukan muli.",procurement:"Pagbili",purchaseOrders:"Mga purchase order",supplierQuotations:"Mga quotation ng supplier",vendors:"Mga supplier",accounts:"Mga account",chequeRequests:"Mga kahilingan sa tseke",email:"Mga setting ng email",agents:"Sentro ng kontrol ng agent",copilot:"Copilot ng kumpanya",developer:"AI developer ng kumpanya",agentReports:"Mga ulat ng agent",dashboard:"Dashboard",employees:"Mga empleyado",humanResources:"Human resources",inventory:"Imbentaryo",items:"Mga item",procurementReports:"Mga ulat sa pagbili",paymentTerms:"Mga tuntunin sa pagbabayad",paymentTerm:"Tuntunin sa pagbabayad",more:"Higit pa",close:"Isara",modules:"Mga module"},
pl:{title:"Obszar roboczy",subtitle:"Zarządzaj operacjami firmy w jednym miejscu",create:"Utwórz firmę",companyName:"Nazwa firmy",legalName:"Nazwa prawna (opcjonalnie)",country:"Kraj",currency:"Waluta",createButton:"Utwórz obszar firmy",loading:"Ładowanie firm...",saving:"Tworzenie firmy...",empty:"Do konta nie jest jeszcze przypisana żadna firma",emptyHint:"Utwórz obszar, aby zarządzać zakupami i zapasami.",choose:"Wybierz firmę",refresh:"Odśwież dane",required:"Wprowadź nazwę firmy.",success:"Firma utworzona. Dodaj dostawców, produkty i pracowników.",error:"Nie udało się wykonać operacji. Spróbuj ponownie.",procurement:"Zakupy",purchaseOrders:"Zamówienia zakupu",supplierQuotations:"Oferty dostawców",vendors:"Dostawcy",accounts:"Konta",chequeRequests:"Wnioski o czek",email:"Ustawienia poczty",agents:"Centrum agentów",copilot:"Copilot firmy",developer:"Firmowy programista AI",agentReports:"Raporty agentów",dashboard:"Pulpit",employees:"Pracownicy",humanResources:"Zasoby ludzkie",inventory:"Magazyn",items:"Pozycje",procurementReports:"Raporty zakupów",paymentTerms:"Warunki płatności",paymentTerm:"Warunek płatności",more:"Więcej",close:"Zamknij",modules:"Moduły"},
nl:{title:"Werkruimte",subtitle:"Beheer uw bedrijfsactiviteiten op één plek",create:"Bedrijf aanmaken",companyName:"Bedrijfsnaam",legalName:"Juridische naam (optioneel)",country:"Land",currency:"Valuta",createButton:"Bedrijfswerkruimte aanmaken",loading:"Bedrijven laden...",saving:"Bedrijf aanmaken...",empty:"Er is nog geen bedrijf aan uw account gekoppeld",emptyHint:"Maak een werkruimte om inkoop en voorraad te beheren.",choose:"Bedrijf selecteren",refresh:"Gegevens vernieuwen",required:"Voer de bedrijfsnaam in.",success:"Bedrijf aangemaakt. Voeg leveranciers, artikelen en medewerkers toe.",error:"De bewerking is mislukt. Probeer het opnieuw.",procurement:"Inkoop",purchaseOrders:"Inkooporders",supplierQuotations:"Offertes van leveranciers",vendors:"Leveranciers",accounts:"Rekeningen",chequeRequests:"Chequeaanvragen",email:"E-mailinstellingen",agents:"Agentbeheercentrum",copilot:"Bedrijfs-Copilot",developer:"Bedrijfs-AI-ontwikkelaar",agentReports:"Agentrapporten",dashboard:"Dashboard",employees:"Medewerkers",humanResources:"Personeelszaken",inventory:"Voorraad",items:"Artikelen",procurementReports:"Inkooprapporten",paymentTerms:"Betalingsvoorwaarden",paymentTerm:"Betalingsvoorwaarde",more:"Meer",close:"Sluiten",modules:"Modules"},
cs:{title:"Pracovní prostor",subtitle:"Spravujte firemní operace na jednom místě",create:"Vytvořit společnost",companyName:"Název společnosti",legalName:"Právní název (volitelné)",country:"Země",currency:"Měna",createButton:"Vytvořit firemní prostor",loading:"Načítání společností...",saving:"Vytváření společnosti...",empty:"K vašemu účtu zatím není přiřazena žádná společnost",emptyHint:"Vytvořte prostor pro správu nákupu a zásob.",choose:"Vybrat společnost",refresh:"Obnovit data",required:"Zadejte název společnosti.",success:"Společnost byla vytvořena. Přidejte dodavatele, položky a zaměstnance.",error:"Operaci se nepodařilo dokončit. Zkuste to znovu.",procurement:"Nákup",purchaseOrders:"Nákupní objednávky",supplierQuotations:"Nabídky dodavatelů",vendors:"Dodavatelé",accounts:"Účty",chequeRequests:"Žádosti o šek",email:"Nastavení e-mailu",agents:"Centrum agentů",copilot:"Firemní Copilot",developer:"Firemní vývojář AI",agentReports:"Zprávy agentů",dashboard:"Přehled",employees:"Zaměstnanci",humanResources:"Lidské zdroje",inventory:"Zásoby",items:"Položky",procurementReports:"Nákupní zprávy",paymentTerms:"Platební podmínky",paymentTerm:"Platební podmínka",more:"Více",close:"Zavřít",modules:"Moduly"},
sv:{title:"Arbetsyta",subtitle:"Hantera företagets verksamhet på ett och samma ställe",create:"Skapa företag",companyName:"Företagsnamn",legalName:"Juridiskt namn (valfritt)",country:"Land",currency:"Valuta",createButton:"Skapa företagsarbetsyta",loading:"Laddar företag...",saving:"Skapar företag...",empty:"Inget företag är ännu kopplat till ditt konto",emptyHint:"Skapa en arbetsyta för att hantera inköp och lager.",choose:"Välj företag",refresh:"Uppdatera data",required:"Ange företagets namn.",success:"Företaget har skapats. Lägg till leverantörer, artiklar och anställda.",error:"Åtgärden kunde inte slutföras. Försök igen.",procurement:"Inköp",purchaseOrders:"Inköpsorder",supplierQuotations:"Leverantörsofferter",vendors:"Leverantörer",accounts:"Konton",chequeRequests:"Checkförfrågningar",email:"E-postinställningar",agents:"Agentkontrollcenter",copilot:"Företagets Copilot",developer:"Företagets AI-utvecklare",agentReports:"Agentrapporter",dashboard:"Instrumentpanel",employees:"Anställda",humanResources:"Personal",inventory:"Lager",items:"Artiklar",procurementReports:"Inköpsrapporter",paymentTerms:"Betalningsvillkor",paymentTerm:"Betalningsvillkor",more:"Mer",close:"Stäng",modules:"Moduler"}
};
for (const [code, values] of Object.entries(primaryWorkspaceTranslations)) translations[code] = {...translations.en, ...values};

const currencies = [
  ["AED", "AED — UAE Dirham"],
  ["DZD", "DZD — Algerian Dinar"],
  ["SAR", "SAR — Saudi Riyal"],
  ["QAR", "QAR — Qatari Riyal"],
  ["OMR", "OMR — Omani Rial"],
  ["KWD", "KWD — Kuwaiti Dinar"],
  ["BHD", "BHD — Bahraini Dinar"],
  ["EGP", "EGP — Egyptian Pound"],
  ["EUR", "EUR — Euro"],
  ["GBP", "GBP — British Pound"],
  ["USD", "USD — US Dollar"],
];

const sections = [
  { id: "dashboard", icon: LayoutDashboard, label: "dashboard", mobile: true },
  { id: "copilot", icon: Bot, label: "copilot", mobile: true },
  {
    id: "inventory",
    icon: Boxes,
    label: "inventory",
    mobile: true,
  },
  {
    id: "employees",
    icon: Users,
    label: "employees",
    mobile: true,
  },
  {
    id: "humanResources",
    icon: Users,
    label: "humanResources",
    mobile: true,
  },
  {
    id: "vendors",
    icon: Users,
    label: "vendors",
    mobile: false,
  },
  {
    id: "supplierQuotations",
    icon: FileSpreadsheet,
    label: "supplierQuotations",
    mobile: false,
  },
  {
    id: "purchaseOrders",
    icon: FileCheck,
    label: "purchaseOrders",
    mobile: false,
  },
  {
    id: "items",
    icon: Boxes,
    label: "items",
    mobile: false,
  },
  { id: "procurementReports", icon: BarChart3, label: "procurementReports", mobile: false },
  { id: "agentReports", icon: BarChart3, label: "agentReports", mobile: false },
  { id: "paymentTerms", icon: FileText, label: "paymentTerms", mobile: false },
  {
    id: "accounts",
    icon: Calculator,
    label: "accounts",
    mobile: false,
  },
  {
    id: "generalLedger",
    icon: BookOpen,
    label: "generalLedger",
    mobile: false,
  },
  {
    id: "receivables",
    icon: Users,
    label: "receivables",
    mobile: false,
  },
  {
    id: "sales",
    icon: FileCheck,
    label: "sales",
    mobile: false,
  },
  {
    id: "projects",
    icon: FolderKanban,
    label: "projects",
    mobile: false,
  },
  {
    id: "fixedAssets",
    icon: Calculator,
    label: "fixedAssets",
    mobile: false,
  },
  {
    id: "quality",
    icon: ShieldCheck,
    label: "quality",
    mobile: false,
  },
  {
    id: "manufacturing",
    icon: Factory,
    label: "manufacturing",
    mobile: false,
  },
  {
    id: "customerService",
    icon: LifeBuoy,
    label: "customerService",
    mobile: false,
  },
  {
    id: "operationsExtras",
    icon: ShieldCheck,
    label: "operationsExtras",
    mobile: false,
  },
  {
    id: "supportPlatform",
    icon: ShieldCheck,
    label: "supportPlatform",
    mobile: false,
  },
  {
    id: "banking",
    icon: Banknote,
    label: "banking",
    mobile: false,
  },
  {
    id: "payrollExpenses",
    icon: Calculator,
    label: "payrollExpenses",
    mobile: false,
  },
  {
    id: "openingBalances",
    icon: Scale,
    label: "openingBalances",
    mobile: false,
  },
  {
    id: "financialClose",
    icon: CalendarCheck,
    label: "financialClose",
    mobile: false,
  },
  {
    id: "taxConfiguration",
    icon: Calculator,
    label: "taxConfiguration",
    mobile: false,
  },
  {
    id: "chequeRequests",
    icon: Banknote,
    label: "chequeRequests",
    mobile: false,
  },
  {
    id: "email",
    icon: Mail,
    label: "email",
    mobile: false,
  },
  {
    id: "agents",
    icon: Bot,
    label: "agents",
    mobile: false,
  },
  {
    id: "developer",
    icon: Code2,
    label: "developer",
    mobile: false,
  },
  {
    id: "companyAdministration",
    icon: ShieldCheck,
    label: "companyAdministration",
    mobile: false,
  },
  {
    id: "platformAdministration",
    icon: ShieldCheck,
    label: "platformAdministration",
    mobile: false,
  },

];

const workspaceGroups = [
  { id: "workspace", label: "workspace", sections: ["dashboard", "copilot"] },
  { id: "operations", label: "operations", sections: ["vendors", "supplierQuotations", "purchaseOrders", "inventory", "items", "paymentTerms", "accounts", "generalLedger", "receivables", "sales", "projects", "fixedAssets", "quality", "manufacturing", "customerService", "operationsExtras", "banking", "payrollExpenses", "openingBalances", "financialClose", "taxConfiguration", "chequeRequests"] },
  { id: "people", label: "people", sections: ["employees", "humanResources"] },
  { id: "intelligence", label: "intelligence", sections: ["agents", "agentReports", "procurementReports"] },
  { id: "platform", label: "platform", sections: ["supportPlatform", "email", "developer", "companyAdministration", "platformAdministration"] },
];

const workspaceGroupLabels = {
  ar: { workspace: "مساحة العمل", operations: "العمليات", people: "الأفراد", intelligence: "الذكاء والتحليلات", platform: "المنصة والإدارة" },
  fr: { workspace: "Espace de travail", operations: "Opérations", people: "Ressources humaines", intelligence: "Intelligence et analyses", platform: "Plateforme et administration" },
  en: { workspace: "Workspace", operations: "Business operations", people: "People", intelligence: "Intelligence & analytics", platform: "Platform & administration" },
};

export default function CompanyWorkspace({ language = "ar", user = null, openCreateOnMount = false, onCreateFormOpened }) {
  const t = { ...translations.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(translations[language] || {}) };
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);

  const [companies, setCompanies] = useState([]);
  const [selectedId, setSelectedId] = useState("");
  const [activeSection, setActiveSection] = useState("dashboard");
  const [moreOpen, setMoreOpen] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [desktopSidebarCollapsed, setDesktopSidebarCollapsed] = useState(false);
  const [floatingWindowSection, setFloatingWindowSection] = useState("");
  const [floatingWindowMinimized, setFloatingWindowMinimized] = useState(false);
  const [floatingWindowMaximized, setFloatingWindowMaximized] = useState(false);
  const [floatingWindowPosition, setFloatingWindowPosition] = useState(null);
  const floatingWindowRef = useRef(null);
  const floatingWindowDrag = useRef(null);

  useEffect(() => {
    const moveWindow = (event) => {
      const drag = floatingWindowDrag.current;
      const panel = floatingWindowRef.current;
      if (!drag || !panel || event.pointerId !== drag.pointerId) return;
      const maxX = Math.max(8, window.innerWidth - panel.offsetWidth - 8);
      const maxY = Math.max(8, window.innerHeight - panel.offsetHeight - 8);
      setFloatingWindowPosition({
        x: Math.min(maxX, Math.max(8, event.clientX - drag.offsetX)),
        y: Math.min(maxY, Math.max(8, event.clientY - drag.offsetY)),
      });
    };
    const stopWindowDrag = (event) => {
      if (floatingWindowDrag.current?.pointerId !== event.pointerId) return;
      floatingWindowDrag.current = null;
    };
    window.addEventListener("pointermove", moveWindow);
    window.addEventListener("pointerup", stopWindowDrag);
    window.addEventListener("pointercancel", stopWindowDrag);
    return () => {
      window.removeEventListener("pointermove", moveWindow);
      window.removeEventListener("pointerup", stopWindowDrag);
      window.removeEventListener("pointercancel", stopWindowDrag);
    };
  }, []);

  function openFloatingWindow(sectionId = activeSection) {
    if (!sectionId || !selectedCompany) return;
    setFloatingWindowSection(sectionId);
    if (!floatingWindowPosition) {
      setFloatingWindowPosition({
        x: Math.max(8, Math.round((window.innerWidth - Math.min(900, window.innerWidth - 32)) / 2)),
        y: Math.max(8, Math.round((window.innerHeight - Math.min(window.innerHeight * 0.78, window.innerHeight - 32)) / 2)),
      });
    }
    setFloatingWindowMinimized(false);
    setFloatingWindowMaximized(false);
  }

  function startFloatingWindowDrag(event) {
    if (event.target.closest("button, a, input, select, textarea")) return;
    if (floatingWindowMaximized) return;
    const rect = event.currentTarget.parentElement.getBoundingClientRect();
    floatingWindowDrag.current = {
      offsetX: event.clientX - rect.left,
      offsetY: event.clientY - rect.top,
      pointerId: event.pointerId,
    };
    setFloatingWindowPosition({ x: rect.left, y: rect.top });
    event.preventDefault();
  }

  const [name, setName] = useState("");
  const [legalName, setLegalName] = useState("");
  const [country, setCountry] = useState("AE");
  const [currency, setCurrency] = useState("AED");

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showCreateForm, setShowCreateForm] = useState(Boolean(openCreateOnMount));
  const [favorites, setFavorites] = useState([]);

  useEffect(() => {
    if (!selectedId) { setFavorites([]); return; }
    let cancelled = false;
    getFavorites(selectedId)
      .then((rows) => { if (!cancelled) setFavorites(Array.isArray(rows) ? rows : []); })
      .catch(() => { if (!cancelled) setFavorites([]); });
    return () => { cancelled = true; };
  }, [selectedId]);

  async function toggleFavorite(section) {
    if (!selectedId) return;
    const existing = favorites.find((row) => row.screen_key === section.id);
    try {
      if (existing) {
        await removeFavorite(selectedId, existing.id);
        setFavorites((rows) => rows.filter((row) => row.id !== existing.id));
      } else {
        const created = await addFavorite(selectedId, {
          screen_key: section.id,
          label: t[section.label] || section.id,
          sort_order: favorites.length,
        });
        setFavorites((rows) => [...rows, created]);
      }
    } catch { /* favorites are best-effort UI state */ }
  }

  const selectedCompany = companies.find(
    (company) => String(company.id) === String(selectedId)
  );

  useEffect(() => {
    const openCurrentSection = () => {
      if (selectedCompany) openFloatingWindow(activeSection);
    };
    window.addEventListener("nova:open-floating-window", openCurrentSection);
    return () => window.removeEventListener("nova:open-floating-window", openCurrentSection);
  }, [selectedCompany, activeSection]);
  const currentMembershipRole = (user?.company_memberships || []).find(
    (membership) => String(membership.company_id) === String(selectedId) && membership.is_active
  )?.role || "viewer";
  const canAdministerCompany = ["company_admin", "company_admin_limited", "finance_manager", "general_manager", "accounts_manager", "accounts_clerk", "internal_auditor"].includes(currentMembershipRole);
  const canViewFinance = ["company_admin", "finance_manager", "general_manager", "board_member", "internal_auditor", "accounts_manager", "accounts_clerk"].includes(currentMembershipRole);
  const canViewSales = ["company_admin", "company_admin_limited", "general_manager", "finance_manager", "board_member", "internal_auditor", "operations_manager", "procurement_manager", "procurement_user", "accounts_clerk", "accounts_manager", "sales_manager", "sales_user", "production_manager", "production_planner", "customer_service_manager", "customer_service_agent", "project_manager"].includes(currentMembershipRole);
  // Projects read roles from the permission matrix (HR/sales_user/etc. excluded).
  const canViewFixedAssets = ["company_admin", "company_admin_limited", "finance_manager", "general_manager", "board_member", "internal_auditor", "accounts_manager", "accounts_clerk"].includes(currentMembershipRole);
  // Quality read roles from the permission matrix (sales/HR excluded).
  const canViewQuality = ["company_admin", "company_admin_limited", "general_manager", "board_member", "internal_auditor", "operations_manager", "procurement_manager", "procurement_user", "quality_manager", "quality_user", "production_manager", "production_planner", "production_supervisor", "customer_service_manager", "customer_service_agent", "project_manager", "warehouse_manager", "warehouse_user"].includes(currentMembershipRole);
  // Project Management: matrix projects-read, incl. scoped engineer/
  // employee (assigned projects only) and warehouse (quantities only).
  const canViewProjects = ["company_admin", "company_admin_limited", "general_manager", "finance_manager", "board_member", "internal_auditor", "operations_manager", "procurement_manager", "accounts_manager", "accounts_clerk", "sales_manager", "quality_manager", "production_manager", "project_manager", "project_engineer", "warehouse_manager", "warehouse_user", "employee"].includes(currentMembershipRole);
  // Manufacturing/customer-service read roles from the permission matrix.
  const canViewManufacturing = ["company_admin", "company_admin_limited", "general_manager", "finance_manager", "board_member", "internal_auditor", "operations_manager", "procurement_manager", "procurement_user", "sales_manager", "sales_user", "quality_manager", "quality_user", "production_manager", "production_planner", "production_supervisor", "production_operator", "customer_service_manager", "project_manager", "warehouse_manager", "warehouse_user"].includes(currentMembershipRole);
  // Procurement nav: matrix procurement-read intersected with the
  // backend commercial READ_ROLES, so no shown section 403s on load
  // (viewer/requester/warehouse_manager/production_manager have matrix
  // read but no backend commercial access; accounts_clerk is the reverse).
  const canViewProcurement = ["company_admin", "company_admin_limited", "general_manager", "finance_manager", "board_member", "internal_auditor", "operations_manager", "procurement_manager", "procurement_user", "accounts_manager", "quality_manager", "project_manager"].includes(currentMembershipRole);
  // Inventory nav: backend INVENTORY_READ_ROLES = matrix inventory-read
  // union procurement READ_ROLES, minus viewer (accounts_clerk included).
  const canViewInventory = ["company_admin", "company_admin_limited", "general_manager", "finance_manager", "board_member", "internal_auditor", "operations_manager", "procurement_manager", "procurement_user", "accounts_clerk", "accounts_manager", "sales_manager", "sales_user", "quality_manager", "quality_user", "production_manager", "production_planner", "production_supervisor", "production_operator", "customer_service_manager", "customer_service_agent", "project_manager", "warehouse_manager", "warehouse_user"].includes(currentMembershipRole);
  // Employees: membership managers plus hr_manager (read-only member list).
  const canViewEmployees = ["company_admin", "company_admin_limited", "procurement_manager", "hr_manager"].includes(currentMembershipRole);
  // Human Resources holds sensitive HR/payroll registers; the backend
  // restricts them to company_admin/hr_manager, so nav matches that
  // (narrower than matrix hr-read) instead of showing a 403 page.
  const canViewHumanResources = ["company_admin", "hr_manager"].includes(currentMembershipRole);
  const canViewCustomerService = ["company_admin", "company_admin_limited", "general_manager", "finance_manager", "board_member", "internal_auditor", "operations_manager", "accounts_manager", "sales_manager", "sales_user", "quality_manager", "quality_user", "production_manager", "customer_service_manager", "customer_service_agent"].includes(currentMembershipRole);
  const visibleSections = sections.filter((section) =>
    (section.id !== "platformAdministration" || Boolean(user?.is_platform_owner)) &&
    (section.id !== "companyAdministration" || canAdministerCompany) &&
    (!["accounts", "generalLedger", "receivables", "banking", "openingBalances", "financialClose", "taxConfiguration"].includes(section.id) || canViewFinance) &&
    (section.id !== "sales" || canViewSales) &&
    (section.id !== "projects" || canViewProjects) &&
    (section.id !== "fixedAssets" || canViewFixedAssets) &&
    (section.id !== "quality" || canViewQuality) &&
    (section.id !== "manufacturing" || canViewManufacturing) &&
    (section.id !== "customerService" || canViewCustomerService) &&
    (!["vendors", "supplierQuotations", "purchaseOrders", "items", "paymentTerms", "procurementReports"].includes(section.id) || canViewProcurement) &&
    (section.id !== "inventory" || canViewInventory) &&
    (section.id !== "employees" || canViewEmployees) &&
    (section.id !== "humanResources" || canViewHumanResources) &&
    (section.id !== "operationsExtras" || ["company_admin","company_admin_limited","general_manager","internal_auditor","operations_manager"].includes(currentMembershipRole))
  );

  async function loadCompanies() {
    setLoading(true);
    setError("");

    try {
      const result = await getCompanies();
      const list = Array.isArray(result) ? result : [];

      setCompanies(list);

      setSelectedId((current) => {
        if (
          current &&
          list.some((company) => String(company.id) === String(current))
        ) {
          return current;
        }

        return list[0]?.id ? String(list[0].id) : "";
      });
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadCompanies();
  }, []);

  useEffect(() => {
    if (!openCreateOnMount) return;
    setShowCreateForm(true);
    onCreateFormOpened?.();
  }, [openCreateOnMount, onCreateFormOpened]);

  async function handleCreate(event) {
    event.preventDefault();
    setError("");
    setNotice("");

    if (name.trim().length < 2) {
      setError(t.required);
      return;
    }

    setSaving(true);

    try {
      const result = await createCompany({
        name: name.trim(),
        legal_name: legalName.trim(),
        country,
        currency,
      });

      const refreshed = await getCompanies();
      const list = Array.isArray(refreshed) ? refreshed : [];

      setCompanies(list);

      const createdId = result?.id;
      const createdExists = list.some(
        (company) => String(company.id) === String(createdId)
      );

      setSelectedId(
        createdExists
          ? String(createdId)
          : list[0]?.id
            ? String(list[0].id)
            : ""
      );

      setActiveSection("agents");
      setShowCreateForm(false);
      setName("");
      setLegalName("");
      setNotice(t.success);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setSaving(false);
    }
  }

  function selectSection(section) {
    setActiveSection(section);
    setMoreOpen(false);
    setSidebarOpen(false);
  }

  function renderSectionContent(sectionId) {
    switch (sectionId) {
      case "dashboard": return <DashboardOverview company={selectedCompany} language={language} role={currentMembershipRole} isPlatformOwner={user?.is_platform_owner} onNavigate={selectSection} />;
      case "copilot": return <CopilotWorkspace company={selectedCompany} language={language} />;
      case "vendors": return <VendorsDirectory company={selectedCompany} language={language} onOpenAccounts={() => setActiveSection("accounts")} onOpenPurchaseOrders={() => setActiveSection("purchaseOrders")} />;
      case "items": return <ItemsManagement company={selectedCompany} language={language} />;
      case "procurementReports": return <ProcurementReports company={selectedCompany} language={language} />;
      case "paymentTerms": return <PaymentTermsWorkspace company={selectedCompany} language={language} variant="terms" />;
      case "paymentTerm": return <PaymentTermsWorkspace company={selectedCompany} language={language} variant="term" />;
      case "supplierQuotations": return <SupplierQuotationsDirectory company={selectedCompany} language={language} />;
      case "purchaseOrders": return <PurchaseOrdersDirectory company={selectedCompany} language={language} onOpenAccounts={() => setActiveSection("accounts")} onOpenInventory={() => setActiveSection("inventory")} />;
      case "accounts": return <AccountsWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "generalLedger": return <GeneralLedgerWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "receivables": return <AccountsReceivableWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "sales": return <SalesWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "projects": return <ProjectsWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "fixedAssets": return <FixedAssetsWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "quality": return <QualityWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "manufacturing": return <ManufacturingWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "customerService": return <CustomerServiceWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "operationsExtras": return <OperationsExtrasWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "supportPlatform": return <PlatformWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "banking": return <BankingWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "payrollExpenses": return <PayrollExpensesWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "openingBalances": return <OpeningBalancesWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "financialClose": return <FinanceControlsWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "taxConfiguration": return <TaxConfigurationWorkspace company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "chequeRequests": return <ChequeRequestsWorkspace company={selectedCompany} language={language} />;
      case "email": return <EmailSendersWorkspace company={selectedCompany} language={language} />;
      case "agents": return <AgentControlCenter company={selectedCompany} language={language} onNavigate={selectSection} />;
      case "developer": return <DeveloperWorkspace company={selectedCompany} language={language} />;
      case "companyAdministration": return <CompanyAdministration company={selectedCompany} language={language} userRole={currentMembershipRole} />;
      case "platformAdministration": return user?.is_platform_owner ? <PlatformAdministration language={language} /> : null;
      case "agentReports": return <AgentReportsWorkspace company={selectedCompany} language={language} />;
      case "employees": return <><EmployeeRequestsPanel company={selectedCompany} language={language} /><EmployeeManagement company={selectedCompany} language={language} /></>;
      case "humanResources": return <DeveloperModulesPanel company={selectedCompany} language={language} titleOverride={t.humanResources} />;
      case "inventory": return <InventoryWorkspace company={selectedCompany} language={language} />;
      default: return null;
    }
  }

  const mobileItems = [
    { id: "dashboard", label: t.dashboard, icon: LayoutDashboard },
    { id: "copilot", label: t.copilot, icon: Bot },
    { id: "purchaseOrders", label: t.purchaseOrders, icon: FileCheck },
    { id: "agents", label: t.agents, icon: Bot },
    { id: "more", label: t.more, icon: MoreHorizontal },
  ].filter((item) => item.id === "more" || visibleSections.some((section) => section.id === item.id));

  const styles = `
    .nova-company {
      width: min(1500px, calc(100% - 48px));
      margin: 22px auto 48px;
      color: var(--text-primary, var(--text, inherit));
      min-width: 0;
    }

    .nova-company-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      flex-wrap: wrap;
      margin-bottom: 22px;
    }

    .nova-company-heading {
      display: flex;
      align-items: center;
      gap: 12px;
      min-width: 0;
    }

    .nova-company-icon {
      width: 44px;
      height: 44px;
      flex-shrink: 0;
      display: grid;
      place-items: center;
      border-radius: 13px;
      color: var(--accent, #7865dc);
      background: var(--accent-soft, rgba(103,82,213,.12));
    }

    .nova-company-heading h2 {
      margin: 0 0 4px;
      font-size: 17px;
      font-weight: 800;
    }

    .nova-company-heading p {
      margin: 0;
      color: var(--muted, #888);
      font-size: 12px;
      line-height: 1.6;
    }

    .nova-company-header-actions {
      display: flex;
      align-items: center;
      gap: 10px;
    }

    .nova-company-picker select {
      min-height: 40px;
      max-width: 250px;
      padding: 0 12px;
      border: 1px solid var(--border, rgba(130,130,150,.25));
      border-radius: 9px;
      color: inherit;
      background: var(--surface, transparent);
      font: inherit;
      font-size: 12px;
    }

    .nova-company-refresh {
      width: 40px;
      height: 40px;
      display: grid;
      place-items: center;
      border: 1px solid var(--border, rgba(130,130,150,.25));
      border-radius: 9px;
      color: var(--muted, #888);
      background: var(--surface, transparent);
      cursor: pointer;
    }

    .nova-company-refresh:hover {
      color: var(--accent, #7865dc);
      background: var(--accent-soft, rgba(103,82,213,.08));
    }

    .nova-company-refresh:disabled {
      opacity: .55;
      cursor: wait;
    }

    .nova-company-alert {
      display: flex;
      align-items: flex-start;
      gap: 10px;
      padding: 11px 13px;
      margin: 12px 0;
      border-radius: 9px;
      font-size: 12px;
      line-height: 1.6;
    }

    .nova-company-alert.error {
      color: var(--danger, #d84b4b);
      background: rgba(220,65,65,.09);
    }

    .nova-company-alert.success {
      color: var(--success, #239c70);
      background: rgba(35,165,110,.09);
    }

    .nova-company-layout {
      display: grid;
      grid-template-columns: 220px minmax(0, 1fr);
      gap: 20px;
      align-items: start;
    }

    .nova-company-sidebar {
      position: sticky;
      top: 20px;
      padding: 7px;
      border: 1px solid var(--border, rgba(130,130,150,.2));
      border-radius: 12px;
      background: var(--surface, transparent);
    }

    .nova-sidebar-caption {
      padding: 10px 10px;
      color: var(--muted, #888);
      font-size: 10px;
      font-weight: 750;
      text-transform: uppercase;
      letter-spacing: .04em;
    }

    .nova-sidebar-item {
      width: 100%;
      min-height: 42px;
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 0 11px;
      margin-bottom: 3px;
      border: 0;
      border-radius: 8px;
      color: var(--text, inherit);
      background: transparent;
      text-align: start;
      font: inherit;
      font-size: 12px;
      font-weight: 650;
      cursor: pointer;
      transition: background .15s ease, color .15s ease;
    }

    .nova-sidebar-item svg {
      flex-shrink: 0;
      color: var(--muted, #888);
    }

    .nova-sidebar-item:hover {
      background: var(--surface-2, rgba(120,120,140,.07));
    }

    .nova-sidebar-item.active {
      color: var(--accent, #7865dc);
      background: var(--accent-soft, rgba(103,82,213,.12));
      font-weight: 750;
    }

    .nova-sidebar-item.active svg {
      color: var(--accent, #7865dc);
    }

    .nova-company-content {
      min-width: 0;
      font-size: 12px;
      line-height: 1.55;
    }

    /* Unified typography for every module displayed inside the workspace */
    .nova-company-content h1 {
      font-size: 18px !important;
      line-height: 1.4 !important;
    }

    .nova-company-content h2 {
      font-size: 16px !important;
      line-height: 1.45 !important;
    }

    .nova-company-content h3 {
      font-size: 14px !important;
      line-height: 1.45 !important;
    }

    .nova-company-content h4,
    .nova-company-content h5,
    .nova-company-content h6 {
      font-size: 13px !important;
      line-height: 1.45 !important;
    }

    .nova-company-content p,
    .nova-company-content label,
    .nova-company-content li,
    .nova-company-content td,
    .nova-company-content th,
    .nova-company-content legend,
    .nova-company-content dt,
    .nova-company-content dd {
      font-size: 12px !important;
      line-height: 1.6;
    }

    .nova-company-content small,
    .nova-company-content .muted,
    .nova-company-content .nova-proc-muted,
    .nova-company-content .nova-rfq-meta,
    .nova-company-content .nova-rfq-reference {
      font-size: 11px !important;
    }

    .nova-company-content button,
    .nova-company-content input,
    .nova-company-content select,
    .nova-company-content textarea {
      font-size: 12px !important;
    }

    .nova-company-content table {
      font-size: 12px !important;
    }

    .nova-company-content th,
    .nova-company-content td {
      padding-top: 8px;
      padding-bottom: 8px;
    }

    .nova-company-panel {
      padding: 20px;
      border: 1px solid var(--border, rgba(130,130,150,.2));
      border-radius: 12px;
      background: var(--surface, transparent);
    }

    .nova-company-form-heading {
      display: flex;
      align-items: center;
      gap: 12px;
      margin-bottom: 18px;
    }

    .nova-company-form-heading h2 {
      margin: 0 0 5px;
      font-size: 16px;
    }

    .nova-company-form-heading p {
      margin: 0;
      color: var(--muted, #888);
      font-size: 12px;
      line-height: 1.6;
    }

    .nova-company-empty-icon {
      width: 46px;
      height: 46px;
      display: grid;
      place-items: center;
      flex-shrink: 0;
      border-radius: 12px;
      color: var(--accent, #7865dc);
      background: var(--accent-soft, rgba(103,82,213,.12));
    }

    .nova-company-form {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
    }

    .nova-company-field {
      display: flex;
      flex-direction: column;
      gap: 7px;
      min-width: 0;
    }

    .nova-company-field label {
      font-size: 12px;
      font-weight: 700;
    }

    .nova-company-field input,
    .nova-company-field select {
      width: 100%;
      min-height: 42px;
      box-sizing: border-box;
      padding: 0 11px;
      border: 1px solid var(--border, rgba(130,130,150,.3));
      border-radius: 8px;
      color: inherit;
      background: var(--input-bg, transparent);
      font: inherit;
      font-size: 12px;
    }

    .nova-company-field input:focus,
    .nova-company-field select:focus {
      outline: 2px solid var(--accent, #7865dc);
      outline-offset: 1px;
    }

    .nova-company-actions {
      display: flex;
      gap: 10px;
      margin-top: 18px;
    }

    .nova-company-primary {
      min-height: 42px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      padding: 0 15px;
      border: 0;
      border-radius: 8px;
      color: white;
      background: var(--accent, #6752d5);
      font: inherit;
      font-size: 12px;
      font-weight: 750;
      cursor: pointer;
    }

    .nova-company-primary:disabled {
      opacity: .6;
      cursor: wait;
    }

    .nova-company-loading {
      padding: 24px 18px;
      border: 1px solid var(--border, rgba(130,130,150,.2));
      border-radius: 11px;
      color: var(--muted, #888);
      background: var(--surface, transparent);
      font-size: 12px;
    }

    .nova-floating-window-launch {
      min-height: 40px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      padding: 0 12px;
      border: 1px solid var(--accent, #3B82F6);
      border-radius: 9px;
      color: var(--accent, #3B82F6);
      background: var(--accent-soft, rgba(59,130,246,.1));
      font: inherit;
      font-size: 12px;
      font-weight: 750;
      cursor: pointer;
      white-space: nowrap;
    }

    .nova-floating-window {
      position: fixed;
      z-index: 1400;
      display: flex;
      flex-direction: column;
      width: min(900px, calc(100vw - 32px));
      height: min(78vh, calc(100vh - 32px));
      min-width: min(360px, calc(100vw - 16px));
      min-height: 260px;
      max-width: calc(100vw - 16px);
      max-height: calc(100vh - 16px);
      overflow: auto;
      resize: both;
      border: 1px solid var(--border, rgba(130,130,150,.25));
      border-radius: 13px;
      color: var(--text, inherit);
      background: var(--surface, #fff);
      box-shadow: 0 22px 70px rgba(0,0,0,.28);
    }

    .nova-floating-window.maximized {
      inset: 8px !important;
      width: auto !important;
      height: auto !important;
      max-width: none;
      max-height: none;
      resize: none;
    }

    .nova-floating-window.minimized {
      height: 52px !important;
      min-height: 52px;
      resize: none;
      overflow: hidden;
    }

    .nova-floating-window-bar {
      min-height: 50px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 0 12px;
      border-bottom: 1px solid var(--border, rgba(130,130,150,.2));
      background: var(--surface-2, rgba(120,120,140,.06));
      cursor: grab;
      user-select: none;
      touch-action: none;
      flex: 0 0 auto;
    }

    .nova-floating-window-bar:active { cursor: grabbing; }

    .nova-floating-window-title {
      display: flex;
      align-items: center;
      gap: 9px;
      min-width: 0;
      font-size: 13px;
      font-weight: 800;
    }

    .nova-floating-window-controls {
      display: flex;
      align-items: center;
      gap: 5px;
      flex: 0 0 auto;
    }

    .nova-floating-window-controls button {
      width: 31px;
      height: 31px;
      display: grid;
      place-items: center;
      border: 1px solid var(--border, rgba(130,130,150,.2));
      border-radius: 7px;
      color: inherit;
      background: var(--surface, #fff);
      cursor: pointer;
    }

    .nova-floating-window-body {
      min-height: 0;
      flex: 1 1 auto;
      overflow: auto;
      padding: 12px;
    }

    .nova-floating-window-body > * { min-width: 0; }

    .nova-mobile-nav {
      display: none;
    }

    .nova-more-overlay {
      position: fixed;
      inset: 0;
      z-index: 100;
      display: flex;
      align-items: flex-end;
      background: rgba(0,0,0,.42);
    }

    .nova-more-sheet {
      width: 100%;
      box-sizing: border-box;
      padding: 18px 17px calc(20px + env(safe-area-inset-bottom));
      border: 1px solid var(--border, rgba(130,130,150,.2));
      border-radius: 18px 18px 0 0;
      color: var(--text, inherit);
      background: var(--surface, #fff);
      box-shadow: 0 -10px 40px rgba(0,0,0,.16);
      animation: nova-sheet-in .2s ease-out;
    }

    @keyframes nova-sheet-in {
      from { transform: translateY(22px); opacity: .5; }
      to { transform: translateY(0); opacity: 1; }
    }

    .nova-more-heading {
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 13px;
    }

    .nova-more-heading h3 {
      margin: 0;
      font-size: 15px;
    }

    .nova-more-close {
      width: 38px;
      height: 38px;
      display: grid;
      place-items: center;
      border: 1px solid var(--border, rgba(130,130,150,.2));
      border-radius: 9px;
      color: inherit;
      background: transparent;
      cursor: pointer;
    }

    .nova-more-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 8px;
    }

    .nova-more-option {
      min-height: 58px;
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 10px;
      border: 1px solid var(--border, rgba(130,130,150,.2));
      border-radius: 9px;
      color: inherit;
      background: var(--surface-2, rgba(120,120,140,.05));
      text-align: start;
      font: inherit;
      font-size: 12px;
      font-weight: 650;
      cursor: pointer;
    }

    .nova-more-option.active {
      border-color: var(--accent, #7865dc);
      color: var(--accent, #7865dc);
      background: var(--accent-soft, rgba(103,82,213,.1));
    }

    @media (max-width: 900px) {
      .nova-company-layout {
        grid-template-columns: 195px minmax(0, 1fr);
        gap: 15px;
      }
    }

    @media (max-width: 700px) {
      .nova-company {
        width: calc(100% - 24px);
        margin: 16px auto 105px;
      }

      .nova-company-header {
        align-items: flex-start;
      }

      .nova-company-heading h2 {
        font-size: 16px;
      }

      .nova-company-heading p {
        font-size: 11px;
      }

      .nova-company-icon {
        width: 40px;
        height: 40px;
      }

      .nova-company-header-actions {
        width: 100%;
        flex-wrap: wrap;
      }

      .nova-floating-window {
        inset: 8px !important;
        width: auto !important;
        height: auto !important;
        min-width: 0;
        min-height: 0;
        max-width: none;
        max-height: none;
        resize: none;
      }

      .nova-floating-window-body { padding: 8px; }

      .nova-company-picker {
        flex: 1;
        min-width: 0;
      }

      .nova-company-picker select {
        width: 100%;
        max-width: none;
      }

      .nova-company-layout {
        display: block;
      }

      .nova-company-sidebar {
        display: none;
      }

      .nova-company-panel {
        padding: 16px;
      }

      .nova-company-form {
        grid-template-columns: 1fr;
        gap: 12px;
      }

      .nova-company-actions {
        position: sticky;
        bottom: 75px;
        padding: 9px 0;
        background: var(--surface, transparent);
      }

      .nova-company-primary {
        width: 100%;
        min-height: 43px;
      }

      .nova-mobile-nav {
        position: fixed;
        z-index: 80;
        inset-inline: 0;
        bottom: 0;
        min-height: 64px;
        padding: 5px 7px calc(5px + env(safe-area-inset-bottom));
        display: grid;
        grid-template-columns: repeat(5, minmax(0, 1fr));
        border-top: 1px solid var(--border, rgba(130,130,150,.2));
        background: var(--surface, #fff);
        box-shadow: 0 -5px 20px rgba(0,0,0,.07);
      }

      .nova-mobile-item {
        min-width: 0;
        min-height: 50px;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: 4px;
        border: 0;
        border-radius: 8px;
        color: var(--muted, #888);
        background: transparent;
        font: inherit;
        font-size: 10px;
        font-weight: 650;
        cursor: pointer;
      }

      .nova-mobile-item.active {
        color: var(--accent, #7865dc);
        background: var(--accent-soft, rgba(103,82,213,.09));
      }

      .nova-mobile-item svg {
        flex-shrink: 0;
      }
    }

    @media (min-width: 701px) {
      .nova-more-overlay {
        display: none;
      }
    }

    @media (prefers-reduced-motion: reduce) {
      .nova-more-sheet {
        animation: none;
      }

      .nova-sidebar-item {
        transition: none;
      }
    }
  `;

  return (
    <>
      <style>{styles}</style>

      <main className="nova-company" dir={rtl ? "rtl" : "ltr"}>
        <header className="nova-company-header">
          <button type="button" className="nova-sidebar-toggle" aria-label="Open navigation" aria-expanded={sidebarOpen} onClick={() => setSidebarOpen(v => !v)}><Menu size={19}/></button>
          <button type="button" className="nova-desktop-sidebar-toggle" aria-label={desktopSidebarCollapsed ? "Expand navigation" : "Collapse navigation"} title={desktopSidebarCollapsed ? "Expand navigation" : "Collapse navigation"} aria-pressed={desktopSidebarCollapsed} onClick={() => setDesktopSidebarCollapsed(v => !v)}>{desktopSidebarCollapsed ? <PanelLeftOpen size={18}/> : <PanelLeftClose size={18}/>}</button>
          <div className="nova-company-heading">
            <div className="nova-company-icon">
              <Building2 size={21} />
            </div>

            <div>
              <h2>{user?.is_platform_owner ? "NOVA Enterprises" : (selectedCompany?.name || NOVA_WORKSPACE_TITLES[language] || t.title)}</h2>
              <p>{user?.is_platform_owner ? (language === "ar" ? "الإدارة المركزية" : language === "fr" ? "Administration centrale" : "Central Administration") : t.subtitle}</p>
            </div>
          </div>

          <div className="nova-company-header-actions">
            {companies.length > 1 && (
              <div className="nova-company-picker">
                <select
                  aria-label={t.choose}
                  value={selectedId}
                  onChange={(event) => {
                    setSelectedId(event.target.value);
                    setActiveSection("purchaseOrders");
                  }}
                >
                  {companies.map((company) => (
                    <option key={company.id} value={String(company.id)}>
                      {company.name}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <button
              type="button"
              className="nova-company-refresh"
              onClick={loadCompanies}
              disabled={loading}
              aria-label={t.refresh}
              title={t.refresh}
            >
              <RefreshCw size={16} />
            </button>
          </div>
        </header>

        {error && (
          <div className="nova-company-alert error" role="alert">
            <AlertCircle size={17} />
            <span>{error}</span>
          </div>
        )}

        {notice && (
          <div className="nova-company-alert success" role="status">
            <CheckCircle2 size={17} />
            <span>{notice}</span>
          </div>
        )}

        {showCreateForm && selectedCompany && !loading && (
          <section className="nova-company-panel" style={{ marginBottom: 18 }}>
            <div className="nova-company-form-heading">
              <div className="nova-company-empty-icon"><Building2 size={23} /></div>
              <div>
                <h2>{t.create}</h2>
                <p>{t.emptyHint}</p>
              </div>
            </div>
            <form onSubmit={handleCreate}>
              <div className="nova-company-form">
                <div className="nova-company-field">
                  <label htmlFor="nova-company-name-new">{t.companyName}</label>
                  <input id="nova-company-name-new" value={name} onChange={(event) => setName(event.target.value)} minLength={2} maxLength={200} required />
                </div>
                <div className="nova-company-field">
                  <label htmlFor="nova-company-legal-new">{t.legalName}</label>
                  <input id="nova-company-legal-new" value={legalName} onChange={(event) => setLegalName(event.target.value)} maxLength={250} />
                </div>
                <div className="nova-company-field">
                  <label htmlFor="nova-company-country-new">{t.country}</label>
                  <select id="nova-company-country-new" value={country} onChange={(event) => setCountry(event.target.value)}>
                    {t.countries.map(([code, label]) => <option key={code} value={code}>{label}</option>)}
                  </select>
                </div>
                <div className="nova-company-field">
                  <label htmlFor="nova-company-currency-new">{t.currency}</label>
                  <select id="nova-company-currency-new" value={currency} onChange={(event) => setCurrency(event.target.value)}>
                    {currencies.map(([code, label]) => <option key={code} value={code}>{label}</option>)}
                  </select>
                </div>
              </div>
              <div className="nova-company-actions">
                <button className="nova-company-primary" type="submit" disabled={saving}>
                  <Plus size={16} />{saving ? t.saving : t.createButton}
                </button>
                <button type="button" className="nova-company-refresh" onClick={() => setShowCreateForm(false)} aria-label={t.close} title={t.close}><X size={16}/></button>
              </div>
            </form>
          </section>
        )}

        {loading ? (
          <section className="nova-company-loading" aria-live="polite">
            {t.loading}
          </section>
        ) : !selectedCompany ? (
          <section className="nova-company-panel">
            <div className="nova-company-form-heading">
              <div className="nova-company-empty-icon">
                <Building2 size={23} />
              </div>

              <div>
                <h2>{t.empty}</h2>
                <p>{t.emptyHint}</p>
              </div>
            </div>

            <form onSubmit={handleCreate}>
              <div className="nova-company-form">
                <div className="nova-company-field">
                  <label htmlFor="nova-company-name">
                    {t.companyName}
                  </label>
                  <input
                    id="nova-company-name"
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                    minLength={2}
                    maxLength={200}
                    required
                  />
                </div>

                <div className="nova-company-field">
                  <label htmlFor="nova-company-legal">
                    {t.legalName}
                  </label>
                  <input
                    id="nova-company-legal"
                    value={legalName}
                    onChange={(event) => setLegalName(event.target.value)}
                    maxLength={250}
                  />
                </div>

                <div className="nova-company-field">
                  <label htmlFor="nova-company-country">{t.country}</label>
                  <select
                    id="nova-company-country"
                    value={country}
                    onChange={(event) => setCountry(event.target.value)}
                  >
                    {t.countries.map(([code, label]) => (
                      <option key={code} value={code}>
                        {label}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="nova-company-field">
                  <label htmlFor="nova-company-currency">{t.currency}</label>
                  <select
                    id="nova-company-currency"
                    value={currency}
                    onChange={(event) => setCurrency(event.target.value)}
                  >
                    {currencies.map(([code, label]) => (
                      <option key={code} value={code}>
                        {label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="nova-company-actions">
                <button
                  className="nova-company-primary"
                  type="submit"
                  disabled={saving}
                >
                  <Plus size={16} />
                  {saving ? t.saving : t.createButton}
                </button>
              </div>
            </form>
          </section>
        ) : (
          <>
            <div className={`nova-company-layout${desktopSidebarCollapsed ? " sidebar-collapsed" : ""}`}>
              {sidebarOpen && <button className="nova-sidebar-backdrop" aria-label="Close navigation" onClick={() => setSidebarOpen(false)} />}
              <aside className={sidebarOpen ? "nova-company-sidebar is-open" : "nova-company-sidebar"}>
                
                <div className="nova-sidebar-caption">
                  {t.modules}
                </div>

                {favorites.length > 0 && (
                  <div className="nova-sidebar-group">
                    <div className="nova-sidebar-caption">{language === "ar" ? "المفضلة" : language === "fr" ? "Favoris" : "Favorites"}</div>
                    {favorites.map((favorite) => {
                      const section = visibleSections.find((item) => item.id === favorite.screen_key);
                      if (!section) return null;
                      const Icon = section.icon;
                      return (
                        <button type="button" key={favorite.id} className={activeSection === section.id ? "nova-sidebar-item active" : "nova-sidebar-item"} onClick={() => selectSection(section.target || section.id)}>
                          <Icon size={17} /><span>{favorite.label}</span>
                        </button>
                      );
                    })}
                  </div>
                )}
                {workspaceGroups.map((group) => {
                  const groupSections = group.sections
                    .map((id) => visibleSections.find((section) => section.id === id))
                    .filter(Boolean);
                  if (!groupSections.length) return null;
                  const groupLabels = workspaceGroupLabels[language] || workspaceGroupLabels.en;
                  return (
                    <div className="nova-sidebar-group" key={group.id}>
                      <div className="nova-sidebar-caption">{groupLabels[group.id] || workspaceGroupLabels.en[group.id]}</div>
                      {groupSections.map((section) => {
                        const Icon = section.icon;
                        const isFavorite = favorites.some((row) => row.screen_key === section.id);
                        return (
                          <div key={section.id} style={{ display: "flex", alignItems: "center", gap: 2 }}>
                            <button
                              type="button"
                              aria-label={t[section.label]}
                              title={t[section.label]}
                              className={activeSection === (section.target || section.id) ? "nova-sidebar-item active" : "nova-sidebar-item"}
                              aria-current={activeSection === (section.target || section.id) ? "page" : undefined}
                              style={{ flex: 1 }}
                              onClick={() => selectSection(section.target || section.id)}
                            >
                              <Icon size={17} />
                              <span>{t[section.label]}</span>
                            </button>
                            <button
                              type="button"
                              className="nova-sidebar-favorite"
                              aria-label={isFavorite ? "Remove favorite" : "Add favorite"}
                              aria-pressed={isFavorite}
                              title={isFavorite ? "Remove favorite" : "Add favorite"}
                              onClick={() => toggleFavorite(section)}
                              style={{ background: "none", border: 0, cursor: "pointer", color: isFavorite ? "#f59e0b" : "inherit", padding: 4 }}
                            >
                              <Star size={14} fill={isFavorite ? "currentColor" : "none"} />
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  );
                })}
              </aside>

              <section className="nova-company-content">
                <Suspense fallback={<div className="nova-card" role="status" aria-live="polite">{language === "ar" ? "جارٍ تحميل الوحدة..." : language === "fr" ? "Chargement du module..." : "Loading module..."}</div>}>
                  {renderSectionContent(activeSection)}
                </Suspense>
              </section>
            </div>

            <nav className="nova-mobile-nav" aria-label={t.modules}>
              {mobileItems.map((item) => {
                const Icon = item.icon;
                const isMore = item.id === "more";

                const active = isMore
                  ? moreOpen || activeSection === "purchaseOrders" || activeSection === "items" || activeSection === "chequeRequests"
                  : activeSection === item.id;

                return (
                  <button
                    type="button"
                    key={item.id}
                    className={
                      active ? "nova-mobile-item active" : "nova-mobile-item"
                    }
                    onClick={() => {
                      if (isMore) {
                        setMoreOpen(true);
                      } else {
                        selectSection(item.id);
                      }
                    }}
                  >
                    <Icon size={19} />
                    <span>{item.label}</span>
                  </button>
                );
              })}
            </nav>

            {floatingWindowSection && selectedCompany && (
              <section
                ref={floatingWindowRef}
                className={`nova-floating-window${floatingWindowMaximized ? " maximized" : ""}${floatingWindowMinimized ? " minimized" : ""}`}
                style={!floatingWindowMaximized ? { left: floatingWindowPosition?.x ?? 24, top: floatingWindowPosition?.y ?? 24 } : undefined}
                role="dialog"
                aria-label={t[sections.find((item) => item.id === floatingWindowSection)?.label] || t.title}
              >
                <header className="nova-floating-window-bar" onPointerDown={startFloatingWindowDrag}>
                  <div className="nova-floating-window-title">
                    {(() => { const WindowIcon = sections.find((item) => item.id === floatingWindowSection)?.icon || LayoutDashboard; return <WindowIcon size={17} />; })()}
                    <span>{t[sections.find((item) => item.id === floatingWindowSection)?.label] || t.title}</span>
                  </div>
                  <div className="nova-floating-window-controls">
                    <button type="button" title={language === "ar" ? "تصغير" : "Minimize"} aria-label={language === "ar" ? "تصغير" : "Minimize"} onPointerDown={(event) => event.stopPropagation()} onClick={() => setFloatingWindowMinimized(v => !v)}>
                      {floatingWindowMinimized ? <Maximize2 size={15} /> : <Minus size={15} />}
                    </button>
                    <button type="button" title={floatingWindowMaximized ? (language === "ar" ? "استعادة الحجم" : "Restore") : (language === "ar" ? "تكبير" : "Maximize")} aria-label={floatingWindowMaximized ? "Restore" : "Maximize"} onPointerDown={(event) => event.stopPropagation()} onClick={() => setFloatingWindowMaximized(v => !v)}>
                      {floatingWindowMaximized ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
                    </button>
                    <button type="button" title={t.close} aria-label={t.close} onPointerDown={(event) => event.stopPropagation()} onClick={() => setFloatingWindowSection("")}><X size={15} /></button>
                  </div>
                </header>
                {!floatingWindowMinimized && (
                  <div className="nova-floating-window-body" dir={rtl ? "rtl" : "ltr"}>
                    <Suspense fallback={<div className="nova-card" role="status" aria-live="polite">{language === "ar" ? "جارٍ تحميل الوحدة..." : language === "fr" ? "Chargement du module..." : "Loading module..."}</div>}>
                      {renderSectionContent(floatingWindowSection)}
                    </Suspense>
                  </div>
                )}
              </section>
            )}

            {moreOpen && (
              <div
                className="nova-more-overlay"
                onClick={() => setMoreOpen(false)}
              >
                <section
                  className="nova-more-sheet"
                  role="dialog"
                  aria-modal="true"
                  aria-label={t.more}
                  onClick={(event) => event.stopPropagation()}
                >
                  <div className="nova-more-heading">
                    <h3>{t.more}</h3>

                    <button
                      type="button"
                      className="nova-more-close"
                      onClick={() => setMoreOpen(false)}
                      aria-label={t.close}
                    >
                      <X size={18} />
                    </button>
                  </div>

                  <div className="nova-more-grid">
                    {visibleSections
                      .filter((section) => !section.mobile)
                      .map((section) => {
                        const Icon = section.icon;

                        return (
                          <button
                            type="button"
                            key={section.id}
                            className={
                              activeSection === section.id
                                ? "nova-more-option active"
                                : "nova-more-option"
                            }
                            onClick={() => selectSection(section.id)}
                          >
                            <Icon size={19} />
                            <span>{t[section.label]}</span>
                          </button>
                        );
                      })}
                  </div>
                </section>
              </div>
            )}
          </>
        )}
      </main>
    </>
  );
}
