import { NOVA_COMMON_TRANSLATIONS, NOVA_MODULE_TITLES } from "./i18n/common.js";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Code2, Plus, RefreshCw, Trash2, Archive, Eye, X, Users } from "lucide-react";
import {
  getCompanyDeveloperModules, createCompanyDeveloperModule, archiveCompanyDeveloperModule,
  getCompanyDeveloperRecords, createCompanyDeveloperRecord, updateCompanyDeveloperRecord,
  deleteCompanyDeveloperRecord, decideCompanyLeaveRequest, decideCompanyPayrollRecord,
  createCompanyBiometricDevice, getCompanyBiometricDevices, revokeCompanyBiometricDevice,
} from "./services/api";

const emptyField = () => ({ key: "field_" + Math.random().toString(36).slice(2, 8), label: "", type: "text", required: false, options: [] });

const MODULE_CATEGORY_MATCHERS = {
  sales: /sales|vente|commercial.?pipeline|sales.?pipeline|opportunit|مبيعات|فرص البيع|مسار المبيعات|صفقات البيع/i,
  production: /production|manufactur|fabrication|atelier|work.?order|shop.?floor|تصنيع|إنتاج|أمر إنتاج/i,
  quality: /quality|inspection|non.?conform|\bqc\b|\bqa\b|capa|quality.?control|جودة|فحص|مطابقة|عدم المطابقة/i,
  customerService: /customer.?service|customer.?support|support.?ticket|service.?desk|service client|assistance client|réclamation|complaint|crm|خدمة العملاء|خدمة الزبائن|دعم العملاء|شكوى|شكاوى/i,
};

