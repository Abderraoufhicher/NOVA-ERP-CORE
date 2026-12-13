"""Role-aware, read-only operational data retrieval for Company Copilot."""
import re
from collections import defaultdict

from sqlalchemy import case, func, select

from app.procurement.models import (
    CompanyMembership,
    ProcurementQuotation,
    ProcurementRFQ,
    ProcurementRFQSupplier,
    ProcurementSupplier,
)


# Batch 7: Copilot inherits the central permission matrix exactly.
# A role sees a module's operational data iff the matrix grants it
# read in that module (GM/board/auditor read; HR/sales do not get
# procurement pricing data, etc.).
from app.permissions import role_has_access as _role_has_access


def _roles_for(module):
    from app.permissions import PERMISSION_MATRIX
    return {
        role for role in PERMISSION_MATRIX
        if _role_has_access(role, module, "read")
    }


# Viewer keeps its legacy denial of procurement/inventory data
# (test_fix_read_roles) despite the matrix read row.
PROCUREMENT_ROLES = _roles_for("procurement") - {"viewer"}
INVENTORY_ROLES = _roles_for("inventory") - {"viewer"}
# Finance aggregates are narrower than matrix finance-read (which
# also covers sales/project/procurement managers for context
# screens): Copilot finance evidence is finance roles only.
FINANCE_ROLES = {
    "company_admin", "finance_manager", "general_manager",
    "board_member", "internal_auditor", "accounts_manager",
    "accounts_clerk",
}
# Salary/payroll detail is narrower than HR/finance read: only the
# payroll roles, and even they never receive individual salaries
# through Copilot (aggregates are not connected either).
PAYROLL_ROLES = {"company_admin", "hr_manager", "accounts_manager"}
# Sales may see purchase-order *status counts* (replenishment
# context) without procurement pricing/supplier data.
PO_STATUS_ROLES = PROCUREMENT_ROLES | {"sales_manager", "sales_user"}


def _contains(text: str, terms: tuple[str, ...]) -> bool:
    return any(term in text for term in terms)


