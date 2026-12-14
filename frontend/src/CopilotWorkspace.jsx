import { useEffect, useMemo, useState } from "react";
import { Bot, RefreshCw, Send, ShieldCheck, Sparkles } from "lucide-react";
import { chatWithCompanyCopilot, refreshCompanyCopilotKnowledge } from "./services/api";

const copy = {
  ar: { title:"NOVA Intelligence", subtitle:"مركز ذكاء وتحليل مستقل لشركتك", placeholder:"اسأل عن أي قسم أو عملية أو بيانات في شركتك...", send:"إرسال", refresh:"تحديث المعرفة", syncing:"يحلل البيانات المصرح بها...", safe:"بيانات شركتك معزولة • قراءة فقط", greeting:"مرحباً بك في NOVA Intelligence. اسأل عن أي مجال في الشركة؛ أستخدم المعرفة المهنية وبيانات NOVA المصرح بها، وأوضح مصدر الإجابة وما لا تتوفر عنه بيانات. لا أنفّذ معاملات أو موافقات.", error:"تعذر الاتصال بالمساعد. حاول مرة أخرى.", live:"بيانات مباشرة", ai:"تحليل ذكي", catalog:"معرفة المنصة", restricted:"صلاحيات محدودة", prompts:["اعرض الأقسام والهيكل التنظيمي","لخص الوضع المالي والفواتير","اعرض ملخص الموارد البشرية والإجازات","اعرض ملخص المشتريات والمخاطر","افحص المخزون والمستودعات","ما أهم مخاطر وأولويات الشركة؟"] },
  en: { title:"NOVA Intelligence", subtitle:"Your isolated company intelligence center", placeholder:"Ask anything about your company, departments, operations or data...", send:"Send", refresh:"Refresh knowledge", syncing:"Analyzing authorized company data...", safe:"Company-isolated • Read only", greeting:"Welcome to NOVA Intelligence. Ask about any business area. I use professional knowledge and NOVA records authorized for your role, and identify the evidence and data gaps. I do not execute transactions or approvals.", error:"Could not reach Copilot. Please try again.", live:"Live company data", ai:"AI reasoning", catalog:"Platform knowledge", restricted:"Role restricted", prompts:["Show company departments and structure","Summarize finance and invoices","Summarize HR and leave requests","Show procurement overview and risks","Review inventory and warehouses","What are the company’s main risks and priorities?"] },
  fr: { title:"NOVA Intelligence", subtitle:"Centre d'intelligence isolé de votre entreprise", placeholder:"Posez toute question sur l’entreprise, ses départements, opérations ou données...", send:"Envoyer", refresh:"Actualiser les connaissances", syncing:"Analyse des données autorisées...", safe:"Données isolées • Lecture seule", greeting:"Bienvenue dans NOVA Intelligence. Posez vos questions sur tous les domaines de l’entreprise. J’utilise les connaissances professionnelles et les données NOVA autorisées pour votre rôle, en indiquant les sources et les données manquantes. Je n’exécute aucune transaction ni approbation.", error:"Impossible de joindre Copilot. Réessayez.", live:"Données en direct", ai:"Raisonnement IA", catalog:"Connaissances plateforme", restricted:"Accès limité", prompts:["Afficher les départements et l’organisation","Synthèse des finances et des factures","Synthèse RH et demandes de congé","Afficher les achats et les risques","Vérifier les stocks et entrepôts","Quels sont les principaux risques de l’entreprise ?"] },
  es: {title:"NOVA Intelligence",subtitle:"Centro de inteligencia aislado de su empresa",placeholder:"Pregunte sobre compras, proveedores o inventario...",send:"Enviar",refresh:"Actualizar conocimientos",syncing:"Analizando datos autorizados...",safe:"Datos aislados de la empresa • Solo lectura",greeting:"Bienvenido a NOVA Intelligence. Analizo los registros reales de su empresa. No realizo cambios ni aprobaciones fuera de un flujo autorizado.",error:"No se pudo conectar con Copilot. Inténtelo de nuevo.",live:"Datos empresariales en directo",ai:"Análisis de IA",catalog:"Conocimiento de la plataforma",restricted:"Acceso restringido",prompts:["Mostrar resumen de compras y riesgos","¿Cuántos proveedores activos hay?","Analizar RFQ y cotizaciones","Revisar inventario y artículos críticos","Analizar precios históricos y negociación","Mostrar respuesta de proveedores"]},
  zh: {title:"NOVA Intelligence",subtitle:"企业隔离智能中心",placeholder:"询问采购、供应商或库存...",send:"发送",refresh:"刷新知识",syncing:"正在分析已授权的数据...",safe:"企业数据隔离 • 只读",greeting:"欢迎使用 NOVA Intelligence。我根据贵公司的实际记录进行分析。未经授权的流程，我不会执行任何更改或审批。",error:"无法连接 Copilot，请重试。",live:"实时企业数据",ai:"智能分析",catalog:"平台知识",restricted:"权限受限",prompts:["查看采购概况和风险","有多少活跃供应商？","分析 RFQ 和报价","检查库存和关键物料","分析历史价格和谈判方案","查看供应商响应情况"]},
  hi: {title:"NOVA Intelligence",subtitle:"आपकी कंपनी का सुरक्षित इंटेलिजेंस केंद्र",placeholder:"खरीद, आपूर्तिकर्ताओं या इन्वेंटरी के बारे में पूछें...",send:"भेजें",refresh:"जानकारी रीफ़्रेश करें",syncing:"अनुमत कंपनी डेटा का विश्लेषण हो रहा है...",safe:"कंपनी डेटा अलग • केवल पढ़ने की अनुमति",greeting:"NOVA Intelligence में आपका स्वागत है। मैं आपकी कंपनी के वास्तविक रिकॉर्ड का विश्लेषण करता हूँ। अधिकृत प्रक्रिया के बिना कोई बदलाव या अनुमोदन नहीं करता।",error:"Copilot से संपर्क नहीं हो सका। पुनः प्रयास करें।",live:"लाइव कंपनी डेटा",ai:"AI विश्लेषण",catalog:"प्लेटफ़ॉर्म जानकारी",restricted:"भूमिका-आधारित प्रतिबंध",prompts:["खरीद सारांश और जोखिम दिखाएँ","सक्रिय आपूर्तिकर्ता कितने हैं?","RFQ और कोटेशन का विश्लेषण करें","इन्वेंटरी और महत्वपूर्ण वस्तुएँ जाँचें","ऐतिहासिक कीमतों और बातचीत का विश्लेषण करें","आपूर्तिकर्ता प्रतिक्रिया दिखाएँ"]},
  pt: {title:"NOVA Intelligence",subtitle:"Centro de inteligência isolado da sua empresa",placeholder:"Pergunte sobre compras, fornecedores ou estoque...",send:"Enviar",refresh:"Atualizar conhecimento",syncing:"Analisando dados autorizados...",safe:"Dados isolados da empresa • Somente leitura",greeting:"Bem-vindo ao NOVA Intelligence. Analiso os registros reais da sua empresa. Não faço alterações nem aprovações fora de um fluxo autorizado.",error:"Não foi possível acessar o Copilot. Tente novamente.",live:"Dados empresariais ao vivo",ai:"Análise de IA",catalog:"Conhecimento da plataforma",restricted:"Acesso restrito",prompts:["Mostrar visão geral de compras e riscos","Quantos fornecedores ativos existem?","Analisar RFQs e cotações","Verificar estoque e itens críticos","Analisar preços históricos e negociação","Mostrar resposta dos fornecedores"]},
  ru: {title:"NOVA Intelligence",subtitle:"Изолированный аналитический центр вашей компании",placeholder:"Задайте вопрос о закупках, поставщиках или запасах...",send:"Отправить",refresh:"Обновить знания",syncing:"Анализ разрешённых данных...",safe:"Данные компании изолированы • Только чтение",greeting:"Добро пожаловать в NOVA Intelligence. Я анализирую реальные записи вашей компании. Изменения и согласования выполняются только через разрешённый процесс.",error:"Не удалось подключиться к Copilot. Повторите попытку.",live:"Актуальные данные компании",ai:"ИИ-анализ",catalog:"Знания платформы",restricted:"Ограничение доступа",prompts:["Обзор закупок и рисков","Сколько активных поставщиков?","Анализ RFQ и предложений","Проверить запасы и критические позиции","Исторические цены и переговоры","Отклик поставщиков"]},
  de: {title:"NOVA Intelligence",subtitle:"Isoliertes Intelligence-Center Ihres Unternehmens",placeholder:"Fragen Sie zu Beschaffung, Lieferanten oder Lagerbestand...",send:"Senden",refresh:"Wissen aktualisieren",syncing:"Autorisierte Unternehmensdaten werden analysiert...",safe:"Unternehmensdaten isoliert • Nur Lesen",greeting:"Willkommen bei NOVA Intelligence. Ich analysiere die tatsächlichen Datensätze Ihres Unternehmens. Änderungen und Genehmigungen erfolgen nur über autorisierte Abläufe.",error:"Copilot ist nicht erreichbar. Bitte erneut versuchen.",live:"Live-Unternehmensdaten",ai:"KI-Analyse",catalog:"Plattformwissen",restricted:"Rollenbeschränkung",prompts:["Beschaffungsübersicht und Risiken","Wie viele aktive Lieferanten?","RFQs und Angebote analysieren","Lagerbestand und kritische Artikel prüfen","Historische Preise und Verhandlung analysieren","Lieferantenreaktion anzeigen"]},
  ja: {title:"NOVA Intelligence",subtitle:"会社専用のインテリジェンスセンター",placeholder:"調達、サプライヤー、在庫について質問...",send:"送信",refresh:"ナレッジを更新",syncing:"許可された会社データを分析中...",safe:"会社データを分離 • 読み取り専用",greeting:"NOVA Intelligenceへようこそ。会社の実際の記録を分析します。許可されたワークフロー以外では変更や承認を行いません。",error:"Copilotに接続できません。もう一度お試しください。",live:"ライブ企業データ",ai:"AI分析",catalog:"プラットフォーム情報",restricted:"権限による制限",prompts:["調達概要とリスク","有効なサプライヤー数","RFQと見積を分析","在庫と重要品目を確認","過去の価格と交渉を分析","サプライヤーの応答状況"]},
  ko: {title:"NOVA Intelligence",subtitle:"회사별 격리형 인텔리전스 센터",placeholder:"구매, 공급업체 또는 재고에 대해 질문하세요...",send:"보내기",refresh:"지식 새로고침",syncing:"승인된 회사 데이터를 분석하는 중...",safe:"회사 데이터 격리 • 읽기 전용",greeting:"NOVA Intelligence에 오신 것을 환영합니다. 회사의 실제 기록을 분석합니다. 승인된 절차 없이는 변경이나 승인을 수행하지 않습니다.",error:"Copilot에 연결할 수 없습니다. 다시 시도하세요.",live:"실시간 회사 데이터",ai:"AI 분석",catalog:"플랫폼 지식",restricted:"권한 제한",prompts:["구매 개요 및 위험 보기","활성 공급업체 수","RFQ 및 견적 분석","재고 및 중요 품목 확인","과거 가격 및 협상 분석","공급업체 응답 보기"]},
  it: {title:"NOVA Intelligence",subtitle:"Centro di intelligence isolato della tua azienda",placeholder:"Chiedi informazioni su acquisti, fornitori o inventario...",send:"Invia",refresh:"Aggiorna conoscenze",syncing:"Analisi dei dati autorizzati...",safe:"Dati aziendali isolati • Sola lettura",greeting:"Benvenuto in NOVA Intelligence. Analizzo i registri effettivi della tua azienda. Non eseguo modifiche o approvazioni al di fuori di un flusso autorizzato.",error:"Impossibile raggiungere Copilot. Riprova.",live:"Dati aziendali in tempo reale",ai:"Analisi IA",catalog:"Conoscenza della piattaforma",restricted:"Accesso limitato",prompts:["Panoramica acquisti e rischi","Quanti fornitori attivi?","Analizza RFQ e offerte","Controlla inventario e articoli critici","Analizza prezzi storici e negoziazione","Mostra reattività dei fornitori"]},
  tr: {title:"NOVA Intelligence",subtitle:"Şirketinize özel izole zeka merkezi",placeholder:"Satın alma, tedarikçiler veya stok hakkında sorun...",send:"Gönder",refresh:"Bilgiyi yenile",syncing:"Yetkili şirket verileri analiz ediliyor...",safe:"Şirket verileri yalıtılmış • Salt okunur",greeting:"NOVA Intelligence'a hoş geldiniz. Şirketinizin gerçek kayıtlarını analiz ederim. Yetkili iş akışı dışında değişiklik veya onay yapmam.",error:"Copilot'a ulaşılamadı. Lütfen tekrar deneyin.",live:"Canlı şirket verileri",ai:"Yapay zekâ analizi",catalog:"Platform bilgisi",restricted:"Rol kısıtlaması",prompts:["Satın alma özeti ve riskler","Aktif tedarikçi sayısı","RFQ ve teklifleri analiz et","Stok ve kritik kalemleri kontrol et","Geçmiş fiyatları ve pazarlığı analiz et","Tedarikçi yanıtlarını göster"]},
  id: {title:"NOVA Intelligence",subtitle:"Pusat intelijen perusahaan yang terisolasi",placeholder:"Tanyakan tentang pengadaan, pemasok, atau inventaris...",send:"Kirim",refresh:"Perbarui pengetahuan",syncing:"Menganalisis data perusahaan yang diizinkan...",safe:"Data perusahaan terisolasi • Hanya baca",greeting:"Selamat datang di NOVA Intelligence. Saya menganalisis catatan aktual perusahaan Anda. Saya tidak melakukan perubahan atau persetujuan di luar alur resmi.",error:"Copilot tidak dapat dihubungi. Silakan coba lagi.",live:"Data perusahaan langsung",ai:"Analisis AI",catalog:"Pengetahuan platform",restricted:"Dibatasi peran",prompts:["Ringkasan pengadaan dan risiko","Berapa pemasok aktif?","Analisis RFQ dan penawaran","Periksa inventaris dan barang kritis","Analisis harga historis dan negosiasi","Tampilkan respons pemasok"]},
  ur: {title:"NOVA Intelligence",subtitle:"آپ کی کمپنی کا علیحدہ ذہانت مرکز",placeholder:"خریداری، سپلائرز یا اسٹاک کے بارے میں سوال کریں...",send:"بھیجیں",refresh:"معلومات تازہ کریں",syncing:"مجاز کمپنی ڈیٹا کا تجزیہ جاری ہے...",safe:"کمپنی ڈیٹا الگ • صرف مطالعہ",greeting:"NOVA Intelligence میں خوش آمدید۔ میں آپ کی کمپنی کے اصل ریکارڈ کا تجزیہ کرتا ہوں۔ مجاز طریقۂ کار کے بغیر کوئی تبدیلی یا منظوری نہیں کرتا۔",error:"Copilot سے رابطہ نہیں ہو سکا۔ دوبارہ کوشش کریں۔",live:"براہ راست کمپنی ڈیٹا",ai:"AI تجزیہ",catalog:"پلیٹ فارم کی معلومات",restricted:"اختیارات محدود",prompts:["خریداری کا خلاصہ اور خطرات","فعال سپلائرز کتنے ہیں؟","RFQ اور کوٹیشن کا تجزیہ","اسٹاک اور اہم اشیا چیک کریں","تاریخی قیمتوں اور مذاکرات کا تجزیہ","سپلائرز کا ردعمل دکھائیں"]},
  fil: {title:"NOVA Intelligence",subtitle:"Nakahiwalay na sentro ng kaalaman ng kumpanya",placeholder:"Magtanong tungkol sa pagbili, supplier, o imbentaryo...",send:"Ipadala",refresh:"I-refresh ang kaalaman",syncing:"Sinusuri ang awtorisadong datos ng kumpanya...",safe:"Hiwalay ang datos ng kumpanya • Read-only",greeting:"Maligayang pagdating sa NOVA Intelligence. Sinusuri ko ang aktuwal na mga tala ng inyong kumpanya. Hindi ako gagawa ng pagbabago o pag-apruba nang walang awtorisadong proseso.",error:"Hindi makakonekta sa Copilot. Subukan muli.",live:"Live na datos ng kumpanya",ai:"Pagsusuri ng AI",catalog:"Kaalaman sa platform",restricted:"Limitado ayon sa tungkulin",prompts:["Buod ng pagbili at mga panganib","Ilang aktibong supplier?","Suriin ang RFQ at mga quotation","Suriin ang imbentaryo at kritikal na item","Suriin ang dating presyo at negosasyon","Ipakita ang tugon ng supplier"]},
  fa: {title:"NOVA Intelligence",subtitle:"مرکز هوشمندی مستقل شرکت شما",placeholder:"درباره خرید، تأمین‌کنندگان یا موجودی سؤال کنید...",send:"ارسال",refresh:"به‌روزرسانی دانش",syncing:"در حال تحلیل داده‌های مجاز...",safe:"داده‌های شرکت جدا شده • فقط خواندنی",greeting:"به NOVA Intelligence خوش آمدید. سوابق واقعی شرکت شما را تحلیل می‌کنم. خارج از فرایند مجاز هیچ تغییری یا تأییدی انجام نمی‌دهم.",error:"اتصال به Copilot ممکن نشد. دوباره تلاش کنید.",live:"داده‌های زنده شرکت",ai:"تحلیل هوش مصنوعی",catalog:"دانش پلتفرم",restricted:"محدودیت دسترسی",prompts:["نمای کلی خرید و ریسک‌ها","تعداد تأمین‌کنندگان فعال","تحلیل RFQ و پیشنهادها","بررسی موجودی و اقلام حیاتی","تحلیل قیمت‌های تاریخی و مذاکره","نمایش پاسخ‌گویی تأمین‌کنندگان"]},
  pl: {title:"NOVA Intelligence",subtitle:"Odizolowane centrum analityczne firmy",placeholder:"Zapytaj o zakupy, dostawców lub zapasy...",send:"Wyślij",refresh:"Odśwież wiedzę",syncing:"Analizowanie autoryzowanych danych...",safe:"Dane firmy odizolowane • Tylko odczyt",greeting:"Witamy w NOVA Intelligence. Analizuję rzeczywiste rejestry firmy. Nie wykonuję zmian ani zatwierdzeń poza autoryzowanym procesem.",error:"Nie można połączyć się z Copilotem. Spróbuj ponownie.",live:"Bieżące dane firmy",ai:"Analiza AI",catalog:"Wiedza o platformie",restricted:"Ograniczenia roli",prompts:["Przegląd zakupów i ryzyk","Ilu jest aktywnych dostawców?","Analizuj RFQ i oferty","Sprawdź zapasy i krytyczne pozycje","Analizuj ceny historyczne i negocjacje","Pokaż responsywność dostawców"]},
  nl: {title:"NOVA Intelligence",subtitle:"Afgeschermd intelligencecentrum van uw bedrijf",placeholder:"Stel een vraag over inkoop, leveranciers of voorraad...",send:"Verzenden",refresh:"Kennis vernieuwen",syncing:"Geautoriseerde bedrijfsgegevens analyseren...",safe:"Bedrijfsgegevens afgeschermd • Alleen-lezen",greeting:"Welkom bij NOVA Intelligence. Ik analyseer de werkelijke bedrijfsgegevens. Ik voer geen wijzigingen of goedkeuringen uit buiten een geautoriseerde workflow.",error:"Copilot kan niet worden bereikt. Probeer het opnieuw.",live:"Live bedrijfsgegevens",ai:"AI-analyse",catalog:"Platformkennis",restricted:"Rolbeperking",prompts:["Inkoopoverzicht en risico's","Hoeveel actieve leveranciers?","RFQ's en offertes analyseren","Voorraad en kritieke artikelen controleren","Historische prijzen en onderhandelingen analyseren","Responsiviteit van leveranciers tonen"]},
  cs: {title:"NOVA Intelligence",subtitle:"Izolované analytické centrum vaší společnosti",placeholder:"Zeptejte se na nákup, dodavatele nebo skladové zásoby...",send:"Odeslat",refresh:"Obnovit znalosti",syncing:"Analyzují se oprávněná firemní data...",safe:"Firemní data oddělena • Pouze pro čtení",greeting:"Vítejte v NOVA Intelligence. Analyzuji skutečné záznamy vaší společnosti. Změny ani schválení neprovádím mimo autorizovaný proces.",error:"Copilot se nepodařilo připojit. Zkuste to znovu.",live:"Živá firemní data",ai:"Analýza AI",catalog:"Znalosti platformy",restricted:"Omezení role",prompts:["Přehled nákupu a rizik","Kolik je aktivních dodavatelů?","Analyzovat RFQ a nabídky","Zkontrolovat zásoby a kritické položky","Analyzovat historické ceny a vyjednávání","Zobrazit reakce dodavatelů"]},
  sv: {title:"NOVA Intelligence",subtitle:"Företagets isolerade intelligenscenter",placeholder:"Fråga om inköp, leverantörer eller lager...",send:"Skicka",refresh:"Uppdatera kunskap",syncing:"Analyserar behöriga företagsdata...",safe:"Företagsdata isolerade • Endast läsning",greeting:"Välkommen till NOVA Intelligence. Jag analyserar företagets faktiska register. Jag gör inga ändringar eller godkännanden utanför ett behörigt arbetsflöde.",error:"Det gick inte att nå Copilot. Försök igen.",live:"Aktuella företagsdata",ai:"AI-analys",catalog:"Plattformskunskap",restricted:"Rollbegränsad",prompts:["Visa inköpsöversikt och risker","Hur många aktiva leverantörer?","Analysera RFQ och offerter","Kontrollera lager och kritiska artiklar","Analysera historiska priser och förhandling","Visa leverantörernas svarsfrekvens"]}
};


