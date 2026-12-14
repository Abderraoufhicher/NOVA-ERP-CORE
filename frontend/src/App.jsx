import { lazy, Suspense, useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  ArrowLeft,
  Eye,
  EyeOff,
  Globe,
  LockKeyhole,
  Mail,
  Moon,
  Sun,
  UserRound,
  ShieldCheck,
  RefreshCw,
  LogOut,
  Package,
  Building2,
  CheckCircle2,
  AlertCircle,
  ChevronDown,
  Palette,
  RotateCcw,
  X,
  Maximize2,
} from "lucide-react";

const CompanyWorkspace = lazy(() => import("./CompanyWorkspace"));
import TwoFactorSettings from "./TwoFactorSettings";
import { NOVA_LANGUAGES, normalizeNovaLanguage, novaLanguageLabel } from "./i18n/languages";
import { NOVA_COMMON_TRANSLATIONS } from "./i18n/common";
import { validatePasswordConfirmation } from "./services/registrationValidation";

import {
  login,
  getCurrentUser,
  logout,
  getToken,
  verifyEmail,
  resendVerification,
  forgotPassword,
  resetPassword,
  getUserUIPreferences,
  saveUserUIPreferences,
  requestCompanyRegistration,
  approveCompanyRegistration,
  acceptCompanyInvite,
  declineCompanyInvite,
  beginMfaSetup,
  verifyMfaSetup,
  verifyMfaLogin,
} from "./services/api";


// Storage access can throw in restricted/private browser contexts. Keep startup resilient.
function safeStorageGet(storageName, key, fallback = null) {
  try { return window[storageName]?.getItem(key) ?? fallback; } catch { return fallback; }
}
function safeStorageSet(storageName, key, value) {
  try { window[storageName]?.setItem(key, value); } catch { /* Storage is optional; the app must still render. */ }
}
function safeStorageRemove(storageName, key) {
  try { window[storageName]?.removeItem(key); } catch { /* Storage is optional; the app must still render. */ }
}

const translations = {
  ar: {
    tagline: "منصة المشتريات الذكية للشركات",
    welcome: "مرحباً بك في NOVA",
    subtitle: "منصة موحدة لإدارة المشتريات والموردين والمخزون وعمليات شركتك.",
    login: "تسجيل الدخول",
    register: "إنشاء حساب",
    createCompanyEntry: "إنشاء شركة جديدة",
    companyRequestTitle: "طلب إنشاء شركة",
    companyRequestSubtitle: "أدخل بيانات الشركة وبياناتك الشخصية كمدير. سيُرسل الطلب إلى إدارة NOVA للمراجعة والموافقة.",
    companyName: "اسم الشركة",
    legalName: "الاسم القانوني للشركة (اختياري)",
    countryCode: "رمز الدولة (مثال AE)",
    currencyCode: "رمز العملة (مثال AED)",
    submitCompanyRequest: "إرسال طلب إنشاء الشركة",
    companyRequestSubmitted: "تم استلام طلبك بنجاح. سيُراجع من إدارة NOVA، ولن تتمكن من الدخول أو استخدام الوكلاء قبل الموافقة والتحقق من بريدك.",
    companyApprovalTitle: "مراجعة طلب إنشاء شركة",
    companyApprovalSubtitle: "اضغط على زر الموافقة لتفعيل الشركة وحساب مديرها. لن يتم تفعيل الحساب قبل هذه الخطوة.",
    approveCompany: "الموافقة وتفعيل الشركة",
    companyApproved: "تمت الموافقة على الشركة. أُرسل إلى مقدم الطلب رابط التحقق من بريده الإلكتروني؛ ويمكنه الدخول بعد التحقق.",
    createCompanyLoginHint: "سجّل الدخول أولاً، وبعدها ستظهر لك استمارة إنشاء الشركة.",
    createTitle: "أنشئ حسابك",
    loginTitle: "مرحباً بعودتك",
    loginSubtitle: "أدخل بياناتك للوصول إلى منصة NOVA.",
    name: "الاسم الكامل",
    email: "البريد الإلكتروني",
    password: "كلمة المرور",
    confirmPassword: "تأكيد كلمة المرور",
    phone: "رقم الهاتف (اختياري)",
    loginButton: "دخول إلى حسابي",
    mfaTitle: "التحقق بخطوتين", mfaSubtitle: "أدخل الرمز المكوّن من 6 أرقام من تطبيق المصادقة.", mfaSetupTitle: "تفعيل المصادقة الثنائية", mfaSetupSubtitle: "أضف هذا المفتاح إلى Google Authenticator أو Microsoft Authenticator ثم أدخل الرمز.", mfaCode: "رمز المصادقة", mfaVerify: "تحقق وتابع", mfaBackupTitle: "احفظ رموز الاسترداد", mfaBackupSubtitle: "تُعرض هذه الرموز مرة واحدة فقط. احتفظ بها في مكان آمن.", mfaContinue: "حفظت الرموز — متابعة",
    registerButton: "إنشاء الحساب",
    forgot: "نسيت كلمة المرور؟",
    noAccount: "ليس لديك حساب؟",
    haveAccount: "لديك حساب بالفعل؟",
    createNow: "أنشئ حسابك",
    loginNow: "سجل الدخول",
    forgotTitle: "استعادة كلمة المرور",
    forgotSubtitle: "أدخل بريدك الإلكتروني لاستلام تعليمات الاستعادة.",
    sendReset: "إرسال رابط الاستعادة",
    resend: "إعادة إرسال رسالة التفعيل",
    resendTitle: "تفعيل البريد الإلكتروني",
    resendSubtitle: "أدخل بريدك الإلكتروني لإعادة إرسال رابط التفعيل.",
    verifyTitle: "التحقق من البريد الإلكتروني",
    verifying: "جارٍ التحقق من بريدك الإلكتروني...",
    resetTitle: "تعيين كلمة مرور جديدة",
    resetButton: "حفظ كلمة المرور الجديدة",
    passwordHint: "8 أحرف على الأقل، مع حرف كبير وصغير ورقم.",
    secure: "حماية وأمان لحسابك",
    verified: "تم التحقق من بريدك الإلكتروني بنجاح. يمكنك تسجيل الدخول الآن.",
    resetSuccess: "تم تغيير كلمة المرور بنجاح. يمكنك تسجيل الدخول.",
    emailSent: "إذا كان الحساب موجوداً، فستصلك رسالة بالتعليمات المطلوبة.",
    resendSent: "إذا كان الحساب يحتاج إلى التفعيل، فستصلك رسالة جديدة.",
    accountCreated: "تم إنشاء الحساب، لكن تعذر إرسال رسالة التفعيل. يمكنك طلب إرسالها مجدداً بعد إعداد خدمة البريد.",
    dashboard: "لوحة التحكم",
    signedIn: "تم تسجيل الدخول بنجاح",
    accountInfo: "معلومات الحساب",
    status: "حالة البريد الإلكتروني",
    confirmed: "مؤكد",
    pending: "بانتظار التفعيل",
    logout: "تسجيل الخروج",
    dashboardSubtitle: "إدارة المشتريات والموردين والمخزون وعمليات الشركة من مكان واحد.",
    errorGeneric: "حدث خطأ. يرجى المحاولة مرة أخرى.",
    passwordMismatch: "كلمتا المرور غير متطابقتين.",
    required: "يرجى ملء جميع الحقول المطلوبة.",
    invalidLink: "الرابط غير صالح أو انتهت صلاحيته.",
    back: "العودة إلى تسجيل الدخول",
    language: "اللغة",
    theme: "المظهر",
    light: "الوضع الفاتح",
    dark: "الوضع الداكن",
    footer: "NOVA Enterprises Platform",
    rights: "جميع الحقوق محفوظة.",
    account: "الحساب",
    loginSuccess: "مرحباً بك، تم تسجيل الدخول بنجاح.",
  },

  fr: {
    tagline: "La plateforme intelligente des achats d'entreprise",
    welcome: "Bienvenue sur NOVA",
    subtitle: "Une plateforme unifiée pour gérer les achats, les fournisseurs, les stocks et les opérations de votre entreprise.",
    login: "Connexion",
    register: "Créer un compte",
    createCompanyEntry: "Créer une entreprise",
    companyRequestTitle: "Demande de création d’entreprise",
    companyRequestSubtitle: "Saisissez les informations de l’entreprise et vos coordonnées en tant qu’administrateur. La demande sera envoyée à NOVA pour approbation.",
    companyName: "Nom de l’entreprise",
    legalName: "Raison sociale (facultatif)",
    countryCode: "Code pays (ex. AE)",
    currencyCode: "Devise (ex. AED)",
    submitCompanyRequest: "Envoyer la demande",
    companyRequestSubmitted: "Votre demande a été reçue. Elle sera examinée par NOVA. Aucun accès à l’entreprise ou aux agents ne sera possible avant l’approbation et la vérification de votre e-mail.",
    companyApprovalTitle: "Examen de la demande d’entreprise",
    companyApprovalSubtitle: "Confirmez l’approbation pour activer l’entreprise et le compte de son administrateur.",
    approveCompany: "Approuver et activer l’entreprise",
    companyApproved: "Entreprise approuvée. Un lien de vérification a été envoyé au demandeur. Il pourra se connecter après vérification.",
    createCompanyLoginHint: "Connectez-vous d’abord pour accéder au formulaire de création de l’entreprise.",
    createTitle: "Créez votre compte",
    loginTitle: "Heureux de vous revoir",
    loginSubtitle: "Entrez vos identifiants pour accéder à NOVA.",
    name: "Nom complet",
    email: "Adresse e-mail",
    password: "Mot de passe",
    confirmPassword: "Confirmer le mot de passe",
    phone: "Téléphone (facultatif)",
    loginButton: "Se connecter",
    mfaTitle: "Authentification à deux facteurs", mfaSubtitle: "Saisissez le code à 6 chiffres de votre application d’authentification.", mfaSetupTitle: "Activer l’authentification à deux facteurs", mfaSetupSubtitle: "Ajoutez cette clé à Google Authenticator ou Microsoft Authenticator, puis saisissez le code.", mfaCode: "Code d’authentification", mfaVerify: "Vérifier et continuer", mfaBackupTitle: "Enregistrez vos codes de secours", mfaBackupSubtitle: "Ces codes ne seront affichés qu’une seule fois. Conservez-les en lieu sûr.", mfaContinue: "Codes enregistrés — Continuer",
    registerButton: "Créer mon compte",
    forgot: "Mot de passe oublié ?",
    noAccount: "Vous n'avez pas de compte ?",
    haveAccount: "Vous avez déjà un compte ?",
    createNow: "Créer un compte",
    loginNow: "Se connecter",
    forgotTitle: "Récupération du mot de passe",
    forgotSubtitle: "Saisissez votre e-mail pour recevoir les instructions.",
    sendReset: "Envoyer le lien de récupération",
    resend: "Renvoyer l'e-mail de vérification",
    resendTitle: "Vérification de l'e-mail",
    resendSubtitle: "Saisissez votre e-mail pour recevoir un nouveau lien.",
    verifyTitle: "Vérification de l'e-mail",
    verifying: "Vérification de votre adresse e-mail...",
    resetTitle: "Nouveau mot de passe",
    resetButton: "Enregistrer le nouveau mot de passe",
    passwordHint: "8 caractères minimum, avec majuscule, minuscule et chiffre.",
    secure: "Votre compte est protégé",
    verified: "Votre adresse e-mail est vérifiée. Vous pouvez vous connecter.",
    resetSuccess: "Mot de passe modifié avec succès. Vous pouvez vous connecter.",
    emailSent: "Si le compte existe, vous recevrez les instructions nécessaires.",
    resendSent: "Si le compte nécessite une vérification, un nouvel e-mail sera envoyé.",
    accountCreated: "Votre compte a été créé, mais l'e-mail de vérification n'a pas pu être envoyé. Vous pourrez demander un nouvel envoi après la configuration du service e-mail.",
    dashboard: "Tableau de bord",
    signedIn: "Connexion réussie",
    accountInfo: "Informations du compte",
    status: "Statut de l'e-mail",
    confirmed: "Vérifié",
    pending: "En attente",
    logout: "Déconnexion",
    dashboardSubtitle: "Gérez les achats, les fournisseurs et les stocks depuis un seul espace.",
    errorGeneric: "Une erreur est survenue. Veuillez réessayer.",
    passwordMismatch: "Les mots de passe ne correspondent pas.",
    required: "Veuillez remplir tous les champs obligatoires.",
    invalidLink: "Le lien est invalide ou a expiré.",
    back: "Retour à la connexion",
    language: "Langue",
    theme: "Apparence",
    light: "Mode clair",
    dark: "Mode sombre",
    footer: "NOVA Enterprises Platform",
    rights: "Tous droits réservés.",
    account: "Compte",
    loginSuccess: "Bienvenue, connexion réussie.",
  },

  en: {
    tagline: "The intelligent enterprise procurement platform",
    welcome: "Welcome to NOVA",
    subtitle: "One platform to manage company procurement, suppliers, inventory and operations.",
    login: "Sign in",
    register: "Create account",
    createCompanyEntry: "Create a company",
    companyRequestTitle: "Company registration request",
    companyRequestSubtitle: "Enter the company details and your details as its administrator. NOVA will review the request before activation.",
    companyName: "Company name",
    legalName: "Legal company name (optional)",
    countryCode: "Country code (e.g. AE)",
    currencyCode: "Currency code (e.g. AED)",
    submitCompanyRequest: "Submit company request",
    companyRequestSubmitted: "Your request has been received and is awaiting NOVA approval. You cannot access the company or its agents until approval and email verification are complete.",
    companyApprovalTitle: "Review company registration",
    companyApprovalSubtitle: "Confirm approval to activate this company and its administrator account.",
    approveCompany: "Approve and activate company",
    companyApproved: "Company approved. A verification link has been sent to the applicant. They can sign in after verifying their email.",
    createCompanyLoginHint: "Sign in first, then the company creation form will open.",
    createTitle: "Create your account",
    loginTitle: "Welcome back",
    loginSubtitle: "Enter your details to access NOVA.",
    name: "Full name",
    email: "Email address",
    password: "Password",
    confirmPassword: "Confirm password",
    phone: "Phone number (optional)",
    loginButton: "Sign in to my account",
    mfaTitle: "Two-factor authentication", mfaSubtitle: "Enter the 6-digit code from your authenticator app.", mfaSetupTitle: "Set up two-factor authentication", mfaSetupSubtitle: "Add this key to Google Authenticator or Microsoft Authenticator, then enter the generated code.", mfaCode: "Authenticator code", mfaVerify: "Verify and continue", mfaBackupTitle: "Save your recovery codes", mfaBackupSubtitle: "These codes are shown only once. Store them somewhere safe.", mfaContinue: "I saved the codes — continue",
    registerButton: "Create account",
    forgot: "Forgot password?",
    noAccount: "Don't have an account?",
    haveAccount: "Already have an account?",
    createNow: "Create your account",
    loginNow: "Sign in",
    forgotTitle: "Reset your password",
    forgotSubtitle: "Enter your email address to receive recovery instructions.",
    sendReset: "Send recovery link",
    resend: "Resend verification email",
    resendTitle: "Email verification",
    resendSubtitle: "Enter your email address to receive a new verification link.",
    verifyTitle: "Verify your email",
    verifying: "Verifying your email address...",
    resetTitle: "Set a new password",
    resetButton: "Save new password",
    passwordHint: "At least 8 characters, including uppercase, lowercase and a number.",
    secure: "Your account is protected",
    verified: "Your email has been successfully verified. You can now sign in.",
    resetSuccess: "Your password has been changed successfully. You can now sign in.",
    emailSent: "If the account exists, you will receive an email with the required instructions.",
    resendSent: "If the account requires verification, a new email will be sent.",
    accountCreated: "Your account was created, but the verification email could not be sent. You can request another email after configuring the email service.",
    dashboard: "Dashboard",
    signedIn: "Successfully signed in",
    accountInfo: "Account information",
    status: "Email status",
    confirmed: "Verified",
    pending: "Pending verification",
    logout: "Sign out",
    dashboardSubtitle: "Manage procurement, suppliers and inventory from one workspace.",
    errorGeneric: "Something went wrong. Please try again.",
    passwordMismatch: "The passwords do not match.",
    required: "Please complete all required fields.",
    invalidLink: "The link is invalid or has expired.",
    back: "Back to sign in",
    language: "Language",
    theme: "Appearance",
    light: "Light mode",
    dark: "Dark mode",
    footer: "NOVA Enterprises Platform",
    rights: "All rights reserved.",
    account: "Account",
    loginSuccess: "Welcome, you have successfully signed in.",
  },
};