# Deterministic native-language strategy fallback. This is deliberately local:
# it remains available when the external model is unavailable and never fabricates
# company figures. Names, currencies, statuses and measured values stay source-derived.
_STRATEGY_LOCALIZED_FALLBACKS = {
    "es": {
        "title":"Plan estratégico de compras y abastecimiento","intro":"Plan de acción basado en los registros disponibles. Se distinguen los datos registrados, las recomendaciones y la información pendiente.",
        "stats":["Artículos activos","Artículos en el mínimo o por debajo","Proveedores activos","Solicitudes RFQ","Invitaciones a proveedores","Cotizaciones registradas","Órdenes de compra","Recepciones"],
        "diagnosis":"Diagnóstico y prioridades","pillars":"Ejes estratégicos","p":["Gobernanza del gasto y planificación de la demanda: consolidar necesidades mensuales y trimestrales, presupuestos, centros de coste y fechas requeridas; agrupar necesidades similares.",
        "Segmentación de categorías: clasificar por gasto, frecuencia, criticidad operativa y volatilidad; calcular ABC/XYZ solo con históricos fiables.",
        "Abastecimiento estratégico: comparar ofertas equivalentes y válidas cuando el mercado lo permita; homologar alternativas para materiales críticos.",
        "Negociación y coste total: normalizar especificaciones, cantidades, moneda, entrega y pago; comparar el coste total puesto en destino, no solo el precio unitario.",
        "Contratos y proveedores: usar acuerdos flexibles para artículos disponibles y compromisos de servicio, revisión de precios y contingencias para los críticos.",
        "Inventario, calidad y continuidad: calcular reposición y stock de seguridad con consumo y plazos reales; exigir especificaciones, certificados e inspección."],
        "rules":"Reglas prácticas de decisión","r":["Artículo estándar: competencia periódica, especificación uniforme y consolidación de volúmenes.",
        "Artículo crítico o de fuente única: alternativa homologada, contingencia documentada y stock de seguridad justificado.",
        "Mercado volátil o compra urgente: validez corta de ofertas, justificación documentada y revisión posterior."],
        "roadmap":"Hoja de ruta de 30 / 60 / 90 días","road":["Días 1–30: depurar datos maestros, validar existencias, identificar materiales críticos y aclarar responsables y aprobaciones.",
        "Días 31–60: analizar gasto y precios comparables, medir respuesta de proveedores, homologar alternativas y normalizar RFQ y contratos.",
        "Días 61–90: aplicar estrategias por categoría, fijar parámetros de reposición basados en datos y revisar mensualmente resultados y riesgos."],
        "kpis":"Indicadores clave de rendimiento","k":["Ahorro realizado frente a una base documentada, separado de las variaciones del mercado.",
        "Entrega completa y puntual (OTIF), plazo real de suministro y su variabilidad.",
        "Roturas de stock, rotación, cobertura y valor de inventario obsoleto o inmovilizado.",
        "Gasto competitivo y bajo contrato, ofertas válidas por concurso y ciclo de solicitud a pedido."],
        "gaps":"Datos necesarios para decisiones cuantificadas","g":["Consumo fechado por artículo y movimientos de inventario.",
        "Plazos reales, fechas prometidas y recibidas, retrasos y rechazos.",
        "Líneas de pedidos, facturas, transporte, costes adicionales, descuentos y monedas.",
        "Incidencias de calidad, contratos, presupuestos y previsiones de proyectos."],
        "safety":"Límite operativo: análisis de solo lectura. No se crean RFQ ni órdenes, no se envían mensajes y no se modifican registros.",
        "source":"Fuentes: registros de inventario, proveedores, RFQ, cotizaciones, órdenes de compra y recepciones de esta empresa."
    },
    "zh": {
        "title":"采购与供应管理战略计划","intro":"本行动计划依据当前可读取的公司记录。明确区分已记录事实、专业建议和仍需补充的数据。",
        "stats":["活跃库存物料","达到或低于最低库存的物料","活跃供应商","RFQ询价请求","供应商邀请","已登记报价","采购订单","收货记录"],
        "diagnosis":"现状诊断与优先事项","pillars":"战略工作支柱","p":["支出治理与需求计划：汇总月度和季度需求、预算、成本中心及需求日期，合并相似需求。",
        "品类细分：按支出、需求频率、运营关键性和市场波动分类；只有具备可靠历史数据时才计算ABC/XYZ。",
        "战略寻源：市场条件允许时比较规格一致且有效的报价；为关键物料认证替代供应来源。",
        "谈判与总成本：统一规格、数量、币种、交付和付款条件；比较到岸总成本，而不只是单价。",
        "合同与供应商管理：常规物料保持灵活；关键物料明确服务水平、价格复核、交付承诺和应急安排。",
        "库存、质量与连续性：依据真实消耗和交期设定补货点及安全库存；明确技术规格、证书和检验要求。"],
        "rules":"实用决策规则","r":["标准物料：定期竞争性询价、统一规格并整合采购量。",
        "关键或单一来源物料：认证替代来源、记录应急方案并合理设置安全库存。",
        "价格波动或紧急采购：缩短报价有效期、记录紧急原因并进行事后复核。"],
        "roadmap":"30 / 60 / 90天实施路线图","road":["第1–30天：清理物料和供应商主数据，核实库存，识别关键物料并明确审批责任。",
        "第31–60天：分析支出和可比历史价格，衡量供应商响应，认证替代来源并统一RFQ及合同模板。",
        "第61–90天：实施品类策略，依据数据设定补货参数，并按月审查绩效与风险。"],
        "kpis":"关键绩效指标","k":["相对于有记录基准的实际节约，并将谈判节约与市场价格变化分开。",
        "准时足量交付率（OTIF）、实际交期及其波动。",
        "缺货率、库存周转、库存覆盖天数及呆滞库存价值。",
        "竞争性采购和合同覆盖率、每次竞价的有效报价数、请购至订单周期。"],
        "gaps":"量化决策所需数据","g":["按物料记录的带日期消耗及库存流水。",
        "实际交期、承诺与收货日期、延误和拒收数量。",
        "订单明细、发票、运费及其他到岸成本、折扣和币种。",
        "供应商质量事件、合同条款、预算和项目预测。"],
        "safety":"执行边界：仅提供只读分析。不会创建RFQ或采购订单、发送消息或更改公司记录。",
        "source":"数据来源：本公司的库存、供应商、RFQ、报价、采购订单和收货记录。"
    },
    "hi": {
        "title":"खरीद और आपूर्ति प्रबंधन की रणनीतिक योजना","intro":"यह कार्ययोजना उपलब्ध कंपनी रिकॉर्ड पर आधारित है। दर्ज तथ्यों, पेशेवर सुझावों और लंबित जानकारी को अलग रखा गया है।",
        "stats":["सक्रिय इन्वेंटरी आइटम","न्यूनतम स्टॉक पर या उससे नीचे के आइटम","सक्रिय आपूर्तिकर्ता","RFQ अनुरोध","आपूर्तिकर्ता आमंत्रण","दर्ज कोटेशन","खरीद आदेश","प्राप्ति रिकॉर्ड"],
        "diagnosis":"स्थिति का आकलन और प्राथमिकताएँ","pillars":"रणनीति के प्रमुख स्तंभ","p":["खर्च नियंत्रण और मांग योजना: मासिक/त्रैमासिक जरूरतें, बजट, लागत केंद्र और आवश्यक तिथियाँ जोड़ें; समान मांग को समेकित करें।",
        "श्रेणी विभाजन: खर्च, मांग की आवृत्ति, परिचालन महत्त्व और बाजार अस्थिरता के आधार पर वर्गीकृत करें; ABC/XYZ केवल विश्वसनीय इतिहास से निकालें।",
        "रणनीतिक सोर्सिंग: बाजार अनुमति दे तो समान विनिर्देश वाले वैध प्रस्तावों की तुलना करें और महत्वपूर्ण सामग्री के वैकल्पिक स्रोत योग्य बनाएं।",
        "वार्ता और कुल लागत: विनिर्देश, मात्रा, मुद्रा, डिलीवरी और भुगतान शर्तें समान करें; केवल यूनिट मूल्य नहीं, कुल landed cost तुलना करें।",
        "अनुबंध और आपूर्तिकर्ता: सामान्य सामग्री के लिए लचीलापन रखें; महत्वपूर्ण सामग्री के लिए सेवा स्तर, मूल्य समीक्षा और आपात व्यवस्था तय करें।",
        "इन्वेंटरी, गुणवत्ता और निरंतरता: वास्तविक खपत और लीड टाइम से रीऑर्डर तथा सेफ्टी स्टॉक तय करें; विनिर्देश, प्रमाणपत्र और निरीक्षण सुनिश्चित करें।"],
        "rules":"व्यावहारिक निर्णय नियम","r":["मानक सामग्री: नियमित प्रतिस्पर्धी निविदा, समान विनिर्देश और मात्रा का समेकन।",
        "महत्वपूर्ण या एकल-स्रोत सामग्री: योग्य वैकल्पिक स्रोत, दर्ज आकस्मिक योजना और उचित सुरक्षा स्टॉक।",
        "अस्थिर बाजार या आपात खरीद: कम वैधता वाले कोटेशन, दर्ज औचित्य और खरीद के बाद समीक्षा।"],
        "roadmap":"30 / 60 / 90-दिन कार्ययोजना","road":["दिन 1–30: मास्टर डेटा साफ करें, स्टॉक सत्यापित करें, महत्वपूर्ण सामग्री पहचानें और अनुमोदन जिम्मेदारियाँ स्पष्ट करें।",
        "दिन 31–60: खर्च और तुलनीय ऐतिहासिक कीमतों का विश्लेषण करें, आपूर्तिकर्ता प्रतिक्रिया मापें और वैकल्पिक स्रोत योग्य बनाएं।",
        "दिन 61–90: श्रेणी रणनीतियाँ लागू करें, डेटा-आधारित रीऑर्डर पैरामीटर तय करें और मासिक प्रदर्शन/जोखिम समीक्षा शुरू करें।"],
        "kpis":"मुख्य प्रदर्शन संकेतक","k":["दस्तावेजीकृत आधार के मुकाबले वास्तविक बचत; बाजार बदलाव से अलग।",
        "समय पर और पूर्ण डिलीवरी (OTIF), वास्तविक लीड टाइम और उसका उतार-चढ़ाव।",
        "स्टॉक-आउट दर, इन्वेंटरी टर्नओवर, कवरेज और निष्क्रिय स्टॉक का मूल्य।",
        "प्रतिस्पर्धी तथा अनुबंधित खर्च का हिस्सा, वैध बोलियों की संख्या और requisition-to-PO समय।"],
        "gaps":"मात्रात्मक निर्णयों के लिए आवश्यक डेटा","g":["प्रत्येक आइटम की तारीख सहित खपत और स्टॉक मूवमेंट।",
        "वास्तविक लीड टाइम, वादा और प्राप्ति तिथियाँ, देरी और अस्वीकृत मात्रा।",
        "PO लाइनें, इनवॉइस, मालभाड़ा, अतिरिक्त लागत, छूट और मुद्राएँ।",
        "आपूर्तिकर्ता गुणवत्ता घटनाएँ, अनुबंध शर्तें, बजट और परियोजना पूर्वानुमान।"],
        "safety":"कार्यान्वयन सीमा: केवल-पठन विश्लेषण। कोई RFQ/PO नहीं बनाया जाएगा, संदेश नहीं भेजे जाएंगे और रिकॉर्ड नहीं बदले जाएंगे।",
        "source":"स्रोत: इस कंपनी के इन्वेंटरी, आपूर्तिकर्ता, RFQ, कोटेशन, खरीद आदेश और प्राप्ति रिकॉर्ड।"
    },
    "pt": {
        "title":"Plano estratégico de compras e gestão de abastecimento","intro":"Plano de ação baseado nos registros disponíveis da empresa. Fatos registrados, recomendações e dados pendentes são apresentados separadamente.",
        "stats":["Itens ativos em estoque","Itens no mínimo ou abaixo","Fornecedores ativos","Solicitações RFQ","Convites a fornecedores","Cotações registradas","Pedidos de compra","Registros de recebimento"],
        "diagnosis":"Diagnóstico e prioridades","pillars":"Pilares estratégicos","p":["Governança de gastos e planejamento da demanda: consolidar necessidades mensais e trimestrais, orçamento, centro de custo e data requerida.",
        "Segmentação de categorias: classificar por gasto, frequência, criticidade operacional e volatilidade; calcular ABC/XYZ somente com histórico confiável.",
        "Sourcing estratégico: comparar propostas válidas e equivalentes quando o mercado permitir; qualificar fontes alternativas para materiais críticos.",
        "Negociação e custo total: padronizar especificação, quantidade, moeda, entrega e pagamento; comparar o custo total posto, não apenas o preço unitário.",
        "Contratos e fornecedores: manter flexibilidade para itens comuns; definir níveis de serviço, revisão de preços e contingências para itens críticos.",
        "Estoque, qualidade e continuidade: definir reposição e estoque de segurança com consumo e prazos reais; exigir especificações, certificados e inspeção."],
        "rules":"Regras práticas de decisão","r":["Item padrão: concorrência periódica, especificação uniforme e consolidação de volumes.",
        "Item crítico ou fonte única: alternativa qualificada, contingência documentada e estoque de segurança justificado.",
        "Mercado volátil ou compra urgente: validade curta da cotação, justificativa registrada e revisão posterior."],
        "roadmap":"Roteiro de execução — 30 / 60 / 90 dias","road":["Dias 1–30: limpar cadastros, validar saldos, identificar materiais críticos e esclarecer responsáveis e aprovações.",
        "Dias 31–60: analisar gastos e preços históricos comparáveis, medir respostas dos fornecedores e qualificar alternativas.",
        "Dias 61–90: aplicar estratégias por categoria, definir parâmetros de reposição baseados em dados e revisar resultados mensalmente."],
        "kpis":"Indicadores-chave de desempenho","k":["Economia realizada contra uma base documentada, separada das variações de mercado.",
        "Entrega completa e no prazo (OTIF), prazo real de fornecimento e variabilidade.",
        "Ruptura, giro, cobertura e valor de estoque obsoleto ou parado.",
        "Cobertura de concorrência e contratos, propostas válidas por disputa e ciclo da requisição ao pedido."],
        "gaps":"Dados necessários para decisões quantificadas","g":["Consumo datado por item e movimentações de estoque.",
        "Prazos reais, datas prometidas e recebidas, atrasos e rejeições.",
        "Itens de pedidos, faturas, frete, custos adicionais, descontos e moedas.",
        "Ocorrências de qualidade, contratos, orçamentos e previsões de projetos."],
        "safety":"Limite operacional: análise somente para leitura. Nenhum RFQ ou pedido será criado, nenhuma mensagem será enviada e nenhum registro será alterado.",
        "source":"Fontes: registros de estoque, fornecedores, RFQs, cotações, pedidos de compra e recebimentos desta empresa."
    },
    "ru": {
        "title":"Стратегический план закупок и управления поставками","intro":"План действий основан на доступных записях компании. Зарегистрированные факты, рекомендации и недостающие данные разделены.",
        "stats":["Активные складские позиции","Позиции на минимуме или ниже","Активные поставщики","Запросы RFQ","Приглашения поставщикам","Зарегистрированные предложения","Заказы на закупку","Записи о приемке"],
        "diagnosis":"Диагностика и приоритеты","pillars":"Основные направления стратегии","p":["Управление расходами и планирование спроса: объединять месячные и квартальные потребности, бюджеты, центры затрат и требуемые даты.",
        "Сегментация категорий: классифицировать по расходам, частоте спроса, критичности и волатильности; ABC/XYZ рассчитывать только по надежной истории.",
        "Стратегический поиск поставщиков: сравнивать сопоставимые действующие предложения и квалифицировать альтернативы для критичных материалов.",
        "Переговоры и полная стоимость: унифицировать спецификацию, количество, валюту, доставку и оплату; сравнивать полную стоимость с доставкой, а не только цену за единицу.",
        "Контракты и поставщики: сохранять гибкость для стандартных позиций; для критичных закреплять уровень сервиса, пересмотр цен и резервные меры.",
        "Запасы, качество и непрерывность: рассчитывать пополнение и страховой запас по фактическому спросу и срокам; закреплять спецификации, сертификаты и инспекции."],
        "rules":"Практические правила принятия решений","r":["Стандартная позиция: регулярная конкуренция, единая спецификация и консолидация объемов.",
        "Критичная позиция или единственный источник: квалифицированная альтернатива, документированный план действий и обоснованный страховой запас.",
        "Волатильный рынок или срочная закупка: короткий срок действия предложения, документированное обоснование и последующий анализ."],
        "roadmap":"План на 30 / 60 / 90 дней","road":["Дни 1–30: очистить справочники, проверить остатки, определить критичные материалы и уточнить ответственность и согласования.",
        "Дни 31–60: проанализировать расходы и сопоставимые исторические цены, измерить отклик поставщиков и квалифицировать альтернативы.",
        "Дни 61–90: внедрить стратегии по категориям, установить параметры пополнения на основе данных и проводить ежемесячный обзор."],
        "kpis":"Ключевые показатели эффективности","k":["Фактическая экономия относительно документированной базы отдельно от рыночных изменений.",
        "Поставка вовремя и в полном объеме (OTIF), фактический срок поставки и его изменчивость.",
        "Дефицит, оборачиваемость, покрытие запасом и стоимость неликвидных запасов.",
        "Доля конкурентных и контрактных закупок, действующие предложения на конкурс и цикл от заявки до заказа."],
        "gaps":"Данные, необходимые для количественных решений","g":["История потребления по датам и движения запасов по каждой позиции.",
        "Фактические сроки, обещанные и полученные даты, задержки и отклоненные количества.",
        "Строки заказов, счета, перевозка, дополнительные расходы, скидки и валюты.",
        "Случаи качества, условия контрактов, бюджеты и прогнозы проектов."],
        "safety":"Граница исполнения: только анализ для чтения. RFQ и заказы не создаются, сообщения не отправляются, записи не изменяются.",
        "source":"Источники: складские остатки, реестр поставщиков, RFQ, предложения, заказы и приемки этой компании."
    },
    "de": {
        "title":"Strategieplan für Einkauf und Lieferantenmanagement","intro":"Dieser Maßnahmenplan basiert auf den verfügbaren Unternehmensdaten. Erfasste Fakten, Empfehlungen und fehlende Informationen werden getrennt dargestellt.",
        "stats":["Aktive Lagerartikel","Artikel auf oder unter Mindestbestand","Aktive Lieferanten","RFQ-Anfragen","Lieferanteneinladungen","Erfasste Angebote","Bestellungen","Wareneingänge"],
        "diagnosis":"Lagebild und Prioritäten","pillars":"Strategische Handlungsfelder","p":["Ausgabensteuerung und Bedarfsplanung: monatliche und quartalsweise Bedarfe, Budgets, Kostenstellen und Bedarfstermine bündeln.",
        "Warengruppen segmentieren: nach Ausgaben, Bedarfshäufigkeit, betrieblicher Kritikalität und Marktvolatilität klassifizieren; ABC/XYZ nur mit belastbaren Historien berechnen.",
        "Strategische Beschaffung: vergleichbare gültige Angebote einholen und Alternativquellen für kritische Materialien qualifizieren.",
        "Verhandlung und Gesamtkosten: Spezifikation, Menge, Währung, Lieferung und Zahlung vereinheitlichen; Gesamtkosten frei Bestimmungsort statt nur Stückpreis vergleichen.",
        "Verträge und Lieferanten: Flexibilität für Standardartikel, klare Servicelevel, Preisprüfungen und Notfallregelungen für kritische Artikel.",
        "Bestand, Qualität und Kontinuität: Meldebestand und Sicherheitsbestand aus echtem Verbrauch und Lieferzeit ableiten; Spezifikationen, Zertifikate und Prüfungen festlegen."],
        "rules":"Praktische Entscheidungsregeln","r":["Standardartikel: regelmäßiger Wettbewerb, einheitliche Spezifikation und Bündelung der Mengen.",
        "Kritischer Artikel oder Einzelquelle: qualifizierte Alternative, dokumentierter Notfallplan und begründeter Sicherheitsbestand.",
        "Volatiler Markt oder Eilbedarf: kurze Angebotsgültigkeit, dokumentierte Begründung und nachträgliche Prüfung."],
        "roadmap":"Umsetzungsplan — 30 / 60 / 90 Tage","road":["Tag 1–30: Stammdaten bereinigen, Bestände prüfen, kritische Materialien bestimmen und Verantwortlichkeiten sowie Freigaben klären.",
        "Tag 31–60: Ausgaben und vergleichbare historische Preise analysieren, Lieferantenreaktion messen und Alternativen qualifizieren.",
        "Tag 61–90: Warengruppenstrategien umsetzen, datenbasierte Bestellparameter festlegen und monatliche Leistungs- und Risikoprüfungen starten."],
        "kpis":"Wichtige Leistungskennzahlen","k":["Realisierte Einsparungen gegenüber einer dokumentierten Basis, getrennt von Marktpreisänderungen.",
        "Termingerechte und vollständige Lieferung (OTIF), tatsächliche Lieferzeit und Schwankung.",
        "Fehlbestandsquote, Lagerumschlag, Reichweite und Wert veralteter oder langsamdrehender Bestände.",
        "Anteil wettbewerblicher und vertraglich gebundener Ausgaben, gültige Angebote je Wettbewerb und Bestellzyklus."],
        "gaps":"Daten für belastbare quantitative Entscheidungen","g":["Datierter Verbrauch je Artikel und Lagerbewegungen.",
        "Tatsächliche Lieferzeiten, zugesagte und erhaltene Termine, Verzögerungen und Ablehnungen.",
        "Bestellpositionen, Rechnungen, Fracht, Zusatzkosten, Rabatte und Währungen.",
        "Qualitätsvorfälle, Vertragsbedingungen, Budgets und Projektprognosen."],
        "safety":"Ausführungsgrenze: reine Leseanalyse. Es werden keine RFQs oder Bestellungen erstellt, keine Nachrichten versendet und keine Unternehmensdaten geändert.",
        "source":"Quellen: Lager-, Lieferanten-, RFQ-, Angebots-, Bestell- und Wareneingangsregister dieses Unternehmens."
    },
    "ja": {
        "title":"調達・サプライヤー管理戦略計画","intro":"本計画は現在参照できる会社記録に基づきます。記録済みの事実、専門的な提案、不足データを明確に区別します。",
        "stats":["有効な在庫品目","最低在庫数以下の品目","有効な仕入先","RFQ依頼","仕入先への招待","登録済み見積","発注書","入庫記録"],
        "diagnosis":"現状診断と優先事項","pillars":"戦略の主要領域","p":["支出管理と需要計画：月次・四半期需要、予算、コストセンター、必要日を集約し、類似需要をまとめます。",
        "カテゴリ分類：支出、需要頻度、業務上の重要度、市場変動で分類し、信頼できる履歴がある場合のみABC/XYZを算出します。",
        "戦略的調達：市場が許す場合、条件を揃えた有効な見積を比較し、重要資材の代替供給元を認定します。",
        "交渉と総コスト：仕様、数量、通貨、納入、支払条件を統一し、単価だけでなく納入総コストを比較します。",
        "契約と仕入先管理：一般品は柔軟性を保ち、重要品はサービス水準、価格見直し、緊急時対応を明確にします。",
        "在庫・品質・事業継続：実際の消費と納期から発注点と安全在庫を設定し、仕様、証明書、検査を定めます。"],
        "rules":"実務的な判断ルール","r":["標準品：定期的な競争見積、仕様統一、数量集約。",
        "重要品または単一供給元：認定済み代替先、文書化した緊急計画、根拠ある安全在庫。",
        "価格変動が大きい市場または緊急購入：見積有効期間を短縮し、理由を記録して事後検証。"],
        "roadmap":"30・60・90日実行計画","road":["1～30日：マスターデータを整理し、在庫を確認し、重要資材と承認責任を明確化します。",
        "31～60日：支出と比較可能な過去価格を分析し、仕入先の応答を測定し、代替先を認定します。",
        "61～90日：カテゴリ戦略を実施し、データに基づく発注条件を設定して月次レビューを開始します。"],
        "kpis":"主要業績指標","k":["文書化された基準に対する実現削減額。市場価格変動とは分離します。",
        "納期・数量遵守率（OTIF）、実際の調達期間とその変動。",
        "欠品率、在庫回転率、在庫カバー日数、滞留在庫額。",
        "競争調達率・契約対象支出率、競争案件ごとの有効見積数、申請から発注までの時間。"],
        "gaps":"定量的判断に必要なデータ","g":["品目別の日付付き消費履歴と在庫移動。",
        "実際の納期、約束日と受領日、遅延および不合格数量。",
        "発注明細、請求書、運賃、追加費用、値引き、通貨。",
        "品質問題、契約条件、予算、プロジェクト予測。"],
        "safety":"実行範囲：読み取り専用の分析です。RFQや発注書の作成、メッセージ送信、会社記録の変更は行いません。",
        "source":"情報源：当該会社の在庫、仕入先、RFQ、見積、発注、入庫記録。"
    },
    "ko": {
        "title":"구매 및 공급망 관리 전략 계획","intro":"이 실행 계획은 현재 확인 가능한 회사 기록을 기반으로 합니다. 기록된 사실, 전문 권고사항 및 추가로 필요한 데이터를 구분합니다.",
        "stats":["활성 재고 품목","최소 재고 수준 이하 품목","활성 공급업체","RFQ 요청","공급업체 초대","등록된 견적","구매 주문","입고 기록"],
        "diagnosis":"현황 진단 및 우선순위","pillars":"전략 실행 축","p":["지출 관리와 수요 계획: 월별·분기별 수요, 예산, 비용 센터 및 필요 일자를 통합하고 유사 수요를 묶습니다.",
        "카테고리 세분화: 지출, 수요 빈도, 운영 중요도 및 시장 변동성으로 분류하고 신뢰할 수 있는 이력이 있을 때만 ABC/XYZ를 계산합니다.",
        "전략적 소싱: 시장 여건이 허용하면 동등한 유효 견적을 비교하고 핵심 자재의 대체 공급처를 승인합니다.",
        "협상과 총비용: 사양, 수량, 통화, 납품 및 결제 조건을 표준화하고 단가뿐 아니라 도착 총비용을 비교합니다.",
        "계약 및 공급업체 관리: 일반 품목은 유연하게 운영하고 핵심 품목은 서비스 수준, 가격 검토 및 비상 대응을 명확히 합니다.",
        "재고·품질·연속성: 실제 소비량과 납기를 기준으로 재주문점과 안전재고를 정하고 사양, 인증서 및 검사를 요구합니다."],
        "rules":"실무 의사결정 규칙","r":["표준 품목: 정기 경쟁 견적, 표준 사양 및 물량 통합.",
        "핵심 또는 단일 공급원 품목: 검증된 대체 공급처, 문서화된 비상 계획 및 근거 있는 안전재고.",
        "변동성이 큰 시장 또는 긴급 구매: 짧은 견적 유효기간, 사유 기록 및 사후 검토."],
        "roadmap":"30 / 60 / 90일 실행 로드맵","road":["1~30일: 기준정보 정리, 재고 검증, 핵심 자재 식별 및 승인 책임 명확화.",
        "31~60일: 지출과 비교 가능한 과거 가격 분석, 공급업체 응답 측정 및 대체 공급처 검증.",
        "61~90일: 카테고리 전략 적용, 데이터 기반 재주문 기준 설정 및 월간 성과·위험 검토."],
        "kpis":"핵심 성과 지표","k":["문서화된 기준 대비 실현 절감액을 시장 가격 변동과 분리해 측정.",
        "정시·완전 납품률(OTIF), 실제 조달 기간 및 변동성.",
        "재고 부족률, 재고 회전율, 재고 커버리지 및 장기 재고 가치.",
        "경쟁 구매 및 계약 지출 비중, 경쟁 건당 유효 견적 수, 요청부터 발주까지의 기간."],
        "gaps":"정량적 의사결정에 필요한 데이터","g":["품목별 날짜가 기록된 소비 및 재고 이동 이력.",
        "실제 납기, 약속일과 입고일, 지연 및 거부 수량.",
        "발주 품목, 송장, 운송비, 추가 비용, 할인 및 통화.",
        "공급업체 품질 이슈, 계약 조건, 예산 및 프로젝트 전망."],
        "safety":"실행 한계: 읽기 전용 분석입니다. RFQ/구매 주문을 생성하거나 메시지를 보내거나 회사 기록을 변경하지 않습니다.",
        "source":"출처: 해당 회사의 재고, 공급업체, RFQ, 견적, 구매 주문 및 입고 기록."
    },
    "it": {
        "title":"Piano strategico degli acquisti e della gestione delle forniture","intro":"Piano operativo basato sui registri aziendali disponibili. Distingue i fatti registrati, le raccomandazioni e i dati ancora necessari.",
        "stats":["Articoli attivi a magazzino","Articoli al minimo o sotto il minimo","Fornitori attivi","Richieste RFQ","Inviti ai fornitori","Offerte registrate","Ordini di acquisto","Registrazioni di ricezione"],
        "diagnosis":"Diagnosi e priorità","pillars":"Pilasti strategici","p":["Governance della spesa e pianificazione della domanda: consolidare fabbisogni mensili e trimestrali, budget, centri di costo e date richieste.",
        "Segmentazione delle categorie: classificare per spesa, frequenza, criticità operativa e volatilità; calcolare ABC/XYZ solo con storico affidabile.",
        "Sourcing strategico: confrontare offerte valide e omogenee quando il mercato lo consente; qualificare fonti alternative per i materiali critici.",
        "Negoziazione e costo totale: uniformare specifiche, quantità, valuta, consegna e pagamento; confrontare il costo totale reso, non solo il prezzo unitario.",
        "Contratti e fornitori: mantenere flessibilità per gli articoli comuni e definire livelli di servizio, revisioni prezzo e contingenze per quelli critici.",
        "Scorte, qualità e continuità: calcolare riordino e scorta di sicurezza con consumi e tempi reali; definire specifiche, certificati e ispezioni."],
        "rules":"Regole pratiche decisionali","r":["Articolo standard: concorrenza periodica, specifiche uniformi e consolidamento dei volumi.",
        "Articolo critico o fonte unica: alternativa qualificata, piano di emergenza documentato e scorta di sicurezza motivata.",
        "Mercato volatile o acquisto urgente: validità breve dell'offerta, motivazione registrata e verifica successiva."],
        "roadmap":"Piano di attuazione — 30 / 60 / 90 giorni","road":["Giorni 1–30: pulire i dati anagrafici, verificare le scorte, identificare i materiali critici e chiarire responsabilità e approvazioni.",
        "Giorni 31–60: analizzare spesa e prezzi storici comparabili, misurare le risposte dei fornitori e qualificare alternative.",
        "Giorni 61–90: applicare strategie per categoria, impostare parametri di riordino basati sui dati e avviare revisioni mensili."],
        "kpis":"Indicatori chiave di prestazione","k":["Risparmio realizzato rispetto a una base documentata, separato dalle variazioni di mercato.",
        "Consegna puntuale e completa (OTIF), tempi effettivi di fornitura e variabilità.",
        "Tasso di rottura stock, rotazione, copertura e valore delle scorte obsolete o lente.",
        "Quota di spesa competitiva e contrattualizzata, offerte valide per gara e ciclo richiesta-ordine."],
        "gaps":"Dati necessari per decisioni quantificate","g":["Consumi datati per articolo e movimenti di magazzino.",
        "Tempi reali, date promesse e ricevute, ritardi e quantità respinte.",
        "Righe d'ordine, fatture, trasporto, costi aggiuntivi, sconti e valute.",
        "Problemi qualità, condizioni contrattuali, budget e previsioni di progetto."],
        "safety":"Limite operativo: analisi in sola lettura. Non vengono creati RFQ o ordini, inviati messaggi o modificati registri aziendali.",
        "source":"Fonti: registri di magazzino, fornitori, RFQ, offerte, ordini di acquisto e ricezioni dell'azienda."
    },
    "tr": {
        "title":"Satın alma ve tedarik yönetimi stratejik planı","intro":"Bu eylem planı mevcut şirket kayıtlarına dayanır. Kayıtlı gerçekler, profesyonel öneriler ve eksik veriler birbirinden ayrılır.",
        "stats":["Aktif stok kalemleri","Minimum seviyede veya altındaki kalemler","Aktif tedarikçiler","RFQ talepleri","Tedarikçi davetleri","Kaydedilen teklifler","Satın alma siparişleri","Mal kabul kayıtları"],
        "diagnosis":"Durum analizi ve öncelikler","pillars":"Stratejik çalışma alanları","p":["Harcama yönetimi ve talep planlama: aylık ve üç aylık ihtiyaçları, bütçeleri, maliyet merkezlerini ve ihtiyaç tarihlerini birleştirin.",
        "Kategori segmentasyonu: harcama, talep sıklığı, operasyonel kritiklik ve piyasa oynaklığına göre sınıflandırın; ABC/XYZ'yi yalnızca güvenilir geçmiş verilerle hesaplayın.",
        "Stratejik tedarik: piyasa elverdiğinde karşılaştırılabilir geçerli teklifleri değerlendirin ve kritik malzemeler için alternatif kaynakları onaylayın.",
        "Pazarlık ve toplam maliyet: teknik şartname, miktar, para birimi, teslimat ve ödeme koşullarını eşitleyin; yalnızca birim fiyatı değil teslim edilmiş toplam maliyeti karşılaştırın.",
        "Sözleşmeler ve tedarikçiler: standart kalemlerde esnekliği, kritik kalemlerde hizmet seviyelerini, fiyat gözden geçirmelerini ve acil durum planlarını koruyun.",
        "Stok, kalite ve süreklilik: gerçek tüketim ve teslim süresine göre yeniden sipariş ve emniyet stoğu belirleyin; şartname, sertifika ve muayene isteyin."],
        "rules":"Uygulamalı karar kuralları","r":["Standart kalem: düzenli rekabet, standart şartname ve hacim birleştirme.",
        "Kritik veya tek kaynaklı kalem: onaylı alternatif, belgelenmiş acil durum planı ve gerekçeli emniyet stoğu.",
        "Oynak piyasa veya acil alım: kısa teklif geçerliliği, belgeli gerekçe ve satın alma sonrası inceleme."],
        "roadmap":"30 / 60 / 90 günlük uygulama yol haritası","road":["1–30. günler: ana verileri temizleyin, stokları doğrulayın, kritik malzemeleri belirleyin ve onay sorumluluklarını netleştirin.",
        "31–60. günler: harcamaları ve karşılaştırılabilir geçmiş fiyatları analiz edin, tedarikçi yanıtlarını ölçün ve alternatifleri onaylayın.",
        "61–90. günler: kategori stratejilerini uygulayın, veriye dayalı yeniden sipariş parametreleri belirleyin ve aylık incelemeler başlatın."],
        "kpis":"Temel performans göstergeleri","k":["Belgelenmiş baz değere göre gerçekleşen tasarruf; piyasa değişimlerinden ayrı ölçülür.",
        "Zamanında ve eksiksiz teslimat (OTIF), gerçek tedarik süresi ve değişkenliği.",
        "Stok tükenme oranı, stok devir hızı, stok kapsamı ve atıl stok değeri.",
        "Rekabetçi ve sözleşmeli harcama oranı, ihale başına geçerli teklif ve talep-sipariş çevrim süresi."],
        "gaps":"Sayısal kararlar için gereken veriler","g":["Kalem bazında tarihli tüketim ve stok hareketleri.",
        "Gerçek teslim süreleri, taahhüt ve teslim tarihleri, gecikmeler ve reddedilen miktarlar.",
        "Sipariş kalemleri, faturalar, navlun, ek maliyetler, indirimler ve para birimleri.",
        "Tedarikçi kalite olayları, sözleşme koşulları, bütçeler ve proje tahminleri."],
        "safety":"Uygulama sınırı: salt okunur analiz. RFQ veya sipariş oluşturulmaz, mesaj gönderilmez ve şirket kayıtları değiştirilmez.",
        "source":"Kaynaklar: bu şirketin stok, tedarikçi, RFQ, teklif, satın alma siparişi ve mal kabul kayıtları."
    },
    "id": {
        "title":"Rencana strategis pengadaan dan manajemen pasokan","intro":"Rencana tindakan ini didasarkan pada catatan perusahaan yang tersedia. Fakta tercatat, rekomendasi profesional, dan data yang masih diperlukan dipisahkan.",
        "stats":["Item inventaris aktif","Item pada atau di bawah stok minimum","Pemasok aktif","Permintaan RFQ","Undangan pemasok","Penawaran tercatat","Pesanan pembelian","Catatan penerimaan"],
        "diagnosis":"Diagnosis dan prioritas","pillars":"Pilar strategi","p":["Tata kelola belanja dan perencanaan kebutuhan: gabungkan kebutuhan bulanan dan triwulanan, anggaran, pusat biaya, dan tanggal kebutuhan.",
        "Segmentasi kategori: kelompokkan berdasarkan belanja, frekuensi permintaan, kekritisan operasi, dan volatilitas; hitung ABC/XYZ hanya dengan riwayat yang andal.",
        "Sourcing strategis: bandingkan penawaran valid yang setara jika pasar memungkinkan; kualifikasi sumber alternatif untuk material kritis.",
        "Negosiasi dan biaya total: samakan spesifikasi, jumlah, mata uang, pengiriman, dan pembayaran; bandingkan total biaya sampai tujuan, bukan hanya harga satuan.",
        "Kontrak dan pemasok: pertahankan fleksibilitas untuk barang umum; tetapkan tingkat layanan, tinjauan harga, dan rencana darurat untuk barang kritis.",
        "Persediaan, mutu, dan kesinambungan: tetapkan pemesanan ulang dan stok pengaman dari konsumsi serta waktu pasok aktual; tetapkan spesifikasi, sertifikat, dan inspeksi."],
        "rules":"Aturan keputusan praktis","r":["Barang standar: persaingan berkala, spesifikasi seragam, dan konsolidasi volume.",
        "Barang kritis atau sumber tunggal: alternatif yang memenuhi syarat, rencana kontingensi terdokumentasi, dan stok pengaman yang beralasan.",
        "Pasar bergejolak atau pembelian mendesak: masa berlaku penawaran singkat, alasan terdokumentasi, dan tinjauan setelah pembelian."],
        "roadmap":"Peta jalan pelaksanaan 30 / 60 / 90 hari","road":["Hari 1–30: bersihkan data induk, validasi stok, identifikasi material kritis, dan perjelas tanggung jawab serta persetujuan.",
        "Hari 31–60: analisis belanja dan harga historis yang sebanding, ukur respons pemasok, dan kualifikasi sumber alternatif.",
        "Hari 61–90: terapkan strategi kategori, tetapkan parameter pemesanan ulang berbasis data, dan mulai tinjauan bulanan."],
        "kpis":"Indikator kinerja utama","k":["Penghematan terealisasi dibandingkan dasar yang terdokumentasi, terpisah dari perubahan pasar.",
        "Pengiriman tepat waktu dan lengkap (OTIF), waktu pasok aktual, dan variasinya.",
        "Tingkat kehabisan stok, perputaran persediaan, cakupan stok, dan nilai stok usang/lambat.",
        "Cakupan belanja kompetitif dan kontrak, penawaran valid per tender, dan waktu siklus permintaan ke pesanan."],
        "gaps":"Data yang diperlukan untuk keputusan terukur","g":["Riwayat konsumsi bertanggal per item dan pergerakan persediaan.",
        "Waktu pasok aktual, tanggal janji dan penerimaan, keterlambatan, serta jumlah yang ditolak.",
        "Rincian pesanan, faktur, angkutan, biaya tambahan, diskon, dan mata uang.",
        "Insiden mutu pemasok, ketentuan kontrak, anggaran, dan proyeksi proyek."],
        "safety":"Batas pelaksanaan: analisis hanya-baca. Tidak membuat RFQ atau pesanan, mengirim pesan, atau mengubah catatan perusahaan.",
        "source":"Sumber: catatan persediaan, pemasok, RFQ, penawaran, pesanan pembelian, dan penerimaan perusahaan ini."
    },
    "ur": {
        "title":"خریداری اور سپلائی مینجمنٹ کا اسٹریٹجک منصوبہ","intro":"یہ عملی منصوبہ کمپنی کے دستیاب ریکارڈ پر مبنی ہے۔ درج شدہ حقائق، پیشہ ورانہ سفارشات اور درکار اضافی معلومات الگ رکھی گئی ہیں۔",
        "stats":["فعال اسٹاک آئٹمز","کم از کم سطح یا اس سے کم آئٹمز","فعال سپلائرز","RFQ درخواستیں","سپلائر دعوت نامے","درج شدہ کوٹیشنز","خریداری آرڈرز","وصولی کے ریکارڈ"],
        "diagnosis":"صورتحال کا جائزہ اور ترجیحات","pillars":"حکمتِ عملی کے بنیادی ستون","p":["اخراجات کا نظم اور طلب کی منصوبہ بندی: ماہانہ اور سہ ماہی ضروریات، بجٹ، لاگت مراکز اور مطلوبہ تاریخیں یکجا کریں۔",
        "کیٹیگری کی تقسیم: اخراجات، طلب کی تکرار، عملی اہمیت اور مارکیٹ کے اتار چڑھاؤ کے مطابق درجہ بندی کریں؛ ABC/XYZ صرف قابلِ اعتماد تاریخ سے نکالیں۔",
        "اسٹریٹجک سورسنگ: مارکیٹ اجازت دے تو یکساں شرائط والی درست پیشکشوں کا موازنہ کریں اور اہم مواد کے متبادل ذرائع منظور کریں۔",
        "مذاکرات اور کل لاگت: وضاحت، مقدار، کرنسی، ترسیل اور ادائیگی کی شرائط یکساں کریں؛ صرف فی یونٹ قیمت نہیں بلکہ مکمل پہنچائی گئی لاگت دیکھیں۔",
        "معاہدے اور سپلائرز: عام مواد کے لیے لچک رکھیں؛ اہم مواد کے لیے سروس معیار، قیمت کے جائزے اور ہنگامی انتظامات طے کریں۔",
        "اسٹاک، معیار اور تسلسل: حقیقی کھپت اور سپلائی مدت سے دوبارہ آرڈر اور حفاظتی اسٹاک طے کریں؛ وضاحتیں، سرٹیفکیٹ اور معائنہ لازمی بنائیں۔"],
        "rules":"عملی فیصلہ سازی کے اصول","r":["معیاری مواد: باقاعدہ مسابقت، یکساں وضاحت اور مقدار کو یکجا کرنا۔",
        "اہم یا واحد ذریعے والا مواد: منظور شدہ متبادل، تحریری ہنگامی منصوبہ اور جواز کے ساتھ حفاظتی اسٹاک۔",
        "غیر مستحکم مارکیٹ یا ہنگامی خرید: مختصر مدتِ اعتبار والی پیشکش، تحریری وجہ اور خرید کے بعد جائزہ۔"],
        "roadmap":"30 / 60 / 90 روزہ عملی نقشہ","road":["دن 1–30: بنیادی ڈیٹا درست کریں، اسٹاک کی تصدیق کریں، اہم مواد شناخت کریں اور منظوری کی ذمہ داریاں واضح کریں۔",
        "دن 31–60: اخراجات اور قابلِ موازنہ تاریخی قیمتوں کا تجزیہ کریں، سپلائر ردعمل ناپیں اور متبادل ذرائع منظور کریں۔",
        "دن 61–90: کیٹیگری حکمتِ عملیاں نافذ کریں، ڈیٹا پر مبنی دوبارہ آرڈر کی حدیں مقرر کریں اور ماہانہ جائزہ شروع کریں۔"],
        "kpis":"اہم کارکردگی کے اشاریے","k":["دستاویزی بنیادی قیمت کے مقابلے میں حقیقی بچت، مارکیٹ کی تبدیلی سے الگ۔",
        "وقت پر اور مکمل ترسیل (OTIF)، حقیقی سپلائی مدت اور اس کا اتار چڑھاؤ۔",
        "اسٹاک ختم ہونے کی شرح، انوینٹری ٹرن اوور، اسٹاک کوریج اور غیر فعال اسٹاک کی مالیت۔",
        "مسابقتی اور معاہدہ شدہ اخراجات کا تناسب، ہر مقابلے میں درست پیشکشیں اور درخواست سے آرڈر تک کا وقت۔"],
        "gaps":"اعدادی فیصلوں کے لیے درکار ڈیٹا","g":["ہر آئٹم کی تاریخ وار کھپت اور اسٹاک کی نقل و حرکت۔",
        "حقیقی سپلائی مدت، وعدہ اور وصولی کی تاریخیں، تاخیر اور مسترد شدہ مقدار۔",
        "آرڈر کی تفصیلات، انوائس، فریٹ، اضافی اخراجات، رعایتیں اور کرنسیاں۔",
        "سپلائر معیار کے واقعات، معاہدے کی شرائط، بجٹ اور منصوبوں کی پیش گوئی۔"],
        "safety":"عملی حد: صرف مطالعہ اور تجزیہ۔ کوئی RFQ یا آرڈر نہیں بنایا جائے گا، پیغام نہیں بھیجا جائے گا اور کمپنی ریکارڈ تبدیل نہیں ہوگا۔",
        "source":"ماخذ: اس کمپنی کے اسٹاک، سپلائر، RFQ، کوٹیشن، خریداری آرڈر اور وصولی کے ریکارڈ۔"
    },
    "fil": {
        "title":"Istratehikong plano sa procurement at pamamahala ng suplay","intro":"Batay ang planong ito sa mga rekord ng kumpanya na kasalukuyang magagamit. Hiwalay ang mga naitalang katotohanan, rekomendasyon, at kulang pang datos.",
        "stats":["Aktibong item sa imbentaryo","Mga item na nasa minimum o mas mababa","Aktibong supplier","Mga kahilingan sa RFQ","Mga imbitasyon sa supplier","Mga naitalang quotation","Mga purchase order","Mga tala ng pagtanggap"],
        "diagnosis":"Pagsusuri ng kalagayan at mga prayoridad","pillars":"Mga pangunahing haligi ng estratehiya","p":["Pamamahala ng gastos at pagpaplano ng demand: pagsamahin ang buwanan at quarterly na pangangailangan, badyet, cost center, at petsa ng pangangailangan.",
        "Pag-uuri ng kategorya: uriin ayon sa gastos, dalas ng demand, kritikalidad sa operasyon, at pagbabago ng merkado; gumamit lamang ng ABC/XYZ kung maaasahan ang kasaysayan.",
        "Strategic sourcing: ihambing ang magkakatulad at wastong alok kapag pinapayagan ng merkado; kwalipikahin ang alternatibong supplier para sa kritikal na materyales.",
        "Negosasyon at kabuuang gastos: ihanay ang espesipikasyon, dami, currency, delivery, at bayad; ihambing ang kabuuang landed cost, hindi lang unit price.",
        "Kontrata at supplier: panatilihin ang flexibility para sa karaniwang item; magtakda ng service level, price review, at contingency para sa kritikal na item.",
        "Imbentaryo, kalidad, at pagpapatuloy: itakda ang reorder at safety stock gamit ang aktuwal na konsumo at lead time; linawin ang espesipikasyon, sertipiko, at inspeksyon."],
        "rules":"Mga praktikal na tuntunin sa pagpapasya","r":["Karaniwang item: regular na kompetisyon, pare-parehong espesipikasyon, at pagsasama ng volume.",
        "Kritikal o iisang pinagmulan: kwalipikadong alternatibo, nakadokumentong contingency, at makatwirang safety stock.",
        "Pabagu-bagong merkado o agarang pagbili: maikling validity ng quotation, nakadokumentong dahilan, at pagsusuri pagkatapos bumili."],
        "roadmap":"30 / 60 / 90-araw na plano","road":["Araw 1–30: linisin ang master data, beripikahin ang stock, tukuyin ang kritikal na materyales, at linawin ang mga responsable sa approval.",
        "Araw 31–60: suriin ang gastos at maihahambing na dating presyo, sukatin ang tugon ng supplier, at kwalipikahin ang mga alternatibo.",
        "Araw 61–90: ipatupad ang mga estratehiya ayon sa kategorya, magtakda ng data-based reorder parameters, at magsimula ng buwanang pagsusuri."],
        "kpis":"Mga pangunahing sukatan ng performance","k":["Aktuwal na natipid kumpara sa dokumentadong baseline, hiwalay sa pagbabago ng merkado.",
        "On-time at in-full delivery (OTIF), aktuwal na lead time, at pagbabago nito.",
        "Stockout rate, inventory turnover, days of cover, at halaga ng luma o mabagal gumalaw na stock.",
        "Bahagi ng competitive at contracted spend, wastong bid bawat kompetisyon, at tagal mula requisition hanggang PO."],
        "gaps":"Datos na kailangan para sa nasusukat na desisyon","g":["May petsang konsumo bawat item at mga galaw ng imbentaryo.",
        "Aktuwal na lead time, ipinangako at natanggap na petsa, pagkaantala, at tinanggihang dami.",
        "Mga linya ng PO, invoice, freight, dagdag na gastos, diskuwento, at currency.",
        "Mga isyu sa kalidad ng supplier, kondisyon ng kontrata, badyet, at pagtataya ng proyekto."],
        "safety":"Hangganan ng pagpapatupad: read-only na pagsusuri. Walang gagawing RFQ o PO, walang mensaheng ipapadala, at walang babaguhing rekord.",
        "source":"Mga pinagmulan: mga rekord ng imbentaryo, supplier, RFQ, quotation, purchase order, at pagtanggap ng kumpanyang ito."
    },
    "fa": {
        "title":"برنامه راهبردی خرید و مدیریت تأمین","intro":"این برنامه اجرایی بر پایه سوابق در دسترس شرکت تهیه شده است. واقعیت‌های ثبت‌شده، پیشنهادهای تخصصی و داده‌های موردنیاز از هم تفکیک شده‌اند.",
        "stats":["اقلام فعال موجودی","اقلام در حداقل موجودی یا پایین‌تر","تأمین‌کنندگان فعال","درخواست‌های RFQ","دعوت‌نامه‌های تأمین‌کنندگان","پیشنهادهای ثبت‌شده","سفارش‌های خرید","سوابق دریافت کالا"],
        "diagnosis":"ارزیابی وضعیت و اولویت‌ها","pillars":"محورهای اصلی راهبرد","p":["حاکمیت هزینه و برنامه‌ریزی تقاضا: نیازهای ماهانه و فصلی، بودجه، مراکز هزینه و تاریخ موردنیاز را تجمیع کنید.",
        "بخش‌بندی گروه‌های کالایی: بر اساس هزینه، تکرار تقاضا، اهمیت عملیاتی و نوسان بازار دسته‌بندی کنید؛ ABC/XYZ را فقط با سابقه قابل‌اعتماد محاسبه کنید.",
        "تأمین راهبردی: در صورت امکان بازار، پیشنهادهای معتبر و هم‌شرایط را مقایسه و منابع جایگزین مواد حیاتی را ارزیابی و تأیید کنید.",
        "مذاکره و هزینه کل: مشخصات، مقدار، ارز، تحویل و پرداخت را یکسان کنید؛ هزینه کل تحویل‌شده را بسنجید، نه فقط قیمت واحد.",
        "قرارداد و مدیریت تأمین‌کننده: برای اقلام معمول انعطاف‌پذیر باشید؛ برای اقلام حیاتی سطح خدمت، بازبینی قیمت و برنامه اضطراری تعیین کنید.",
        "موجودی، کیفیت و تداوم: نقطه سفارش و ذخیره ایمنی را بر اساس مصرف و زمان تأمین واقعی تعیین کنید؛ مشخصات، گواهی و بازرسی را الزامی کنید."],
        "rules":"قواعد عملی تصمیم‌گیری","r":["قلم استاندارد: رقابت دوره‌ای، مشخصات یکسان و تجمیع حجم خرید.",
        "قلم حیاتی یا تک‌منبعی: منبع جایگزین تأییدشده، برنامه اضطراری مستند و ذخیره ایمنی توجیه‌شده.",
        "بازار پرنوسان یا خرید فوری: اعتبار کوتاه پیشنهاد، ثبت دلیل و بررسی پس از خرید."],
        "roadmap":"نقشه راه اجرایی ۳۰ / ۶۰ / ۹۰ روزه","road":["روزهای ۱ تا ۳۰: پاک‌سازی داده‌های پایه، تأیید موجودی، شناسایی مواد حیاتی و روشن‌کردن مسئولیت تأییدها.",
        "روزهای ۳۱ تا ۶۰: تحلیل هزینه و قیمت‌های تاریخی قابل‌مقایسه، سنجش پاسخ تأمین‌کنندگان و تأیید منابع جایگزین.",
        "روزهای ۶۱ تا ۹۰: اجرای راهبردهای گروه کالایی، تعیین پارامترهای سفارش مجدد مبتنی بر داده و آغاز بازبینی ماهانه."],
        "kpis":"شاخص‌های کلیدی عملکرد","k":["صرفه‌جویی تحقق‌یافته نسبت به مبنای مستند، جدا از تغییرات بازار.",
        "تحویل به‌موقع و کامل (OTIF)، زمان واقعی تأمین و میزان نوسان آن.",
        "نرخ کمبود موجودی، گردش موجودی، پوشش روزهای موجودی و ارزش اقلام راکد.",
        "سهم خرید رقابتی و قراردادی، تعداد پیشنهاد معتبر در هر رقابت و زمان چرخه درخواست تا سفارش."],
        "gaps":"داده‌های لازم برای تصمیم‌های کمی","g":["سابقه مصرف تاریخ‌دار هر قلم و گردش موجودی.",
        "زمان واقعی تأمین، تاریخ وعده و دریافت، تأخیرها و مقادیر مردود.",
        "اقلام سفارش، فاکتورها، حمل، هزینه‌های جانبی، تخفیف‌ها و ارزها.",
        "رخدادهای کیفیت تأمین‌کننده، شرایط قرارداد، بودجه و پیش‌بینی پروژه."],
        "safety":"محدودیت اجرا: تحلیل فقط‌خواندنی است. RFQ یا سفارش خرید ایجاد نمی‌شود، پیامی ارسال نمی‌شود و سوابق شرکت تغییر نمی‌کند.",
        "source":"منابع: سوابق موجودی، تأمین‌کنندگان، RFQ، پیشنهادها، سفارش‌های خرید و دریافت کالای این شرکت."
    }
}