function renderInlineMarkdown(value, keyPrefix) {
  const parts = String(value || "").split(/(\*\*[^*]+\*\*|\*[^*]+\*)/g);
  return parts.map((part, index) => {
    const key = keyPrefix + "-" + index;
    if (part.startsWith("**") && part.endsWith("**")) return <strong key={key}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("*") && part.endsWith("*")) return <em key={key}>{part.slice(1, -1)}</em>;
    return part;
  });
}

// Render a safe Markdown subset; model output is never injected as HTML.
function renderCopilotMarkdown(content) {
  const lines = String(content || "").replace(/\r\n?/g, "\n").split("\n");
  const blocks = [];
  let paragraph = [];
  let listItems = [];
  let listType = null;

  const flushParagraph = () => {
    if (!paragraph.length) return;
    const key = "p-" + blocks.length;
    blocks.push(<p key={key}>{renderInlineMarkdown(paragraph.join(" "), key)}</p>);
    paragraph = [];
  };
  const flushList = () => {
    if (!listItems.length) return;
    const Tag = listType === "ol" ? "ol" : "ul";
    const key = "list-" + blocks.length;
    blocks.push(<Tag key={key}>{listItems.map((item, index) =>
      <li key={key + "-" + index}>{renderInlineMarkdown(item, key + "-" + index)}</li>
    )}</Tag>);
    listItems = [];
    listType = null;
  };
  const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map(cell => cell.trim());
  const isTableDivider = (line) => cells(line).length > 0 && cells(line).every(cell => /^:?-{3,}:?$/.test(cell));

  for (let index = 0; index < lines.length; index += 1) {
    const trimmed = lines[index].trim();
    if (!trimmed) { flushParagraph(); flushList(); continue; }

    if (trimmed.includes("|") && index + 1 < lines.length && isTableDivider(lines[index + 1])) {
      flushParagraph(); flushList();
      const headers = cells(trimmed);
      index += 2;
      const rows = [];
      while (index < lines.length && lines[index].trim().includes("|")) {
        rows.push(cells(lines[index]));
        index += 1;
      }
      index -= 1;
      const key = "table-" + blocks.length;
      blocks.push(
        <div className="nova-copilot-table-wrap" key={key}>
          <table>
            <thead><tr>{headers.map((cell, cellIndex) =>
              <th key={key + "-h-" + cellIndex}>{renderInlineMarkdown(cell, key + "-h-" + cellIndex)}</th>
            )}</tr></thead>
            <tbody>{rows.map((row, rowIndex) =>
              <tr key={key + "-r-" + rowIndex}>{headers.map((_, cellIndex) =>
                <td key={key + "-r-" + rowIndex + "-c-" + cellIndex}>
                  {renderInlineMarkdown(row[cellIndex] || "—", key + "-r-" + rowIndex + "-c-" + cellIndex)}
                </td>
              )}</tr>
            )}</tbody>
          </table>
        </div>
      );
      continue;
    }

    const heading = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (heading) {
      flushParagraph(); flushList();
      const Tag = heading[1].length <= 2 ? "h3" : "h4";
      blocks.push(<Tag key={"h-" + index}>{renderInlineMarkdown(heading[2], "h-" + index)}</Tag>);
      continue;
    }
    if (/^([-*_]\s*){3,}$/.test(trimmed)) {
      flushParagraph(); flushList();
      blocks.push(<hr key={"hr-" + index} />);
      continue;
    }

    const unordered = trimmed.match(/^[-*+]\s+(.+)$/);
    const ordered = trimmed.match(/^\d+[.)]\s+(.+)$/);
    if (unordered || ordered) {
      flushParagraph();
      const nextType = ordered ? "ol" : "ul";
      if (listType && listType !== nextType) flushList();
      listType = nextType;
      listItems.push((unordered || ordered)[1]);
      continue;
    }
    if (trimmed.startsWith("> ")) {
      flushParagraph(); flushList();
      blocks.push(<blockquote key={"q-" + index}>{renderInlineMarkdown(trimmed.slice(2), "q-" + index)}</blockquote>);
      continue;
    }
    flushList();
    paragraph.push(trimmed);
  }

  flushParagraph();
  flushList();
  return blocks;
}