const primaryAppTranslations = {
es:{tagline:"La plataforma inteligente de compras empresariales",welcome:"Bienvenido a NOVA",subtitle:"Una plataforma para gestionar compras, proveedores, inventario y operaciones.",login:"Iniciar sesión",register:"Crear cuenta",createCompanyEntry:"Crear una empresa",companyRequestTitle:"Solicitud de registro de empresa",companyName:"Nombre de la empresa",legalName:"Nombre legal (opcional)",countryCode:"Código de país",currencyCode:"Código de moneda",submitCompanyRequest:"Enviar solicitud",loginTitle:"Bienvenido de nuevo",loginSubtitle:"Introduzca sus datos para acceder a NOVA.",name:"Nombre completo",email:"Correo electrónico",password:"Contraseña",confirmPassword:"Confirmar contraseña",phone:"Teléfono (opcional)",loginButton:"Iniciar sesión",registerButton:"Crear cuenta",forgot:"¿Olvidó su contraseña?",noAccount:"¿No tiene una cuenta?",haveAccount:"¿Ya tiene una cuenta?",createNow:"Crear cuenta",loginNow:"Iniciar sesión",forgotTitle:"Recuperar contraseña",sendReset:"Enviar enlace de recuperación",resend:"Reenviar verificación",verifyTitle:"Verificar correo electrónico",resetTitle:"Establecer nueva contraseña",resetButton:"Guardar nueva contraseña",dashboard:"Panel",logout:"Cerrar sesión",language:"Idioma",theme:"Apariencia",light:"Modo claro",dark:"Modo oscuro",back:"Volver al inicio de sesión"},
zh:{tagline:"智能企业采购平台",welcome:"欢迎使用 NOVA",subtitle:"统一管理企业采购、供应商、库存和运营。",login:"登录",register:"创建账户",createCompanyEntry:"创建公司",companyRequestTitle:"公司注册申请",companyName:"公司名称",legalName:"法定名称（可选）",countryCode:"国家代码",currencyCode:"货币代码",submitCompanyRequest:"提交公司申请",loginTitle:"欢迎回来",loginSubtitle:"输入您的信息以访问 NOVA。",name:"姓名",email:"电子邮件",password:"密码",confirmPassword:"确认密码",phone:"电话号码（可选）",loginButton:"登录账户",registerButton:"创建账户",forgot:"忘记密码？",noAccount:"还没有账户？",haveAccount:"已有账户？",createNow:"创建账户",loginNow:"登录",forgotTitle:"找回密码",sendReset:"发送重置链接",resend:"重新发送验证邮件",verifyTitle:"验证电子邮件",resetTitle:"设置新密码",resetButton:"保存新密码",dashboard:"仪表板",logout:"退出登录",language:"语言",theme:"外观",light:"浅色模式",dark:"深色模式",back:"返回登录"},
hi:{tagline:"स्मार्ट एंटरप्राइज़ खरीद मंच",welcome:"NOVA में आपका स्वागत है",subtitle:"खरीद, आपूर्तिकर्ता, इन्वेंटरी और कंपनी संचालन के लिए एक मंच।",login:"लॉग इन",register:"खाता बनाएँ",createCompanyEntry:"कंपनी बनाएँ",companyRequestTitle:"कंपनी पंजीकरण अनुरोध",companyName:"कंपनी का नाम",legalName:"कानूनी नाम (वैकल्पिक)",countryCode:"देश कोड",currencyCode:"मुद्रा कोड",submitCompanyRequest:"कंपनी अनुरोध भेजें",loginTitle:"वापसी पर स्वागत है",loginSubtitle:"NOVA तक पहुँचने के लिए विवरण दर्ज करें।",name:"पूरा नाम",email:"ईमेल पता",password:"पासवर्ड",confirmPassword:"पासवर्ड की पुष्टि करें",phone:"फ़ोन नंबर (वैकल्पिक)",loginButton:"लॉग इन करें",registerButton:"खाता बनाएँ",forgot:"पासवर्ड भूल गए?",noAccount:"खाता नहीं है?",haveAccount:"पहले से खाता है?",createNow:"खाता बनाएँ",loginNow:"लॉग इन",forgotTitle:"पासवर्ड पुनर्प्राप्त करें",sendReset:"रीसेट लिंक भेजें",resend:"सत्यापन फिर भेजें",verifyTitle:"ईमेल सत्यापित करें",resetTitle:"नया पासवर्ड सेट करें",resetButton:"नया पासवर्ड सहेजें",dashboard:"डैशबोर्ड",logout:"लॉग आउट",language:"भाषा",theme:"दिखावट",light:"लाइट मोड",dark:"डार्क मोड",back:"लॉग इन पर वापस जाएँ"},
pt:{tagline:"A plataforma inteligente de compras empresariais",welcome:"Bem-vindo à NOVA",subtitle:"Uma plataforma para compras, fornecedores, estoque e operações.",login:"Entrar",register:"Criar conta",createCompanyEntry:"Criar empresa",companyRequestTitle:"Solicitação de cadastro da empresa",companyName:"Nome da empresa",legalName:"Nome legal (opcional)",countryCode:"Código do país",currencyCode:"Código da moeda",submitCompanyRequest:"Enviar solicitação",loginTitle:"Bem-vindo de volta",loginSubtitle:"Informe seus dados para acessar a NOVA.",name:"Nome completo",email:"E-mail",password:"Senha",confirmPassword:"Confirmar senha",phone:"Telefone (opcional)",loginButton:"Entrar na conta",registerButton:"Criar conta",forgot:"Esqueceu a senha?",noAccount:"Não tem uma conta?",haveAccount:"Já tem uma conta?",createNow:"Criar conta",loginNow:"Entrar",forgotTitle:"Recuperar senha",sendReset:"Enviar link de recuperação",resend:"Reenviar verificação",verifyTitle:"Verificar e-mail",resetTitle:"Definir nova senha",resetButton:"Salvar nova senha",dashboard:"Painel",logout:"Sair",language:"Idioma",theme:"Aparência",light:"Modo claro",dark:"Modo escuro",back:"Voltar ao login"},
ru:{tagline:"Интеллектуальная платформа корпоративных закупок",welcome:"Добро пожаловать в NOVA",subtitle:"Единая платформа для закупок, поставщиков, запасов и операций компании.",login:"Войти",register:"Создать аккаунт",createCompanyEntry:"Создать компанию",companyRequestTitle:"Заявка на регистрацию компании",companyName:"Название компании",legalName:"Юридическое название (необязательно)",countryCode:"Код страны",currencyCode:"Код валюты",submitCompanyRequest:"Отправить заявку",loginTitle:"С возвращением",loginSubtitle:"Введите данные для доступа к NOVA.",name:"Полное имя",email:"Электронная почта",password:"Пароль",confirmPassword:"Подтвердите пароль",phone:"Телефон (необязательно)",loginButton:"Войти в аккаунт",registerButton:"Создать аккаунт",forgot:"Забыли пароль?",noAccount:"Нет аккаунта?",haveAccount:"Уже есть аккаунт?",createNow:"Создать аккаунт",loginNow:"Войти",forgotTitle:"Восстановление пароля",sendReset:"Отправить ссылку",resend:"Повторно отправить подтверждение",verifyTitle:"Подтверждение электронной почты",resetTitle:"Новый пароль",resetButton:"Сохранить пароль",dashboard:"Панель управления",logout:"Выйти",language:"Язык",theme:"Оформление",light:"Светлая тема",dark:"Тёмная тема",back:"Вернуться ко входу"},
de:{tagline:"Die intelligente Plattform für Unternehmenseinkauf",welcome:"Willkommen bei NOVA",subtitle:"Eine Plattform für Einkauf, Lieferanten, Lager und Unternehmensabläufe.",login:"Anmelden",register:"Konto erstellen",createCompanyEntry:"Unternehmen erstellen",companyRequestTitle:"Antrag auf Unternehmensregistrierung",companyName:"Unternehmensname",legalName:"Rechtlicher Name (optional)",countryCode:"Ländercode",currencyCode:"Währungscode",submitCompanyRequest:"Antrag senden",loginTitle:"Willkommen zurück",loginSubtitle:"Geben Sie Ihre Daten ein, um NOVA zu nutzen.",name:"Vollständiger Name",email:"E-Mail-Adresse",password:"Passwort",confirmPassword:"Passwort bestätigen",phone:"Telefon (optional)",loginButton:"Anmelden",registerButton:"Konto erstellen",forgot:"Passwort vergessen?",noAccount:"Noch kein Konto?",haveAccount:"Sie haben bereits ein Konto?",createNow:"Konto erstellen",loginNow:"Anmelden",forgotTitle:"Passwort zurücksetzen",sendReset:"Link zum Zurücksetzen senden",resend:"Bestätigung erneut senden",verifyTitle:"E-Mail bestätigen",resetTitle:"Neues Passwort festlegen",resetButton:"Neues Passwort speichern",dashboard:"Dashboard",logout:"Abmelden",language:"Sprache",theme:"Darstellung",light:"Helles Design",dark:"Dunkles Design",back:"Zurück zur Anmeldung"},
ja:{tagline:"スマート企業調達プラットフォーム",welcome:"NOVAへようこそ",subtitle:"調達、仕入先、在庫、企業業務を一元管理するプラットフォーム。",login:"ログイン",register:"アカウント作成",createCompanyEntry:"会社を作成",companyRequestTitle:"会社登録申請",companyName:"会社名",legalName:"正式名称（任意）",countryCode:"国コード",currencyCode:"通貨コード",submitCompanyRequest:"申請を送信",loginTitle:"おかえりなさい",loginSubtitle:"NOVAにアクセスするため情報を入力してください。",name:"氏名",email:"メールアドレス",password:"パスワード",confirmPassword:"パスワードを確認",phone:"電話番号（任意）",loginButton:"ログイン",registerButton:"アカウント作成",forgot:"パスワードをお忘れですか？",noAccount:"アカウントをお持ちでないですか？",haveAccount:"すでにアカウントをお持ちですか？",createNow:"アカウント作成",loginNow:"ログイン",forgotTitle:"パスワードの再設定",sendReset:"再設定リンクを送信",resend:"確認メールを再送",verifyTitle:"メールアドレスの確認",resetTitle:"新しいパスワードを設定",resetButton:"新しいパスワードを保存",dashboard:"ダッシュボード",logout:"ログアウト",language:"言語",theme:"外観",light:"ライトモード",dark:"ダークモード",back:"ログインに戻る"},
ko:{tagline:"스마트 기업 구매 플랫폼",welcome:"NOVA에 오신 것을 환영합니다",subtitle:"구매, 공급업체, 재고 및 회사 운영을 통합 관리하는 플랫폼입니다.",login:"로그인",register:"계정 만들기",createCompanyEntry:"회사 만들기",companyRequestTitle:"회사 등록 요청",companyName:"회사명",legalName:"법적 명칭(선택)",countryCode:"국가 코드",currencyCode:"통화 코드",submitCompanyRequest:"회사 요청 제출",loginTitle:"다시 오신 것을 환영합니다",loginSubtitle:"NOVA에 접속하려면 정보를 입력하세요.",name:"이름",email:"이메일 주소",password:"비밀번호",confirmPassword:"비밀번호 확인",phone:"전화번호(선택)",loginButton:"로그인",registerButton:"계정 만들기",forgot:"비밀번호를 잊으셨나요?",noAccount:"계정이 없으신가요?",haveAccount:"이미 계정이 있으신가요?",createNow:"계정 만들기",loginNow:"로그인",forgotTitle:"비밀번호 복구",sendReset:"재설정 링크 보내기",resend:"인증 메일 다시 보내기",verifyTitle:"이메일 인증",resetTitle:"새 비밀번호 설정",resetButton:"새 비밀번호 저장",dashboard:"대시보드",logout:"로그아웃",language:"언어",theme:"테마",light:"라이트 모드",dark:"다크 모드",back:"로그인으로 돌아가기"},
it:{tagline:"La piattaforma intelligente per gli acquisti aziendali",welcome:"Benvenuto in NOVA",subtitle:"Una piattaforma per acquisti, fornitori, magazzino e operazioni aziendali.",login:"Accedi",register:"Crea account",createCompanyEntry:"Crea azienda",companyRequestTitle:"Richiesta di registrazione aziendale",companyName:"Nome azienda",legalName:"Ragione sociale (facoltativa)",countryCode:"Codice paese",currencyCode:"Codice valuta",submitCompanyRequest:"Invia richiesta",loginTitle:"Bentornato",loginSubtitle:"Inserisci i tuoi dati per accedere a NOVA.",name:"Nome completo",email:"Indirizzo e-mail",password:"Password",confirmPassword:"Conferma password",phone:"Telefono (facoltativo)",loginButton:"Accedi",registerButton:"Crea account",forgot:"Password dimenticata?",noAccount:"Non hai un account?",haveAccount:"Hai già un account?",createNow:"Crea account",loginNow:"Accedi",forgotTitle:"Recupero password",sendReset:"Invia link di recupero",resend:"Invia di nuovo la verifica",verifyTitle:"Verifica e-mail",resetTitle:"Imposta una nuova password",resetButton:"Salva nuova password",dashboard:"Dashboard",logout:"Esci",language:"Lingua",theme:"Aspetto",light:"Modalità chiara",dark:"Modalità scura",back:"Torna all'accesso"},
tr:{tagline:"Akıllı kurumsal satın alma platformu",welcome:"NOVA'ya hoş geldiniz",subtitle:"Satın alma, tedarikçi, stok ve şirket operasyonları için tek platform.",login:"Giriş yap",register:"Hesap oluştur",createCompanyEntry:"Şirket oluştur",companyRequestTitle:"Şirket kayıt talebi",companyName:"Şirket adı",legalName:"Yasal ad (isteğe bağlı)",countryCode:"Ülke kodu",currencyCode:"Para birimi kodu",submitCompanyRequest:"Talebi gönder",loginTitle:"Tekrar hoş geldiniz",loginSubtitle:"NOVA'ya erişmek için bilgilerinizi girin.",name:"Ad soyad",email:"E-posta adresi",password:"Şifre",confirmPassword:"Şifreyi onayla",phone:"Telefon (isteğe bağlı)",loginButton:"Hesabıma giriş yap",registerButton:"Hesap oluştur",forgot:"Şifrenizi mi unuttunuz?",noAccount:"Hesabınız yok mu?",haveAccount:"Zaten hesabınız var mı?",createNow:"Hesap oluştur",loginNow:"Giriş yap",forgotTitle:"Şifre kurtarma",sendReset:"Kurtarma bağlantısı gönder",resend:"Doğrulamayı yeniden gönder",verifyTitle:"E-posta doğrulama",resetTitle:"Yeni şifre belirle",resetButton:"Yeni şifreyi kaydet",dashboard:"Kontrol paneli",logout:"Çıkış yap",language:"Dil",theme:"Görünüm",light:"Açık tema",dark:"Koyu tema",back:"Girişe dön"},
id:{tagline:"Platform pengadaan perusahaan yang cerdas",welcome:"Selamat datang di NOVA",subtitle:"Satu platform untuk pengadaan, pemasok, inventaris, dan operasi perusahaan.",login:"Masuk",register:"Buat akun",createCompanyEntry:"Buat perusahaan",companyRequestTitle:"Permohonan pendaftaran perusahaan",companyName:"Nama perusahaan",legalName:"Nama resmi (opsional)",countryCode:"Kode negara",currencyCode:"Kode mata uang",submitCompanyRequest:"Kirim permohonan",loginTitle:"Selamat datang kembali",loginSubtitle:"Masukkan detail Anda untuk mengakses NOVA.",name:"Nama lengkap",email:"Alamat email",password:"Kata sandi",confirmPassword:"Konfirmasi kata sandi",phone:"Nomor telepon (opsional)",loginButton:"Masuk ke akun",registerButton:"Buat akun",forgot:"Lupa kata sandi?",noAccount:"Belum punya akun?",haveAccount:"Sudah punya akun?",createNow:"Buat akun",loginNow:"Masuk",forgotTitle:"Pemulihan kata sandi",sendReset:"Kirim tautan pemulihan",resend:"Kirim ulang verifikasi",verifyTitle:"Verifikasi email",resetTitle:"Atur kata sandi baru",resetButton:"Simpan kata sandi baru",dashboard:"Dasbor",logout:"Keluar",language:"Bahasa",theme:"Tampilan",light:"Mode terang",dark:"Mode gelap",back:"Kembali ke masuk"},
ur:{tagline:"ذہین کاروباری خریداری پلیٹ فارم",welcome:"NOVA میں خوش آمدید",subtitle:"خریداری، سپلائرز، اسٹاک اور کمپنی کے امور کے لیے ایک متحد پلیٹ فارم۔",login:"لاگ اِن",register:"اکاؤنٹ بنائیں",createCompanyEntry:"کمپنی بنائیں",companyRequestTitle:"کمپنی رجسٹریشن کی درخواست",companyName:"کمپنی کا نام",legalName:"قانونی نام (اختیاری)",countryCode:"ملک کا کوڈ",currencyCode:"کرنسی کوڈ",submitCompanyRequest:"درخواست بھیجیں",loginTitle:"واپسی پر خوش آمدید",loginSubtitle:"NOVA تک رسائی کے لیے اپنی تفصیلات درج کریں۔",name:"پورا نام",email:"ای میل پتہ",password:"پاس ورڈ",confirmPassword:"پاس ورڈ کی تصدیق",phone:"فون نمبر (اختیاری)",loginButton:"اکاؤنٹ میں داخل ہوں",registerButton:"اکاؤنٹ بنائیں",forgot:"پاس ورڈ بھول گئے؟",noAccount:"اکاؤنٹ نہیں ہے؟",haveAccount:"پہلے سے اکاؤنٹ ہے؟",createNow:"اکاؤنٹ بنائیں",loginNow:"لاگ اِن",forgotTitle:"پاس ورڈ کی بازیابی",sendReset:"بازیابی کا لنک بھیجیں",resend:"تصدیقی ای میل دوبارہ بھیجیں",verifyTitle:"ای میل کی تصدیق",resetTitle:"نیا پاس ورڈ مقرر کریں",resetButton:"نیا پاس ورڈ محفوظ کریں",dashboard:"ڈیش بورڈ",logout:"لاگ آؤٹ",language:"زبان",theme:"ظاہری انداز",light:"روشن موڈ",dark:"ڈارک موڈ",back:"لاگ اِن پر واپس جائیں"},
fa:{tagline:"پلتفرم هوشمند تدارکات سازمانی",welcome:"به NOVA خوش آمدید",subtitle:"پلتفرمی یکپارچه برای خرید، تأمین‌کنندگان، موجودی و عملیات شرکت.",login:"ورود",register:"ایجاد حساب",createCompanyEntry:"ایجاد شرکت",companyRequestTitle:"درخواست ثبت شرکت",companyName:"نام شرکت",legalName:"نام قانونی (اختیاری)",countryCode:"کد کشور",currencyCode:"کد ارز",submitCompanyRequest:"ارسال درخواست",loginTitle:"خوش آمدید",loginSubtitle:"برای ورود به NOVA اطلاعات خود را وارد کنید.",name:"نام کامل",email:"نشانی ایمیل",password:"گذرواژه",confirmPassword:"تأیید گذرواژه",phone:"تلفن (اختیاری)",loginButton:"ورود به حساب",registerButton:"ایجاد حساب",forgot:"گذرواژه را فراموش کرده‌اید؟",noAccount:"حساب ندارید؟",haveAccount:"از قبل حساب دارید؟",createNow:"ایجاد حساب",loginNow:"ورود",forgotTitle:"بازیابی گذرواژه",sendReset:"ارسال پیوند بازیابی",resend:"ارسال دوباره تأیید",verifyTitle:"تأیید ایمیل",resetTitle:"تنظیم گذرواژه جدید",resetButton:"ذخیره گذرواژه جدید",dashboard:"داشبورد",logout:"خروج",language:"زبان",theme:"ظاهر",light:"حالت روشن",dark:"حالت تیره",back:"بازگشت به ورود"},
fil:{tagline:"Matalinong platform para sa enterprise procurement",welcome:"Maligayang pagdating sa NOVA",subtitle:"Isang platform para sa procurement, supplier, imbentaryo at operasyon ng kumpanya.",login:"Mag-sign in",register:"Gumawa ng account",createCompanyEntry:"Gumawa ng kumpanya",companyRequestTitle:"Kahilingan sa pagpaparehistro ng kumpanya",companyName:"Pangalan ng kumpanya",legalName:"Legal na pangalan (opsyonal)",countryCode:"Code ng bansa",currencyCode:"Code ng pera",submitCompanyRequest:"Ipadala ang kahilingan",loginTitle:"Maligayang pagbabalik",loginSubtitle:"Ilagay ang iyong detalye upang ma-access ang NOVA.",name:"Buong pangalan",email:"Email address",password:"Password",confirmPassword:"Kumpirmahin ang password",phone:"Numero ng telepono (opsyonal)",loginButton:"Mag-sign in",registerButton:"Gumawa ng account",forgot:"Nakalimutan ang password?",noAccount:"Wala pang account?",haveAccount:"May account na?",createNow:"Gumawa ng account",loginNow:"Mag-sign in",forgotTitle:"Pagbawi ng password",sendReset:"Ipadala ang reset link",resend:"Ipadala muli ang verification",verifyTitle:"I-verify ang email",resetTitle:"Magtakda ng bagong password",resetButton:"I-save ang bagong password",dashboard:"Dashboard",logout:"Mag-sign out",language:"Wika",theme:"Hitsura",light:"Light mode",dark:"Dark mode",back:"Bumalik sa pag-sign in"},
pl:{tagline:"Inteligentna platforma zakupowa dla firm",welcome:"Witamy w NOVA",subtitle:"Jedna platforma do zarządzania zakupami, dostawcami, zapasami i operacjami.",login:"Zaloguj się",register:"Utwórz konto",createCompanyEntry:"Utwórz firmę",companyRequestTitle:"Wniosek o rejestrację firmy",companyName:"Nazwa firmy",legalName:"Nazwa prawna (opcjonalnie)",countryCode:"Kod kraju",currencyCode:"Kod waluty",submitCompanyRequest:"Wyślij wniosek",loginTitle:"Witamy ponownie",loginSubtitle:"Wprowadź dane, aby uzyskać dostęp do NOVA.",name:"Imię i nazwisko",email:"Adres e-mail",password:"Hasło",confirmPassword:"Potwierdź hasło",phone:"Telefon (opcjonalnie)",loginButton:"Zaloguj się",registerButton:"Utwórz konto",forgot:"Nie pamiętasz hasła?",noAccount:"Nie masz konta?",haveAccount:"Masz już konto?",createNow:"Utwórz konto",loginNow:"Zaloguj się",forgotTitle:"Odzyskiwanie hasła",sendReset:"Wyślij link resetowania",resend:"Wyślij ponownie weryfikację",verifyTitle:"Zweryfikuj e-mail",resetTitle:"Ustaw nowe hasło",resetButton:"Zapisz nowe hasło",dashboard:"Panel",logout:"Wyloguj",language:"Język",theme:"Wygląd",light:"Tryb jasny",dark:"Tryb ciemny",back:"Wróć do logowania"},
nl:{tagline:"Het intelligente platform voor zakelijke inkoop",welcome:"Welkom bij NOVA",subtitle:"Eén platform voor inkoop, leveranciers, voorraad en bedrijfsactiviteiten.",login:"Inloggen",register:"Account aanmaken",createCompanyEntry:"Bedrijf aanmaken",companyRequestTitle:"Aanvraag bedrijfsregistratie",companyName:"Bedrijfsnaam",legalName:"Juridische naam (optioneel)",countryCode:"Landcode",currencyCode:"Valutacode",submitCompanyRequest:"Aanvraag verzenden",loginTitle:"Welkom terug",loginSubtitle:"Voer uw gegevens in om NOVA te openen.",name:"Volledige naam",email:"E-mailadres",password:"Wachtwoord",confirmPassword:"Wachtwoord bevestigen",phone:"Telefoon (optioneel)",loginButton:"Inloggen",registerButton:"Account aanmaken",forgot:"Wachtwoord vergeten?",noAccount:"Nog geen account?",haveAccount:"Heeft u al een account?",createNow:"Account aanmaken",loginNow:"Inloggen",forgotTitle:"Wachtwoord herstellen",sendReset:"Herstellink verzenden",resend:"Verificatie opnieuw verzenden",verifyTitle:"E-mail verifiëren",resetTitle:"Nieuw wachtwoord instellen",resetButton:"Nieuw wachtwoord opslaan",dashboard:"Dashboard",logout:"Uitloggen",language:"Taal",theme:"Weergave",light:"Lichte modus",dark:"Donkere modus",back:"Terug naar inloggen"},
cs:{tagline:"Inteligentní platforma firemního nákupu",welcome:"Vítejte v NOVA",subtitle:"Jedna platforma pro nákup, dodavatele, zásoby a firemní provoz.",login:"Přihlásit se",register:"Vytvořit účet",createCompanyEntry:"Vytvořit společnost",companyRequestTitle:"Žádost o registraci společnosti",companyName:"Název společnosti",legalName:"Právní název (volitelné)",countryCode:"Kód země",currencyCode:"Kód měny",submitCompanyRequest:"Odeslat žádost",loginTitle:"Vítejte zpět",loginSubtitle:"Zadejte údaje pro přístup do NOVA.",name:"Celé jméno",email:"E-mailová adresa",password:"Heslo",confirmPassword:"Potvrdit heslo",phone:"Telefon (volitelné)",loginButton:"Přihlásit se",registerButton:"Vytvořit účet",forgot:"Zapomněli jste heslo?",noAccount:"Nemáte účet?",haveAccount:"Již máte účet?",createNow:"Vytvořit účet",loginNow:"Přihlásit se",forgotTitle:"Obnovení hesla",sendReset:"Odeslat odkaz pro obnovení",resend:"Znovu odeslat ověření",verifyTitle:"Ověřit e-mail",resetTitle:"Nastavit nové heslo",resetButton:"Uložit nové heslo",dashboard:"Přehled",logout:"Odhlásit se",language:"Jazyk",theme:"Vzhled",light:"Světlý režim",dark:"Tmavý režim",back:"Zpět na přihlášení"},
sv:{tagline:"Den intelligenta plattformen för företagsinköp",welcome:"Välkommen till NOVA",subtitle:"En plattform för inköp, leverantörer, lager och företagets verksamhet.",login:"Logga in",register:"Skapa konto",createCompanyEntry:"Skapa företag",companyRequestTitle:"Ansökan om företagsregistrering",companyName:"Företagsnamn",legalName:"Juridiskt namn (valfritt)",countryCode:"Landskod",currencyCode:"Valutakod",submitCompanyRequest:"Skicka ansökan",loginTitle:"Välkommen tillbaka",loginSubtitle:"Ange dina uppgifter för att komma åt NOVA.",name:"Fullständigt namn",email:"E-postadress",password:"Lösenord",confirmPassword:"Bekräfta lösenord",phone:"Telefon (valfritt)",loginButton:"Logga in",registerButton:"Skapa konto",forgot:"Glömt lösenordet?",noAccount:"Har du inget konto?",haveAccount:"Har du redan ett konto?",createNow:"Skapa konto",loginNow:"Logga in",forgotTitle:"Återställ lösenord",sendReset:"Skicka återställningslänk",resend:"Skicka verifiering igen",verifyTitle:"Verifiera e-post",resetTitle:"Ange nytt lösenord",resetButton:"Spara nytt lösenord",dashboard:"Översikt",logout:"Logga ut",language:"Språk",theme:"Utseende",light:"Ljust läge",dark:"Mörkt läge",back:"Tillbaka till inloggning"}
};
for (const [code, values] of Object.entries(primaryAppTranslations)) translations[code] = {...translations.en, ...values};