def _localized_strategy_fallback(language, items, low, suppliers, rfqs, invitations,
                                 quotes, orders, receipts, spend_rows,
                                 category_spend_rows, supplier_spend_rows,
                                 price_text, supplier_text):
    """Render a complete deterministic strategy in the requested supported language."""
    t = _STRATEGY_LOCALIZED_FALLBACKS[language]
    lines = [f"# {t['title']}", t["intro"], f"## 1. {t['stats'][0]} — {len(items)}",
             f"- {t['stats'][1]}: **{len(low)}**",
             f"- {t['stats'][2]}: **{suppliers}**",
             f"- {t['stats'][3]}: **{rfqs}**",
             f"- {t['stats'][4]}: **{invitations}**",
             f"- {t['stats'][5]}: **{quotes}**",
             f"- {t['stats'][6]}: **{orders}**",
             f"- {t['stats'][7]}: **{receipts}**"]
    lines.extend(["", f"## 2. {t['diagnosis']}"])
    # Do not infer a diagnosis from missing records; state the planning action
    # and let the company-specific counts above show exactly what is present.
    lines.append("- " + t["p"][0])
    lines.extend(["", f"## 3. {t['pillars']}"])
    lines.extend([f"- {x}" for x in t["p"]])
    lines.extend(["", f"## 4. {t['rules']}"])
    lines.extend([f"- {x}" for x in t["r"]])
    lines.extend(["", f"## 5. {t['roadmap']}"])
    lines.extend([f"- {x}" for x in t["road"]])
    lines.extend(["", f"## 6. {t['kpis']}"])
    lines.extend([f"- {x}" for x in t["k"]])
    lines.extend(["", f"## 7. {t['gaps']}"])
    lines.extend([f"- {x}" for x in t["g"]])
    lines.extend(["", f"## 8. " + t["stats"][5]])
    if spend_rows:
        lines.append("- " + " | ".join(f"{currency}: {count} / {amount:,.2f}" for currency, status, count, amount in spend_rows))
    if category_spend_rows:
        lines.append("- " + " | ".join(f"{category} ({currency}): {count} / {amount:,.2f}" for category, currency, count, amount in category_spend_rows[:10]))
    if supplier_spend_rows:
        lines.append("- " + " | ".join(f"{supplier} ({currency}): {count} / {amount:,.2f}" for supplier, currency, count, amount in supplier_spend_rows[:10]))
    if price_text:
        lines.extend(["", price_text])
    if supplier_text:
        lines.extend(["", supplier_text])
    if low:
        lines.extend(["", "## " + t["stats"][1]])
        lines.extend([f"- {name}: {qty:g} {unit} / {minimum:g}" for name, qty, minimum, unit in low[:12]])
    lines.extend(["", t["safety"], t["source"]])
    return {"answer":"\n\n".join(x for x in lines if x and x.strip()),
            "source":"company_purchase_strategy_read_only"}