export default function CopilotWorkspace({ company, language = "ar", readOnly = false }) {
  const t = copy[language] || copy.en;
  const [messages, setMessages] = useState([{ role: "assistant", content: t.greeting }]);
  const [draft, setDraft] = useState("");
  const [conversationId, setConversationId] = useState("");
  const [knowledge, setKnowledge] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    setMessages([{ role: "assistant", content: t.greeting }]);
    setConversationId("");
    setKnowledge(null);
    setError("");
    refreshCompanyCopilotKnowledge(company.id).then(result => {
      if (active) setKnowledge(result);
    }).catch(err => {
      if (active) setError(err.message || t.error);
    });
    return () => { active = false; };
  }, [company.id, language]);

  async function refresh() {
    if (readOnly) return;
    setBusy(true);
    setError("");
    try {
      const result = await refreshCompanyCopilotKnowledge(company.id);
      setKnowledge(result);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }

  async function send(event) {
    if (readOnly) { event.preventDefault(); return; }
    event?.preventDefault();
    const message = draft.trim();
    if (!message || busy) return;
    setMessages(current => [...current, { role: "user", content: message }]);
    setDraft("");
    setBusy(true);
    setError("");
    try {
      const result = await chatWithCompanyCopilot(company.id, message, conversationId || null, language);
      setConversationId(result.conversation_id);
      setMessages(current => [...current, { role: "assistant", content: result.answer, mode: result.mode, source: result.data_source, ai_used: result.ai_used, ai_status: result.ai_status, ai_model: result.ai_model }]);
      setKnowledge(current => current ? { ...current, version: result.knowledge_version } : current);
    } catch (err) {
      setError(err.message || t.error);
    } finally {
      setBusy(false);
    }
  }

  const styles = useMemo(() => `
    .nova-copilot { display:flex; flex-direction:column; gap:14px; min-height: min(680px, calc(100vh - 190px)); color:var(--text-primary,var(--text,inherit)); }
    .nova-copilot-head { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:16px 18px; border:1px solid var(--border,rgba(130,130,150,.2)); border-radius:13px; background:var(--surface,transparent); }
    .nova-copilot-brand { display:flex; align-items:center; gap:12px; min-width:0; }
    .nova-copilot-logo { width:42px; height:42px; display:grid; place-items:center; border-radius:12px; color:#fff; background:#1e2a38; flex-shrink:0; }
    .nova-copilot h2 { margin:0 0 3px; font-size:16px; }
    .nova-copilot-muted { color:var(--muted,#888); font-size:11px; }
    .nova-copilot-refresh { display:flex; align-items:center; gap:7px; border:1px solid var(--border,rgba(130,130,150,.25)); border-radius:8px; padding:9px 11px; color:var(--text,inherit); background:var(--surface-2,transparent); cursor:pointer; }
    .nova-copilot-chat { display:flex; flex:1; flex-direction:column; gap:12px; min-height:360px; max-height:calc(100vh - 340px); overflow:auto; padding:16px; border:1px solid var(--border,rgba(130,130,150,.2)); border-radius:13px; background:var(--surface,transparent); }
    .nova-copilot-msg { max-width:min(82%,760px); white-space:pre-wrap; line-height:1.7; font-size:13px; padding:11px 14px; border-radius:12px; }
    .nova-copilot-msg.assistant { align-self:flex-start; background:var(--surface-2,rgba(120,120,140,.08)); border:1px solid var(--border,rgba(130,130,150,.16)); }
    .nova-copilot-md { white-space:normal; overflow-wrap:anywhere; }
    .nova-copilot-md p { margin:0 0 9px; }
    .nova-copilot-md p:last-child { margin-bottom:0; }
    .nova-copilot-md h3 { margin:15px 0 7px; font-size:14px; line-height:1.5; font-weight:750; color:var(--text-primary,var(--text,inherit)); }
    .nova-copilot-md h3:first-child { margin-top:0; }
    .nova-copilot-md h4 { margin:11px 0 6px; font-size:13px; font-weight:700; }
    .nova-copilot-md ul,.nova-copilot-md ol { margin:5px 0 11px; padding-inline-start:23px; }
    .nova-copilot-md li { margin:4px 0; padding-inline-start:2px; }
    .nova-copilot-md strong { font-weight:750; }
    .nova-copilot-md blockquote { margin:8px 0; padding-inline-start:10px; border-inline-start:3px solid var(--border, #94a3b8); color:var(--muted,#888); }
    .nova-copilot-md hr { border:0; border-top:1px solid var(--border,rgba(130,130,150,.2)); margin:12px 0; }
    .nova-copilot-table-wrap { max-width:100%; overflow-x:auto; margin:8px 0 12px; }
    .nova-copilot-md table { width:100%; border-collapse:collapse; font-size:12px; }
    .nova-copilot-md th,.nova-copilot-md td { padding:7px 9px; border:1px solid var(--border,rgba(130,130,150,.2)); text-align:start; vertical-align:top; }
    .nova-copilot-md th { font-weight:700; background:var(--surface,rgba(120,120,140,.08)); }
    .nova-copilot-msg.user { align-self:flex-end; color:#fff; background:#1e2a38; }
    .nova-copilot-compose { display:flex; align-items:flex-end; gap:9px; padding:10px; border:1px solid var(--border,rgba(130,130,150,.25)); border-radius:12px; background:var(--surface,transparent); }
    .nova-copilot-compose textarea { flex:1; min-height:44px; max-height:130px; resize:vertical; border:0; outline:0; color:var(--text,inherit); background:transparent; font:inherit; font-size:13px; padding:10px; }
    .nova-copilot-send { display:grid; place-items:center; width:42px; height:42px; border:0; border-radius:9px; color:#fff; background:#1e2a38; cursor:pointer; }
    .nova-copilot-send:disabled,.nova-copilot-refresh:disabled { opacity:.5; cursor:wait; }
    .nova-copilot-status { display:flex; align-items:center; gap:7px; font-size:11px; color:var(--muted,#888); }
    .nova-copilot-prompts { display:flex; flex-wrap:wrap; gap:7px; }
    .nova-copilot-prompt { border:1px solid var(--border,rgba(130,130,150,.22)); border-radius:999px; padding:7px 11px; color:var(--text,inherit); background:var(--surface,transparent); font-size:11px; cursor:pointer; }
    .nova-copilot-prompt:hover { border-color:#64748b; background:var(--surface-2,rgba(120,120,140,.08)); }
    .nova-copilot-source { display:block; margin-top:7px; color:var(--muted,#888); font-size:10px; }
    .nova-copilot-error { color:#c34b4b; font-size:12px; }
    @media(max-width:640px) { .nova-copilot-head { align-items:flex-start; } .nova-copilot-refresh span { display:none; } .nova-copilot-msg { max-width:94%; } }
  `, []);

  return <section className="nova-copilot" dir={language === "ar" || language === "fa" || language === "ur" || language === "ps" || language === "he" ? "rtl" : "ltr"}>
    <style>{styles}</style>
    <header className="nova-copilot-head">
      <div className="nova-copilot-brand">
        <div className="nova-copilot-logo"><Bot size={23} /></div>
        <div><h2>{t.title}</h2><div className="nova-copilot-muted">{company.name} · {t.subtitle}</div></div>
      </div>
      {!readOnly && <button className="nova-copilot-refresh" type="button" onClick={refresh} disabled={busy}><RefreshCw size={15}/><span>{t.refresh}</span></button>}
    </header>
    <div className="nova-copilot-status"><ShieldCheck size={14}/>{t.safe}{knowledge ? ` · v${knowledge.version || 1}` : ` · ${t.syncing}`}</div>
    <div className="nova-copilot-prompts">
      {t.prompts.map(prompt => <button key={prompt} type="button" className="nova-copilot-prompt" onClick={() => setDraft(prompt)}>{prompt}</button>)}
    </div>
    <div className="nova-copilot-chat" aria-live="polite">
      {messages.map((item,index) => <div key={index} dir="auto" className={`nova-copilot-msg ${item.role}`}>{item.role === "assistant" ? <div className="nova-copilot-md">{renderCopilotMarkdown(item.content)}</div> : item.content}{item.role === "assistant" && item.mode && <span className="nova-copilot-source">{item.ai_used ? "ASI:One · " + (item.ai_model || "asi1") + " · " + t.ai : item.ai_status === "unavailable" ? "ASI:One unavailable · local fallback" : item.mode === "live_data_read_only" ? t.live : item.mode === "role_restricted" ? t.restricted : t.catalog}</span>}</div>)}
      {busy && <div className="nova-copilot-muted"><Sparkles size={13} style={{display:"inline",verticalAlign:"middle"}}/> {t.syncing}</div>}
    </div>
    {error && <div className="nova-copilot-error">{error}</div>}
    <form className="nova-copilot-compose" onSubmit={send}>
      <textarea dir="auto" value={draft} onChange={e=>setDraft(e.target.value)} placeholder={t.placeholder} maxLength={4000} onKeyDown={e=>{if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();send(e);}}}/>
      <button className="nova-copilot-send" type="submit" disabled={readOnly || busy || !draft.trim()} aria-label={t.send}><Send size={17}/></button>
    </form>
  </section>;
}