function App() {
  const [preferencesReady, setPreferencesReady] = useState(false);
  const [language, setLanguage] = useState(() => {
    const saved = safeStorageGet("localStorage", "nova_language");
    return normalizeNovaLanguage(saved, "ar");
  });

  const [dark, setDark] = useState(() => {
    const saved = safeStorageGet("localStorage", "nova_theme");
    if (saved === "dark") return true;
    if (saved === "light") return false;
    return window.matchMedia?.("(prefers-color-scheme: dark)")?.matches ?? false;
  });

  const defaultPalette = {
    primary: "#3B82F6", primaryDark: "#2563EB", primarySoft: "#EAF2FF",
    background: "#F8F9FA", surface: "#FFFFFF", surfaceAlt: "#F4F7FB",
    surfaceRaised: "#EAF0F8", text: "#1F2937", muted: "#6B7280",
    border: "#DEE2E6", success: "#258B63", danger: "#C65D6A",
    sidebarActive: "#2B3A4D",
  };
  const [paletteColors, setPaletteColors] = useState(() => {
    try {
      const saved = JSON.parse(safeStorageGet("localStorage", "nova_custom_palette", "null") || "null");
      return saved && typeof saved === "object" ? { ...defaultPalette, ...saved } : defaultPalette;
    } catch { return defaultPalette; }
  });
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [palettePanelPosition, setPalettePanelPosition] = useState(null);
  const [paletteDragging, setPaletteDragging] = useState(false);
  const palettePanelRef = useRef(null);
  const paletteDragOffset = useRef(null);
  const paletteLabels = {
    ar: { title: "ألوان الواجهة", primary: "اللون الأساسي", primaryDark: "الأساسي الداكن", primarySoft: "الأساسي الفاتح", background: "خلفية الصفحة", surface: "البطاقات", surfaceAlt: "خلفية الحقول", surfaceRaised: "السطح الثانوي", text: "النصوص", muted: "النص الثانوي", border: "الحدود", success: "النجاح", danger: "الخطر", sidebarActive: "القائمة النشطة", reset: "استعادة الافتراضي", close: "إغلاق لوحة الألوان" },
    en: { title: "Interface colors", primary: "Primary", primaryDark: "Primary dark", primarySoft: "Primary soft", background: "Page background", surface: "Cards", surfaceAlt: "Input background", surfaceRaised: "Secondary surface", text: "Text", muted: "Muted text", border: "Borders", success: "Success", danger: "Danger", sidebarActive: "Active navigation", reset: "Reset defaults", close: "Close color panel" },
    fr: { title: "Couleurs de l’interface", primary: "Principale", primaryDark: "Principale foncée", primarySoft: "Principale douce", background: "Fond de page", surface: "Cartes", surfaceAlt: "Fond des champs", surfaceRaised: "Surface secondaire", text: "Texte", muted: "Texte secondaire", border: "Bordures", success: "Succès", danger: "Danger", sidebarActive: "Navigation active", reset: "Réinitialiser", close: "Fermer la palette" },
  };
  const paletteText = paletteLabels[language] || paletteLabels.en;

  useEffect(() => {
    if (preferencesReady && getToken()) saveUserUIPreferences({ palette: paletteColors }).catch(() => {});
  }, [paletteColors, preferencesReady]);

  useEffect(() => {
    if (!paletteDragging) return;
    const handleMove = (event) => {
      const drag = paletteDragOffset.current;
      const panel = palettePanelRef.current;
      if (!drag || !panel || event.pointerId !== drag.pointerId) return;
      const maxX = Math.max(8, window.innerWidth - panel.offsetWidth - 8);
      const maxY = Math.max(8, window.innerHeight - panel.offsetHeight - 8);
      setPalettePanelPosition({
        x: Math.min(maxX, Math.max(8, event.clientX - drag.x)),
        y: Math.min(maxY, Math.max(8, event.clientY - drag.y)),
      });
    };
    const handleEnd = (event) => {
      if (paletteDragOffset.current?.pointerId !== event.pointerId) return;
      paletteDragOffset.current = null;
      setPaletteDragging(false);
    };
    window.addEventListener("pointermove", handleMove);
    window.addEventListener("pointerup", handleEnd);
    window.addEventListener("pointercancel", handleEnd);
    return () => {
      window.removeEventListener("pointermove", handleMove);
      window.removeEventListener("pointerup", handleEnd);
      window.removeEventListener("pointercancel", handleEnd);
    };
  }, [paletteDragging]);
  const paletteStyle = {
    "--accent": paletteColors.primary, "--accent-strong": paletteColors.primaryDark,
    "--accent-soft": paletteColors.primarySoft, "--nova-blue": paletteColors.primary,
    "--nova-green": paletteColors.primary, "--nova-active": paletteColors.sidebarActive,
    "--bg": paletteColors.background, "--nova-page": paletteColors.background,
    "--surface": paletteColors.surface, "--surface-2": paletteColors.surfaceAlt,
    "--surface-3": paletteColors.surfaceRaised, "--text": paletteColors.text,
    "--nova-text": paletteColors.text, "--muted": paletteColors.muted,
    "--nova-muted": paletteColors.muted, "--border": paletteColors.border,
    "--nova-line": paletteColors.border, "--success": paletteColors.success,
    "--danger": paletteColors.danger,
  };
  function updatePaletteColor(key, value) {
    setPaletteColors((current) => {
      const next = { ...current, [key]: value };
      safeStorageSet("localStorage", "nova_custom_palette", JSON.stringify(next));
      return next;
    });
  }
  function resetPalette() {
    setPaletteColors(defaultPalette);
    safeStorageRemove("localStorage", "nova_custom_palette");
  }

  const [mode, setMode] = useState("login");
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(false);
  const [initializing, setInitializing] = useState(true);
  const [showPassword, setShowPassword] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  const [companyName, setCompanyName] = useState("");
  const [legalName, setLegalName] = useState("");
  const [countryCode, setCountryCode] = useState("AE");
  const [currencyCode, setCurrencyCode] = useState("AED");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [actionToken, setActionToken] = useState("");
  const [inviteCompanyId, setInviteCompanyId] = useState("");
  const [toast, setToast] = useState("");
  const [openCreateCompanyAfterLogin, setOpenCreateCompanyAfterLogin] = useState(false);
  const [mfaChallengeToken, setMfaChallengeToken] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [mfaSecret, setMfaSecret] = useState("");
  const [mfaBackupCodes, setMfaBackupCodes] = useState([]);
  const [pendingMfaUser, setPendingMfaUser] = useState(null);

  const t = { ...translations.en, ...(NOVA_COMMON_TRANSLATIONS[language] || {}), ...(translations[language] || {}) };
  const isArabic = ["ar", "fa", "ur", "ps", "he"].includes(language);

  useEffect(() => {
    safeStorageSet("localStorage", "nova_language", language);
    if (preferencesReady && getToken()) saveUserUIPreferences({ language }).catch(() => {});
    document.documentElement.lang = language;
    document.documentElement.dir = isArabic ? "rtl" : "ltr";
  }, [language, isArabic, preferencesReady]);

  // Spelling assistance groundwork (batch 7): enable the browser's
  // native spellcheck, in the UI language, on free-text inputs.
  // No external service; quality depends on the browser dictionary.
  useEffect(() => {
    const apply = (root) => {
      root.querySelectorAll?.("textarea, input:not([type]) , input[type='text'], input[type='search']").forEach((field) => {
        field.spellcheck = true;
        field.lang = language;
        field.setAttribute("autocapitalize", "sentences");
      });
    };
    apply(document);
    const observer = new MutationObserver((mutations) => {
      mutations.forEach((mutation) => mutation.addedNodes.forEach((node) => {
        if (node.nodeType === 1) apply(node);
      }));
    });
    observer.observe(document.body, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [language]);

  useEffect(() => {
    safeStorageSet("localStorage", "nova_theme", dark ? "dark" : "light");
    if (preferencesReady && getToken()) saveUserUIPreferences({ theme: dark ? "dark" : "light" }).catch(() => {});
    document.documentElement.dataset.novaTheme = dark ? "dark" : "light";
    document.documentElement.style.colorScheme = dark ? "dark" : "light";
  }, [dark, preferencesReady]);

  useEffect(() => {
    if (!toast) return;

    const timer = window.setTimeout(() => {
      setToast("");
    }, 3000);

    return () => window.clearTimeout(timer);
  }, [toast]);

  useEffect(() => {
    const onSessionExpired = () => {
      setUser(null);
      setMode("login");
      setToast("");
    };
    const onServerWaking = () =>
      setToast("الخادم يستيقظ الآن، جارٍ إعادة المحاولة… / Server is waking up, retrying…");
    window.addEventListener("nova:session-expired", onSessionExpired);
    window.addEventListener("nova:server-waking", onServerWaking);
    return () => {
      window.removeEventListener("nova:session-expired", onSessionExpired);
      window.removeEventListener("nova:server-waking", onServerWaking);
    };
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const token = params.get("token");
    // Approval token arrives in the URL fragment (never sent to servers);
    // fall back to the legacy query parameter for old links.
    const hashParams = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    const companyApprovalToken =
      hashParams.get("company_approval_token") || params.get("company_approval_token");
    if (hashParams.get("company_approval_token")) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
    const path = window.location.pathname;

    const inviteToken =
      hashParams.get("company_invite_token") ||
      safeStorageGet("sessionStorage", "nova_invite_token");
    const inviteCompany =
      hashParams.get("company_id") ||
      safeStorageGet("sessionStorage", "nova_invite_company");
    if (hashParams.get("company_invite_token")) {
      safeStorageSet("sessionStorage", "nova_invite_token", hashParams.get("company_invite_token"));
      safeStorageSet("sessionStorage", "nova_invite_company", hashParams.get("company_id") || "");
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
    if (companyApprovalToken) {
      setActionToken(companyApprovalToken);
      setMode("company-approval");
    } else if (inviteToken && inviteCompany) {
      setActionToken(inviteToken);
      setInviteCompanyId(inviteCompany);
      setMode("company-invite");
    } else if (token && path.includes("reset-password")) {
      setActionToken(token);
      setMode("reset");
    } else if (token && path.includes("verify-email")) {
      setActionToken(token);
      setMode("verify");
    }

    if (getToken() && !companyApprovalToken && !(inviteToken && inviteCompany)) {
      getCurrentUser()
        .then(async (currentUser) => {
          setUser(currentUser);
          try {
            const preferences = await getUserUIPreferences();
            if (preferences?.language) setLanguage(normalizeNovaLanguage(preferences.language, "en"));
            if (preferences?.theme) setDark(preferences.theme === "dark");
            if (preferences?.palette && typeof preferences.palette === "object") {
              setPaletteColors({ ...defaultPalette, ...preferences.palette });
            } else {
              await saveUserUIPreferences({
                language: safeStorageGet("localStorage", "nova_language") || "ar",
                theme: safeStorageGet("localStorage", "nova_theme") || (dark ? "dark" : "light"),
                palette: paletteColors,
              });
            }
          } catch {}
        })
        .catch(() => logout())
        .finally(() => { setPreferencesReady(true); setInitializing(false); });
    } else {
      setPreferencesReady(true);
      setInitializing(false);
    }
  }, []);

  useEffect(() => {
    if (mode !== "verify" || !actionToken) return;

    let active = true;

    verifyEmail(actionToken)
      .then((result) => {
        if (!active) return;

        setNotice(result.message || t.verified);
        setError("");
        setMode("login");
        window.history.replaceState({}, "", "/");
      })
      .catch(() => {
        if (!active) return;

        setError(t.invalidLink);
        setMode("login");
        window.history.replaceState({}, "", "/");
      });

    return () => {
      active = false;
    };
  }, [mode, actionToken]);

  function startCompanyCreation() {
    safeStorageRemove("sessionStorage", "nova_open_create_company_after_login");
    setOpenCreateCompanyAfterLogin(false);
    clearMessages();
    setMode("company-request");
  }

  function clearMessages() {
    setNotice("");
    setError("");
  }

  function changeMode(nextMode) {
    clearMessages();
    setMode(nextMode);
    setPassword("");
    setConfirm("");
  }

  function changeLanguage() {
    const languages = NOVA_LANGUAGES.map(({ code }) => code);
    setLanguage(
      languages[(languages.indexOf(language) + 1) % languages.length]
    );
  }

  const languageLabels = Object.fromEntries(NOVA_LANGUAGES.map(({ code }) => [code, novaLanguageLabel(code)]));

  async function handleLogin(event) {
    event.preventDefault();
    clearMessages();

    if (!email.trim() || !password) {
      setError(t.required);
      return;
    }

    setLoading(true);

    try {
      const loginResult = await login(email, password);
      if (loginResult?.mfa_required) {
        setMfaChallengeToken(loginResult.challenge_token || "");
        setPassword("");
        setMfaCode("");
        if (loginResult.enrollment_required) {
          const setup = await beginMfaSetup(loginResult.challenge_token);
          setMfaSecret(setup.secret || "");
          setMode("mfa-enroll");
        } else {
          setMode("mfa-challenge");
        }
        return;
      }
      await completeAuthenticatedLogin();
    } catch (err) {
      setError(err.message || t.errorGeneric);
    } finally {
      setLoading(false);
    }
  }

  async function completeAuthenticatedLogin(backupCodes = []) {
      const currentUser = await getCurrentUser();
      try {
        const preferences = await getUserUIPreferences();
        if (preferences?.language) setLanguage(normalizeNovaLanguage(preferences.language, "en"));
        if (preferences?.theme) setDark(preferences.theme === "dark");
        if (preferences?.palette && typeof preferences.palette === "object") {
          setPaletteColors({ ...defaultPalette, ...preferences.palette });
        } else {
          await saveUserUIPreferences({
            language: safeStorageGet("localStorage", "nova_language") || language,
            theme: safeStorageGet("localStorage", "nova_theme") || (dark ? "dark" : "light"),
            palette: paletteColors,
          });
        }
      } catch {}
      setPreferencesReady(true);
      if (backupCodes.length) {
        setPendingMfaUser(currentUser);
        setMfaBackupCodes(backupCodes);
        setMode("mfa-backup");
      } else {
        setUser(currentUser);
        setToast(t.loginSuccess);
      }
  }

  async function handleMfaChallenge(event) {
    event.preventDefault(); clearMessages();
    if (!/^\d{6}$/.test(mfaCode.trim()) && mfaCode.trim().length < 8) { setError(t.required); return; }
    setLoading(true);
    try { await verifyMfaLogin(mfaChallengeToken, mfaCode); setMfaCode(""); await completeAuthenticatedLogin(); }
    catch (err) { setError(err.message || t.errorGeneric); }
    finally { setLoading(false); }
  }

  async function handleMfaEnrollment(event) {
    event.preventDefault(); clearMessages();
    if (!/^\d{6}$/.test(mfaCode.trim())) { setError(t.required); return; }
    setLoading(true);
    try { const result = await verifyMfaSetup(mfaChallengeToken, mfaCode); setMfaCode(""); await completeAuthenticatedLogin(result.backup_codes || []); }
    catch (err) { setError(err.message || t.errorGeneric); }
    finally { setLoading(false); }
  }

  async function handleCompanyRequest(event) {
    event.preventDefault();
    clearMessages();
    if (!companyName.trim() || !fullName.trim() || !email.trim()) {
      setError(t.required);
      return;
    }
    const passwordValidation = validatePasswordConfirmation(password, confirm);
    if (passwordValidation) {
      setError(t[passwordValidation]);
      return;
    }
    setLoading(true);
    try {
      await requestCompanyRegistration({
        company_name: companyName.trim(),
        full_name: fullName.trim(),
        email: email.trim(),
        phone: phone.trim() || null,
        password,
      });
      setNotice(t.companyRequestSubmitted);
      setMode("login");
      setPassword("");
      setConfirm("");
      setCompanyName("");
      setLegalName("");
    } catch (err) {
      setError(err.message || t.errorGeneric);
    } finally {
      setLoading(false);
    }
  }

  async function handleCompanyApproval(event) {
    event.preventDefault();
    clearMessages();
    setLoading(true);
    try {
      await approveCompanyRegistration(actionToken);
      setNotice(t.companyApproved);
      setMode("login");
      setActionToken("");
      window.history.replaceState({}, "", "/");
    } catch (err) {
      setError(err.message || t.invalidLink);
    } finally {
      setLoading(false);
    }
  }

  async function handleCompanyInvite(event, decline = false) {
    event.preventDefault();
    clearMessages();
    setLoading(true);
    try {
      if (decline) {
        await declineCompanyInvite(inviteCompanyId, actionToken);
        setNotice(isArabic ? "تم رفض الدعوة." : "Invitation declined.");
      } else {
        await acceptCompanyInvite(inviteCompanyId, actionToken);
        setNotice(isArabic ? "تم قبول الدعوة. سجّل الدخول للوصول إلى الشركة." : "Invitation accepted. Sign in to access the company.");
      }
      safeStorageRemove("sessionStorage", "nova_invite_token");
      safeStorageRemove("sessionStorage", "nova_invite_company");
      setActionToken("");
      setInviteCompanyId("");
      setMode("login");
    } catch (err) {
      setError(err.message || t.invalidLink);
    } finally {
      setLoading(false);
    }
  }

  async function handleForgot(event) {
    event.preventDefault();
    clearMessages();

    if (!email.trim()) {
      setError(t.required);
      return;
    }

    setLoading(true);

    try {
      await forgotPassword(email);
      setNotice(t.emailSent);
    } catch (err) {
      setError(err.message || t.errorGeneric);
    } finally {
      setLoading(false);
    }
  }

  async function handleResend(event) {
    event.preventDefault();
    clearMessages();

    if (!email.trim()) {
      setError(t.required);
      return;
    }

    setLoading(true);

    try {
      await resendVerification(email);
      setNotice(t.resendSent);
    } catch (err) {
      setError(err.message || t.errorGeneric);
    } finally {
      setLoading(false);
    }
  }

  async function handleReset(event) {
    event.preventDefault();
    clearMessages();

    if (!password || !confirm) {
      setError(t.required);
      return;
    }

    if (password !== confirm) {
      setError(t.passwordMismatch);
      return;
    }

    setLoading(true);

    try {
      const result = await resetPassword(actionToken, password);
      setNotice(result.message || t.resetSuccess);
      setMode("login");
      setPassword("");
      setConfirm("");
      window.history.replaceState({}, "", "/");
    } catch (err) {
      setError(err.message || t.invalidLink);
    } finally {
      setLoading(false);
    }
  }

  async function handleLogout() {
    await logout();
    setPreferencesReady(false);
    setUser(null);
    setToast("");
    setEmail("");
    setPassword("");
    changeMode("login");
  }

  if (initializing) {
    return (
      <div className={`app-shell nova-core-ui ${dark ? "dark" : "light"}`} style={paletteStyle}>
        <div className="loading-screen">
          <div className="nova-mark">N</div>
          <span>NOVA</span>
        </div>
      </div>
    );
  }

  return (
    <div className={`app-shell nova-core-ui ${dark ? "dark" : "light"}`} style={paletteStyle}>
      <style>{`
        .nova-user-menu {
          position: relative;
          display: flex;
          flex-direction: column;
          align-items: flex-end;
          gap: 4px;
        }

        .nova-floating-shortcut {
          min-height: 25px;
          display: inline-flex;
          align-items: center;
          justify-content: center;
          gap: 5px;
          padding: 2px 8px;
          border: 1px solid var(--border);
          border-radius: 7px;
          color: var(--muted);
          background: var(--surface-2);
          font: inherit;
          font-size: 10px;
          font-weight: 650;
          cursor: pointer;
          white-space: nowrap;
        }

        .nova-floating-shortcut:hover {
          color: var(--accent);
          border-color: var(--accent);
        }

        .nova-user-trigger {
          min-height: 44px;
          display: flex;
          align-items: center;
          gap: 10px;
          padding: 5px 12px;
          border: 1px solid var(--border);
          border-radius: 13px;
          color: var(--text);
          background: var(--surface-2);
          cursor: pointer;
          list-style: none;
        }

        .nova-user-trigger::-webkit-details-marker {
          display: none;
        }

        .nova-user-avatar {
          width: 33px;
          height: 33px;
          display: grid;
          place-items: center;
          border-radius: 50%;
          color: #08252c;
          background: linear-gradient(135deg, #5be5cf, #75a9ff);
          font-weight: 800;
        }

        .nova-user-name {
          max-width: 150px;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
          font-size: 13px;
          font-weight: 700;
        }

        .nova-user-dropdown {
          position: absolute;
          top: calc(100% + 10px);
          inset-inline-end: 0;
          z-index: 30;
          width: 250px;
          padding: 10px;
          border: 1px solid var(--border);
          border-radius: 15px;
          background: var(--surface);
          box-shadow: var(--shadow);
        }

        .nova-user-details {
          padding: 10px 9px 13px;
          border-bottom: 1px solid var(--border);
          margin-bottom: 7px;
          overflow: hidden;
        }

        .nova-user-details strong,
        .nova-user-details span {
          display: block;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }

        .nova-user-details strong {
          font-size: 13px;
          margin-bottom: 5px;
        }

        .nova-user-details span {
          color: var(--muted);
          font-size: 11px;
        }

        .nova-menu-action {
          width: 100%;
          min-height: 43px;
          display: flex;
          align-items: center;
          gap: 11px;
          padding: 0 10px;
          border: 0;
          border-radius: 9px;
          color: var(--text);
          background: transparent;
          text-align: start;
          font-size: 12px;
          font-weight: 650;
          cursor: pointer;
        }

        .nova-menu-action:hover {
          background: var(--surface-2);
        }

        .nova-menu-action svg {
          color: var(--muted);
          flex-shrink: 0;
        }

        .nova-menu-logout {
          color: var(--danger);
        }

        .nova-menu-logout svg {
          color: var(--danger);
        }

        .nova-dashboard-heading {
          display: flex;
          flex-direction: column;
          gap: 5px;
        }

        .nova-dashboard-heading h1 {
          margin: 0;
          font-size: clamp(23px, 3vw, 30px);
          font-weight: 800;
        }

        .nova-dashboard-heading p {
          margin: 0;
          color: var(--muted);
          font-size: 13px;
          line-height: 1.8;
        }

        .nova-toast {
          position: fixed;
          top: 88px;
          inset-inline-end: 22px;
          z-index: 100;
          max-width: min(420px, calc(100% - 32px));
          display: flex;
          align-items: center;
          gap: 10px;
          padding: 13px 17px;
          border: 1px solid rgba(42, 201, 154, .25);
          border-radius: 12px;
          color: var(--success);
          background: var(--surface);
          box-shadow: var(--shadow);
          font-size: 13px;
          font-weight: 650;
          animation: nova-toast-in .2s ease-out;
        }

        @keyframes nova-toast-in {
          from {
            opacity: 0;
            transform: translateY(-8px);
          }
          to {
            opacity: 1;
            transform: translateY(0);
          }
        }

        .auth-panel.has-company-entry {
          flex-direction: column;
          gap: 18px;
        }

        .nova-create-company-entry {
          width: 100%;
          max-width: 450px;
          min-height: 50px;
          display: flex;
          align-items: center;
          justify-content: center;
          gap: 9px;
          margin: 0 auto;
          padding: 0 18px;
          border: 0;
          border-radius: 12px;
          color: #07242b;
          background: linear-gradient(110deg, #52dfc8, #70d8ed);
          box-shadow: 0 9px 24px rgba(54, 214, 194, 0.14);
          font: inherit;
          font-size: 14px;
          font-weight: 800;
          cursor: pointer;
          transition: 0.2s ease;
        }
        .nova-create-company-entry:hover {
          transform: translateY(-2px);
          box-shadow: 0 13px 30px rgba(54, 214, 194, 0.23);
        }
        .nova-create-company-entry:focus-visible {
          outline: 3px solid var(--accent-soft);
          outline-offset: 3px;
        }

        .nova-auth-top-actions {
          display: flex;
          align-items: center;
          gap: 9px;
        }

        @media (max-width: 600px) {
          .nova-user-name {
            max-width: 95px;
          }

          .nova-user-dropdown {
            width: min(250px, calc(100vw - 28px));
          }

          .nova-dashboard-heading h1 {
            font-size: 23px;
          }

          .nova-toast {
            top: 75px;
            inset-inline-end: 12px;
          }
        }
      `}</style>
      <style>{".app-shell .nova-brand-cluster{display:flex;align-items:center;gap:14px;direction:ltr;flex:0 0 auto}.app-shell .nova-color-tools{position:relative;z-index:121;display:flex;flex-direction:column;align-items:flex-start;gap:8px;flex:0 0 auto}\n.app-shell .nova-color-tools-trigger{width:36px;height:36px;display:grid;place-items:center;border:1px solid var(--border);border-radius:10px;color:var(--accent);background:var(--surface);box-shadow:0 2px 8px rgba(0,0,0,.08);cursor:pointer}\n.app-shell .nova-color-tools-trigger:hover{color:var(--accent-strong);border-color:var(--accent);background:var(--surface-2)}\n.app-shell .nova-color-panel{position:relative;width:min(260px,calc(100vw - 24px));max-height:min(62vh,470px);overflow:auto;padding:10px;border:1px solid var(--border);border-radius:12px;color:var(--text);background:var(--surface);box-shadow:0 8px 28px rgba(0,0,0,.14);z-index:1000;cursor:grab;user-select:none;touch-action:none}.app-shell .nova-color-panel:active{cursor:grabbing}.app-shell .nova-color-panel input,.app-shell .nova-color-panel button{cursor:pointer;user-select:auto;touch-action: manipulation}\n.app-shell .nova-color-panel-heading{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px;font-size:13px}\n.app-shell .nova-color-panel-heading button{width:26px;height:26px;display:grid;place-items:center;border:0;border-radius:7px;color:var(--muted);background:var(--surface-2);cursor:pointer}\n.app-shell .nova-color-grid{display:grid;grid-template-columns:1fr 1fr;gap:5px}\n.app-shell .nova-color-option{min-width:0;display:flex;align-items:center;justify-content:space-between;gap:4px;padding:5px 6px;border:1px solid var(--border);border-radius:8px;background:var(--surface-2);font-size:10px}\n.app-shell .nova-color-option span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}\n.app-shell .nova-color-option input[type=color]{flex:0 0 24px;width:24px;height:22px;padding:2px;border:1px solid var(--border);border-radius:6px;background:var(--surface);cursor:pointer}\n.app-shell .nova-color-reset{width:100%;min-height:34px;display:flex;align-items:center;justify-content:center;gap:7px;margin-top:10px;border:1px solid var(--border);border-radius:8px;color:var(--accent);background:var(--surface);font-size:11px;cursor:pointer}\n.app-shell .nova-color-reset:hover{background:var(--accent-soft);border-color:var(--accent)}\n@media(max-width:520px){.app-shell .nova-brand-cluster{gap:9px}.app-shell .nova-color-panel{max-height:68vh}}"}</style>

      <header className="topbar">
        <div className="nova-brand-cluster">
        <a
          className="brand"
          href="/"
          onClick={(event) => {
            event.preventDefault();

            if (!user) {
              changeMode("login");
            }
          }}
        >
          <span className="brand-symbol">N</span>
          <span className="brand-name">NOVA</span>
        </a>
        <div className="nova-color-tools">
          <button type="button" className="nova-color-tools-trigger" aria-label={paletteText.title} title={paletteText.title} aria-expanded={paletteOpen} onClick={() => setPaletteOpen((open) => !open)}>
            {paletteOpen ? <X size={17} /> : <Palette size={17} />}
          </button>
          {paletteOpen && (
            <section
              ref={palettePanelRef}
              className="nova-color-panel"
              aria-label={paletteText.title}
              style={palettePanelPosition ? { position: "fixed", left: palettePanelPosition.x, top: palettePanelPosition.y, right: "auto", zIndex: 1300 } : undefined}
              onPointerDown={(event) => {
                if (event.target.closest("input, button")) return;
                const rect = event.currentTarget.getBoundingClientRect();
                paletteDragOffset.current = { x: event.clientX - rect.left, y: event.clientY - rect.top, pointerId: event.pointerId };
                setPalettePanelPosition({ x: rect.left, y: rect.top });
                setPaletteDragging(true);
                event.preventDefault();
              }}
            >
              <div className="nova-color-panel-heading">
                <strong>{paletteText.title}</strong>
                <button type="button" onPointerDown={(event) => event.stopPropagation()} onClick={() => setPaletteOpen(false)} aria-label={paletteText.close} title={paletteText.close}>
                  <X size={15}/><span>{language === "ar" ? "إغلاق" : language === "fr" ? "Fermer" : "Close"}</span>
                </button>
              </div>
              <div className="nova-color-grid">
                {Object.entries(defaultPalette).map(([key]) => (
                  <label className="nova-color-option" key={key}>
                    <span>{paletteText[key]}</span>
                    <input type="color" value={paletteColors[key]} onChange={(event) => updatePaletteColor(key, event.target.value)} />
                  </label>
                ))}
              </div>
              <button type="button" className="nova-color-reset" onClick={resetPalette}><RotateCcw size={14}/>{paletteText.reset}</button>
            </section>
          )}
        </div>
        </div>

        {user ? (
          <details className="nova-user-menu">
            <summary className="nova-user-trigger">
              <span className="nova-user-avatar">
                {(user.full_name || user.email || "N").charAt(0).toUpperCase()}
              </span>

              <span className="nova-user-name">
                {user.full_name || user.email}
              </span>

              <ChevronDown size={16} />
            </summary>

            <button
              type="button"
              className="nova-floating-shortcut"
              onClick={() => window.dispatchEvent(new Event("nova:open-floating-window"))}
              aria-label={language === "ar" ? "فتح القسم الحالي في نافذة" : language === "fr" ? "Ouvrir le module dans une fenêtre" : "Open current section in a window"}
              title={language === "ar" ? "فتح القسم الحالي في نافذة" : language === "fr" ? "Ouvrir le module dans une fenêtre" : "Open current section in a window"}
            >
              <Maximize2 size={12} />
              <span>{language === "ar" ? "فتح كنافذة" : language === "fr" ? "Ouvrir en fenêtre" : "Open in window"}</span>
            </button>

            <div className="nova-user-dropdown">
              <div className="nova-user-details">
                <strong>{user.full_name || t.account}</strong>
                <span>{user.email}</span>
              </div>

              <details style={{ borderBottom: "1px solid var(--border)", paddingBottom: 8, marginBottom: 7 }}>
                <summary className="nova-menu-action" style={{ cursor: "pointer", listStyle: "none" }}>
                  <ShieldCheck size={17} />
                  <span>{language === "ar" ? "هوية الحساب والصلاحيات" : language === "fr" ? "Identité et autorisations" : "Account identity & access"}</span>
                  <ChevronDown size={14} />
                </summary>
                <div style={{ padding: "7px 10px 9px", display: "grid", gap: 8, fontSize: 11 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8, alignItems: "center" }}>
                    <span style={{ color: "var(--muted)" }}>{language === "ar" ? "الدور العام" : language === "fr" ? "Rôle global" : "Global role"}</span>
                    <strong style={{ color: user.is_platform_owner ? "var(--success)" : "var(--text)" }}>
                      {user.is_platform_owner
                        ? (language === "ar" ? "مالك المنصة" : language === "fr" ? "Propriétaire de la plateforme" : "Platform Owner")
                        : user.is_platform_admin
                          ? (language === "ar" ? "مسؤول منصة مفوض" : language === "fr" ? "Administrateur délégué" : "Delegated Platform Admin")
                          : (language === "ar" ? "مستخدم حساب" : language === "fr" ? "Utilisateur du compte" : "Account user")}
                    </strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                    <span style={{ color: "var(--muted)" }}>{language === "ar" ? "البريد الإلكتروني" : language === "fr" ? "E-mail" : "Email verification"}</span>
                    <strong>{user.email_verified
                      ? (language === "ar" ? "موثّق" : language === "fr" ? "Vérifié" : "Verified")
                      : (language === "ar" ? "غير موثّق" : language === "fr" ? "Non vérifié" : "Not verified")}</strong>
                  </div>

                  <div style={{ color: "var(--muted)", fontWeight: 700 }}>
                    {language === "ar" ? "صلاحيات الشركات" : language === "fr" ? "Accès aux entreprises" : "Company access"}
                  </div>
                  {(user.company_memberships || []).length ? user.company_memberships.map((membership) => (
                    <div key={membership.company_id} style={{ padding: "7px 8px", borderRadius: 8, background: "var(--surface-2)", display: "grid", gap: 3 }}>
                      <strong style={{ color: "var(--text)" }}>{membership.company_name}</strong>
                      <span style={{ color: "var(--muted)" }}>
                        {({ company_admin: language === "ar" ? "مدير الشركة" : language === "fr" ? "Administrateur" : "Company Admin",
                            procurement_manager: language === "ar" ? "مدير المشتريات" : language === "fr" ? "Responsable achats" : "Procurement Manager",
                            procurement_user: language === "ar" ? "مستخدم المشتريات" : language === "fr" ? "Utilisateur achats" : "Procurement User",
                            requester: language === "ar" ? "مقدم طلبات" : language === "fr" ? "Demandeur" : "Requester",
                            hr_manager: language === "ar" ? "مدير الموارد البشرية" : language === "fr" ? "Responsable RH" : "HR Manager",
                            accounting_manager: language === "ar" ? "مدير الحسابات" : language === "fr" ? "Responsable comptable" : "Accounting Manager" })[membership.role] || membership.role}
                        {" · "}{membership.is_active
                          ? (language === "ar" ? "نشط" : language === "fr" ? "Actif" : "Active")
                          : (language === "ar" ? "غير نشط" : language === "fr" ? "Inactif" : "Inactive")}
                      </span>
                    </div>
                  )) : <span style={{ color: "var(--muted)" }}>{language === "ar" ? "لا توجد عضويات شركات" : language === "fr" ? "Aucune entreprise associée" : "No company memberships"}</span>}
                  <span style={{ color: "var(--muted)", lineHeight: 1.6 }}>
                    {language === "ar" ? "صلاحية مالك المنصة مستقلة عن صلاحياتك داخل كل شركة." : language === "fr" ? "Le rôle de propriétaire est distinct des rôles dans chaque entreprise." : "Platform ownership is separate from your role in each company."}
                  </span>
                </div>
              </details>

              <TwoFactorSettings language={language} />

              <label className="nova-menu-action" style={{display:"flex",alignItems:"center",gap:8}}>
                <Globe size={17} />
                <span>{t.language}</span>
                <select value={language} onChange={(event) => setLanguage(normalizeNovaLanguage(event.target.value, "en"))} aria-label={t.language} style={{maxWidth:180,background:"transparent",color:"inherit",border:0,font:"inherit"}}>
                  {NOVA_LANGUAGES.map(({code,label}) => <option key={code} value={code}>{label}</option>)}
                </select>
              </label>

              <button
                className="nova-menu-action"
                type="button"
                onClick={() => setDark((value) => !value)}
              >
                {dark ? <Sun size={17} /> : <Moon size={17} />}
                <span>{dark ? t.light : t.dark}</span>
              </button>

              <button
                className="nova-menu-action nova-menu-logout"
                type="button"
                onClick={handleLogout}
              >
                <LogOut size={17} />
                <span>{t.logout}</span>
              </button>
            </div>
          </details>
        ) : (
          <div className="top-actions nova-auth-top-actions">
            <button
              className="icon-button"
              type="button"
              title={t.theme}
              aria-label={t.theme}
              onClick={() => setDark((value) => !value)}
            >
              {dark ? <Sun size={18} /> : <Moon size={18} />}
            </button>

            <label className="language-button" title={t.language} style={{display:"inline-flex",alignItems:"center",gap:6}}>
              <Globe size={16} />
              <select value={language} onChange={(event) => setLanguage(normalizeNovaLanguage(event.target.value, "en"))} aria-label={t.language} style={{maxWidth:145,background:"transparent",color:"inherit",border:0,font:"inherit"}}>
                {NOVA_LANGUAGES.map(({code,label}) => <option key={code} value={code}>{label}</option>)}
              </select>
            </label>
          </div>
        )}
      </header>

      {toast && (
        <div className="nova-toast" role="status" aria-live="polite">
          <CheckCircle2 size={18} />
          <span>{toast}</span>
        </div>
      )}

      {user ? (
        <main className="dashboard-page">
          {!user.is_platform_owner && (
          <section className="dashboard-welcome">
            <div className="nova-dashboard-heading">
              <h1>{t.dashboard}</h1>
              <p>{t.dashboardSubtitle}</p>
            </div>
          </section>
          )}

          
          <Suspense fallback={<div className="nova-card" role="status" aria-live="polite">{t.loading || "Loading..."}</div>}>
            <CompanyWorkspace language={language} user={user} openCreateOnMount={openCreateCompanyAfterLogin} onCreateFormOpened={() => { safeStorageRemove("sessionStorage", "nova_open_create_company_after_login"); setOpenCreateCompanyAfterLogin(false); }} />
          </Suspense>
        </main>
      ) : (
        <main className="auth-layout">
          <section className="intro-panel">
            <div className="intro-content">
              <div className="intro-badge">
                <ShieldCheck size={15} />
                {t.secure}
              </div>

              <div className="intro-heading">
                <span className="intro-kicker">NOVA ENTERPRISES PLATFORM</span>
                <h1>{t.welcome}</h1>
                <p>{t.subtitle}</p>
              </div>

              <div className="intro-visual">
                <div className="visual-orbit orbit-one"></div>
                <div className="visual-orbit orbit-two"></div>
                <div className="visual-core">
                  <span>N</span>
                </div>
                <div className="floating-tile tile-one">
                  <Building2 size={22} />
                </div>
                <div className="floating-tile tile-two">
                  <Package size={22} />
                </div>
                <div className="floating-tile tile-three">
                  <ShieldCheck size={22} />
                </div>
              </div>

              <div className="intro-bottom">
                <span className="intro-line"></span>
                <span>{t.tagline}</span>
              </div>
            </div>
          </section>

          <section className={`auth-panel${mode === "login" ? " has-company-entry" : ""}`}>
            <div className="auth-card">
              <div className="form-heading">
                <span className="form-icon">
                  {mode === "company-request" || mode === "company-approval" ? (
                    <Building2 size={21} />
                  ) : mode === "reset" ? (
                    <LockKeyhole size={21} />
                  ) : mode === "forgot" ? (
                    <Mail size={21} />
                  ) : mode === "resend" ? (
                    <RefreshCw size={21} />
                  ) : (
                    <ShieldCheck size={21} />
                  )}
                </span>

                <h2>
                  {mode === "company-request"
                    ? t.companyRequestTitle
                    : mode === "forgot"
                      ? t.forgotTitle
                      : mode === "resend"
                        ? t.resendTitle
                        : mode === "reset"
                          ? t.resetTitle
                          : mode === "mfa-enroll"
                            ? t.mfaSetupTitle
                            : mode === "mfa-challenge"
                              ? t.mfaTitle
                              : mode === "mfa-backup"
                                ? t.mfaBackupTitle
                                : mode === "company-approval"
                                  ? t.companyApprovalTitle
                                  : mode === "company-invite"
                                    ? (isArabic ? "دعوة للانضمام إلى شركة" : "Company invitation")
                                  : mode === "verify"
                                    ? t.verifyTitle
                                    : t.loginTitle}
                </h2>

                <p>
                  {mode === "login"
                    ? t.loginSubtitle
                    : mode === "company-request"
                      ? t.companyRequestSubtitle
                      : mode === "forgot"
                        ? t.forgotSubtitle
                        : mode === "resend"
                          ? t.resendSubtitle
                          : mode === "mfa-enroll"
                              ? t.mfaSetupSubtitle
                              : mode === "mfa-challenge"
                                ? t.mfaSubtitle
                                : mode === "mfa-backup"
                                  ? t.mfaBackupSubtitle
                                  : mode === "company-approval"
                                    ? t.companyApprovalSubtitle
                                    : mode === "company-invite"
                                      ? (isArabic ? "سجّل الدخول بحسابك المدعو أولًا إن لم تكن مسجلًا، ثم اقبل أو ارفض الدعوة." : "Sign in with the invited account first if needed, then accept or decline.")
                                    : mode === "verify"
                                ? t.verifying
                                : t.passwordHint}
                </p>
              </div>

              {notice && (
                <div className="message success-message">
                  <CheckCircle2 size={18} />
                  <span>{notice}</span>
                </div>
              )}

              {error && (
                <div className="message error-message">
                  <AlertCircle size={18} />
                  <span>{error}</span>
                </div>
              )}

              {mode === "mfa-backup" ? (
                <div className="verify-wait" style={{gap:14}}>
                  <div style={{display:"grid",gridTemplateColumns:"repeat(2,minmax(0,1fr))",gap:8,width:"100%"}}>
                    {mfaBackupCodes.map((code) => <code key={code} style={{padding:10,borderRadius:8,background:"var(--surface-2)",textAlign:"center",fontWeight:800}}>{code}</code>)}
                  </div>
                  <button className="submit-button" type="button" onClick={() => { setUser(pendingMfaUser); setPendingMfaUser(null); setMfaBackupCodes([]); setMfaChallengeToken(""); setMfaSecret(""); setMode("login"); setToast(t.loginSuccess); }}>{t.mfaContinue}</button>
                </div>
              ) : mode === "verify" ? (
                <div className="verify-wait">
                  <div className="spinner"></div>
                  <p>{t.verifying}</p>
                </div>
              ) : (
                <form
                  className="auth-form"
                  onSubmit={
                    mode === "mfa-enroll"
                      ? handleMfaEnrollment
                      : mode === "mfa-challenge"
                        ? handleMfaChallenge
                        : mode === "login"
                          ? handleLogin
                      : mode === "company-request"
                        ? handleCompanyRequest
                        : mode === "company-approval"
                          ? handleCompanyApproval
                          : mode === "company-invite"
                            ? handleCompanyInvite
                          : mode === "forgot"
                          ? handleForgot
                          : mode === "resend"
                            ? handleResend
                            : handleReset
                  }
                >
                  {mode === "mfa-enroll" && (
                    <div className="field-group">
                      <label>{t.mfaCode}</label>
                      <div className="input-wrap"><LockKeyhole size={18}/><input value={mfaCode} onChange={(event) => setMfaCode(event.target.value.replace(/[^0-9]/g, "").slice(0,6))} inputMode="numeric" autoComplete="one-time-code" placeholder="000000" required /></div>
                      <div style={{padding:12,borderRadius:10,background:"var(--surface-2)",overflowWrap:"anywhere",fontFamily:"monospace",fontWeight:800,letterSpacing:1.5}}>{mfaSecret}</div>
                    </div>
                  )}
                  {mode === "mfa-challenge" && (
                    <div className="field-group">
                      <label>{t.mfaCode}</label>
                      <div className="input-wrap"><LockKeyhole size={18}/><input value={mfaCode} onChange={(event) => setMfaCode(event.target.value.replace(/[^a-zA-Z0-9]/g, "").slice(0,20))} autoComplete="one-time-code" placeholder="000000" required /></div>
                    </div>
                  )}
                  {mode === "company-request" && (
                    <>
                      <div className="field-group">
                        <label htmlFor="companyName">{t.companyName}</label>
                        <div className="input-wrap">
                          <Building2 size={18} />
                          <input id="companyName" type="text" value={companyName}
                            onChange={(event) => setCompanyName(event.target.value)}
                            maxLength={200} required />
                        </div>
                      </div>

                    </>
                  )}

                  {(mode === "login" ||
                    mode === "company-request" ||
                    mode === "forgot" ||
                    mode === "resend") && (
                    <div className="field-group">
                      <label htmlFor="email">{t.email}</label>

                      <div className="input-wrap">
                        <Mail size={18} />
                        <input
                          id="email"
                          type="email"
                          value={email}
                          onChange={(event) => setEmail(event.target.value)}
                          placeholder="name@example.com"
                          autoComplete="email"
                          required
                        />
                      </div>
                    </div>
                  )}

                  {mode === "company-request" && (
                    <>
                      <div className="field-group">
                        <label htmlFor="fullName">{t.name}</label>

                        <div className="input-wrap">
                          <UserRound size={18} />
                          <input
                            id="fullName"
                            type="text"
                            value={fullName}
                            onChange={(event) =>
                              setFullName(event.target.value)
                            }
                            placeholder={t.name}
                            autoComplete="name"
                            maxLength={120}
                            required
                          />
                        </div>
                      </div>

                      <div className="field-group">
                        <label htmlFor="phone">{t.phone}</label>

                        <div className="input-wrap">
                          <UserRound size={18} />
                          <input
                            id="phone"
                            type="tel"
                            value={phone}
                            onChange={(event) => setPhone(event.target.value)}
                            placeholder="+971..."
                            autoComplete="tel"
                            maxLength={20}
                          />
                        </div>
                      </div>
                    </>
                  )}

                  {(mode === "login" ||
                    mode === "company-request" ||
                    mode === "reset") && (
                    <div className="field-group">
                      <label htmlFor="password">{t.password}</label>

                      <div className="input-wrap">
                        <LockKeyhole size={18} />
                        <input
                          id="password"
                          name="password"
                          type={showPassword ? "text" : "password"}
                          value={password}
                          onChange={(event) =>
                            setPassword(event.target.value)
                          }
                          placeholder="••••••••"
                          autoComplete={
                            mode === "login"
                              ? "current-password"
                              : "new-password"
                          }
                          minLength={8}
                          maxLength={72}
                          required
                        />

                        <button
                          className="password-toggle"
                          type="button"
                          onClick={() =>
                            setShowPassword((value) => !value)
                          }
                          aria-label="Toggle password visibility"
                        >
                          {showPassword ? (
                            <EyeOff size={17} />
                          ) : (
                            <Eye size={17} />
                          )}
                        </button>
                      </div>

                      {mode !== "login" && (
                        <span className="field-hint">{t.passwordHint}</span>
                      )}
                    </div>
                  )}

                  {(mode === "reset" || mode === "company-request") && (
                    <div className="field-group">
                      <label htmlFor="confirm">{t.confirmPassword}</label>

                      <div className="input-wrap">
                        <LockKeyhole size={18} />
                        <input
                          id="confirm"
                          name="confirmPassword"
                          type="password"
                          value={confirm}
                          onChange={(event) =>
                            setConfirm(event.target.value)
                          }
                          placeholder="••••••••"
                          autoComplete="new-password"
                          minLength={8}
                          maxLength={72}
                          required
                        />
                      </div>
                    </div>
                  )}

                  {mode === "login" && (
                    <div
                      className="forgot-row"
                      style={{
                        justifyContent: "space-between",
                        gap: "12px",
                        flexWrap: "wrap",
                      }}
                    >
                      <button
                        type="button"
                        onClick={() => changeMode("resend")}
                      >
                        {t.resend}
                      </button>

                      <button
                        type="button"
                        onClick={() => changeMode("forgot")}
                      >
                        {t.forgot}
                      </button>
                    </div>
                  )}

                  {mode === "company-invite" && (
                    <button
                      className="back-link"
                      type="button"
                      disabled={loading}
                      onClick={(event) => handleCompanyInvite(event, true)}
                    >
                      {isArabic ? "رفض الدعوة" : "Decline invitation"}
                    </button>
                  )}
                  <button
                    className="submit-button"
                    type="submit"
                    disabled={loading}
                  >
                    {loading ? (
                      <span className="button-spinner"></span>
                    ) : (
                      <>
                        {mode === "mfa-enroll" || mode === "mfa-challenge"
                          ? t.mfaVerify
                          : mode === "login"
                            ? t.loginButton
                          : mode === "company-request"
                            ? t.submitCompanyRequest
                            : mode === "company-approval"
                              ? t.approveCompany
                              : mode === "company-invite"
                                ? (isArabic ? "قبول الدعوة" : "Accept invitation")
                              : mode === "forgot"
                              ? t.sendReset
                              : mode === "resend"
                                ? t.resend
                                : t.resetButton}

                        {isArabic ? (
                          <ArrowLeft size={18} />
                        ) : (
                          <ArrowRight size={18} />
                        )}
                      </>
                    )}
                  </button>
                </form>
              )}

              {(mode === "forgot" ||
                mode === "resend" ||
                mode === "reset" ||
                mode === "verify" ||
                mode === "company-request" ||
                mode === "company-approval" ||
                mode === "company-invite" ||
                mode === "mfa-enroll" ||
                mode === "mfa-challenge") && (
                <button
                  type="button"
                  className="back-link"
                  onClick={() => changeMode("login")}
                >
                  {isArabic ? (
                    <ArrowRight size={16} />
                  ) : (
                    <ArrowLeft size={16} />
                  )}
                  {t.back}
                </button>
              )}

              <div className="form-security">
                <ShieldCheck size={15} />
                <span>{t.secure}</span>
              </div>
            </div>
            {mode === "login" && (
              <button type="button" className="nova-create-company-entry" onClick={startCompanyCreation}>
                <Building2 size={18} />
                {t.createCompanyEntry}
              </button>
            )}
          </section>
        </main>
      )}

      <footer className="site-footer">
        <span>
          {t.footer} © {new Date().getFullYear()}
        </span>
        <span>{t.rights}</span>
      </footer>
    </div>
  );
}

export default App;