_OVERVIEW_TEXT = {
"es":("Resumen de compras — datos en vivo de solo lectura","Proveedores activos","Solicitudes RFQ","Cotizaciones recibidas","Órdenes de compra","Artículos activos en inventario","Artículos en o por debajo del stock mínimo","Puntos de atención","No hay proveedores activos registrados; registre y verifique proveedores antes de emitir RFQ.","Hay RFQ sin cotizaciones registradas; revise las invitaciones y el seguimiento a proveedores.","Posible riesgo de falta de stock: revise los artículos en el mínimo o por debajo.","No se detectaron alertas en los indicadores disponibles.","Fuente: registros de proveedores, RFQ, cotizaciones, órdenes de compra e inventario de esta empresa."),
"zh":("采购概览 — 实时只读数据","活跃供应商","RFQ 询价请求","已收到的供应商报价","采购订单","活跃库存物料","库存达到或低于最低水平的物料","注意事项","尚无活跃供应商；发送 RFQ 前请先登记并核实供应商。","存在 RFQ，但尚未记录报价；请检查邀请和供应商跟进情况。","存在潜在缺货风险：请检查库存达到或低于最低水平的物料。","现有指标未发现预警信号。","来源：本公司的供应商、RFQ、报价、采购订单和库存登记册。"),
"hi":("खरीद अवलोकन — लाइव केवल-पठन डेटा","सक्रिय आपूर्तिकर्ता","RFQ अनुरोध","प्राप्त आपूर्तिकर्ता कोटेशन","खरीद आदेश","सक्रिय इन्वेंटरी आइटम","न्यूनतम स्टॉक पर या उससे नीचे के आइटम","ध्यान देने योग्य बातें","कोई सक्रिय आपूर्तिकर्ता पंजीकृत नहीं है; RFQ जारी करने से पहले आपूर्तिकर्ताओं को दर्ज और सत्यापित करें।","RFQ मौजूद हैं लेकिन कोई कोटेशन दर्ज नहीं है; निमंत्रण और आपूर्तिकर्ता फॉलो-अप जाँचें।","स्टॉक समाप्त होने का संभावित जोखिम: न्यूनतम स्तर पर या उससे नीचे के आइटम जाँचें।","उपलब्ध संकेतकों में कोई चेतावनी नहीं मिली।","स्रोत: इस कंपनी के आपूर्तिकर्ता, RFQ, कोटेशन, खरीद आदेश और इन्वेंटरी रजिस्टर।"),
"pt":("Visão geral de compras — dados ao vivo somente para leitura","Fornecedores ativos","Solicitações RFQ","Cotações recebidas","Pedidos de compra","Itens ativos no estoque","Itens no nível mínimo ou abaixo dele","Pontos de atenção","Não há fornecedores ativos cadastrados; cadastre e verifique fornecedores antes de emitir RFQs.","Existem RFQs sem cotações registradas; verifique os convites e o acompanhamento dos fornecedores.","Possível risco de falta de estoque: revise os itens no nível mínimo ou abaixo dele.","Nenhum alerta foi identificado nos indicadores disponíveis.","Fonte: registros de fornecedores, RFQs, cotações, pedidos de compra e estoque desta empresa."),
"ru":("Обзор закупок — актуальные данные, только чтение","Активные поставщики","Запросы RFQ","Полученные предложения поставщиков","Заказы на закупку","Активные складские позиции","Позиции на минимальном уровне или ниже","На что обратить внимание","Активные поставщики не зарегистрированы; зарегистрируйте и проверьте поставщиков перед отправкой RFQ.","Есть RFQ, но предложения не зарегистрированы; проверьте приглашения и последующие обращения к поставщикам.","Возможен риск дефицита: проверьте позиции на минимальном уровне или ниже.","По доступным показателям предупреждений не обнаружено.","Источник: реестры поставщиков, RFQ, предложений, заказов и запасов этой компании."),
"de":("Beschaffungsübersicht — aktuelle Daten, nur lesend","Aktive Lieferanten","RFQ-Anfragen","Eingegangene Lieferantenangebote","Bestellungen","Aktive Lagerartikel","Artikel auf oder unter dem Mindestbestand","Wichtige Hinweise","Es sind keine aktiven Lieferanten registriert. Erfassen und prüfen Sie Lieferanten vor dem Versand von RFQs.","RFQs sind vorhanden, aber keine Angebote erfasst. Prüfen Sie Einladungen und Lieferantennachverfolgung.","Mögliches Fehlbestandsrisiko: Prüfen Sie Artikel auf oder unter dem Mindestbestand.","In den verfügbaren Kennzahlen wurden keine Warnsignale erkannt.","Quelle: Lieferanten-, RFQ-, Angebots-, Bestell- und Lagerregister dieses Unternehmens."),
"ja":("調達概要 — ライブ読み取り専用データ","有効な仕入先","RFQ 依頼","受領した仕入先見積","発注書","有効な在庫品目","最低在庫数以下の品目","確認事項","有効な仕入先が登録されていません。RFQ の発行前に仕入先を登録して確認してください。","RFQ はありますが見積が記録されていません。招待と仕入先へのフォローアップを確認してください。","欠品の可能性があります。最低在庫数以下の品目を確認してください。","利用可能な指標では警告は検出されませんでした。","出典：この会社の仕入先、RFQ、見積、発注、在庫の各台帳。"),
"ko":("구매 개요 — 실시간 읽기 전용 데이터","활성 공급업체","RFQ 요청","접수된 공급업체 견적","구매 주문","활성 재고 품목","최소 재고 수준 이하 품목","주의 사항","등록된 활성 공급업체가 없습니다. RFQ 발행 전에 공급업체를 등록하고 확인하세요.","RFQ는 있지만 등록된 견적이 없습니다. 초대 및 공급업체 후속 조치를 확인하세요.","재고 부족 위험이 있을 수 있습니다. 최소 재고 수준 이하 품목을 검토하세요.","사용 가능한 지표에서 경고 신호가 발견되지 않았습니다.","출처: 이 회사의 공급업체, RFQ, 견적, 구매 주문 및 재고 등록부."),
"it":("Panoramica acquisti — dati aggiornati in sola lettura","Fornitori attivi","Richieste RFQ","Offerte ricevute","Ordini di acquisto","Articoli attivi in magazzino","Articoli al livello minimo o inferiore","Punti di attenzione","Non risultano fornitori attivi. Registrare e verificare i fornitori prima di inviare RFQ.","Sono presenti RFQ senza offerte registrate. Verificare gli inviti e i solleciti ai fornitori.","Possibile rischio di esaurimento scorte: controllare gli articoli al livello minimo o inferiore.","Nessun segnale di allarme rilevato negli indicatori disponibili.","Fonte: registri aziendali di fornitori, RFQ, offerte, ordini di acquisto e magazzino."),
"tr":("Satın alma özeti — canlı, salt okunur veriler","Aktif tedarikçiler","RFQ talepleri","Alınan tedarikçi teklifleri","Satın alma siparişleri","Aktif stok kalemleri","Minimum stok seviyesinde veya altındaki kalemler","Dikkat edilmesi gerekenler","Kayıtlı aktif tedarikçi yok. RFQ göndermeden önce tedarikçileri kaydedip doğrulayın.","RFQ kayıtları var ancak teklif yok. Davetleri ve tedarikçi takiplerini kontrol edin.","Olası stok tükenmesi riski: minimum seviyedeki veya altındaki kalemleri inceleyin.","Mevcut göstergelerde uyarı sinyali bulunmadı.","Kaynak: bu şirketin tedarikçi, RFQ, teklif, satın alma siparişi ve stok kayıtları."),
"id":("Ringkasan pengadaan — data langsung hanya-baca","Pemasok aktif","Permintaan RFQ","Penawaran pemasok diterima","Pesanan pembelian","Item inventaris aktif","Item pada atau di bawah stok minimum","Hal yang perlu diperhatikan","Belum ada pemasok aktif terdaftar; daftarkan dan verifikasi pemasok sebelum menerbitkan RFQ.","RFQ tersedia tetapi belum ada penawaran tercatat; periksa undangan dan tindak lanjut pemasok.","Ada potensi risiko kehabisan stok: tinjau item pada atau di bawah stok minimum.","Tidak ada tanda peringatan pada indikator yang tersedia.","Sumber: daftar pemasok, RFQ, penawaran, pesanan pembelian, dan inventaris perusahaan ini."),
"ur":("خریداری کا جائزہ — براہ راست صرف مطالعہ ڈیٹا","فعال سپلائرز","RFQ درخواستیں","موصولہ سپلائر کوٹیشنز","خریداری کے آرڈرز","فعال اسٹاک آئٹمز","کم از کم اسٹاک کی سطح یا اس سے کم والے آئٹمز","توجہ طلب امور","کوئی فعال سپلائر رجسٹرڈ نہیں؛ RFQ جاری کرنے سے پہلے سپلائرز درج اور تصدیق کریں۔","RFQ موجود ہیں لیکن کوٹیشنز درج نہیں؛ دعوت نامے اور سپلائر فالو اَپ چیک کریں۔","اسٹاک ختم ہونے کا ممکنہ خطرہ: کم از کم سطح یا اس سے کم آئٹمز کا جائزہ لیں۔","دستیاب اشاریوں میں کوئی انتباہ نہیں ملا۔","ماخذ: اس کمپنی کے سپلائر، RFQ، کوٹیشن، خریداری آرڈر اور اسٹاک رجسٹر۔"),
"fa":("نمای کلی خرید — داده زنده فقط‌خواندنی","تأمین‌کنندگان فعال","درخواست‌های RFQ","پیشنهادهای دریافتی تأمین‌کنندگان","سفارش‌های خرید","اقلام فعال موجودی","اقلام در سطح حداقل یا پایین‌تر","موارد قابل توجه","تأمین‌کننده فعال ثبت نشده است؛ پیش از ارسال RFQ، تأمین‌کنندگان را ثبت و تأیید کنید.","RFQ وجود دارد اما پیشنهادی ثبت نشده است؛ دعوت‌ها و پیگیری تأمین‌کنندگان را بررسی کنید.","احتمال کمبود موجودی وجود دارد؛ اقلام در سطح حداقل یا پایین‌تر را بررسی کنید.","در شاخص‌های موجود هشداری شناسایی نشد.","منبع: دفترهای تأمین‌کنندگان، RFQ، پیشنهادها، سفارش‌های خرید و موجودی این شرکت."),
"fil":("Pangkalahatang tanaw sa procurement — live na read-only na datos","Mga aktibong supplier","Mga kahilingan sa RFQ","Mga natanggap na quotation","Mga purchase order","Mga aktibong item sa imbentaryo","Mga item na nasa minimum o mas mababa","Mga dapat bigyang-pansin","Walang rehistradong aktibong supplier; magrehistro at magberipika ng supplier bago maglabas ng RFQ.","May mga RFQ ngunit walang naitalang quotation; suriin ang mga imbitasyon at follow-up sa supplier.","Posibleng panganib na maubos ang stock: suriin ang mga item na nasa minimum o mas mababa.","Walang nakitang babala sa mga available na indicator.","Pinagmulan: mga talaan ng supplier, RFQ, quotation, purchase order at imbentaryo ng kumpanyang ito."),
"pl":("Przegląd zakupów — bieżące dane tylko do odczytu","Aktywni dostawcy","Zapytania RFQ","Otrzymane oferty dostawców","Zamówienia zakupu","Aktywne pozycje magazynowe","Pozycje na poziomie minimalnym lub poniżej","Punkty wymagające uwagi","Brak zarejestrowanych aktywnych dostawców; zarejestruj i zweryfikuj dostawców przed wysłaniem RFQ.","Istnieją RFQ bez zarejestrowanych ofert; sprawdź zaproszenia i dalszy kontakt z dostawcami.","Możliwe ryzyko braku zapasów: sprawdź pozycje na poziomie minimalnym lub poniżej.","W dostępnych wskaźnikach nie wykryto sygnałów ostrzegawczych.","Źródło: firmowe rejestry dostawców, RFQ, ofert, zamówień i zapasów."),
"nl":("Inkoopoverzicht — actuele gegevens, alleen-lezen","Actieve leveranciers","RFQ-aanvragen","Ontvangen leveranciersoffertes","Inkooporders","Actieve voorraadartikelen","Artikelen op of onder het minimumvoorraadniveau","Aandachtspunten","Er zijn geen actieve leveranciers geregistreerd. Registreer en controleer leveranciers voordat u RFQ's verstuurt.","Er zijn RFQ's maar geen offertes geregistreerd. Controleer uitnodigingen en opvolging bij leveranciers.","Mogelijk risico op voorraadtekort: controleer artikelen op of onder het minimumvoorraadniveau.","In de beschikbare indicatoren zijn geen waarschuwingssignalen gevonden.","Bron: leveranciers-, RFQ-, offerte-, inkooporder- en voorraadregisters van dit bedrijf."),
"cs":("Přehled nákupu — aktuální data pouze pro čtení","Aktivní dodavatelé","Požadavky RFQ","Přijaté nabídky dodavatelů","Nákupní objednávky","Aktivní skladové položky","Položky na minimální úrovni nebo pod ní","Body k pozornosti","Nejsou registrováni žádní aktivní dodavatelé. Před odesláním RFQ dodavatele zaregistrujte a ověřte.","Existují RFQ, ale nejsou zaznamenány žádné nabídky. Zkontrolujte pozvánky a následnou komunikaci s dodavateli.","Možné riziko vyčerpání zásob: zkontrolujte položky na minimální úrovni nebo pod ní.","V dostupných ukazatelích nebyly zjištěny žádné varovné signály.","Zdroj: firemní registry dodavatelů, RFQ, nabídek, objednávek a zásob."),
"sv":("Inköpsöversikt — aktuella data, endast läsning","Aktiva leverantörer","RFQ-förfrågningar","Mottagna leverantörsofferter","Inköpsorder","Aktiva lagerartiklar","Artiklar på eller under miniminivån","Att uppmärksamma","Inga aktiva leverantörer är registrerade. Registrera och verifiera leverantörer innan RFQ skickas.","RFQ finns men inga offerter har registrerats. Kontrollera inbjudningar och uppföljning med leverantörer.","Det finns risk för lagerbrist: granska artiklar på eller under miniminivån.","Inga varningssignaler upptäcktes i tillgängliga indikatorer.","Källa: företagets register över leverantörer, RFQ, offerter, inköpsorder och lager."),
}
def _overview_answer(db, company_id: str, language: str):

    """Build a compact, explainable procurement snapshot from tenant-scoped counts."""
    from app.procurement.purchase_orders import PurchaseOrder, PurchaseOrderItem
    from app.procurement.manual_purchase_orders import ManualPurchaseOrder, ManualPurchaseOrderItem
    from app.procurement.manual_purchase_orders import ManualPurchaseOrder, ManualPurchaseOrderItem
    from app.procurement.inventory_models import InventoryBalance, InventoryItem

    suppliers = int(db.scalar(select(func.count(ProcurementSupplier.id)).where(
        ProcurementSupplier.company_id == company_id, ProcurementSupplier.is_active.is_(True)
    )) or 0)
    rfqs = int(db.scalar(select(func.count(ProcurementRFQ.id)).where(
        ProcurementRFQ.company_id == company_id
    )) or 0)
    quotations = int(db.scalar(
        select(func.count(ProcurementQuotation.id))
        .join(ProcurementRFQSupplier, ProcurementRFQSupplier.id == ProcurementQuotation.rfq_supplier_id)
        .join(ProcurementRFQ, ProcurementRFQ.id == ProcurementRFQSupplier.rfq_id)
        .where(ProcurementRFQ.company_id == company_id)
    ) or 0)
    orders = int(db.scalar(select(func.count(PurchaseOrder.id)).where(
        PurchaseOrder.company_id == company_id
    )) or 0)
    items = db.scalars(select(InventoryItem).where(
        InventoryItem.company_id == company_id, InventoryItem.is_active.is_(True)
    ).order_by(InventoryItem.name.asc()).limit(1000)).all()
    balances = db.execute(select(InventoryBalance.item_id, func.sum(InventoryBalance.quantity))
        .where(InventoryBalance.company_id == company_id)
        .group_by(InventoryBalance.item_id)).all()
    on_hand = {item_id: float(quantity or 0) for item_id, quantity in balances}
    low_items = [item.name for item in items if on_hand.get(item.id, 0.0) <= float(item.minimum_stock or 0)]

    if language == "fr":
        lines = ["Vue d'ensemble des achats — données en lecture seule",
            f"Fournisseurs actifs : {suppliers}", f"Demandes RFQ : {rfqs}",
            f"Offres reçues : {quotations}", f"Bons de commande : {orders}",
            f"Articles de stock actifs : {len(items)}",
            f"Articles au seuil minimum ou en dessous : {len(low_items)}"]
        insights = []
        if suppliers == 0: insights.append("Aucun fournisseur actif : enregistrez et vérifiez des fournisseurs avant les RFQ.")
        if rfqs and quotations == 0: insights.append("Des RFQ existent sans offre enregistrée : vérifiez les invitations et les relances.")
        if low_items: insights.append("Risque de rupture potentiel : contrôlez les articles au seuil minimum.")
        if not insights: insights.append("Aucun signal d'alerte détecté dans les indicateurs disponibles.")
        lines.append("Points d'attention : " + " ".join(insights))
        lines.append("Source : registres de cette entreprise (fournisseurs, RFQ, offres, commandes et stock).")
    elif language == "en":
        lines = ["Procurement overview — live read-only snapshot",
            f"Active suppliers: {suppliers}", f"RFQs: {rfqs}",
            f"Supplier quotations received: {quotations}", f"Purchase orders: {orders}",
            f"Active inventory items: {len(items)}",
            f"Items at or below minimum stock: {len(low_items)}"]
        insights = []
        if suppliers == 0: insights.append("No active suppliers are registered. Register and verify suppliers before issuing RFQs.")
        if rfqs and quotations == 0: insights.append("RFQs exist but no quotations are recorded. Check invitations and supplier follow-ups.")
        if low_items: insights.append("Potential stockout exposure: review items at or below minimum stock.")
        if not insights: insights.append("No warning signal was detected in the available indicators.")
        lines.append("Attention points: " + " ".join(insights))
        lines.append("Source: this company's supplier, RFQ, quotation, purchase-order and inventory registers.")
    elif language in _OVERVIEW_TEXT:
        labels = _OVERVIEW_TEXT[language]
        lines = [labels[0], f"{labels[1]}: {suppliers}", f"{labels[2]}: {rfqs}",
            f"{labels[3]}: {quotations}", f"{labels[4]}: {orders}",
            f"{labels[5]}: {len(items)}", f"{labels[6]}: {len(low_items)}"]
        insights = []
        if suppliers == 0: insights.append(labels[8])
        if rfqs and quotations == 0: insights.append(labels[9])
        if low_items: insights.append(labels[10])
        if not insights: insights.append(labels[11])
        lines.append(labels[7] + ": " + " ".join(insights))
        lines.append(labels[12])
    else:
        lines = ["نظرة شاملة على المشتريات — بيانات مباشرة للقراءة فقط",
            f"الموردون النشطون: {suppliers}", f"طلبات RFQ: {rfqs}",
            f"عروض الأسعار المستلمة: {quotations}", f"أوامر الشراء: {orders}",
            f"أصناف المخزون النشطة: {len(items)}",
            f"الأصناف عند الحد الأدنى أو دونه: {len(low_items)}"]
        insights = []
        if suppliers == 0: insights.append("لا يوجد موردون نشطون؛ سجّل الموردين وتحقق منهم قبل إرسال طلبات RFQ.")
        if rfqs and quotations == 0: insights.append("توجد طلبات RFQ دون عروض مسجلة؛ راجع الدعوات ومتابعة الموردين.")
        if low_items: insights.append("يوجد احتمال نفاد مخزون؛ راجع الأصناف التي بلغت الحد الأدنى.")
        if not insights: insights.append("لم تظهر إشارة تحذير ضمن المؤشرات المتاحة.")
        lines.append("نقاط تستحق الانتباه: " + " ".join(insights))
        lines.append("المصدر: سجلات الموردين وRFQ والعروض وأوامر الشراء والمخزون الخاصة بهذه الشركة.")
    return {"answer": "\\n".join(lines), "source": "company_procurement_overview"}


def _is_overview_request(message: str) -> bool:
    q = (message or "").casefold()
    return _contains(q, (
        "overview", "executive summary", "procurement summary", "procurement health",
        "dashboard", "overall status", "risk overview", "تحليل شامل", "ملخص المشتريات",
        "نظرة عامة", "حالة المشتريات", "تقرير المشتريات", "ملخص شامل",
        "vue d'ensemble", "synthèse des achats", "tableau de bord", "état des achats",
        "resumen de compras", "visión general de compras", "采购概览", "采购摘要", "खरीद सारांश", "संपूर्ण खरीद स्थिति",
        "resumo de compras", "visão geral de compras", "обзор закупок", "сводка закупок", "beschaffungsübersicht",
        "einkaufsübersicht", "調達概要", "購買概要", "구매 개요", "구매 요약", "panoramica acquisti",
        "riepilogo acquisti", "satın alma özeti", "pengadaan", "ringkasan pengadaan", "خریداری کا خلاصہ",
        "نمای کلی خرید", "نمای کلی تدارکات", "przegląd zakupów", "overzicht inkoop", "přehled nákupu",
        "översikt inköp", "inköpsöversikt",
    ))