export default function DeveloperModulesPanel({ company, language = "ar", titleOverride = "", categoryFilter = "", categoryTitle = "" }) {
  const ar = language === "ar";
  const rtl = ["ar", "fa", "ur", "ps", "he"].includes(language);
  const fr = language === "fr";
  const isHRWorkspace = Boolean(titleOverride);
  const t = ar ? {
    title:"وحدات الشركة المخصصة", name:"اسم الوحدة", desc:"وصف مختصر (اختياري)",
    fieldLabel:"اسم الحقل", type:"نوع البيانات", required:"إلزامي", options:"الخيارات (افصل بينها بفاصلة)",
    addField:"إضافة حقل", remove:"حذف", create:"إنشاء الوحدة", records:"سجلات الوحدة",
    empty:"لا توجد وحدات بعد", open:"فتح", addRecord:"إضافة سجل", saved:"تم إنشاء الوحدة بنجاح",
    recordSaved:"تم حفظ السجل", archived:"تمت أرشفة الوحدة", error:"تعذر تنفيذ العملية",
    hint:"يمكنك معاينة شكل الوحدة قبل إنشائها. ستبقى بياناتها داخل هذه الشركة فقط.",
    preview:"معاينة الحقول", archive:"أرشفة الوحدة", noRecords:"لا توجد سجلات بعد",
    close:"إغلاق", refresh:"تحديث", choose:"اختر", text:"نص", number:"رقم", date:"تاريخ",
    boolean:"نعم / لا", select:"قائمة اختيار", selectValue:"اختر قيمة",
    requiredError:"أدخل اسم الحقل لكل الحقول المضافة.", nameError:"أدخل اسم الوحدة.",
    approveLeave:"موافقة على الإجازة", rejectLeave:"رفض الإجازة", leaveReviewed:"تم تحديث قرار الإجازة",
    editRecord:"تعديل", deleteRecord:"حذف السجل", updated:"تم تحديث السجل",
    approvePayroll:"اعتماد كشف الراتب", payrollUpdated:"تم تحديث حالة الاعتماد",
    biometricInfo:"واجهة ربط أجهزة البصمة: أرسل أحداث الحضور والانصراف إلى هذا المسار باستخدام رمز مصادقة الشركة. لا تُرسل صور البصمة أو القوالب البيومترية؛ تُرسل معرف الموظف ووقت الحدث فقط.",
    copyEndpoint:"نسخ مسار الربط", deviceName:"اسم جهاز البصمة", registerDevice:"تسجيل جهاز البصمة",
    deviceToken:"رمز الجهاز (يظهر مرة واحدة)", copyToken:"نسخ الرمز", revokeDevice:"إلغاء ربط الجهاز",
    registeredDevices:"الأجهزة المسجلة", active:"نشط", inactive:"ملغى", lastUsed:"آخر اتصال",
    eventExample:"مثال البيانات المرسلة مع ترويسة X-Company-Device-Token"
  } : fr ? {
    title:"Modules personnalisés", name:"Nom du module", desc:"Description (facultative)",
    fieldLabel:"Nom du champ", type:"Type", required:"Obligatoire", options:"Options (séparées par virgule)",
    addField:"Ajouter un champ", remove:"Supprimer", create:"Créer le module", records:"Enregistrements",
    empty:"Aucun module", open:"Ouvrir", addRecord:"Ajouter", saved:"Module créé",
    recordSaved:"Enregistrement sauvegardé", archived:"Module archivé", error:"Opération impossible",
    hint:"Prévisualisez le formulaire avant sa création. Les données restent dans cette entreprise.",
    preview:"Aperçu des champs", archive:"Archiver", noRecords:"Aucun enregistrement",
    close:"Fermer", refresh:"Actualiser", choose:"Choisir", text:"Texte", number:"Nombre", date:"Date",
    boolean:"Oui / Non", select:"Liste", selectValue:"Choisir une valeur",
    requiredError:"Veuillez nommer chaque champ.", nameError:"Veuillez nommer le module.",
    approveLeave:"Approuver le congé", rejectLeave:"Refuser le congé", leaveReviewed:"Décision de congé mise à jour",
    editRecord:"Modifier", deleteRecord:"Supprimer", updated:"Enregistrement mis à jour",
    approvePayroll:"Approuver la paie", payrollUpdated:"Statut d’approbation de la paie mis à jour",
    biometricInfo:"Point d'intégration des appareils biométriques : envoyez les événements avec l'authentification de l'entreprise. N'envoyez aucune empreinte ni modèle biométrique, uniquement l'identifiant employé et l'heure.",
    copyEndpoint:"Copier le chemin", deviceName:"Nom de l'appareil", registerDevice:"Enregistrer l'appareil",
    deviceToken:"Jeton de l'appareil (affiché une seule fois)", copyToken:"Copier le jeton", revokeDevice:"Révoquer l'appareil",
    registeredDevices:"Appareils enregistrés", active:"Actif", inactive:"Révoqué", lastUsed:"Dernière connexion",
    eventExample:"Exemple de requête avec l'en-tête X-Company-Device-Token"
  } : {
    title:"Custom company modules", name:"Module name", desc:"Short description (optional)",
    fieldLabel:"Field name", type:"Data type", required:"Required", options:"Options (comma separated)",
    addField:"Add field", remove:"Remove", create:"Create module", records:"Module records",
    empty:"No custom modules yet", open:"Open", addRecord:"Add record", saved:"Module created successfully",
    recordSaved:"Record saved", archived:"Module archived", error:"Operation failed",
    hint:"Preview the form before creating it. Its data remains inside this company only.",
    preview:"Field preview", archive:"Archive module", noRecords:"No records yet",
    close:"Close", refresh:"Refresh", choose:"Choose", text:"Text", number:"Number", date:"Date",
    boolean:"Yes / No", select:"Select list", selectValue:"Choose a value",
    requiredError:"Please name every field.", nameError:"Please enter a module name.",
    approveLeave:"Approve leave", rejectLeave:"Reject leave", leaveReviewed:"Leave decision updated",
    editRecord:"Edit", deleteRecord:"Delete record", updated:"Record updated",
    approvePayroll:"Approve payroll", payrollUpdated:"Payroll approval status updated",
    biometricInfo:"Biometric device integration endpoint. Send events with company authentication. Do not send fingerprint images or biometric templates; send only employee ID and event time.",
    copyEndpoint:"Copy endpoint", deviceName:"Device name", registerDevice:"Register biometric device",
    deviceToken:"Device token (shown once)", copyToken:"Copy token", revokeDevice:"Revoke device",
    registeredDevices:"Registered devices", active:"Active", inactive:"Revoked", lastUsed:"Last connection",
    eventExample:"Example request body; send X-Company-Device-Token header"
  };
  Object.assign(t, NOVA_COMMON_TRANSLATIONS[language] || {});
  const [modules,setModules]=useState([]);
  const [name,setName]=useState("");
  const [description,setDescription]=useState("");
  const [fields,setFields]=useState([{key:"title",label:"",type:"text",required:true,options:[]}]);
  const [selected,setSelected]=useState(null);
  const [records,setRecords]=useState([]);
  const [recordValues,setRecordValues]=useState({});
  const [editingRecordId,setEditingRecordId]=useState(null);
  const [deviceName,setDeviceName]=useState("");
  const [deviceCredential,setDeviceCredential]=useState(null);
  const [biometricDevices,setBiometricDevices]=useState([]);
  const [busy,setBusy]=useState(false);
  const [message,setMessage]=useState("");
  const [error,setError]=useState("");

  const selectedModule = useMemo(()=>modules.find(m=>m.id===selected)||null,[modules,selected]);
  const load=useCallback(async()=>{
    if(!company?.id)return;
    try{
      let data=await getCompanyDeveloperModules(company.id);
      data = Array.isArray(data) ? data : [];
      if (titleOverride) data = data.filter(module => !module.fields?.some(field => field.key === "leave_type"));
      const matcher = MODULE_CATEGORY_MATCHERS[categoryFilter];
      if (matcher) {
        data = data.filter(module => matcher.test([
          module.name || "",
          module.description || "",
          module.category || "",
          module.module_type || "",
          module.slug || "",
          ...(module.fields || []).flatMap(field => [field.key || "", field.label || ""]),
        ].join(" ")));
      }
      setModules(data);setError("");
    }catch(e){setError(e.message||t.error);}
  },[company?.id,t.error,titleOverride,categoryFilter]);
  useEffect(()=>{load();},[load]);

  async function createStarterModule(){
    if(!company?.id || !categoryFilter || modules.length || busy) return;
    const templates = {
      sales: {
        name: ar ? "مسار المبيعات" : fr ? "Pipeline commercial" : "Sales Pipeline",
        description: ar ? "متابعة فرص البيع ومراحل التفاوض والأنشطة القادمة." : fr ? "Suivi des opportunités, étapes commerciales et prochaines actions." : "Track sales opportunities, pipeline stages and next activities.",
        fields: [["opportunity_number","رقم الفرصة","Opportunity number","text",true],["customer_name","اسم العميل","Customer name","text",true],["contact_person","جهة الاتصال","Contact person","text",false],["lead_source","مصدر الفرصة","Lead source","text",false],["opportunity_value","قيمة الفرصة","Opportunity value","number",false],["expected_close_date","تاريخ الإغلاق المتوقع","Expected close date","date",false],["owner","مسؤول المبيعات","Sales owner","text",false],["stage","مرحلة البيع","Sales stage","select",true],["next_action","الإجراء التالي","Next action","text",false],["next_action_date","تاريخ المتابعة","Next action date","date",false]]
      },
      production: {
        name: ar ? "أوامر الإنتاج" : fr ? "Ordres de production" : "Production Orders",
        description: ar ? "متابعة أوامر التصنيع والكميات والمواعيد والحالة." : fr ? "Suivi des ordres, quantités, échéances et statuts de fabrication." : "Track manufacturing orders, quantities, due dates and status.",
        fields: [["order_number","رقم أمر الإنتاج","Production order","text",true],["product","المنتج","Product","text",true],["planned_quantity","الكمية المخططة","Planned quantity","number",true],["produced_quantity","الكمية المنجزة","Completed quantity","number",false],["start_date","تاريخ البدء","Start date","date",false],["due_date","تاريخ التسليم","Due date","date",false],["status","الحالة","Status","select",true]]
      },
      quality: {
        name: ar ? "فحوصات الجودة" : fr ? "Contrôles qualité" : "Quality Inspections",
        description: ar ? "تسجيل نتائج الفحص والعيوب والإجراءات التصحيحية." : fr ? "Enregistrer les inspections, défauts et actions correctives." : "Record inspections, defects and corrective actions.",
        fields: [["inspection_number","رقم الفحص","Inspection number","text",true],["item","المنتج أو المادة","Item or product","text",true],["inspector","المفتش","Inspector","text",false],["inspection_date","تاريخ الفحص","Inspection date","date",true],["result","نتيجة الفحص","Inspection result","select",true],["defects","العيوب المكتشفة","Defects found","text",false],["corrective_action","الإجراء التصحيحي","Corrective action","text",false]]
      },
      customerService: {
        name: ar ? "تذاكر خدمة العملاء" : fr ? "Tickets du service client" : "Customer Service Tickets",
        description: ar ? "متابعة استفسارات العملاء وشكاواهم وأولويات المعالجة." : fr ? "Suivi des demandes, réclamations et priorités clients." : "Track customer requests, complaints and resolution priorities.",
        fields: [["ticket_number","رقم التذكرة","Ticket number","text",true],["customer","العميل","Customer","text",true],["subject","الموضوع","Subject","text",true],["details","التفاصيل","Details","text",false],["priority","الأولوية","Priority","select",true],["status","الحالة","Status","select",true],["assigned_to","المسؤول","Assigned to","text",false],["resolution","الحل","Resolution","text",false]]
      }
    };
    const template = templates[categoryFilter];
    if(!template) return;
    setBusy(true);setError("");setMessage("");
    try{
      const fields = template.fields.map(([key,arLabel,enLabel,type,required])=>({
        key, label: ar ? arLabel : fr ? enLabel : enLabel, type, required,
        options: type === "select" ? (key === "result" ? ["مقبول","مرفوض","قيد المراجعة"] : key === "priority" ? ["منخفضة","متوسطة","عالية","عاجلة"] : key === "stage" ? ["Lead","Qualified","Proposal","Negotiation","Won","Lost"] : ["جديد","قيد التنفيذ","مكتمل","متوقف"]) : []
      }));
      await createCompanyDeveloperModule(company.id,{name:template.name,description:template.description,fields});
      setMessage(ar ? "تم إنشاء الوحدة الأساسية بنجاح." : fr ? "Le module de base a été créé." : "Starter module created successfully.");
      await load();
    }catch(e){setError(e.message||t.error);}
    finally{setBusy(false);}
  }

  function updateField(index,patch){
    setFields(current=>current.map((field,i)=>i===index?{...field,...patch}:field));
  }
  function addField(){
    setFields(current=>[...current,emptyField()]);
  }
  function removeField(index){
    setFields(current=>current.length>1?current.filter((_,i)=>i!==index):current);
  }
  async function create(event){
    event.preventDefault();setBusy(true);setError("");setMessage("");
    try{
      if(!name.trim())throw new Error(t.nameError);
      if(fields.some(f=>!f.label.trim()))throw new Error(t.requiredError);
      const schema=fields.map((f,i)=>({
        key:"field_"+(i+1),
        label:f.label.trim(),
        type:f.type,
        required:Boolean(f.required),
        options:f.type==="select"?String(f.optionsText||"").split(",").map(x=>x.trim()).filter(Boolean):[]
      }));
      await createCompanyDeveloperModule(company.id,{name:name.trim(),description:description.trim()||null,fields:schema});
      setName("");setDescription("");setFields([{key:"title",label:"",type:"text",required:true,options:[]}]);
      setMessage(t.saved);await load();
    }catch(e){setError(e.message||t.error);}finally{setBusy(false);}
  }
  async function open(id){
    setSelected(id);setRecordValues({});setEditingRecordId(null);setError("");setDeviceCredential(null);setBiometricDevices([]);
    try{
      const data=await getCompanyDeveloperRecords(company.id,id);setRecords(Array.isArray(data)?data:[]);
      if(modules.find(module=>module.id===id)?.fields?.some(field=>field.key==="biometric_event_ids")){
        const devices=await getCompanyBiometricDevices(company.id,id);setBiometricDevices(Array.isArray(devices)?devices:[]);
      }
    }catch(e){setError(e.message||t.error);}
  }
  async function addRecord(event){
    event.preventDefault();if(!selectedModule)return;
    setBusy(true);setError("");setMessage("");
    try{
      const data={};
      for(const field of selectedModule.fields||[]){
        let value=recordValues[field.key];
        if(field.type==="number"&&value!==""&&value!=null)value=Number(value);
        if(field.type==="boolean")value=Boolean(value);
        data[field.key]=value??"";
      }
      if(editingRecordId){
        await updateCompanyDeveloperRecord(company.id,selected,editingRecordId,data);
        setMessage(t.updated);
      }else{
        await createCompanyDeveloperRecord(company.id,selected,data);
        setMessage(t.recordSaved);
      }
      setRecordValues({});setEditingRecordId(null);
      const rows=await getCompanyDeveloperRecords(company.id,selected);setRecords(Array.isArray(rows)?rows:[]);
    }catch(e){setError(e.message||t.error);}finally{setBusy(false);}
  }
  async function archive(id){
    setBusy(true);setError("");setMessage("");
    try{
      await archiveCompanyDeveloperModule(company.id,id);
      if(selected===id){setSelected(null);setRecords([]);}
      setMessage(t.archived);await load();
    }catch(e){setError(e.message||t.error);}finally{setBusy(false);}
  }
  function editRecord(row){
    const values={};
    for(const field of selectedModule?.fields||[]){
      const value=row.data?.[field.key];
      values[field.key]=field.type==="boolean"?Boolean(value):(value??"");
    }
    setRecordValues(values);setEditingRecordId(row.id);setMessage("");setError("");
  }
  async function removeRecord(recordId){
    if(!selectedModule)return;
    setBusy(true);setError("");setMessage("");
    try{
      await deleteCompanyDeveloperRecord(company.id,selectedModule.id,recordId);
      const rows=await getCompanyDeveloperRecords(company.id,selectedModule.id);
      setRecords(Array.isArray(rows)?rows:[]);
      if(editingRecordId===recordId){setEditingRecordId(null);setRecordValues({});}
    }catch(e){setError(e.message||t.error);}finally{setBusy(false);}
  }
  async function reviewLeave(recordId, decision){
    if(!selectedModule)return;
    setBusy(true);setError("");setMessage("");
    try{
      await decideCompanyLeaveRequest(company.id,selectedModule.id,recordId,decision);
      const rows=await getCompanyDeveloperRecords(company.id,selectedModule.id);
      setRecords(Array.isArray(rows)?rows:[]);
      setMessage(t.leaveReviewed);
    }catch(e){setError(e.message||t.error);}finally{setBusy(false);}
  }
  async function registerBiometricDevice(){
    if(!selectedModule||!deviceName.trim())return;
    setBusy(true);setError("");setMessage("");setDeviceCredential(null);
    try{
      const result=await createCompanyBiometricDevice(company.id,selectedModule.id,deviceName.trim());
      setDeviceCredential(result);setDeviceName("");
      const devices=await getCompanyBiometricDevices(company.id,selectedModule.id);setBiometricDevices(Array.isArray(devices)?devices:[]);
      setMessage(t.registerDevice);
    }catch(e){setError(e.message||t.error);}finally{setBusy(false);}
  }
  async function revokeBiometricDevice(deviceId){
    if(!selectedModule||!deviceId)return;
    setBusy(true);setError("");setMessage("");
    try{
      await revokeCompanyBiometricDevice(company.id,selectedModule.id,deviceId);
      const devices=await getCompanyBiometricDevices(company.id,selectedModule.id);setBiometricDevices(Array.isArray(devices)?devices:[]);
      if(deviceCredential?.id===deviceId)setDeviceCredential(null);
      setMessage(t.revokeDevice);
    }catch(e){setError(e.message||t.error);}finally{setBusy(false);}
  }
  async function reviewPayroll(recordId, decision){
    if(!selectedModule)return;
    setBusy(true);setError("");setMessage("");
    try{
      await decideCompanyPayrollRecord(company.id,selectedModule.id,recordId,decision);
      const rows=await getCompanyDeveloperRecords(company.id,selectedModule.id);
      setRecords(Array.isArray(rows)?rows:[]);
      setMessage(t.payrollUpdated);
    }catch(e){setError(e.message||t.error);}finally{setBusy(false);}
  }
  const isPayroll=selectedModule?.fields?.some(field=>field.key==="pay_period")&&selectedModule?.fields?.some(field=>field.key==="net_pay");
  const isAttendance=selectedModule?.fields?.some(field=>field.key==="biometric_event_ids");
  const biometricEndpoint=selectedModule?"/procurement/companies/"+encodeURIComponent(company.id)+"/developer/modules/"+encodeURIComponent(selectedModule.id)+"/attendance/biometric-events":"";
  const typeLabels={text:t.text,number:t.number,date:t.date,boolean:t.boolean,select:t.select};

  return <section dir={rtl ? "rtl" : "ltr"} className={isHRWorkspace ? "nova-hr-workspace" : "nova-developer-card"} style={{display:"grid",gap:14}}>
    <div className={isHRWorkspace ? "nova-hr-head" : "nova-developer-head"}>
      <div className={isHRWorkspace ? "nova-hr-heading" : ""}>
        {isHRWorkspace && <span className="nova-hr-heading-icon"><Users size={22}/></span>}
        <div>
          <h2>{titleOverride || categoryTitle || NOVA_MODULE_TITLES[language]?.companyModules || t.title}</h2>
          {isHRWorkspace && <p>{ar ? "إدارة الموظفين والطلبات والإجراءات اليومية من مساحة موحدة." : fr ? "Gérez les employés, les demandes et les opérations quotidiennes depuis un espace unique." : "Manage employees, requests and day-to-day operations in one organized workspace."}</p>}
        </div>
      </div>
      <button type="button" className={isHRWorkspace ? "nova-emp-btn" : undefined} onClick={load} disabled={busy}><RefreshCw size={14}/>{t.refresh}</button>
    </div>
    {!isHRWorkspace && <p className="nova-developer-meta">{t.hint}</p>}
    {categoryFilter && modules.length === 0 && (
      <div style={{display:"flex",gap:10,alignItems:"center",flexWrap:"wrap",padding:12,border:"1px solid var(--border,rgba(130,130,150,.2))",borderRadius:10}}>
        <span style={{fontSize:13,flex:1,minWidth:180}}>{ar ? "لا توجد وحدة لهذا القسم بعد. أنشئ قالباً عملياً جاهزاً ثم ابدأ بإضافة السجلات." : fr ? "Aucun module pour cette section. Créez un modèle prêt à l'emploi puis ajoutez vos enregistrements." : "No module exists for this section yet. Create a ready-to-use template, then add records."}</span>
        <button type="button" className="primary" onClick={createStarterModule} disabled={busy}>{busy ? t.loading || "…" : (ar ? "إنشاء الوحدة الأساسية" : fr ? "Créer le module de base" : "Create starter module")}</button>
      </div>
    )}
    {!isHRWorkspace && <form onSubmit={create} style={{display:"grid",gap:10}}>
      <input required minLength={2} maxLength={120} value={name} onChange={e=>setName(e.target.value)} aria-label={t.name} placeholder={t.name}/>
      <input maxLength={1000} value={description} onChange={e=>setDescription(e.target.value)} placeholder={t.desc}/>
      <div style={{display:"grid",gap:9}}>
        {fields.map((field,index)=><div key={field.key} style={{display:"grid",gridTemplateColumns:"minmax(130px,1.5fr) minmax(110px,1fr) auto auto",gap:7,alignItems:"center",padding:9,border:"1px solid var(--border,rgba(130,130,150,.2))",borderRadius:9}}>
          <input required value={field.label} onChange={e=>updateField(index,{label:e.target.value})} placeholder={t.fieldLabel}/>
          <select value={field.type} onChange={e=>updateField(index,{type:e.target.value,optionsText:""})} aria-label={t.type}>
            {Object.entries(typeLabels).map(([value,label])=><option key={value} value={value}>{label}</option>)}
          </select>
          <label style={{display:"flex",gap:5,alignItems:"center",whiteSpace:"nowrap",fontSize:12}}><input type="checkbox" checked={field.required} onChange={e=>updateField(index,{required:e.target.checked})}/>{t.required}</label>
          <button type="button" onClick={()=>removeField(index)} disabled={fields.length===1} title={t.remove}><Trash2 size={14}/></button>
          {field.type==="select"&&<input style={{gridColumn:"1 / -1"}} value={field.optionsText||""} onChange={e=>updateField(index,{optionsText:e.target.value})} placeholder={t.options}/>}
        </div>)}
      </div>
      <div style={{display:"flex",gap:8,flexWrap:"wrap"}}>
        <button type="button" onClick={addField}><Plus size={14}/>{t.addField}</button>
        <button className="primary" type="submit" disabled={busy||!company?.id}><Plus size={14}/>{t.create}</button>
      </div>
    </form>}
    {!isHRWorkspace && <div style={{display:"grid",gap:8}}>
      <strong>{t.preview}</strong>
      <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(150px,1fr))",gap:8}}>
        {fields.map((f,i)=><div key={f.key} style={{padding:9,border:"1px dashed var(--border,rgba(130,130,150,.3))",borderRadius:8}}>
          <small>{f.label||t.fieldLabel} {f.required?"*":""}</small>
          <div className="nova-developer-meta">{typeLabels[f.type]}{f.type==="select"&&f.optionsText?" · "+f.optionsText:""}</div>
        </div>)}
      </div>
    </div>}
    {error&&<p className="nova-developer-error" role="alert">{error}</p>}
    {message&&<p className="nova-developer-success" role="status">{message}</p>}
    <div className={isHRWorkspace ? "nova-hr-module-grid" : "nova-developer-list"}>
      {modules.length===0?<div className={isHRWorkspace ? "nova-hr-empty" : ""}><Users size={24}/><p>{isHRWorkspace ? (ar ? "لم يتم إعداد وحدات الموارد البشرية لهذه الشركة بعد." : fr ? "Aucun module RH n’est encore configuré pour cette entreprise." : "No HR modules have been configured for this company yet.") : t.empty}</p></div>:modules.map(m=><article className={isHRWorkspace ? "nova-hr-module-card" : "nova-developer-request"} key={m.id}>
        <div className="nova-developer-request-top"><strong>{m.name}</strong><div style={{display:"flex",gap:6}}>
          <button type="button" className={isHRWorkspace ? "nova-emp-btn" : undefined} onClick={()=>open(m.id)}><Eye size={14}/>{t.open}</button>
          <button type="button" className={isHRWorkspace ? "nova-emp-btn danger" : undefined} onClick={()=>archive(m.id)} disabled={busy}><Archive size={14}/>{t.archive}</button>
        </div></div>
        {m.description&&<p>{m.description}</p>}
        <small>{(m.fields||[]).map(f=>f.label).join(" · ")}</small>
      </article>)}
    </div>
    {selectedModule&&<div className={isHRWorkspace ? "nova-hr-records" : ""} style={{display:"grid",gap:9,borderTop:"1px solid var(--border,rgba(130,130,150,.2))",paddingTop:12}}>
      <div className="nova-developer-head"><h4>{t.records}: {selectedModule.name}</h4><button type="button" className={isHRWorkspace ? "nova-emp-btn" : undefined} onClick={()=>setSelected(null)}><X size={14}/>{t.close}</button></div>
      {isAttendance&&<div style={{padding:10,border:"1px solid var(--border,rgba(130,130,150,.2))",borderRadius:9,display:"grid",gap:7}}>
        <strong>{t.biometricInfo}</strong>
        <code style={{overflowWrap:"anywhere",fontSize:11}}>{biometricEndpoint}</code>
        <button type="button" className={isHRWorkspace ? "nova-emp-btn" : undefined} onClick={()=>navigator.clipboard?.writeText(biometricEndpoint)}>{t.copyEndpoint}</button>
        <small>{t.eventExample}</small>
        <pre style={{whiteSpace:"pre-wrap",fontSize:10,overflowWrap:"anywhere",margin:0}}>{'{ "employee_code": "E-001", "device_id": "GATE-01", "event_id": "unique-event-id", "timestamp": "2026-12-05T08:00:00+04:00", "event_type": "check_in" }'}</pre>
        <div style={{display:"flex",gap:8,flexWrap:"wrap"}}>
          <input value={deviceName} onChange={e=>setDeviceName(e.target.value)} placeholder={t.deviceName} maxLength={120}/>
          <button type="button" className={isHRWorkspace ? "nova-emp-btn primary" : "primary"} disabled={busy||deviceName.trim().length<2} onClick={registerBiometricDevice}>{t.registerDevice}</button>
        </div>
        {deviceCredential&&<div style={{display:"grid",gap:6}}>
          <strong>{t.deviceToken}</strong>
          <code style={{overflowWrap:"anywhere"}}>{deviceCredential.token}</code>
          <button type="button" className={isHRWorkspace ? "nova-emp-btn" : undefined} onClick={()=>navigator.clipboard?.writeText(deviceCredential.token)}>{t.copyToken}</button>
        </div>}
        <div style={{display:"grid",gap:6}}>
          <strong>{t.registeredDevices}</strong>
          {biometricDevices.map(device=><div key={device.id} style={{display:"flex",gap:8,alignItems:"center",justifyContent:"space-between",flexWrap:"wrap",padding:7,border:"1px solid var(--border,rgba(130,130,150,.2))",borderRadius:8}}>
            <span>{device.device_name} · {device.is_active?t.active:t.inactive}</span>
            <span className="nova-developer-meta">{device.last_used_at?new Date(device.last_used_at).toLocaleString():"—"}</span>
            {device.is_active&&<button type="button" className={isHRWorkspace ? "nova-emp-btn danger" : undefined} disabled={busy} onClick={()=>revokeBiometricDevice(device.id)}>{t.revokeDevice}</button>}
          </div>)}
        </div>
      </div>}
      <form onSubmit={addRecord} style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(180px,1fr))",gap:9}}>
        {(selectedModule.fields||[]).filter(field=>{
          const leaveSystemField=selectedModule.fields?.some(item=>item.key==="leave_type")&&["status","review_note"].includes(field.key);
          const payrollSystemField=isPayroll&&["status","gross_pay","net_pay","approval_note"].includes(field.key);
          return !leaveSystemField&&!payrollSystemField;
        }).map(field=><label key={field.key} style={{display:"grid",gap:5,fontSize:12}}>
          {field.label}{field.required?" *":""}
          {field.type==="select"?<select required={field.required} value={recordValues[field.key]??""} onChange={e=>setRecordValues(v=>({...v,[field.key]:e.target.value}))}><option value="">{t.selectValue}</option>{(field.options||[]).map(o=><option key={o} value={o}>{o}</option>)}</select>:
          field.type==="boolean"?<input type="checkbox" checked={Boolean(recordValues[field.key])} onChange={e=>setRecordValues(v=>({...v,[field.key]:e.target.checked}))}/>:
          <input type={field.type==="number"?"number":field.type==="date"?"date":"text"} required={field.required} value={recordValues[field.key]??""} onChange={e=>setRecordValues(v=>({...v,[field.key]:e.target.value}))}/>}
        </label>)}
        <div style={{gridColumn:"1 / -1",display:"flex",gap:8,flexWrap:"wrap"}}>
          <button className={isHRWorkspace ? "nova-emp-btn primary" : "primary"} type="submit" disabled={busy}><Plus size={14}/>{editingRecordId?t.editRecord:t.addRecord}</button>
          {editingRecordId&&<button type="button" className={isHRWorkspace ? "nova-emp-btn" : undefined} disabled={busy} onClick={()=>{setEditingRecordId(null);setRecordValues({});}}>{t.close}</button>}
        </div>
      </form>
      {records.length===0?<p className="nova-developer-meta">{t.noRecords}</p>:records.map(row=><article className="nova-developer-request" key={row.id}>
        {(selectedModule.fields||[]).map(field=><div key={field.key} style={{display:"flex",gap:8,flexWrap:"wrap"}}><strong>{field.label}:</strong><span>{String(row.data?.[field.key]??"—")}</span></div>)}
        <div style={{display:"flex",gap:8,marginTop:8,flexWrap:"wrap"}}>
          <button type="button" className={isHRWorkspace ? "nova-emp-btn" : undefined} disabled={busy} onClick={()=>editRecord(row)}>{t.editRecord}</button>
          <button type="button" className={isHRWorkspace ? "nova-emp-btn danger" : undefined} disabled={busy} onClick={()=>removeRecord(row.id)}>{t.deleteRecord}</button>
        </div>
        {selectedModule.fields?.some(field=>field.key==="status")&&row.data?.status==="Pending"&&selectedModule.fields?.some(field=>field.key==="leave_type")&&<div style={{display:"flex",gap:8,marginTop:8,flexWrap:"wrap"}}>
          <button type="button" className={isHRWorkspace ? "nova-emp-btn primary" : "primary"} disabled={busy} onClick={()=>reviewLeave(row.id,"Approved")}>{t.approveLeave}</button>
          <button type="button" className={isHRWorkspace ? "nova-emp-btn danger" : undefined} disabled={busy} onClick={()=>reviewLeave(row.id,"Rejected")}>{t.rejectLeave}</button>
        </div>}
        {isPayroll&&row.data?.status==="Draft"&&<div style={{display:"flex",gap:8,marginTop:8,flexWrap:"wrap"}}>
          <button type="button" className={isHRWorkspace ? "nova-emp-btn primary" : "primary"} disabled={busy} onClick={()=>reviewPayroll(row.id,"Approved")}>{t.approvePayroll}</button>
        </div>}
      </article>)}
    </div>}
  </section>;
}