_ANALYSIS_LABELS = {
"es":{"no":"No se encontraron precios históricos coincidentes; no se inventó ningún precio de referencia.","advice":"Use la mediana como referencia y verifique especificaciones, cantidades y condiciones de entrega antes de negociar.","source":"Fuente: historial de cotizaciones de esta empresa.","intro":"Solo mide la respuesta a invitaciones RFQ; no evalúa la calidad del producto ni la puntualidad de entrega.","empty":"No hay historial de invitaciones a proveedores.","source_resp":"Fuente: registros de invitaciones RFQ y cotizaciones de esta empresa.","min":"mínimo","median":"mediana","max":"máximo","latest":"última oferta","change":"variación"},
"zh":{"no":"未找到匹配的历史单价记录；未编造基准价格。","advice":"可将中位数作为谈判参考；谈判前请核实规格、数量和交付条件。","source":"来源：本公司的报价历史记录。","intro":"此指标仅反映对 RFQ 邀请的响应，不代表产品质量或准时交付评分。","empty":"没有供应商邀请历史记录。","source_resp":"来源：本公司的 RFQ 邀请和报价记录。","min":"最低","median":"中位数","max":"最高","latest":"最新报价","change":"变化"},
"hi":{"no":"मेल खाते ऐतिहासिक मूल्य रिकॉर्ड नहीं मिले; कोई संदर्भ मूल्य नहीं गढ़ा गया।","advice":"मध्यिका को बातचीत के संदर्भ के रूप में उपयोग करें और विनिर्देश, मात्रा तथा डिलीवरी शर्तें जाँचें।","source":"स्रोत: इस कंपनी का कोटेशन इतिहास।","intro":"यह केवल RFQ आमंत्रणों की प्रतिक्रिया दर्शाता है; गुणवत्ता या समय पर डिलीवरी का स्कोर नहीं है।","empty":"आपूर्तिकर्ता आमंत्रण का कोई इतिहास दर्ज नहीं है।","source_resp":"स्रोत: इस कंपनी के RFQ और कोटेशन रिकॉर्ड।","min":"न्यूनतम","median":"मध्यिका","max":"अधिकतम","latest":"नवीनतम प्रस्ताव","change":"परिवर्तन"},
"pt":{"no":"Nenhum preço histórico correspondente foi encontrado; nenhum preço de referência foi inventado.","advice":"Use a mediana como referência e verifique especificações, quantidades e condições de entrega antes de negociar.","source":"Fonte: histórico de cotações desta empresa.","intro":"Mede apenas a resposta aos convites RFQ; não avalia qualidade do produto nem pontualidade da entrega.","empty":"Não há histórico de convites a fornecedores.","source_resp":"Fonte: registros de convites RFQ e cotações desta empresa.","min":"mínimo","median":"mediana","max":"máximo","latest":"oferta mais recente","change":"variação"},
"ru":{"no":"Совпадающие исторические цены не найдены; эталонная цена не выдумывалась.","advice":"Используйте медиану как ориентир и проверьте спецификации, количество и условия поставки.","source":"Источник: история предложений этой компании.","intro":"Показатель отражает только ответы на приглашения RFQ, а не качество продукции или своевременность поставки.","empty":"История приглашений поставщикам не зарегистрирована.","source_resp":"Источник: записи приглашений RFQ и предложений этой компании.","min":"минимум","median":"медиана","max":"максимум","latest":"последнее предложение","change":"изменение"},
"de":{"no":"Keine passenden historischen Preise gefunden; es wurde kein Richtpreis erfunden.","advice":"Verwenden Sie den Median als Referenz und prüfen Sie Spezifikationen, Mengen und Lieferbedingungen.","source":"Quelle: Angebotshistorie dieses Unternehmens.","intro":"Misst nur Antworten auf RFQ-Einladungen, nicht Produktqualität oder pünktliche Lieferung.","empty":"Es ist kein Verlauf von Lieferanteneinladungen erfasst.","source_resp":"Quelle: RFQ-Einladungs- und Angebotsdaten dieses Unternehmens.","min":"Minimum","median":"Median","max":"Maximum","latest":"neuestes Angebot","change":"Änderung"},
"ja":{"no":"一致する過去の単価記録はありません。基準価格は作成していません。","advice":"中央値を交渉の参考にし、仕様、数量、納入条件を確認してください。","source":"出典：この会社の見積履歴。","intro":"RFQ 招待への応答のみを示し、製品品質や納期遵守の評価ではありません。","empty":"仕入先への招待履歴はありません。","source_resp":"出典：この会社の RFQ 招待および見積記録。","min":"最低","median":"中央値","max":"最高","latest":"最新見積","change":"変化"},
"ko":{"no":"일치하는 과거 단가 기록이 없습니다. 기준 가격을 만들어내지 않았습니다.","advice":"중앙값을 협상 참고값으로 사용하고 사양, 수량 및 납품 조건을 확인하세요.","source":"출처: 이 회사의 견적 이력.","intro":"RFQ 초대에 대한 응답만 나타내며 제품 품질이나 정시 납품 점수가 아닙니다.","empty":"공급업체 초대 기록이 없습니다.","source_resp":"출처: 이 회사의 RFQ 초대 및 견적 기록.","min":"최저","median":"중앙값","max":"최고","latest":"최신 견적","change":"변화"},
"it":{"no":"Nessun prezzo storico corrispondente trovato; non è stato inventato alcun prezzo di riferimento.","advice":"Usa la mediana come riferimento e verifica specifiche, quantità e condizioni di consegna.","source":"Fonte: storico delle offerte di questa azienda.","intro":"Misura solo le risposte agli inviti RFQ, non la qualità del prodotto o la puntualità delle consegne.","empty":"Nessuno storico degli inviti ai fornitori è registrato.","source_resp":"Fonte: registri degli inviti RFQ e delle offerte di questa azienda.","min":"minimo","median":"mediana","max":"massimo","latest":"ultima offerta","change":"variazione"},
"tr":{"no":"Eşleşen geçmiş fiyat bulunamadı; referans fiyat uydurulmadı.","advice":"Medyanı pazarlık referansı olarak kullanın; teknik özellikleri, miktarı ve teslimat koşullarını doğrulayın.","source":"Kaynak: bu şirketin teklif geçmişi.","intro":"Yalnızca RFQ davetlerine yanıtı ölçer; ürün kalitesi veya zamanında teslimat puanı değildir.","empty":"Tedarikçi davet geçmişi kaydedilmemiş.","source_resp":"Kaynak: bu şirketin RFQ davet ve teklif kayıtları.","min":"en düşük","median":"medyan","max":"en yüksek","latest":"en son teklif","change":"değişim"},
"id":{"no":"Tidak ditemukan harga historis yang cocok; tidak ada harga acuan yang dibuat-buat.","advice":"Gunakan median sebagai acuan negosiasi dan periksa spesifikasi, jumlah, serta ketentuan pengiriman.","source":"Sumber: riwayat penawaran perusahaan ini.","intro":"Hanya mengukur respons terhadap undangan RFQ; bukan penilaian kualitas produk atau ketepatan pengiriman.","empty":"Tidak ada riwayat undangan pemasok yang tercatat.","source_resp":"Sumber: catatan undangan RFQ dan penawaran perusahaan ini.","min":"terendah","median":"median","max":"tertinggi","latest":"penawaran terbaru","change":"perubahan"},
"ur":{"no":"مطابق تاریخی قیمت کا ریکارڈ نہیں ملا؛ کوئی فرضی حوالہ قیمت نہیں بنائی گئی۔","advice":"میڈین قیمت کو مذاکرات کے حوالے کے طور پر استعمال کریں اور تفصیلات، مقدار اور ترسیل کی شرائط کی تصدیق کریں۔","source":"ماخذ: اس کمپنی کی کوٹیشن کی تاریخ۔","intro":"یہ صرف RFQ دعوتوں کے جواب کی شرح ہے؛ مصنوعات کے معیار یا بروقت ترسیل کا اسکور نہیں۔","empty":"سپلائر دعوتوں کی کوئی تاریخ درج نہیں۔","source_resp":"ماخذ: اس کمپنی کے RFQ دعوت اور کوٹیشن ریکارڈ۔","min":"کم ترین","median":"میڈین","max":"زیادہ ترین","latest":"تازہ ترین پیشکش","change":"تبدیلی"},
"fa":{"no":"سابقه قیمت منطبق پیدا نشد؛ قیمت مرجعی ساختگی ایجاد نشده است.","advice":"میانه را مرجع مذاکره قرار دهید و مشخصات، مقدار و شرایط تحویل را بررسی کنید.","source":"منبع: تاریخچه پیشنهادهای این شرکت.","intro":"این شاخص فقط پاسخ به دعوت‌های RFQ را نشان می‌دهد و امتیاز کیفیت یا تحویل به‌موقع نیست.","empty":"سابقه‌ای از دعوت تأمین‌کنندگان ثبت نشده است.","source_resp":"منبع: سوابق دعوت RFQ و پیشنهادهای این شرکت.","min":"کمینه","median":"میانه","max":"بیشینه","latest":"آخرین پیشنهاد","change":"تغییر"},
"fil":{"no":"Walang tumugmang makasaysayang presyo; walang ginawang pekeng benchmark.","advice":"Gamitin ang median bilang sanggunian at tiyakin ang detalye, dami at kondisyon ng paghahatid.","source":"Pinagmulan: kasaysayan ng quotation ng kumpanyang ito.","intro":"Sinusukat lamang ang tugon sa mga imbitasyong RFQ; hindi ito marka ng kalidad o maagap na paghahatid.","empty":"Walang naitalang kasaysayan ng imbitasyon sa supplier.","source_resp":"Pinagmulan: mga tala ng RFQ invitation at quotation ng kumpanyang ito.","min":"pinakamababa","median":"median","max":"pinakamataas","latest":"pinakabagong alok","change":"pagbabago"},
"pl":{"no":"Nie znaleziono pasujących cen historycznych; nie utworzono fikcyjnej ceny referencyjnej.","advice":"Użyj mediany jako punktu odniesienia i sprawdź specyfikacje, ilości oraz warunki dostawy.","source":"Źródło: historia ofert tej firmy.","intro":"Wskaźnik mierzy wyłącznie odpowiedzi na zaproszenia RFQ; nie ocenia jakości ani terminowości dostaw.","empty":"Brak zarejestrowanej historii zaproszeń dostawców.","source_resp":"Źródło: rejestry zaproszeń RFQ i ofert tej firmy.","min":"minimum","median":"mediana","max":"maksimum","latest":"najnowsza oferta","change":"zmiana"},
"nl":{"no":"Geen overeenkomende historische prijzen gevonden; er is geen richtprijs verzonnen.","advice":"Gebruik de mediaan als onderhandelingsreferentie en controleer specificaties, aantallen en leveringsvoorwaarden.","source":"Bron: offertehistorie van dit bedrijf.","intro":"Meet uitsluitend reacties op RFQ-uitnodigingen; geen score voor productkwaliteit of tijdige levering.","empty":"Er is geen historie van leveranciersuitnodigingen geregistreerd.","source_resp":"Bron: RFQ-uitnodigings- en offertegegevens van dit bedrijf.","min":"laagste","median":"mediaan","max":"hoogste","latest":"recentste offerte","change":"verandering"},
"cs":{"no":"Nebyly nalezeny odpovídající historické ceny; referenční cena nebyla vymyšlena.","advice":"Použijte medián jako podklad pro jednání a ověřte specifikace, množství a dodací podmínky.","source":"Zdroj: historie nabídek této společnosti.","intro":"Ukazatel měří pouze reakce na pozvánky RFQ; nehodnotí kvalitu výrobku ani včasnost dodání.","empty":"Historie pozvánek dodavatelům není zaznamenána.","source_resp":"Zdroj: záznamy pozvánek RFQ a nabídek této společnosti.","min":"minimum","median":"medián","max":"maximum","latest":"nejnovější nabídka","change":"změna"},
"sv":{"no":"Inga matchande historiska priser hittades; inget riktpris har hittats på.","advice":"Använd medianen som förhandlingsreferens och kontrollera specifikationer, kvantiteter och leveransvillkor.","source":"Källa: företagets offerthistorik.","intro":"Mäter endast svar på RFQ-inbjudningar; det är inget betyg på produktkvalitet eller leverans i tid.","empty":"Ingen historik över leverantörsinbjudningar finns registrerad.","source_resp":"Källa: företagets RFQ-inbjudningar och offerter.","min":"lägsta","median":"median","max":"högsta","latest":"senaste offert","change":"förändring"}
}
_REPORT_TERMS = {
"es":{"observations":"observaciones","from":"de","responses":"respuestas","quotes":"cotizaciones","avg":"plazo medio indicado","no_lead":"plazo no registrado","change":"Variación","affected":"Artículos afectados"},
"zh":{"observations":"条记录","from":"来自","responses":"响应","quotes":"份报价","avg":"申报平均交货期","no_lead":"未记录交货期","change":"变化","affected":"受影响物料"},
"hi":{"observations":"अवलोकन","from":"से","responses":"प्रतिक्रियाएँ","quotes":"कोटेशन","avg":"बताई गई औसत आपूर्ति अवधि","no_lead":"आपूर्ति अवधि दर्ज नहीं","change":"परिवर्तन","affected":"प्रभावित आइटम"},
"pt":{"observations":"observações","from":"de","responses":"respostas","quotes":"cotações","avg":"prazo médio informado","no_lead":"prazo não registrado","change":"Variação","affected":"Itens afetados"},
"ru":{"observations":"наблюдений","from":"от","responses":"ответов","quotes":"предложений","avg":"указанный средний срок поставки","no_lead":"срок поставки не указан","change":"Изменение","affected":"Затронутые позиции"},
"de":{"observations":"Beobachtungen","from":"von","responses":"Antworten","quotes":"Angebote","avg":"angegebene durchschnittliche Lieferzeit","no_lead":"Lieferzeit nicht erfasst","change":"Veränderung","affected":"Betroffene Artikel"},
"ja":{"observations":"件の記録","from":"提供元","responses":"回答","quotes":"件の見積","avg":"申告された平均納期","no_lead":"納期未記録","change":"変化","affected":"該当品目"},
"ko":{"observations":"건의 기록","from":"제출 업체","responses":"응답","quotes":"건의 견적","avg":"기재된 평균 납기","no_lead":"납기 미기록","change":"변동","affected":"해당 품목"},
"it":{"observations":"osservazioni","from":"da","responses":"risposte","quotes":"offerte","avg":"tempo medio dichiarato","no_lead":"tempo di consegna non registrato","change":"Variazione","affected":"Articoli interessati"},
"tr":{"observations":"gözlem","from":"tedarikçi","responses":"yanıt","quotes":"teklif","avg":"belirtilen ortalama teslim süresi","no_lead":"teslim süresi kaydedilmedi","change":"Değişim","affected":"Etkilenen kalemler"},
"id":{"observations":"observasi","from":"dari","responses":"respons","quotes":"penawaran","avg":"rata-rata waktu pengiriman yang dinyatakan","no_lead":"waktu pengiriman tidak tercatat","change":"Perubahan","affected":"Item terdampak"},
"ur":{"observations":"ریکارڈ","from":"کی طرف سے","responses":"جوابات","quotes":"کوٹیشنز","avg":"بتائی گئی اوسط ترسیلی مدت","no_lead":"ترسیلی مدت درج نہیں","change":"تبدیلی","affected":"متاثرہ اشیا"},
"fa":{"observations":"مشاهده","from":"از","responses":"پاسخ","quotes":"پیشنهاد","avg":"میانگین زمان تحویل اعلام‌شده","no_lead":"زمان تحویل ثبت نشده","change":"تغییر","affected":"اقلام تحت تأثیر"},
"fil":{"observations":"obserbasyon","from":"mula kay","responses":"sagot","quotes":"quotation","avg":"iniulat na karaniwang lead time","no_lead":"hindi naitala ang lead time","change":"Pagbabago","affected":"Mga apektadong item"},
"pl":{"observations":"obserwacji","from":"od","responses":"odpowiedzi","quotes":"ofert","avg":"deklarowany średni czas dostawy","no_lead":"brak danych o czasie dostawy","change":"Zmiana","affected":"Pozycje objęte"},
"nl":{"observations":"waarnemingen","from":"van","responses":"reacties","quotes":"offertes","avg":"opgegeven gemiddelde levertijd","no_lead":"levertijd niet geregistreerd","change":"Verandering","affected":"Betrokken artikelen"},
"cs":{"observations":"záznamů","from":"od","responses":"odpovědí","quotes":"nabídek","avg":"uvedená průměrná dodací lhůta","no_lead":"dodací lhůta není zaznamenána","change":"Změna","affected":"Dotčené položky"},
"sv":{"observations":"observationer","from":"från","responses":"svar","quotes":"offerter","avg":"angiven genomsnittlig ledtid","no_lead":"ledtid saknas","change":"Förändring","affected":"Berörda artiklar"}
}
def _report_term(language: str, key: str, fallback: str) -> str:
    return _REPORT_TERMS.get(language, {}).get(key, fallback)


def _analysis_label(language: str, key: str, fallback: str) -> str:
    return _ANALYSIS_LABELS.get(language, {}).get(key, fallback)

def _price_intelligence_answer(db, company_id: str, message: str, language: str):
    """Compare only recorded quote lines, scoped to this tenant and same unit/currency."""
    from app.procurement.models import ProcurementQuotationItem, ProcurementRFQItem
    rows = db.execute(
        select(ProcurementQuotationItem, ProcurementQuotation, ProcurementRFQItem, ProcurementSupplier)
        .join(ProcurementQuotation, ProcurementQuotation.id == ProcurementQuotationItem.quotation_id)
        .join(ProcurementRFQItem, ProcurementRFQItem.id == ProcurementQuotationItem.rfq_item_id)
        .join(ProcurementRFQSupplier, ProcurementRFQSupplier.id == ProcurementQuotation.rfq_supplier_id)
        .join(ProcurementRFQ, ProcurementRFQ.id == ProcurementRFQSupplier.rfq_id)
        .join(ProcurementSupplier, ProcurementSupplier.id == ProcurementRFQSupplier.supplier_id)
        .where(ProcurementRFQ.company_id == company_id)
        .order_by(ProcurementQuotation.received_at.desc()).limit(500)
    ).all()
    stop = {"the","for","and","show","compare","historical","history","prices","price","benchmark","negotiate","negotiation","analyse","analyze","our","latest","supplier","suppliers","سعر","الأسعار","السعر","تاريخية","التاريخية","قارن","تحليل","حلل","تفاوض","الموردين","المورد","prix","historiques","historique","comparer","analyse","négocier","precio","precios","histórico","históricos","comparar","negociación","采购","价格","历史","比较","कीमत","कीमतों","ऐतिहासिक","तुलना","preço","preços","histórico","históricos","сравнить","цены","исторические","preis","preise","historische","vergleich","価格","過去","比較","가격","과거","비교","prezzo","prezzi","storico","storici","fiyat","geçmiş","harga","historis","perbandingan","قیمت","تاریخی","مقایسه","cena","ceny","historyczna","historische","prijzen","historiska","priser"}
    tokens = [t for t in re.findall(r"[a-zA-Z0-9\u0600-\u06FF]+", (message or "").casefold()) if len(t)>2 and t not in stop]
    grouped = defaultdict(list)
    for line, quote, rfq_item, supplier in rows:
        desc = (line.quoted_description or rfq_item.item_description or "").strip()
        if tokens and not any(t in desc.casefold() for t in tokens): continue
        key = (re.sub(r"\s+", " ", desc.casefold()), (line.unit or "").casefold(), (line.currency or quote.currency or "").upper())
        grouped[key].append((float(line.unit_price), supplier.name, quote.received_at, desc))
    if not grouped:
        msg = ("No matching historical unit-price records were found. No benchmark was invented." if language=="en" else "Aucun historique de prix correspondant n'est enregistré ; aucun prix de référence n'a été inventé." if language=="fr" else "لا توجد سجلات أسعار تاريخية مطابقة؛ لم يتم اختلاق أي سعر مرجعي." if language=="ar" else _analysis_label(language, "no", "No matching historical unit-price records were found."))
        return {"answer": msg, "source":"company_quotation_history"}
    chosen = sorted(grouped.values(), key=lambda x:(len(x),max((r[2] for r in x if r[2]),default=datetime.min)), reverse=True)[:5]
    out = []
    for values in chosen:
        prices=sorted(v[0] for v in values); n=len(prices)
        median=prices[n//2] if n%2 else (prices[n//2-1]+prices[n//2])/2
        old=min(values,key=lambda v:v[2] or datetime.min); new=max(values,key=lambda v:v[2] or datetime.min)
        delta=((new[0]-old[0])/old[0]*100) if old[0] else None
        desc=new[3]; unit=next((k[1] for k,v in grouped.items() if v is values),"")
        currency=next((k[2] for k,v in grouped.items() if v is values),"")
        labels = _ANALYSIS_LABELS.get(language, {})
        out.append(
            f"{desc} ({currency}/{unit}): {n} {_report_term(language, 'observations', 'observations')}; "
            f"{labels.get('min', 'low')} {prices[0]:g}, {labels.get('median', 'median')} {median:g}, "
            f"{labels.get('max', 'high')} {prices[-1]:g}; {labels.get('latest', 'latest')} {new[0]:g} "
            f"{_report_term(language, 'from', 'from')} {new[1]}."
            + (f" {_report_term(language, 'change', 'Change')}: {delta:+.1f}%." if delta is not None and n>1 else "")
        )
    advice = ("Use the median as a discussion reference; verify specifications, quantity, dates and delivery terms before negotiating." if language=="en" else "Utilisez la médiane comme repère et vérifiez les spécifications, quantités et conditions avant négociation." if language=="fr" else "استخدم السعر الوسيط كمرجع تفاوضي، وتحقق من تطابق المواصفات والكميات وشروط التسليم أولاً." if language=="ar" else _analysis_label(language, "advice", "Use the median as a discussion reference; verify specifications and delivery terms before negotiating."))
    out.append(advice)
    out.append("Source: company quotation line-item history." if language=="en" else "Source : historique des lignes de devis de cette entreprise." if language=="fr" else "المصدر: سجل بنود عروض الأسعار الخاص بهذه الشركة." if language=="ar" else _analysis_label(language, "source", "Source: company quotation history."))
    return {"answer":"\\n".join(out),"source":"company_quotation_history"}


def _supplier_responsiveness_answer(db, company_id: str, language: str):
    """Report invitation response metrics, not unsupported quality/delivery ratings."""
    rows=db.execute(
        select(ProcurementSupplier.name, func.count(ProcurementRFQSupplier.id),
               func.sum(case((ProcurementRFQSupplier.responded_at.is_not(None),1),else_=0)),
               func.count(ProcurementQuotation.id), func.avg(ProcurementQuotation.delivery_days))
        .join(ProcurementRFQSupplier,ProcurementRFQSupplier.supplier_id==ProcurementSupplier.id)
        .join(ProcurementRFQ,ProcurementRFQ.id==ProcurementRFQSupplier.rfq_id)
        .outerjoin(ProcurementQuotation,ProcurementQuotation.rfq_supplier_id==ProcurementRFQSupplier.id)
        .where(ProcurementSupplier.company_id==company_id,ProcurementRFQ.company_id==company_id)
        .group_by(ProcurementSupplier.id,ProcurementSupplier.name).order_by(ProcurementSupplier.name).limit(100)
    ).all()
    if not rows:
        return {"answer":"No supplier invitation history is recorded." if language=="en" else "Aucun historique d'invitation fournisseur n'est enregistré." if language=="fr" else "لا توجد سجلات تاريخية لدعوات الموردين." if language=="ar" else _analysis_label(language, "empty", "No supplier invitation history is recorded."),"source":"company_supplier_responsiveness"}
    rows=sorted(rows,key=lambda r:((int(r[2] or 0)/int(r[1])) if r[1] else 0,int(r[3] or 0)),reverse=True)
    out=["RFQ invitation responsiveness only — this is not a product-quality or on-time-delivery score." if language=="en" else "Réactivité aux invitations RFQ uniquement — ce n'est pas une note de qualité ni de ponctualité." if language=="fr" else "مؤشر استجابة لدعوات RFQ فقط — وليس تقييماً لجودة المنتج أو الالتزام الفعلي بالتسليم." if language=="ar" else _analysis_label(language, "intro", "RFQ invitation responsiveness only; not a quality or delivery score.")]
    for name,invited,responded,quotes,avg_days in rows[:10]:
        rate=(int(responded or 0)/int(invited)*100) if invited else 0
        out.append(
            f"{name}: {int(responded or 0)}/{int(invited)} {_report_term(language, 'responses', 'responses')} "
            f"({rate:.0f}%), {int(quotes or 0)} {_report_term(language, 'quotes', 'quotations')}; "
            + (f"{_report_term(language, 'avg', 'stated average lead time')} {float(avg_days):.1f} days."
               if avg_days is not None else _report_term(language, 'no_lead', 'lead time not recorded') + ".")
        )
    out.append("Source: company RFQ invitation and quotation records." if language=="en" else "Source : registres des invitations RFQ et des offres de cette entreprise." if language=="fr" else "المصدر: سجلات دعوات RFQ وعروض الأسعار الخاصة بهذه الشركة." if language=="ar" else _analysis_label(language, "source_resp", "Source: company RFQ invitation and quotation records."))
    return {"answer":"\\n".join(out),"source":"company_supplier_responsiveness"}


_OP_TEXT = {
"es":("Proveedores activos registrados","registro de proveedores de esta empresa","Cotizaciones de proveedores recibidas","registro de cotizaciones","Órdenes de compra","registro de órdenes de compra","Artículos activos en inventario","Artículos en el nivel mínimo o por debajo","artículos y saldos de inventario de esta empresa"),
"zh":("已登记的活跃供应商","本公司的供应商登记册","已收到的供应商报价","报价登记册","采购订单","本公司的采购订单登记册","活跃库存物料","库存达到或低于最低水平的物料","本公司的库存物料及余额"),
"hi":("पंजीकृत सक्रिय आपूर्तिकर्ता","इस कंपनी का आपूर्तिकर्ता रजिस्टर","प्राप्त आपूर्तिकर्ता कोटेशन","कोटेशन रजिस्टर","खरीद आदेश","इस कंपनी का खरीद आदेश रजिस्टर","सक्रिय इन्वेंटरी आइटम","न्यूनतम स्तर पर या उससे नीचे के आइटम","इस कंपनी के इन्वेंटरी आइटम और शेष मात्रा"),
"pt":("Fornecedores ativos cadastrados","cadastro de fornecedores desta empresa","Cotações de fornecedores recebidas","registro de cotações","Pedidos de compra","registro de pedidos de compra desta empresa","Itens ativos no estoque","Itens no nível mínimo ou abaixo dele","itens e saldos de estoque desta empresa"),
"ru":("Зарегистрированные активные поставщики","реестр поставщиков этой компании","Полученные предложения поставщиков","реестр предложений","Заказы на закупку","реестр заказов на закупку этой компании","Активные складские позиции","Позиции на минимальном уровне или ниже","складские позиции и остатки этой компании"),
"de":("Registrierte aktive Lieferanten","Lieferantenregister dieses Unternehmens","Eingegangene Lieferantenangebote","Angebotsregister","Bestellungen","Bestellregister dieses Unternehmens","Aktive Lagerartikel","Artikel auf oder unter dem Mindestbestand","Lagerartikel und Bestände dieses Unternehmens"),
"ja":("登録済みの有効な仕入先","この会社の仕入先台帳","受領した仕入先見積","見積台帳","発注書","この会社の発注台帳","有効な在庫品目","最低在庫数以下の品目","この会社の在庫品目と在庫残高"),
"ko":("등록된 활성 공급업체","이 회사의 공급업체 등록부","접수된 공급업체 견적","견적 등록부","구매 주문","이 회사의 구매 주문 등록부","활성 재고 품목","최소 재고 수준 이하 품목","이 회사의 재고 품목 및 잔량"),
"it":("Fornitori attivi registrati","registro fornitori di questa azienda","Offerte dei fornitori ricevute","registro delle offerte","Ordini di acquisto","registro ordini di acquisto di questa azienda","Articoli attivi in magazzino","Articoli al livello minimo o inferiore","articoli e saldi di magazzino di questa azienda"),
"tr":("Kayıtlı aktif tedarikçiler","bu şirketin tedarikçi kaydı","Alınan tedarikçi teklifleri","teklif kaydı","Satın alma siparişleri","bu şirketin satın alma siparişi kaydı","Aktif stok kalemleri","Minimum stok seviyesinde veya altındaki kalemler","bu şirketin stok kalemleri ve bakiyeleri"),
"id":("Pemasok aktif terdaftar","daftar pemasok perusahaan ini","Penawaran pemasok yang diterima","daftar penawaran","Pesanan pembelian","daftar pesanan pembelian perusahaan ini","Item inventaris aktif","Item pada atau di bawah stok minimum","item dan saldo inventaris perusahaan ini"),
"ur":("رجسٹرڈ فعال سپلائرز","اس کمپنی کا سپلائر رجسٹر","موصولہ سپلائر کوٹیشنز","کوٹیشن رجسٹر","خریداری کے آرڈرز","اس کمپنی کا خریداری آرڈر رجسٹر","فعال اسٹاک آئٹمز","کم از کم سطح یا اس سے کم والے آئٹمز","اس کمپنی کے اسٹاک آئٹمز اور بیلنس"),
"fa":("تأمین‌کنندگان فعال ثبت‌شده","دفتر ثبت تأمین‌کنندگان این شرکت","پیشنهادهای دریافتی تأمین‌کنندگان","دفتر پیشنهادها","سفارش‌های خرید","دفتر سفارش‌های خرید این شرکت","اقلام فعال موجودی","اقلام در سطح حداقل یا پایین‌تر","اقلام و مانده موجودی این شرکت"),
"fil":("Mga rehistradong aktibong supplier","talaan ng supplier ng kumpanyang ito","Mga natanggap na quotation ng supplier","talaan ng quotation","Mga purchase order","talaan ng purchase order ng kumpanyang ito","Mga aktibong item sa imbentaryo","Mga item na nasa minimum o mas mababa","mga item at balanse ng imbentaryo ng kumpanyang ito"),
"pl":("Zarejestrowani aktywni dostawcy","rejestr dostawców tej firmy","Otrzymane oferty dostawców","rejestr ofert","Zamówienia zakupu","rejestr zamówień zakupu tej firmy","Aktywne pozycje magazynowe","Pozycje na poziomie minimalnym lub poniżej","pozycje i stany magazynowe tej firmy"),
"nl":("Geregistreerde actieve leveranciers","leveranciersregister van dit bedrijf","Ontvangen leveranciersoffertes","offerteregister","Inkooporders","inkooporderregister van dit bedrijf","Actieve voorraadartikelen","Artikelen op of onder het minimumvoorraadniveau","voorraadartikelen en saldi van dit bedrijf"),
"cs":("Registrovaní aktivní dodavatelé","registr dodavatelů této společnosti","Přijaté nabídky dodavatelů","registr nabídek","Nákupní objednávky","registr nákupních objednávek této společnosti","Aktivní skladové položky","Položky na minimální úrovni nebo pod ní","skladové položky a zůstatky této společnosti"),
"sv":("Registrerade aktiva leverantörer","företagets leverantörsregister","Mottagna leverantörsofferter","offertregister","Inköpsorder","företagets inköpsorderregister","Aktiva lagerartiklar","Artiklar på eller under miniminivån","företagets lagerartiklar och lagersaldon")
}

_ROLE_DENIED = {
"ar":"دورك الحالي لا يسمح بالاطلاع على بيانات المشتريات التشغيلية. يرجى التواصل مع مدير المشتريات.",
"en":"Your current role is not authorized to view procurement operational data. Contact your procurement manager.",
"fr":"Votre rôle actuel ne permet pas de consulter les données opérationnelles des achats. Contactez le responsable des achats.",
"es":"Su función actual no permite consultar los datos operativos de compras. Póngase en contacto con el responsable de compras.",
"zh":"您当前的角色无权查看采购运营数据。请联系采购经理。",
"hi":"आपकी वर्तमान भूमिका को खरीद संबंधी परिचालन डेटा देखने की अनुमति नहीं है। खरीद प्रबंधक से संपर्क करें।",
"pt":"Sua função atual não está autorizada a consultar dados operacionais de compras. Entre em contato com o gerente de compras.",
"ru":"Ваша текущая роль не позволяет просматривать операционные данные закупок. Обратитесь к руководителю отдела закупок.",
"de":"Ihre aktuelle Rolle ist nicht berechtigt, operative Beschaffungsdaten einzusehen. Wenden Sie sich an die Einkaufsleitung.",
"ja":"現在の役割では調達の運用データを閲覧できません。調達マネージャーにお問い合わせください。",
"ko":"현재 역할에는 구매 운영 데이터를 조회할 권한이 없습니다. 구매 관리자에게 문의하세요.",
"it":"Il tuo ruolo attuale non è autorizzato a visualizzare i dati operativi degli acquisti. Contatta il responsabile acquisti.",
"tr":"Mevcut rolünüz satın alma operasyon verilerini görüntüleme yetkisine sahip değil. Satın alma yöneticinizle iletişime geçin.",
"id":"Peran Anda saat ini tidak berwenang melihat data operasional pengadaan. Hubungi manajer pengadaan.",
"ur":"آپ کے موجودہ کردار کو خریداری کا عملی ڈیٹا دیکھنے کی اجازت نہیں۔ خریداری مینیجر سے رابطہ کریں۔",
"fil":"Walang pahintulot ang kasalukuyan mong tungkulin na tingnan ang datos ng procurement. Makipag-ugnayan sa procurement manager.",
"fa":"نقش فعلی شما مجاز به مشاهده داده‌های عملیاتی خرید نیست. با مدیر خرید تماس بگیرید.",
"pl":"Twoja obecna rola nie uprawnia do przeglądania danych operacyjnych zakupów. Skontaktuj się z kierownikiem zakupów.",
"nl":"Uw huidige rol geeft geen toegang tot operationele inkoopgegevens. Neem contact op met de inkoopmanager.",
"cs":"Vaše aktuální role nemá oprávnění zobrazit provozní údaje nákupu. Obraťte se na vedoucího nákupu.",
"sv":"Din nuvarande roll har inte behörighet att visa operativa inköpsdata. Kontakta inköpschefen."
}
_STATUS_LABELS = {
"es":{"breakdown":"Desglose por estado","none":"ninguno","source":"Fuente"},
"zh":{"breakdown":"状态分布","none":"无","source":"来源"},
"hi":{"breakdown":"स्थिति के अनुसार विवरण","none":"कोई नहीं","source":"स्रोत"},
"pt":{"breakdown":"Detalhamento por status","none":"nenhum","source":"Fonte"},
"ru":{"breakdown":"Распределение по статусам","none":"нет","source":"Источник"},
"de":{"breakdown":"Statusübersicht","none":"keine","source":"Quelle"},
"ja":{"breakdown":"ステータス内訳","none":"なし","source":"出典"},
"ko":{"breakdown":"상태별 내역","none":"없음","source":"출처"},
"it":{"breakdown":"Dettaglio per stato","none":"nessuno","source":"Fonte"},
"tr":{"breakdown":"Duruma göre dağılım","none":"yok","source":"Kaynak"},
"id":{"breakdown":"Rincian status","none":"tidak ada","source":"Sumber"},
"ur":{"breakdown":"حیثیت کے لحاظ سے تفصیل","none":"کوئی نہیں","source":"ماخذ"},
"fa":{"breakdown":"تفکیک بر اساس وضعیت","none":"هیچ‌کدام","source":"منبع"},
"fil":{"breakdown":"Pagkakahati ayon sa status","none":"wala","source":"Pinagmulan"},
"pl":{"breakdown":"Podział według statusu","none":"brak","source":"Źródło"},
"nl":{"breakdown":"Uitsplitsing naar status","none":"geen","source":"Bron"},
"cs":{"breakdown":"Rozdělení podle stavu","none":"žádné","source":"Zdroj"},
"sv":{"breakdown":"Fördelning efter status","none":"inga","source":"Källa"}
}
def _status_text(language: str, key: str, fallback: str) -> str:
    return _STATUS_LABELS.get(language, {}).get(key, fallback)


def _role_denied(language: str) -> str:
    return _ROLE_DENIED.get(language, _ROLE_DENIED["en"])



def _is_purchase_strategy_request(message: str) -> bool:
    """Broad, typo-tolerant intent recognition for procurement strategy and improvement."""
    import difflib
    import unicodedata

    raw = (message or "").casefold()
    normalized = unicodedata.normalize("NFKD", raw)
    # Remove accent marks from Latin words only. Preserve combining vowel signs
    # and viramas in Indic scripts; stripping those makes Hindi keywords unmatchable.
    cleaned = []
    previous_base_latin = False
    for ch in normalized:
        if unicodedata.category(ch).startswith("M"):
            if not previous_base_latin:
                cleaned.append(ch)
            continue
        cleaned.append(ch if (ch.isalnum() or ch.isspace() or ch == "_") else " ")
        previous_base_latin = ch.isalpha() and "LATIN" in unicodedata.name(ch, "")
    # NFKD helps compare Latin accents, but decomposes Hangul syllables into Jamo.
    # Recompose the cleaned string so Korean keywords remain searchable.
    q = unicodedata.normalize("NFC", " ".join("".join(cleaned).split()))
    domain_terms = (
        "procurement", "procuremnet", "procuremnt", "purchasing", "purchase", "purcahse",
        "purchse", "sourcing", "strategic sourcing", "buying", "inventory", "inventroy",
        "stock", "supply chain", "supply management", "category management", "contract", "contracts", "tender", "tenders", "vendor management", "supplier management", "materials management", "supplier", "suppliers", "vendor", "vendors", "supply", "supply chain", "procurement function", "purchasing function", "purchasing department", "supply continuity",
        "compras", "approvisionnement", "achats", "procurement", "采购", "खरीद", "खरीदारी", "закуп", "einkauf",
        "beschaffung", "調達", "구매", "공급", "供应", "供应链", "供应商", "आपूर्ति", "suministro", "lieferant", "lieferanten", "lieferkette", "lieferketten", "versorgung", "pasokan", "pemasok", "acquisti", "satın alma", "pengadaan",
        "خریداری", "خرید", "تأمین", "تامین", "تدارکات", "مشتريات", "الشراء", "التوريد", "المخزون", "الشراء والتوريد",
        "zakup", "inkoop", "inköp", "inkop",
    )
    strategy_terms = (
        "strategy", "strategic", "strategies", "stratgey", "stratagy", "stratagy",
        "plan", "planning", "roadmap", "approach", "framework", "policy", "action plan", "plan d achats", "plan des achats", "plan de compras", "plano de compras", "strategie achat", "estrategia de compras", "estrategia de adquisiciones", "einkaufsplan", "beschaffungsplan", "einkaufsstrategie", "beschaffungsstrategie", "закупочный план", "стратегия закупок", "खरीद योजना", "खरीद रणनीति", "구매 전략", "조달 전략", "調達計画", "調達戦略", "采购计划", "采购策略", "satın alma planı", "satın alma stratejisi", "inkoopplan", "inkoopstrategie", "inköpsplan", "inköpsstrategi", "inkopsplan", "inkopsstrategi", "strategia acquisti", "strategia di acquisto", "strategia zakupowa", "strategia zakupów",
        "improve", "improvement", "optimize", "optimise", "optimization", "optimisation",
        "reduce cost", "reduce costs", "cost reduction", "cost saving", "savings", "spend management", "spend optimization", "spend optimisation", "efficiency", "efficient", "best practices", "procurement excellence", "procurement transformation", "risk mitigation", "supplier development", "value for money", "contract strategy", "tender strategy",
        "supplier strategy", "sourcing strategy", "procurement policy", "purchasing policy",
        "استراتيجية", "استراتيجي", "استراتيجيه", "خطة", "خطه", "تخطيط", "تحسين",
        "تطوير", "رفع الكفاءة", "كفاءة المشتريات", "تحسين عمليات الشراء", "استراتيجية التوريد", "تطوير التوريد", "إدارة التكاليف", "ترشيد الإنفاق", "أفضل الممارسات", "تقليل المصاريف", "خفض التكاليف", "ترشيد التكاليف", "تقليل التكلفة", "توفير التكاليف",
        "سياسة المشتريات", "سياسة الشراء", "إدارة الإنفاق", "إدارة الموردين",
        "stratégie", "strategie", "planification", "planification stratégique", "feuille de route", "améliorer", "ameliorer", "efficacité", "efficacite", "optimisation des achats", "réduction des coûts", "reduction des couts", "réduire les coûts", "reduire les couts",
        "estrategia", "planificación", "planificacion", "mejorar", "eficiencia", "optimización de compras", "optimizacion de compras", "reducir costos", "采购策略", "采购计划",
        "采购优化", "采购效率", "供应商管理策略", "降低采购成本", "खरीद रणनीति", "खरीद योजना", "खरीद दक्षता", "लागत कम",
        "закупочная стратегия", "план закупок", "снижение затрат", "einkaufsstrategie",
        "beschaffungsstrategie", "調達戦略", "調達計画", "구매 전략", "구매 계획",
        "strategia acquisti", "strategia di approvvigionamento", "satın alma stratejisi",
        "satın alma planı", "strategi pengadaan", "rencana pengadaan",
        "خریداری کی حکمت عملی", "خریداری کا منصوبہ", "برنامه راهبردی", "راهبرد", "راهبردی", "بهینه سازی خرید", "کاهش هزینه خرید", "strategia zakupowa",
        "inkoopstrategie", "inkoopplan", "inköpsstrategi", "inköpsplan",
    )
    # Recognize procurement transformation requests even when users do not say
    # the literal word "strategy". These are management-level intents, not generic
    # questions, and must enter the evidence-backed strategy workflow.
    capability_terms = (
        "build a procurement function", "build procurement function",
        "build a purchasing function", "establish a procurement", "establish a purchasing", "establish a purchasing department", "establish a procurement department", "establish procurement", "establish purchasing", "set up a procurement department", "set up a purchasing department",
        "set up procurement", "set up purchasing", "design procurement", "design purchasing",
        "procurement operating model", "purchasing operating model", "procurement governance",
        "purchasing governance", "procurement maturity", "procurement transformation",
        "supplier diversification", "diversify suppliers", "supplier base", "single source",
        "single-source", "supply continuity", "continuity of supply", "supply resilience",
        "supply chain resilience", "supply disruption", "critical materials strategy",
        "category management plan", "category sourcing", "category strategy",
        "strategic purchasing function", "strategic procurement function",
        "استمرارية التوريد", "استمرارية الإمداد", "تنويع الموردين",
        "بناء إدارة المشتريات", "تأسيس إدارة المشتريات", "تأسيس المشتريات",
        "حوكمة المشتريات", "حوكمة الإنفاق", "نموذج تشغيل المشتريات",
        "تطوير سلسلة الإمداد", "مرونة سلسلة التوريد", "مخاطر سلسلة الإمداد",
        "continuite de l'approvisionnement", "continuite des approvisionnements",
        "diversification des fournisseurs", "gouvernance des achats",
        "modele operationnel achats", "transformation des achats",
        "continuidad del suministro", "diversificación de proveedores",
        "gobernanza de compras", "transformación de compras",
        "lieferkettenresilienz", "versorgungssicherheit", "lieferantendiversifizierung",
        "Einkaufsorganisation aufbauen", "Beschaffungsorganisation aufbauen",
        "fornecimento continuo", "diversificacao de fornecedores", "continuidade do fornecimento",
        "governanca de compras", "transformacao de compras",
        "continuita delle forniture", "diversificazione dei fornitori",
        "tedarik surekliligi", "tedarikci cesitlendirme",
        "keberlanjutan pasokan", "diversifikasi pemasok",
        "आपूर्ति निरंतरता", "आपूर्तिकर्ता विविधीकरण",
        "供应连续性", "供应商多元化", "采购治理",
        "調達の継続性", "サプライヤーの多様化",
        "공급 연속성", "공급업체 다변화",
        "تدارکات کا تسلسل", "سپلائرز میں تنوع",
        "تداوم تأمین", "تنوع تأمین‌کنندگان",
    )
    has_domain = any(term in q for term in domain_terms)
    if has_domain and any(term in q for term in capability_terms):
        return True
    tokens = q.split()
    fuzzy_domain = any(
        difflib.get_close_matches(token, ("purchase", "procurement", "sourcing", "inventory"), n=1, cutoff=0.76)
        for token in tokens if len(token) >= 6
    )
    if not (has_domain or fuzzy_domain):
        return False
    if any(term in q for term in strategy_terms):
        return True
    fuzzy_strategy = any(
        difflib.get_close_matches(token, ("strategy", "planning", "roadmap", "optimization"), n=1, cutoff=0.76)
        for token in tokens if len(token) >= 6
    )
    return fuzzy_strategy or any(phrase in q for phrase in (
        "how can we improve", "how to improve", "make better", "be more efficient",
        "reduce our costs", "save money", "خفض", "تحسين", "تطوير", "améliorer",
        "mejorar", "verbessern", "migliorare", "iyilestir",
    ))


def _purchase_strategy_answer(db, company_id: str, language: str):
    """Create a decision-ready strategy from tenant-scoped operational evidence."""
    from app.procurement.inventory_models import InventoryBalance, InventoryItem, InventoryReceipt, ManualInventoryReceipt
    from app.procurement.models import (
        ProcurementSupplier, ProcurementRFQ, ProcurementQuotation,
        ProcurementRFQSupplier,
    )
    from app.procurement.purchase_orders import PurchaseOrder, PurchaseOrderItem
    from app.procurement.manual_purchase_orders import ManualPurchaseOrder, ManualPurchaseOrderItem

    items = db.scalars(
        select(InventoryItem).where(
            InventoryItem.company_id == company_id,
            InventoryItem.is_active.is_(True),
        ).order_by(InventoryItem.name.asc()).limit(1000)
    ).all()
    balances = db.execute(
        select(InventoryBalance.item_id, func.sum(InventoryBalance.quantity))
        .where(InventoryBalance.company_id == company_id)
        .group_by(InventoryBalance.item_id)
    ).all()
    on_hand = {item_id: float(qty or 0) for item_id, qty in balances}
    low = [
        (item.name, on_hand.get(item.id, 0.0), float(item.minimum_stock or 0), item.unit)
        for item in items
        if float(item.minimum_stock or 0) > 0
        and on_hand.get(item.id, 0.0) <= float(item.minimum_stock or 0)
    ]
    suppliers = int(db.scalar(select(func.count(ProcurementSupplier.id)).where(
        ProcurementSupplier.company_id == company_id,
        ProcurementSupplier.is_active.is_(True),
    )) or 0)
    rfqs = int(db.scalar(select(func.count(ProcurementRFQ.id)).where(
        ProcurementRFQ.company_id == company_id,
    )) or 0)
    invitations = int(db.scalar(
        select(func.count(ProcurementRFQSupplier.id))
        .join(ProcurementRFQ, ProcurementRFQ.id == ProcurementRFQSupplier.rfq_id)
        .where(ProcurementRFQ.company_id == company_id)
    ) or 0)
    quotes = int(db.scalar(
        select(func.count(ProcurementQuotation.id))
        .join(ProcurementRFQSupplier, ProcurementRFQSupplier.id == ProcurementQuotation.rfq_supplier_id)
        .join(ProcurementRFQ, ProcurementRFQ.id == ProcurementRFQSupplier.rfq_id)
        .where(ProcurementRFQ.company_id == company_id)
    ) or 0)
    # NOVA has two legitimate PO workflows: RFQ/award POs and manually created POs.
    # Include both; otherwise the strategy can incorrectly report zero purchasing activity.
    regular_orders = int(db.scalar(select(func.count(PurchaseOrder.id)).where(
        PurchaseOrder.company_id == company_id,
    )) or 0)
    manual_orders = int(db.scalar(select(func.count(ManualPurchaseOrder.id)).where(
        ManualPurchaseOrder.company_id == company_id,
    )) or 0)
    orders = regular_orders + manual_orders
    regular_receipts = int(db.scalar(select(func.count(InventoryReceipt.id)).where(
        InventoryReceipt.company_id == company_id,
    )) or 0)
    manual_receipts = int(db.scalar(select(func.count(ManualInventoryReceipt.id)).where(
        ManualInventoryReceipt.company_id == company_id,
    )) or 0)
    receipts = regular_receipts + manual_receipts
    spend_rows = db.execute(
        select(
            PurchaseOrder.currency,
            PurchaseOrder.status,
            func.count(PurchaseOrder.id),
            func.sum(PurchaseOrder.total_amount),
        )
        .where(PurchaseOrder.company_id == company_id)
        .group_by(PurchaseOrder.currency, PurchaseOrder.status)
        .order_by(PurchaseOrder.currency, PurchaseOrder.status)
    ).all()

    # Join line items through the tenant-scoped PO header; line items have no company_id.
    category_spend_rows = db.execute(
        select(
            func.coalesce(PurchaseOrderItem.category, "Uncategorized"),
            PurchaseOrderItem.currency,
            func.count(PurchaseOrderItem.id),
            func.sum(PurchaseOrderItem.line_total),
        )
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
        .where(PurchaseOrder.company_id == company_id)
        .group_by(PurchaseOrderItem.category, PurchaseOrderItem.currency)
        .order_by(func.sum(PurchaseOrderItem.line_total).desc())
        .limit(10)
    ).all()
    supplier_spend_rows = db.execute(
        select(
            PurchaseOrder.supplier_name_snapshot,
            PurchaseOrder.currency,
            func.count(PurchaseOrder.id),
            func.sum(PurchaseOrder.total_amount),
        )
        .where(PurchaseOrder.company_id == company_id)
        .group_by(PurchaseOrder.supplier_name_snapshot, PurchaseOrder.currency)
        .order_by(func.sum(PurchaseOrder.total_amount).desc())
        .limit(10)
    ).all()

    manual_spend_rows = db.execute(
        select(
            ManualPurchaseOrder.currency,
            ManualPurchaseOrder.status,
            func.count(ManualPurchaseOrder.id),
            func.sum(ManualPurchaseOrder.total_amount),
        )
        .where(ManualPurchaseOrder.company_id == company_id)
        .group_by(ManualPurchaseOrder.currency, ManualPurchaseOrder.status)
    ).all()
    manual_category_rows = db.execute(
        select(
            func.coalesce(ManualPurchaseOrderItem.category, "Uncategorized"),
            ManualPurchaseOrderItem.currency,
            func.count(ManualPurchaseOrderItem.id),
            func.sum(ManualPurchaseOrderItem.line_total),
        )
        .join(ManualPurchaseOrder, ManualPurchaseOrder.id == ManualPurchaseOrderItem.purchase_order_id)
        .where(ManualPurchaseOrder.company_id == company_id)
        .group_by(ManualPurchaseOrderItem.category, ManualPurchaseOrderItem.currency)
    ).all()
    manual_supplier_rows = db.execute(
        select(
            ManualPurchaseOrder.supplier_name_snapshot,
            ManualPurchaseOrder.currency,
            func.count(ManualPurchaseOrder.id),
            func.sum(ManualPurchaseOrder.total_amount),
        )
        .where(ManualPurchaseOrder.company_id == company_id)
        .group_by(ManualPurchaseOrder.supplier_name_snapshot, ManualPurchaseOrder.currency)
    ).all()

    def merge_totals(rows, extra_rows, key_count):
        totals = {}
        for row in list(rows) + list(extra_rows):
            key = tuple(row[:key_count])
            current = totals.get(key, [0, 0.0])
            current[0] += int(row[key_count] or 0)
            current[1] += float(row[key_count + 1] or 0)
            totals[key] = current
        return [( *key, values[0], values[1]) for key, values in totals.items()]

    spend_rows = merge_totals(spend_rows, manual_spend_rows, 2)
    category_spend_rows = merge_totals(category_spend_rows, manual_category_rows, 2)
    supplier_spend_rows = merge_totals(supplier_spend_rows, manual_supplier_rows, 2)
    category_spend_rows.sort(key=lambda row: row[3], reverse=True)
    supplier_spend_rows.sort(key=lambda row: row[3], reverse=True)
    category_spend_rows = category_spend_rows[:10]
    supplier_spend_rows = supplier_spend_rows[:10]

    if language == "ar":
        spend_lines = [
            f"- {currency} — {int(count)} أمر شراء بحالة {status}: {float(amount or 0):,.2f}"
            for currency, status, count, amount in spend_rows
        ] or ["- لا توجد قيمة مسجلة لأوامر الشراء."]
    elif language == "fr":
        spend_lines = [
            f"- {currency} — {int(count)} bon(s) de commande ({status}) : {float(amount or 0):,.2f}"
            for currency, status, count, amount in spend_rows
        ] or ["- Aucune valeur de bon de commande n’est enregistrée."]
    else:
        spend_lines = [
            f"- {currency} — {int(count)} {status} purchase order(s): {float(amount or 0):,.2f}"
            for currency, status, count, amount in spend_rows
        ] or ["- No purchase-order value is recorded."]


    if language == "ar":
        category_lines = [
            f"- {category} ({currency}): {int(count)} بنداً، إجمالي {float(amount or 0):,.2f}"
            for category, currency, count, amount in category_spend_rows
        ] or ["- لا توجد بنود أوامر شراء مصنفة مسجلة."]
        supplier_spend_lines = [
            f"- {supplier} ({currency}): {int(count)} أمر شراء، إجمالي {float(amount or 0):,.2f}"
            for supplier, currency, count, amount in supplier_spend_rows
        ] or ["- لا توجد بيانات إنفاق حسب المورد في أوامر الشراء."]
    elif language == "fr":
        category_lines = [
            f"- {category} ({currency}) : {int(count)} ligne(s), total {float(amount or 0):,.2f}"
            for category, currency, count, amount in category_spend_rows
        ] or ["- Aucune ligne de commande catégorisée n’est enregistrée."]
        supplier_spend_lines = [
            f"- {supplier} ({currency}) : {int(count)} commande(s), total {float(amount or 0):,.2f}"
            for supplier, currency, count, amount in supplier_spend_rows
        ] or ["- Aucune dépense par fournisseur n’est enregistrée dans les commandes."]
    else:
        category_lines = [
            f"- {category} ({currency}): {int(count)} line(s), total {float(amount or 0):,.2f}"
            for category, currency, count, amount in category_spend_rows
        ] or ["- No categorized purchase-order lines are recorded."]
        supplier_spend_lines = [
            f"- {supplier} ({currency}): {int(count)} purchase order(s), total {float(amount or 0):,.2f}"
            for supplier, currency, count, amount in supplier_spend_rows
        ] or ["- No purchase-order spend by supplier is recorded."]

    # Reuse the existing, tenant-scoped analytics instead of inventing new benchmarks.
    price_result = _price_intelligence_answer(db, company_id, "", language)
    supplier_result = _supplier_responsiveness_answer(db, company_id, language)
    price_text = price_result.get("answer", "")
    supplier_text = supplier_result.get("answer", "")

    if language in _STRATEGY_LOCALIZED_FALLBACKS:
        return _localized_strategy_fallback(
            language, items, low, suppliers, rfqs, invitations, quotes, orders,
            receipts, spend_rows, category_spend_rows, supplier_spend_rows,
            price_text, supplier_text,
        )


    if language == "ar":
        title = "الخطة الاستراتيجية للمشتريات وإدارة التوريد"
        intro = (
            "هذه خطة تنفيذية قابلة للتطبيق، وليست نصائح عامة فقط. بُنيت على المؤشرات التي أمكن قراءتها من سجلات الشركة، "
            "وتفصل بين الحقائق المسجلة والتوصيات المهنية والبيانات التي ما زالت مطلوبة."
        )
        data_heading = "1. صورة الوضع الحالي — بيانات الشركة"
        data = [
            f"- أصناف المخزون النشطة: **{len(items)}**",
            f"- أصناف عند الحد الأدنى أو دونه: **{len(low)}**",
            f"- الموردون النشطون: **{suppliers}**",
            f"- طلبات عروض الأسعار RFQ: **{rfqs}**",
            f"- دعوات الموردين المرتبطة بطلبات RFQ: **{invitations}**",
            f"- عروض الأسعار المسجلة: **{quotes}**",
            f"- أوامر الشراء: **{orders}**",
            f"- سجلات الاستلام: **{receipts}**",
            "- قيمة أوامر الشراء المسجلة حسب العملة والحالة (وليست مبالغ مدفوعة فعلياً):",
            *spend_lines,
            "- توزيع بنود أوامر الشراء حسب الفئة والعملة:",
            *category_lines,
            "- تركّز الإنفاق حسب المورد والعملة:",
            *supplier_spend_lines,
        ]
        diagnosis_heading = "2. التشخيص والأولويات"
        diagnosis = []
        if not items:
            diagnosis.append("- **رؤية المخزون غير مكتملة:** لا توجد أصناف نشطة مسجلة؛ لا يمكن تحديد ما يجب شراؤه أو كمياته من النظام حالياً.")
        elif low:
            diagnosis.append(f"- **أولوية فورية للمخزون:** يوجد {len(low)} صنفاً عند حد إعادة الطلب المسجل أو دونه؛ يجب التحقق من الرصيد الفعلي والطلبات المفتوحة قبل أي قرار.")
        else:
            diagnosis.append("- لا توجد أصناف ذات حد أدنى موجب ظهرت عند الحد أو دونه في الأرصدة المسجلة؛ لا يعني ذلك أن جميع المواد آمنة أو أن حدود المخزون مكتملة.")
        if suppliers == 0:
            diagnosis.append("- **مخاطر قاعدة الموردين:** لا يوجد مورد نشط مسجل؛ لا يمكن قياس المنافسة أو تنويع مصادر التوريد من النظام.")
        if rfqs == 0:
            diagnosis.append("- **ضعف أدلة المنافسة:** لا توجد طلبات RFQ مسجلة يمكن منها تقييم تغطية السوق أو استجابة الموردين.")
        elif quotes == 0:
            diagnosis.append("- توجد طلبات RFQ لكن لا توجد عروض مرتبطة مسجلة؛ يجب مراجعة الدعوات والمتابعة وجودة بيانات الاستلام.")
        if orders == 0:
            diagnosis.append("- لا توجد أوامر شراء مسجلة في السجل الذي تمت قراءته؛ لا يمكن استخراج اتجاه الإنفاق أو تحليل الالتزام بالموردين.")
        if not diagnosis:
            diagnosis.append("- المؤشرات الأساسية متاحة جزئياً؛ الخطوة التالية هي تحليل الإنفاق والاستهلاك وأداء التسليم قبل تحديد أهداف مالية.")
        pillars_heading = "3. الاستراتيجية المقترحة — محاور العمل"
        pillars = [
            "**أ. حوكمة الإنفاق وتخطيط الطلب:** اجمع الاحتياجات من الإدارات في خطة شهرية وربع سنوية؛ اربط كل طلب شراء بميزانية ومركز تكلفة ومبرر وموعد احتياج. اجمع الطلبات المتشابهة لتقليل الشراء العاجل وتجزئة الطلبات.",
            "**ب. تقسيم المواد وفئات الشراء:** صنّف المواد حسب قيمة الإنفاق، وتكرار الطلب، وحرجية توقف العمل، وتقلب السوق. استخدم ABC بعد توفر قيمة الاستهلاك السنوي، وXYZ بعد توفر نمط الطلب؛ لا تستخدم التصنيفين دون بيانات.",
            "**ج. استراتيجية التوريد والمنافسة:** للمواد القياسية المتاحة استخدم منافسة موحدة ومقارنة 3–5 عروض متى سمح السوق والوقت. للمواد الحرجة أو محدودة المصادر، أهلّ أكثر من مورد إن أمكن، واتفق على بدائل ومخزون احتياطي وخطة طوارئ.",
            "**د. التفاوض والتكلفة الكلية:** فاوض على السعر مع توحيد المواصفة والكمية والعملة وشروط التسليم والدفع والضمان. قارن التكلفة الكلية الواصلة، لا سعر الوحدة فقط؛ وافصل أثر تغير السوق عن وفر التفاوض.",
            "**هـ. العقود وإدارة الموردين:** استخدم طلبات شراء أو اتفاقيات قصيرة للمواد المتاحة والمتكررة عندما تكون مرونة السوق مهمة. استخدم اتفاقيات إطارية أطول للمواد الحرجة فقط مع مراجعة الأسعار، ومستويات الخدمة، ومواعيد التسليم، وآلية معالجة الإخفاق.",
            "**و. المخزون واستمرارية الأعمال:** حدّد نقطة إعادة الطلب من متوسط الاستهلاك خلال مدة التوريد، وأضف مخزون أمان مبنياً على تذبذب الطلب والتوريد. راجع المواد الراكدة والفائضة، ولا ترفع المخزون دون تحليل تكلفة التخزين والتقادم.",
            "**ز. الجودة والامتثال:** ثبّت المواصفات الفنية وشهادات المطابقة والفحص والاستلام في طلبات العروض وأوامر الشراء. لا تعتبر السعر الأقل فائزاً إذا لم يستوفِ الجودة أو شروط التسليم والامتثال.",
            "**ح. التحول الرقمي والرقابة:** اجعل مسار الطلب والموافقة وRFQ وتحليل العروض وأمر الشراء والاستلام قابلاً للتتبع. افصل طالب الشراء عن المعتمد، واحتفظ بسجل تدقيق لكل تعديل أو موافقة.",
        ]
        sourcing_heading = "4. قواعد قرار عملية"
        sourcing = [
            "- **مادة متاحة وسوقها تنافسي:** منافسة سعرية دورية، مواصفة موحدة، تجميع الاحتياجات، ومراجعة تكلفة الشراء.",
            "- **مادة حرجة أو أحادية المصدر:** تقييم مخاطر التوقف، مصدر بديل مؤهل، اتفاقية توريد واضحة، ومخزون أمان محسوب.",
            "- **سعر متقلب أو سوق شحيح:** صلاحية عرض قصيرة، تثبيت آلية مراجعة السعر، وعدم الالتزام بكميات طويلة دون توقع طلب موثوق.",
            "- **طلب عاجل:** توثيق سبب الاستعجال، والتحقق من السعر المعقول، ومراجعة لاحقة لمنع تكرار الشراء الطارئ.",
        ]
        execution_heading = "5. خارطة التنفيذ — 30 / 60 / 90 يوماً"
        execution = [
            "**الأيام 1–30 | ضبط الأساس:** تنظيف بيانات الأصناف والموردين؛ تحديد المواد الحرجة؛ مراجعة الحدود والأرصدة؛ استخراج الإنفاق وأوامر الشراء؛ تحديد أصحاب الصلاحيات ومسار الموافقات.",
            "**الأيام 31–60 | التحليل والتفاوض:** تحليل الإنفاق حسب الفئة والمورد؛ مقارنة الأسعار التاريخية المتجانسة؛ قياس استجابة الموردين؛ تأهيل بدائل؛ توحيد نماذج RFQ والتقييم والعقود.",
            "**الأيام 61–90 | التطبيق والقياس:** اعتماد استراتيجية لكل فئة؛ ضبط نقاط إعادة الطلب من بيانات فعلية؛ تفعيل بطاقات أداء الموردين؛ إطلاق مراجعة شهرية للوفورات والمخاطر والالتزام.",
        ]
        kpi_heading = "6. مؤشرات الأداء التي يجب متابعتها"
        kpis = [
            "- وفر الشراء المحقق مقارنة بخط أساس موثق، مع فصل وفر السعر عن تغير السوق.",
            "- نسبة التسليم كاملاً وفي الموعد (OTIF)، ومتوسط مدة التوريد وتذبذبها.",
            "- معدل نفاد المخزون، وقيمة المخزون الراكد، ودوران المخزون وتغطية الأيام.",
            "- نسبة الإنفاق التنافسي، ونسبة الإنفاق تحت العقود، ومتوسط عدد العروض الصالحة لكل منافسة.",
            "- زمن دورة طلب الشراء إلى أمر الشراء، ونسبة المشتريات الطارئة، ومعدل رفض الجودة.",
        ]
        gaps_heading = "7. البيانات المطلوبة لتحويل الخطة إلى قرارات رقمية"
        gaps = [
            "- سجل استهلاك وصرف مؤرخ لكل صنف، وأرصدة افتتاحية وحالية وحركات الاستلام والصرف.",
            "- مدد التوريد الفعلية، ومواعيد الوعد والاستلام، والكميات المتأخرة أو المرفوضة.",
            "- بنود أوامر الشراء والفواتير والتكاليف الإضافية والخصومات والعملة لكل صنف.",
            "- فئات الموردين ومصادرهم ونتائج الجودة وشكاوى الأداء وشروط العقود.",
            "- الميزانيات ومراكز التكلفة وتوقعات المشاريع والطلب المستقبلي.",
        ]
        next_heading = "8. تحليل الأدلة المتاحة حالياً"
        priority_heading = "الأصناف التي تستحق مراجعة فورية"
        safety = "**حدود التنفيذ:** هذا تحليل وتخطيط للقراءة فقط. لا ينشئ أوامر شراء أو RFQ، ولا يرسل مراسلات، ولا يعتمد ميزانية أو مورداً، ولا يغيّر أي سجل."
        source = "**المصادر:** سجلات الشركة المرتبطة بالمخزون والأرصدة والموردين وRFQ ودعوات الموردين والعروض وأوامر الشراء والاستلام."
    elif language == "fr":
        title = "Plan stratégique des achats et de l’approvisionnement"
        intro = "Plan d’action fondé sur les indicateurs disponibles. Les faits enregistrés, les recommandations et les données manquantes sont distingués."
        data_heading = "1. Situation actuelle — données de l’entreprise"
        data = [
            f"- Articles actifs : **{len(items)}**", f"- Articles au seuil minimum ou en dessous : **{len(low)}**",
            f"- Fournisseurs actifs : **{suppliers}**", f"- RFQ : **{rfqs}**",
            f"- Invitations fournisseurs : **{invitations}**", f"- Devis enregistrés : **{quotes}**",
            f"- Bons de commande : **{orders}**", f"- Réceptions : **{receipts}**",
            "- Valeur enregistrée des bons de commande par devise et statut (pas les paiements effectués) :",
            *spend_lines,
            "- Dépenses par catégorie et devise :",
            *category_lines,
            "- Concentration des dépenses par fournisseur et devise :",
            *supplier_spend_lines,
        ]
        diagnosis_heading = "2. Diagnostic et priorités"
        diagnosis = []
        if not items: diagnosis.append("- **Visibilité des stocks insuffisante :** aucun article actif n’est enregistré ; les besoins et quantités ne peuvent pas être établis.")
        elif low: diagnosis.append(f"- **Priorité stock :** {len(low)} article(s) sont au seuil minimum ou en dessous ; vérifiez les soldes et commandes ouvertes.")
        else: diagnosis.append("- Aucun article avec seuil minimum positif n’apparaît au seuil ou en dessous ; cela ne garantit pas l’absence de risque.")
        if suppliers == 0: diagnosis.append("- **Risque fournisseurs :** aucun fournisseur actif n’est enregistré ; la concurrence et la diversification ne sont pas mesurables.")
        if rfqs == 0: diagnosis.append("- **Peu de preuves de concurrence :** aucun RFQ n’est enregistré.")
        elif quotes == 0: diagnosis.append("- Des RFQ existent sans devis liés ; vérifiez les invitations et les relances.")
        if orders == 0: diagnosis.append("- Aucun bon de commande n’est enregistré pour analyser les dépenses ou la performance.")
        if not diagnosis: diagnosis.append("- Les indicateurs de base sont partiellement disponibles ; analysez les dépenses, la consommation et les livraisons avant de fixer des objectifs.")
        pillars_heading = "3. Stratégie recommandée — axes de travail"
        pillars = [
            "**A. Gouvernance et prévision :** consolider les besoins mensuels et trimestriels, les budgets, centres de coûts et dates requises ; regrouper les demandes similaires.",
            "**B. Segmentation des catégories :** classer selon dépenses, fréquence, criticité et volatilité. Calculer ABC/XYZ uniquement avec des historiques fiables.",
            "**C. Sourcing et concurrence :** comparer 3 à 5 offres comparables lorsque le marché le permet ; qualifier des alternatives pour les articles critiques.",
            "**D. Négociation et coût total :** normaliser spécifications, quantités, devise, livraison, paiement et garantie ; comparer le coût total rendu, pas seulement le prix unitaire.",
            "**E. Contrats et fournisseurs :** privilégier la flexibilité pour les articles courants ; encadrer les articles critiques par des accords avec niveaux de service et revues de prix.",
            "**F. Stocks et continuité :** calculer les points de commande et stocks de sécurité à partir de la consommation et de la variabilité réelle des délais ; traiter le stock dormant.",
            "**G. Qualité et conformité :** intégrer spécifications, certificats, inspections et critères de réception dans les RFQ et commandes.",
            "**H. Contrôle numérique :** tracer demandes, approbations, RFQ, évaluations, commandes et réceptions ; séparer demandeur et approbateur.",
        ]
        sourcing_heading = "4. Règles de décision"
        sourcing = [
            "- Article standard et marché concurrentiel : mise en concurrence, spécification uniforme et regroupement des volumes.",
            "- Article critique ou source unique : source alternative qualifiée, accord de service et stock de sécurité justifié.",
            "- Marché volatil : validité courte des offres, mécanisme de révision des prix et engagement prudent sur les volumes.",
            "- Achat urgent : justification documentée, contrôle du prix et analyse après achat.",
        ]
        execution_heading = "5. Feuille de route — 30 / 60 / 90 jours"
        execution = [
            "**Jours 1–30 | Fiabiliser :** nettoyer articles et fournisseurs, identifier les articles critiques, vérifier les stocks, extraire les dépenses et clarifier les validations.",
            "**Jours 31–60 | Analyser :** analyser les dépenses, les prix historiques comparables et la réactivité ; qualifier des alternatives et standardiser RFQ et contrats.",
            "**Jours 61–90 | Déployer :** appliquer les stratégies par catégorie, valider les seuils fondés sur les données et lancer les revues KPI mensuelles.",
        ]
        kpi_heading = "6. Indicateurs de performance"
        kpis = [
            "- Économies réalisées par rapport à une base documentée, séparées des variations du marché.",
            "- OTIF, délai moyen et variabilité des délais fournisseurs.",
            "- Taux de rupture, stock dormant, rotation et couverture des stocks.",
            "- Part des dépenses mises en concurrence et sous contrat ; nombre moyen d’offres valides.",
            "- Cycle demande-commande, achats urgents et taux de rejet qualité.",
        ]
        gaps_heading = "7. Données nécessaires aux décisions chiffrées"
        gaps = [
            "- Consommation datée par article et mouvements de stock.",
            "- Délais réels, dates promises et reçues, retards et rejets.",
            "- Lignes de commande, factures, frais, remises et devises.",
            "- Qualité, incidents, contrats et résultats fournisseurs.",
            "- Budgets, centres de coûts et prévisions de projets.",
        ]
        next_heading = "8. Analyse des preuves disponibles"
        priority_heading = "Articles à vérifier en priorité"
        safety = "**Limites :** analyse en lecture seule. Aucun RFQ, commande, message, budget ou fournisseur n’est créé ou approuvé."
        source = "**Sources :** registres de stock, fournisseurs, RFQ, invitations, devis, commandes et réceptions de cette entreprise."
    else:
        title = "Procurement Strategy & Supply Management Plan"
        intro = "A decision-ready action plan based on the company records currently available. Recorded facts, professional recommendations and missing evidence are kept separate."
        data_heading = "1. Company baseline — recorded evidence"
        data = [
            f"- Active inventory items: **{len(items)}**", f"- Items at or below a positive minimum level: **{len(low)}**",
            f"- Active suppliers: **{suppliers}**", f"- RFQs: **{rfqs}**",
            f"- Supplier invitations: **{invitations}**", f"- Recorded quotations: **{quotes}**",
            f"- Purchase orders: **{orders}**", f"- Receipt records: **{receipts}**",
            "- Recorded purchase-order value by currency and status (not cash paid):",
            *spend_lines,
            "- Purchase-order line spend by category and currency:",
            *category_lines,
            "- Supplier spend concentration by currency:",
            *supplier_spend_lines,
        ]
        diagnosis_heading = "2. Diagnosis and priorities"
        diagnosis = []
        if not items: diagnosis.append("- **Inventory visibility gap:** no active items are registered, so required materials and quantities cannot be established from NOVA.")
        elif low: diagnosis.append(f"- **Immediate stock priority:** {len(low)} item(s) are at or below a positive minimum threshold; validate physical balances and open orders.")
        else: diagnosis.append("- No item with a positive minimum threshold appears at or below minimum; this does not prove all materials are safe or thresholds complete.")
        if suppliers == 0: diagnosis.append("- **Supplier-base exposure:** no active supplier is registered; competition and source diversification cannot be measured.")
        if rfqs == 0: diagnosis.append("- **Limited competition evidence:** no RFQs are recorded to assess market coverage or supplier responsiveness.")
        elif quotes == 0: diagnosis.append("- RFQs exist but no linked quotations are recorded; review invitations, follow-ups and quote capture.")
        if orders == 0: diagnosis.append("- No purchase orders are recorded for spend trends or supplier execution analysis.")
        if not diagnosis: diagnosis.append("- Baseline indicators are partially available; analyze spend, consumption and delivery history before setting financial targets.")
        pillars_heading = "3. Recommended strategy — operating pillars"
        pillars = [
            "**A. Spend governance and demand planning:** consolidate monthly and quarterly requirements; link each request to budget, cost centre, business justification and required date. Aggregate similar demand and reduce avoidable urgent orders.",
            "**B. Category segmentation:** segment by annual spend, demand frequency, operational criticality and market volatility. Use ABC only with annual consumption value and XYZ only with dated demand history.",
            "**C. Strategic sourcing and competition:** use standardized, like-for-like RFQs and compare 3–5 valid offers when the market and timeline allow. Qualify alternatives for critical or constrained materials.",
            "**D. Negotiation and total cost:** normalize specification, quantity, currency, delivery, payment and warranty. Compare landed total cost, not unit price alone; separate negotiation savings from market movements.",
            "**E. Contracts and supplier management:** use flexible shorter arrangements for readily available items where appropriate. Use longer framework agreements for critical items only with service levels, price-review rules, delivery commitments and remedies.",
            "**F. Inventory and continuity:** set reorder points from demand during replenishment lead time; calculate safety stock from demand and lead-time variability. Review excess, obsolete and slow-moving stock against holding and obsolescence cost.",
            "**G. Quality and compliance:** embed technical specifications, certificates, inspection and acceptance criteria in RFQs and purchase orders. The lowest bid is not the best award if it fails quality or delivery requirements.",
            "**H. Digital control and auditability:** make requisition, approval, RFQ, evaluation, PO and receipt traceable. Separate requester and approver and retain an audit trail for decisions.",
        ]
        sourcing_heading = "4. Practical decision rules"
        sourcing = [
            "- **Standard, competitive item:** periodic competition, standardized specifications, aggregated volume and total-cost comparison.",
            "- **Critical or single-source item:** qualified alternative where feasible, documented contingency, clear service commitments and justified safety stock.",
            "- **Volatile or constrained market:** shorter quote validity, transparent price-adjustment terms and cautious volume commitments.",
            "- **Emergency purchase:** document the cause, validate price reasonableness and conduct a post-event review to prevent recurrence.",
        ]
        execution_heading = "5. 30 / 60 / 90-day execution roadmap"
        execution = [
            "**Days 1–30 | Stabilize the baseline:** clean item and supplier master data; identify critical materials; validate stock balances; extract spend and PO history; confirm approval limits and process ownership.",
            "**Days 31–60 | Analyze and negotiate:** build category spend views; compare like-for-like historical prices; measure RFQ response; qualify alternatives; standardize RFQ, evaluation and contract templates.",
            "**Days 61–90 | Implement and control:** approve category strategies; set evidence-based reorder parameters; launch supplier scorecards and monthly reviews of savings, service, risk and compliance.",
        ]
        kpi_heading = "6. Procurement KPIs and definitions"
        kpis = [
            "- Realized savings vs. a documented baseline, separating price negotiation from market-price changes.",
            "- OTIF (on-time, in-full) delivery; actual lead time and lead-time variability.",
            "- Stockout rate, inventory turns, days of cover and obsolete/slow-moving stock value.",
            "- Competitive-spend and contract-spend coverage; valid bids per competitive event.",
            "- Requisition-to-PO cycle time, emergency-buy share and quality rejection rate.",
        ]
        gaps_heading = "7. Evidence required for quantified decisions"
        gaps = [
            "- Dated consumption/issue history per item, opening and current balances, receipts and issues.",
            "- Actual lead times, promised vs. received dates, delays and rejected quantities.",
            "- PO line items, invoices, freight/other landed costs, discounts and currencies.",
            "- Supplier quality incidents, contract terms, service performance and risk information.",
            "- Budgets, cost centres, project forecasts and future demand.",
        ]
        next_heading = "8. Available supplier and price evidence"
        priority_heading = "Items requiring immediate review"
        safety = "**Execution boundary:** read-only analysis and planning. Copilot does not create RFQs or POs, send messages, approve budgets or suppliers, or change company records."
        source = "**Sources:** this company's inventory balances, supplier register, RFQs, supplier invitations, quotation history, purchase orders and receipt registers."

    sections = [
        f"# {title}", intro,
        f"## {data_heading}", *data,
        f"## {diagnosis_heading}", *diagnosis,
        f"## {pillars_heading}", *pillars,
        f"## {sourcing_heading}", *sourcing,
        f"## {execution_heading}", *execution,
        f"## {kpi_heading}", *kpis,
        f"## {gaps_heading}", *gaps,
        f"## {next_heading}",
        price_text,
        supplier_text,
    ]
    if low:
        sections.extend([
            f"## {priority_heading}",
            *[
                f"- **{name}:** {qty:g} {unit} on hand vs. minimum {minimum:g}. Validate physical stock, open POs and demand before replenishing."
                for name, qty, minimum, unit in low[:12]
            ],
        ])
    sections.extend([safety, source])
    return {
        "answer": "\n\n".join(part for part in sections if part and part.strip()),
        "source": "company_purchase_strategy_read_only",
    }
def operational_answer(db, company_id: str, role: str, message: str, language: str):
    """Answer only supported operational intents using tenant-filtered ORM queries.

    Returns None for non-operational questions. This function never accepts SQL,
    model names, table names, or arbitrary filters from the caller.
    """
    q = (message or "").casefold()
    # Sensitive-domain extraction guard (batch 7): salary, bank and
    # finance questions are answered only within the caller's
    # module permissions, and individual salary/bank details are
    # never disclosed through Copilot to anyone.
    salary_terms = (
        "salary", "salaries", "payroll", "wage", "wages", "compensation of",
        "راتب", "رواتب", "مسير الرواتب", "salaire", "salaires", "paie",
        "iban", "bank account number", "account number of",
        "رقم الحساب", "الآيبان", "coordonnées bancaires",
    )
    if _contains(q, salary_terms):
        if role not in PAYROLL_ROLES:
            return {"answer": _role_denied(language), "source": "role_policy"}
        return {
            "answer": (
                "Individual salary and bank-account details are never "
                "disclosed through Copilot. Use the payroll/banking "
                "screens, where access is role-controlled and audited."
            ),
            "source": "role_policy",
        }
    finance_terms = (
        "invoice total", "accounts payable", "accounts receivable",
        "bank balance", "cash balance", "general ledger", "trial balance",
        "profit and loss", "balance sheet", "الذمم", "الميزانية العمومية",
        "كشف الحساب البنكي", "balance bancaire", "grand livre",
    )
    if _contains(q, finance_terms) and role not in FINANCE_ROLES:
        return {"answer": _role_denied(language), "source": "role_policy"}
    hr_terms = (
        "employee list", "list of employees", "leave balance",
        "قائمة الموظفين", "رصيد الإجازات", "liste des employés",
    )
    if _contains(q, hr_terms) and role not in {
            "company_admin", "hr_manager", "general_manager",
            "board_member", "internal_auditor", "company_admin_limited"}:
        return {"answer": _role_denied(language), "source": "role_policy"}
    if _is_purchase_strategy_request(message):
        if role not in PROCUREMENT_ROLES:
            return {"answer": _role_denied(language), "source": "role_policy"}
        return _purchase_strategy_answer(db, company_id, language)
    price_terms = ("historical price", "price history", "price benchmark", "compare prices", "negotiate", "negotiation", "historical prices", "تحليل الأسعار", "الأسعار التاريخية", "قارن الأسعار", "تفاوض", "التفاوض", "prix historique", "prix historiques", "comparer les prix", "négociation", "precio histórico", "precios históricos", "comparar precios", "negociación", "历史价格", "价格比较", "价格谈判", "ऐतिहासिक कीमत", "कीमतों की तुलना", "preço histórico", "preços históricos", "сравнить цены", "исторические цены", "historische preise", "preisvergleich", "過去の価格", "価格比較", "과거 가격", "가격 비교", "prezzo storico", "prezzi storici", "fiyat geçmişi", "geçmiş fiyat", "harga historis", "perbandingan harga", "تاریخی قیمت", "قیمتوں کا موازنہ", "قیمت‌های تاریخی", "cena historyczna", "ceny historyczne", "historische prijzen", "historiska priser")
    supplier_terms = ("supplier performance", "supplier responsiveness", "supplier response rate", "supplier score", "أداء الموردين", "تقييم الموردين", "استجابة الموردين", "performance fournisseur", "réactivité fournisseur", "rendimiento de proveedores", "respuesta de proveedores", "proveedor respuesta", "供应商响应", "供应商表现", "आपूर्तिकर्ता प्रतिक्रिया", "desempenho do fornecedor", "resposta do fornecedor", "реакция поставщиков", "эффективность поставщиков", "lieferantenreaktion", "lieferantenleistung", "仕入先の対応", "공급업체 응답", "risposta dei fornitori", "prestazioni fornitori", "tedarikçi yanıtı", "kinerja pemasok", "سپلائر کی کارکردگی", "پاسخ‌گویی تأمین‌کنندگان", "reakcja dostawców", "reactie van leveranciers", "leverantörers svar")
    if _contains(q, price_terms):
        if role not in PROCUREMENT_ROLES:
            return {"answer": _role_denied(language), "source": "role_policy"}
        return _price_intelligence_answer(db, company_id, message, language)
    if _contains(q, supplier_terms):
        if role not in PROCUREMENT_ROLES:
            return {"answer": _role_denied(language), "source": "role_policy"}
        return _supplier_responsiveness_answer(db, company_id, language)

    supplier_terms = ("supplier", "suppliers", "vendor", "vendors", "مورد", "الموردين", "المورد", "fournisseur", "fournisseurs", "proveedor", "proveedores", "lieferant", "lieferanten", "fornecedor", "fornecedores", "fornitore", "fornitori", "leverancier", "leveranciers", "dostawca", "dostawcy", "dodavatel", "dodavatelé", "leverantör", "leverantörer", "仕入先", "供应商", "공급업체", "आपूर्तिकर्ता", "tedarikçi", "pemasok", "تأمین‌کننده", "سپلائر")
    rfq_terms = ("rfq", "request for quotation", "requests for quotation", "طلب عرض", "طلبات عروض", "appel d'offres", "solicitud de cotización", "solicitudes de cotización", "询价", "报价请求", "कोटेशन अनुरोध", "solicitação de cotação", "запрос предложений", "angebot anfordern", "見積依頼", "견적 요청", "richiesta di offerta", "teklif talebi", "permintaan penawaran", "ofertaanvraag", "zapytanie ofertowe", "poptávka", "offertförfrågan")
    quotation_terms = ("quotation", "quotations", "quote", "quotes", "عرض سعر", "عروض الأسعار", "devis", "cotización", "cotizaciones", "报价", "कोटेशन", "orçamento", "предложение", "angebot", "見積", "견적", "preventivo", "teklif", "penawaran", "offerte", "oferta", "nabídka", "offert")
    po_terms = ("purchase order", "purchase orders", " po ", "أمر شراء", "أوامر الشراء", "bon de commande", "orden de compra", "órdenes de compra", "采购订单", "खरीद आदेश", "pedido de compra", "заказ на закупку", "bestellung", "発注書", "구매 주문", "ordine di acquisto", "satın alma siparişi", "pesanan pembelian", "zamówienie zakupu", "nákupní objednávka", "inköpsorder")
    stock_terms = ("inventory", "stock", "warehouse", "المخزون", "المستودع", "المستودعات", "stock", "inventario", "existencias", "库存", "इन्वेंटरी", "estoque", "запасы", "lagerbestand", "在庫", "재고", "magazzino", "stok", "persediaan", "voorraad", "zapas", "zásoby", "lager")

    intent = None
    if _contains(q, po_terms):
        intent = "purchase_orders"
    elif _contains(q, rfq_terms):
        intent = "rfqs"
    elif _contains(q, quotation_terms):
        intent = "quotations"
    elif _contains(q, supplier_terms):
        intent = "suppliers"
    elif _contains(q, stock_terms):
        intent = "inventory"
    if intent is None:
        # Generic company overviews belong to the cross-functional ASI assistant.
        # Only explicitly procurement-scoped overviews use this procurement report.
        procurement_scope_terms = (
            "procurement", "purchas", "achats", "achat", "compras", "采购",
            "खरीद", "einkauf", "調達", "구매", "acquisti", "satın alma",
            "pengadaan", "خرید", "المشتريات", "الشراء", "przegląd zakupów",
            "inkoop", "nákup", "inköp",
        )
        if _is_overview_request(q) and _contains(q, procurement_scope_terms):
            if role not in PROCUREMENT_ROLES:
                return {"answer": _role_denied(language), "source": "role_policy"}
            return _overview_answer(db, company_id, language)
        return None

    if intent == "inventory":
        allowed_roles = INVENTORY_ROLES
    elif intent == "purchase_orders":
        allowed_roles = PO_STATUS_ROLES
    else:
        allowed_roles = PROCUREMENT_ROLES
    if role not in allowed_roles:
        return {"answer": _role_denied(language), "source": "role_policy"}

    if intent == "suppliers":
        total = db.scalar(select(func.count(ProcurementSupplier.id)).where(
            ProcurementSupplier.company_id == company_id,
            ProcurementSupplier.is_active.is_(True),
        )) or 0
        if language in {"en", "fr", "ar"}:
            answer = f"Active suppliers registered: {total}. Source: this company's supplier register." if language == "en" else f"Fournisseurs actifs enregistrés : {total}. Source : registre des fournisseurs de cette entreprise." if language == "fr" else f"عدد الموردين النشطين المسجلين: {total}. المصدر: سجل الموردين الخاص بهذه الشركة."
        else:
            labels = _OP_TEXT.get(language)
            answer = f"{labels[0]}: {total}. Source: {labels[1]}." if labels else f"Active suppliers registered: {total}. Source: this company's supplier register."
        return {"answer": answer, "source": "procurement_suppliers"}

    if intent == "rfqs":
        rows = db.execute(select(ProcurementRFQ.status, func.count(ProcurementRFQ.id))
            .where(ProcurementRFQ.company_id == company_id)
            .group_by(ProcurementRFQ.status)).all()
        counts = {str(status or "unknown"): int(count) for status, count in rows}
        total = sum(counts.values())
        details = ", ".join(f"{key}: {value}" for key, value in sorted(counts.items())) or _status_text(language, "none", "none")
        if language in {"en", "fr", "ar"}:
            answer = f"RFQs: {total} total. {_status_text(language, 'breakdown', 'Status breakdown')}: {details}. {_status_text(language, 'source', 'Source')}: this company's RFQ register." if language == "en" else f"Demandes de prix (RFQ) : {total} au total. Répartition par statut : {details}. Source : registre RFQ de cette entreprise." if language == "fr" else f"طلبات عروض الأسعار (RFQ): {total} إجمالاً. التوزيع حسب الحالة: {details}. المصدر: سجل RFQ الخاص بهذه الشركة."
        else:
            rfq_names = {"es":"Solicitudes de cotización (RFQ)","zh":"询价请求（RFQ）","hi":"कोटेशन अनुरोध (RFQ)","pt":"Solicitações de cotação (RFQ)","ru":"Запросы предложений (RFQ)","de":"Angebotsanfragen (RFQ)","ja":"見積依頼（RFQ）","ko":"견적 요청(RFQ)","it":"Richieste di offerta (RFQ)","tr":"Teklif talepleri (RFQ)","id":"Permintaan penawaran (RFQ)","ur":"RFQ کی درخواستیں","fa":"درخواست‌های استعلام قیمت (RFQ)","fil":"Mga kahilingan sa quotation (RFQ)","pl":"Zapytania ofertowe (RFQ)","nl":"Offerteaanvragen (RFQ)","cs":"Poptávky (RFQ)","sv":"Offertförfrågningar (RFQ)"}
            rfq_sources = {"es":"registro RFQ de esta empresa","zh":"本公司的 RFQ 登记册","hi":"इस कंपनी का RFQ रजिस्टर","pt":"registro de RFQ desta empresa","ru":"реестр RFQ этой компании","de":"RFQ-Register dieses Unternehmens","ja":"この会社のRFQ台帳","ko":"이 회사의 RFQ 등록부","it":"registro RFQ di questa azienda","tr":"bu şirketin RFQ kaydı","id":"daftar RFQ perusahaan ini","ur":"اس کمپنی کا RFQ رجسٹر","fa":"دفتر RFQ این شرکت","fil":"talaan ng RFQ ng kumpanyang ito","pl":"rejestr RFQ tej firmy","nl":"RFQ-register van dit bedrijf","cs":"registr RFQ této společnosti","sv":"företagets RFQ-register"}
            answer = f"{rfq_names.get(language, 'RFQs')}: {total}. {_status_text(language, 'breakdown', 'Status breakdown')}: {details}. {_status_text(language, 'source', 'Source')}: {rfq_sources.get(language, 'company RFQ register')}."
        return {"answer": answer, "source": "procurement_rfqs"}

    if intent == "quotations":
        total = db.scalar(
            select(func.count(ProcurementQuotation.id))
            .join(ProcurementRFQSupplier, ProcurementRFQSupplier.id == ProcurementQuotation.rfq_supplier_id)
            .join(ProcurementRFQ, ProcurementRFQ.id == ProcurementRFQSupplier.rfq_id)
            .where(ProcurementRFQ.company_id == company_id)
        ) or 0
        if language in {"en", "fr", "ar"}:
            answer = f"Supplier quotations received: {total}. The count is limited to this company's RFQs. Source: quotation register." if language == "en" else f"Offres fournisseurs reçues : {total}. Le décompte est limité aux RFQ de cette entreprise. Source : registre des offres." if language == "fr" else f"عدد عروض الأسعار المستلمة: {total}. تم حصر العدد في طلبات RFQ التابعة لهذه الشركة. المصدر: سجل عروض الأسعار."
        else:
            labels = _OP_TEXT.get(language)
            answer = f"{labels[2]}: {total}. Source: {labels[3]}." if labels else f"Supplier quotations received: {total}. Source: quotation register."
        return {"answer": answer, "source": "procurement_quotations"}

    if intent == "purchase_orders":
        # Importing this module also registers the PO models with SQLAlchemy metadata.
        from app.procurement.purchase_orders import PurchaseOrder
        rows = db.execute(select(PurchaseOrder.status, func.count(PurchaseOrder.id))
            .where(PurchaseOrder.company_id == company_id)
            .group_by(PurchaseOrder.status)).all()
        counts = {str(status or "unknown"): int(count) for status, count in rows}
        total = sum(counts.values())
        details = ", ".join(f"{key}: {value}" for key, value in sorted(counts.items())) or _status_text(language, "none", "none")
        if language in {"en", "fr", "ar"}:
            answer = f"Purchase orders: {total} total. {_status_text(language, 'breakdown', 'Status breakdown')}: {details}. {_status_text(language, 'source', 'Source')}: this company's purchase-order register." if language == "en" else f"Bons de commande : {total} au total. Répartition par statut : {details}. Source : registre des bons de commande de cette entreprise." if language == "fr" else f"أوامر الشراء: {total} إجمالاً. التوزيع حسب الحالة: {details}. المصدر: سجل أوامر الشراء الخاص بهذه الشركة."
        else:
            labels = _OP_TEXT.get(language)
            answer = f"{labels[4]}: {total}. {_status_text(language, 'breakdown', 'Status breakdown')}: {details}. {_status_text(language, 'source', 'Source')}: {labels[5]}." if labels else f"Purchase orders: {total} total. {_status_text(language, 'breakdown', 'Status breakdown')}: {details}. {_status_text(language, 'source', 'Source')}: this company's purchase-order register."
        return {"answer": answer, "source": "procurement_purchase_orders"}

    if intent == "inventory":
        from app.procurement.inventory_models import InventoryBalance, InventoryItem
        items = db.scalars(select(InventoryItem).where(
            InventoryItem.company_id == company_id,
            InventoryItem.is_active.is_(True),
        ).order_by(InventoryItem.name.asc()).limit(1000)).all()
        balances = db.execute(select(InventoryBalance.item_id, func.sum(InventoryBalance.quantity))
            .where(InventoryBalance.company_id == company_id)
            .group_by(InventoryBalance.item_id)).all()
        quantity_by_item = {item_id: float(quantity or 0) for item_id, quantity in balances}
        low = []
        for item in items:
            on_hand = quantity_by_item.get(item.id, 0.0)
            minimum = float(item.minimum_stock or 0)
            if on_hand <= minimum:
                low.append((item.name, on_hand, minimum, item.unit))
        if language in {"en", "fr", "ar"}:
            answer = f"Active inventory items: {len(items)}. Items at or below minimum stock: {len(low)}. Source: this company's inventory items and balances." if language == "en" else f"Articles actifs en stock : {len(items)}. Articles au seuil minimum ou en dessous : {len(low)}. Source : articles et soldes d'inventaire de cette entreprise." if language == "fr" else f"عدد أصناف المخزون النشطة: {len(items)}. الأصناف عند الحد الأدنى أو دونه: {len(low)}. المصدر: أصناف وأرصدة مخزون هذه الشركة."
        else:
            labels = _OP_TEXT.get(language)
            answer = f"{labels[6]}: {len(items)}. {labels[7]}: {len(low)}. Source: {labels[8]}." if labels else f"Active inventory items: {len(items)}. Items at or below minimum stock: {len(low)}. Source: this company's inventory items and balances."
        if low:
            sample = "; ".join(f"{name}: {qty:g} {unit} (minimum {minimum:g})" for name, qty, minimum, unit in low[:8])
            answer += " " + _report_term(language, "affected", "Affected items") + ": " + sample
        return {"answer": answer, "source": "inventory_items_and_balances"}

    return None
