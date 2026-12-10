const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];
const state={lang:localStorage.getItem('nomi-lang')||'zh',route:location.hash||'#/'};
let companyApplication=null;
let companyApplicationStatus='preview';
let companyApplicationError='';
let platformReviewItems=null;
let platformReviewAccount=null;
let platformReviewError='';
let platformReviewDetail=null;
let platformReviewAttachments=null;
let platformReviewAttachmentError='';

function companyApiConnected(){return Boolean(companyApplication&&window.NomiApi);}
window.NomiCompanyPortal=Object.freeze({
  configure:function(baseUrl){window.NomiApi.configure({baseUrl});},
  authenticate:async function(verifiedAccessToken){
    window.NomiApi.setAccessToken(verifiedAccessToken);
    companyApplication=window.NomiCompanyApplication.create(window.NomiApi);
    companyApplicationStatus='loading';
    companyApplicationError='';
    try{
      const loaded=await companyApplication.load();
      const w=wizardData();
      w.data=loaded.data;
      w.attachments=loaded.attachments||[];
      const detailSteps=loaded.application.steps||[];
      const firstIncomplete=wizardSteps.findIndex(step=>{
        const item=detailSteps.find(x=>x.step_code===step.id);
        return !item||item.step_status!=='complete';
      });
      w.step=firstIncomplete<0?6:firstIncomplete;
      companyApplicationStatus=loaded.application.status||'draft';
      if((location.hash||'').includes('/company'))render();
      return loaded.application;
    }catch(error){
      companyApplicationError=error.message||'Unable to load application';
      companyApplicationStatus='error';
      window.NomiApi.clearAccessToken();
      companyApplication=null;
      throw error;
    }
  },
  signOut:function(){
    window.NomiApi.clearAccessToken();
    companyApplication=null;
    companyApplicationStatus='preview';
    companyApplicationError='';
    wizardData().step=0;
    wizardData().data={enterprise:{},factory:{},products:{},equipment_capacity:{},quality_qualification:{},site_media:{}};
    wizardData().attachments=[];
    if((location.hash||'').includes('/company'))render();
  },
  isConnected:companyApiConnected
});
window.NomiAdminPortal=Object.freeze({
  authenticate:async function(verifiedAccessToken){
    window.NomiApi.setAccessToken(verifiedAccessToken);
    platformReviewItems=null;
    platformReviewAccount=null;
    platformReviewDetail=null;
    platformReviewAttachments=null;
    platformReviewAttachmentError='';
    platformReviewError='';
    try{
      platformReviewAccount=await window.NomiApi.currentAccount();
      const result=await window.NomiApi.review.list();
      platformReviewItems=result.items||[];
      platformReviewDetail=null;
      platformReviewAttachments=null;
      platformReviewAttachmentError='';
      if((location.hash||'').includes('/app/reviews'))render();
      return {account:platformReviewAccount,items:platformReviewItems};
    }catch(error){
      platformReviewError=error.message||'Unable to load review queue';
      window.NomiApi.clearAccessToken();
      platformReviewItems=null;
      platformReviewAccount=null;
      platformReviewDetail=null;
      platformReviewAttachments=null;
      platformReviewAttachmentError='';
      if((location.hash||'').includes('/app/reviews'))render();
      throw error;
    }
  },
  refresh:async function(){
    const result=await window.NomiApi.review.list();
    platformReviewItems=result.items||[];
    return platformReviewItems;
  },
  openReview:async function(id){
    platformReviewDetail=await window.NomiApi.review.get(id);
    platformReviewAttachments=null;
    platformReviewAttachmentError='';
    try{const result=await window.NomiApi.review.attachments(id);platformReviewAttachments=result.items||[];}
    catch(error){platformReviewAttachmentError=error.message||'附件列表加载失败';}
    location.hash='#/app/reviews/'+id;
    return platformReviewDetail;
  },
  act:async function(action,id,comment){
    let result;
    if(action==='start')result=await window.NomiApi.review.start(id);
    else if(action==='supplement')result=await window.NomiApi.review.requestSupplement(id,comment);
    else if(action==='approve')result=await window.NomiApi.review.approve(id);
    else if(action==='reject')result=await window.NomiApi.review.reject(id,comment);
    else throw new TypeError('Unsupported review action');
    platformReviewDetail=await window.NomiApi.review.get(id);
    try{const attachmentResult=await window.NomiApi.review.attachments(id);platformReviewAttachments=attachmentResult.items||[];platformReviewAttachmentError='';}
    catch(error){platformReviewAttachments=null;platformReviewAttachmentError=error.message||'附件列表加载失败';}
    await this.refresh();
    render();
    return result;
  },
  signOut:function(){
    window.NomiApi.clearAccessToken();
    platformReviewItems=null;
    platformReviewAccount=null;
    platformReviewDetail=null;
    platformReviewAttachments=null;
    platformReviewAttachmentError='';
    platformReviewError='';
    companyApplication=null;
    companyApplicationStatus='preview';
    if((location.hash||'').includes('/app/reviews'))render();
  }
});const dict={zh:{navHow:'合作流程',navWhy:'加入诺米',login:'企业登录',join:'企业入库',footerLine:'连接中国制造与全球采购需求。'},en:{navHow:'How it works',navWhy:'Join Nomi',login:'Supplier login',join:'Join as a supplier',footerLine:'Connecting Chinese manufacturing with global sourcing needs.'}};
const suppliers=[{name:'湖州恒远精密制造有限公司',area:'中国 · 浙江 · 湖州',industry:'精密金属加工',products:'CNC 车削件、精密轴类、连接件',status:'核心供应商',level:'green',updated:'2026-12-06'},{name:'苏州启成工业设备有限公司',area:'中国 · 江苏 · 苏州',industry:'工业设备制造',products:'自动化设备、非标工装',status:'储备供应商',level:'blue',updated:'2026-12-05'},{name:'宁波海拓电气科技有限公司',area:'中国 · 浙江 · 宁波',industry:'电气零部件',products:'电缆接头、密封连接件',status:'潜在供应商',level:'gold',updated:'2026-12-04'}];
const t=(zh,en)=>state.lang==='zh'?zh:en;function toast(msg){const el=$('#toast')||document.body.appendChild(Object.assign(document.createElement('div'),{id:'toast',className:'toast'}));el.textContent=msg;el.classList.add('show');setTimeout(()=>el.classList.remove('show'),2200)}
function header(){ $$('.topbar [data-i18n]').forEach(el=>{const k=el.dataset.i18n;el.textContent=dict[state.lang][k]||el.textContent});}
function home(){return `<section class="hero"><div><div class="eyebrow">${t('面向全球采购的中国制造网络','A sourcing network for global buyers')}</div><h1>${t('让中国制造，<em>连接全球采购</em>','Connecting <em>Chinese manufacturing</em> with global buyers')}</h1><p class="hero-copy">${t('诺米帮助海外采购商寻找合适的中国生产工厂，也帮助有实力的制造企业更清晰地展示产品、设备与生产能力。','NOMI helps overseas procurement teams discover suitable manufacturers in China — and helps capable factories present their products, equipment and manufacturing capabilities with clarity.')}</p><div class="hero-actions"><a class="button button-dark" href="#/register">${t('申请加入供应商库','Apply to join the supplier network')} <span>→</span></a><a class="button button-outline" href="#/login">${t('企业登录','Supplier login')}</a></div><div class="hero-note">${t('企业自主提交资料 · 诺米审核入库 · 采购需求精准筛选','Self-submitted company profiles · Nomi review · Relevant supplier discovery')}</div></div><div class="hero-art"><div class="orbit"></div><div class="floating-tag tag-top"><span class="tag-dot"></span>${t('企业资料自主维护','Company-managed profiles')}</div><div class="factory-card"><div class="factory-visual"></div><div class="factory-meta"><div><span class="mini-label">${t('制造能力档案','MANUFACTURING PROFILE')}</span><br><strong>${t('真实工厂 · 清晰能力','Real factories · Clear capabilities')}</strong></div><span class="status green">NOMI VERIFIED*</span></div><p class="muted" style="font-size:11px;margin:12px 0 0">${t('*核实状态以具体资料和调查记录为准。','*Verification status is determined by individual records and evidence.')}</p></div><div class="floating-tag tag-bottom">✦ ${t('AI 辅助资料整理','AI-assisted profile building')}</div></div></section><section class="section" id="how"><div class="section-heading"><div class="eyebrow">${t('简单开始','GET STARTED')}</div><h2>${t('从企业资料，到采购机会','From your factory profile to sourcing opportunities')}</h2><p>${t('加入诺米不复杂。企业提供真实资料，诺米协助整理并审核，后续根据海外采购需求筛选合适的供应商。','Joining NOMI is straightforward: your company provides accurate information, NOMI helps organize and review it, and suitable suppliers can be shortlisted for future overseas sourcing needs.')}</p></div><div class="steps"><article class="step"><span class="step-num">01 / REGISTER</span><h3>${t('注册企业账号','Create an account')}</h3><p>${t('使用企业邮箱或联系人信息创建账号，提交企业主体资料及入库申请。','Create an account and submit your company details and supplier registration request.')}</p></article><article class="step"><span class="step-num">02 / BUILD PROFILE</span><h3>${t('完善工厂档案','Build your factory profile')}</h3><p>${t('填写工厂、产品、设备和生产能力，上传现场照片及可提供的证明材料。','Describe your factories, products, equipment and capabilities, and add photos or supporting documents.')}</p></article><article class="step"><span class="step-num">03 / REVIEW</span><h3>${t('审核与供应商入库','Review and admission')}</h3><p>${t('诺米结合资料和调查情况进行评估。提交资料不代表自动成为核心供应商。','NOMI reviews submitted information and investigation findings. Submission does not automatically grant core-supplier status.')}</p></article></div></section><section class="section why" id="why"><div class="section-heading"><div class="eyebrow">${t('为什么加入诺米','WHY NOMI')}</div><h2>${t('让工厂能力，被采购需求看见','Make your manufacturing capabilities easier to discover')}</h2></div><div class="benefits"><article class="benefit"><div class="benefit-icon">⌕</div><h3>${t('更清晰地展示能力','Present capabilities clearly')}</h3><p>${t('通过结构化的产品、设备、工艺与工厂资料，帮助采购方理解企业实际能做什么。','Structured product, equipment, process and factory information helps buyers understand what your business can actually make.')}</p></article><article class="benefit"><div class="benefit-icon">◎</div><h3>${t('匹配相关采购需求','Be considered for relevant sourcing')}</h3><p>${t('当海外采购商提出需求，诺米可根据产品和生产能力筛选合适的工厂。','When overseas buyers have a requirement, NOMI can shortlist factories based on product and manufacturing fit.')}</p></article><article class="benefit"><div class="benefit-icon">✧</div><h3>${t('资料持续维护','Keep your profile up to date')}</h3><p>${t('企业可以持续更新产品、设备、工厂和质量资料，逐步形成完整的能力档案。','Keep product, equipment, factory and quality information current as your capabilities evolve.')}</p></article></div></section><section class="cta-band"><div><h2>${t('准备好让更多海外采购商了解您的工厂？','Ready to help global buyers discover your factory?')}</h2><p>${t('现在提交企业资料，开启诺米供应商入库申请。','Submit your company profile to begin the NOMI supplier application.')}</p></div><a class="button button-light" href="#/register">${t('开始企业入库','Start supplier registration')} →</a></section>`;}
function auth(kind){const register=kind==='register';return `<section class="auth-wrap"><div class="auth-card"><div class="eyebrow">NOMI SUPPLIER PORTAL</div><h1>${register?t('企业入库申请','Supplier registration'):t('企业账号登录','Supplier portal login')}</h1><p>${register?t('创建企业账号，提交资料并申请加入诺米核心供应商库。','Create a company account, submit your profile and apply to join the NOMI supplier network.'):t('登录后可维护已关联企业的资料，查看入库申请进度。','Sign in to manage your linked company profile and track your application.')}</p><div class="notice">${t('企业注册后需完成企业身份关联与审核，审核通过后方可管理对应企业档案。','Company access is granted only after the company relationship has been reviewed and approved.')}</div>${register?'<div class="form-field"><label>'+t('企业名称','Company legal name')+'</label><input placeholder="'+t('请输入营业执照或注册文件上的企业名称','Enter the registered company name')+'"></div>':''}<div class="form-field"><label>${t('邮箱','Email')}</label><input type="email" placeholder="name@company.com"></div><div class="form-field"><label>${t('密码','Password')}</label><input type="password" placeholder="${t('请输入密码','Enter password')}"></div>${register?'<div class="form-field"><label>'+t('联系人姓名','Contact name')+'</label><input placeholder="'+t('请输入联系人姓名','Enter contact name')+'"></div><p class="form-hint">'+t('此页面为前端原型，暂未连接真实账号系统。','Prototype only — account services are not connected yet.')+'</p>':''}<button class="button button-dark" data-action="auth-submit">${register?t('提交注册申请（演示）','Submit registration (demo)'):t('登录（演示）','Sign in (demo)')}</button><div class="auth-links"><a href="#/">← ${t('返回诺米首页','Back to NOMI home')}</a><a href="#/${register?'login':'register'}">${register?t('已有账号？登录','Already registered? Sign in'):t('还没有账号？企业入库','New supplier? Register')}</a></div></div></section>`;}
function sidebar(active){const groups=[['工作台',[['⌂','智能搜索','search'],['▦','管理总览','overview']]],['供应商资源',[['▣','供应商管理','suppliers'],['＋','邀请供应商','invite'],['✓','入库审核','reviews']]],['资料与知识',[['▤','企业档案','profiles'],['◇','产品与设备','catalog'],['▧','调查与证据','evidence'],['✧','AI 知识库','knowledge']]],['系统设置',[['文','多语言管理','translations'],['♙','用户与权限','users'],['≡','操作日志','audit']]]];return `<aside class="sidebar"><div class="side-caption">NOMI WORKSPACE</div>${groups.map(([g,items])=>'<div class="side-caption">'+g+'</div>'+items.map(([ic,label,id])=>'<a class="side-link '+(active===id?'active':'')+'" href="#/app/'+id+'"><span class="side-icon">'+ic+'</span>'+label+'</a>').join('')).join('')}<div class="side-bottom"><a class="side-link" href="#/">↗ 返回官方主页</a></div></aside>`;}
function shell(active,content){return '<div class="app-shell">'+sidebar(active)+'<section class="workspace"><div class="notice" role="status"><strong>演示环境：</strong>当前管理工作区包含示例数据，尚未连接真实供应商数据库、权限与审核 API；请勿将页面数字或企业记录作为实际业务数据。</div>'+content+'</section></div>'}
function searchPage(){return shell('search',`<div class="search-hero"><div class="eyebrow" style="justify-content:center">NOMI AI SEARCH</div><h1>${t('你要寻找什么样的供应商？','What kind of supplier are you looking for?')}</h1><p>${t('用文字描述需求，或上传产品图片、技术文件，让 AI 帮你理解并筛选工厂。','Describe your requirement or upload product images and technical files. Let AI help interpret and shortlist factories.')}</p></div><div class="ai-searchbox"><textarea id="query" placeholder="${t('例如：寻找能生产不锈钢电缆密封接头、具备 CNC 加工能力的中国工厂……','e.g. Find manufacturers in China producing stainless steel cable glands with CNC machining capabilities...')}"></textarea><div class="search-tools"><div><label class="upload-label">▧ ${t('上传图片','Add image')}<input type="file" id="image-file" accept="image/*"></label><label class="upload-label">＋ ${t('上传文件','Add file')}<input type="file" id="doc-file" accept=".pdf,.doc,.docx,.xls,.xlsx"></label><span class="file-name" id="file-name"></span></div><button class="button button-dark button-small" data-action="run-search">✧ ${t('AI 搜索','AI Search')} →</button></div></div><div class="suggestions"><button class="suggestion" data-query="${t('寻找湖州童装生产工厂','Find children clothing manufacturers in Huzhou')}">${t('湖州童装工厂','Huzhou clothing factories')}</button><button class="suggestion" data-query="${t('精密金属零件加工供应商','Precision metal parts suppliers')}">${t('精密金属加工','Precision metal machining')}</button><button class="suggestion" data-query="${t('电缆密封接头生产厂家','Cable gland manufacturers')}">${t('电缆密封接头','Cable glands')}</button></div><div id="search-results" class="hidden"></div>`);}
function results(){return '<div class="panel" style="margin-top:28px"><div class="panel-title"><h3>'+t('供应商匹配结果','Supplier matches')+'</h3><span class="status blue">'+t('演示结果','DEMO RESULTS')+'</span></div><div class="panel">'+suppliers.map(s=>'<article class="supplier-card"><div><h3>'+s.name+'</h3><p>'+s.area+' · '+s.industry+'</p><p>'+s.products+'</p></div><span class="status '+s.level+'">'+s.status+'</span></article>').join('')+'</div></div>';}
function supplierTable(){return `<div class="workspace-head"><div><div class="eyebrow">SUPPLIER DIRECTORY</div><h1>${t('供应商管理','Supplier management')}</h1><p>${t('管理潜在、储备及核心供应商，跟踪资料完整度与最新动态。','Manage prospective, reserve and core suppliers, profile completeness and updates.')}</p></div><a class="button button-dark" href="#/app/invite">＋ ${t('邀请供应商入库','Invite supplier')}</a></div><div class="stat-grid"><div class="stat"><span>${t('供应商总数','Total suppliers')}</span><strong>1,284</strong><small>演示数据 · 非真实统计</small><small>+ 18 ${t('本月新增','this month')}</small></div><div class="stat"><span>${t('潜在供应商','Prospective')}</span><strong>412</strong><small>演示数据</small></div><div class="stat"><span>${t('储备供应商','Reserve')}</span><strong>536</strong><small>演示数据</small></div><div class="stat"><span>${t('核心供应商','Core')}</span><strong>336</strong><small>演示数据</small></div></div><div class="panel"><div class="toolbar"><input class="search-input" placeholder="${t('搜索企业、产品、地区或工艺','Search company, product, region or process')}"><select class="search-input" style="max-width:150px"><option>${t('全部层级','All tiers')}</option><option>${t('潜在供应商','Prospective')}</option><option>${t('储备供应商','Reserve')}</option><option>${t('核心供应商','Core')}</option></select><button class="button button-outline button-small" data-action="toast" data-message="${t('筛选条件已应用（演示）','Filters applied (demo)')}">${t('筛选','Filter')}</button></div><div class="table-wrap"><table><thead><tr><th>${t('企业名称','COMPANY')}</th><th>${t('地区','LOCATION')}</th><th>${t('主营方向','SPECIALTY')}</th><th>${t('层级','TIER')}</th><th>${t('最近更新','UPDATED')}</th><th></th></tr></thead><tbody>${suppliers.map((s,i)=>'<tr><td><strong>'+s.name+'</strong></td><td>'+s.area+'</td><td>'+s.industry+'</td><td><span class="status '+s.level+'">'+s.status+'</span></td><td>'+s.updated+'</td><td><a class="text-link" href="#/app/detail/'+i+'">'+t('详情','Details')+' →</a></td></tr>').join('')}</tbody></table></div></div>`;}
function detail(id){const s=suppliers[Number(id)]||suppliers[0];return `<div class="workspace-head"><div><div class="eyebrow">SUPPLIER PROFILE</div><h1>${s.name}</h1><p>${s.area} · ${s.industry}</p></div><span class="status ${s.level}">${s.status}</span></div><div class="profile-hero"><div class="mini-label" style="color:#9db6c1">AI MANUFACTURING CAPABILITY SUMMARY</div><h1>${t('AI 生产能力总结','AI manufacturing capability summary')}</h1><p>${t('根据当前示例档案，企业涉及','Based on this sample profile, the company is associated with')}${s.products}。${t('以上为档案摘要，不代表已完成现场核验。',' This is a profile summary, not proof of on-site verification.')}</p></div><div class="tabs">${['企业概况','工厂信息','产品档案','设备档案','生产工艺','生产能力','质量管理','研发技术','资质认证','现场资料','AI 分析','历史记录'].map((x,i)=>'<button class="'+(!i?'active':'')+'" data-tab="'+i+'">'+t(x,['Overview','Factories','Products','Equipment','Processes','Capabilities','Quality','R&D','Certifications','Media','AI analysis','History'][i])+'</button>').join('')}</div><div id="detail-tab" class="panel"><h3 style="font-size:14px">${t('企业基本信息','Company overview')}</h3><div class="split"><div><p class="mini-label">${t('供应商层级','Supplier tier')}</p><b>${s.status}</b><p class="mini-label" style="margin-top:20px">${t('主要产品','Main products')}</p><b>${s.products}</b></div><div><p class="mini-label">${t('资料更新时间','Last updated')}</p><b>${s.updated}</b><p class="mini-label" style="margin-top:20px">${t('资料来源状态','Information source')}</p><b>${t('示例数据，待实际接入','Sample data, pending integration')}</b></div></div></div>`;}

function reviewStatusLabel(status){return ({submitted:'待审核',under_review:'审核中',supplement_required:'待补充',approved:'已通过',rejected:'已拒绝'})[status]||status||'未知';}
function renderPlatformReviewQueue(){
  if(!platformReviewItems){
    return '<div class="panel"><div class="notice">当前审核列表仍为演示内容。真实审核队列需要平台管理员通过已配置的 OIDC 身份认证，并由后端校验 supplier_application.read 权限。</div>'+(platformReviewError?'<p class="form-hint">'+wizardEscape(platformReviewError)+'</p>':'')+'<span class="status blue">演示数据 · 非真实申请</span><div class="table-wrap"><table><thead><tr><th>示例企业</th><th>提交时间</th><th>完整度</th><th>状态</th></tr></thead><tbody><tr><td>东莞市某精密科技有限公司</td><td>2026-12-08</td><td>78%</td><td><span class="status gold">待审核</span></td></tr><tr><td>嘉兴某新材料有限公司</td><td>2026-12-07</td><td>61%</td><td><span class="status blue">待补充</span></td></tr></tbody></table></div></div>';
  }
  return '<div class="panel"><div class="panel-title"><h3>真实申请队列</h3><span class="status green">'+platformReviewItems.length+' 条</span></div><div class="toolbar"><button class="button button-outline button-small" data-review-refresh>刷新队列</button><span class="muted">当前数据来自供应商申请 API，审核操作受后端权限控制。</span></div><div class="table-wrap"><table><thead><tr><th>申请编号</th><th>提交时间</th><th>版本</th><th>状态</th><th>操作</th></tr></thead><tbody>'+platformReviewItems.map(item=>'<tr><td><strong>'+wizardEscape(item.id)+'</strong></td><td>'+wizardEscape(item.submitted_at||'—')+'</td><td>R'+wizardEscape(item.current_revision_no||0)+'</td><td><span class="status '+(item.status==='submitted'?'gold':'blue')+'">'+wizardEscape(reviewStatusLabel(item.status))+'</span></td><td><button class="button button-outline button-small" data-review-open="'+wizardEscape(item.id)+'">查看审核</button></td></tr>').join('')+'</tbody></table></div></div>';
}
function reviewAttachmentSize(value){
  const size=Number(value||0);
  if(!Number.isFinite(size)||size<0)return '大小未知';
  if(size<1024)return size+' B';
  if(size<1024*1024)return (size/1024).toFixed(1)+' KB';
  return (size/1024/1024).toFixed(2)+' MB';
}
function renderReviewAttachments(id){
  if(platformReviewAttachmentError)return '<div class="panel"><div class="panel-title"><h3>现场附件与证明材料</h3><button class="button button-outline button-small" data-review-attachments-refresh="'+wizardEscape(id)+'">重试</button></div><p class="form-hint">'+wizardEscape(platformReviewAttachmentError)+'</p></div>';
  if(platformReviewAttachments===null)return '<div class="panel"><h3>现场附件与证明材料</h3><p class="muted">正在读取附件清单…</p></div>';
  const items=platformReviewAttachments;
  const rows=items.length?items.map(file=>{
    const clean=file.attachment_status==='available'&&file.scan_status==='clean';
    const status=file.scan_status==='clean'?'安全检查通过':file.scan_status==='infected'?'检测到风险':file.scan_status==='error'?'扫描异常':'待安全检查';
    const validation=file.attachment_status==='available'?'可用':file.attachment_status==='rejected'?'已拒绝':'待验证';
    return '<tr><td><strong>'+wizardEscape(file.file_name||'未命名附件')+'</strong><div class="muted">'+wizardEscape(file.step_code||'')+' · SHA-256 '+wizardEscape(file.sha256||'未提供')+'</div></td><td>'+wizardEscape(file.detected_mime_type||'未知类型')+' · '+reviewAttachmentSize(file.file_size_bytes)+'</td><td><span class="status '+(clean?'green':file.scan_status==='infected'?'gold':'blue')+'">'+status+'</span><div class="muted">'+validation+'</div></td><td>'+(clean?'<button type="button" class="button button-outline button-small" data-review-attachment-download="'+wizardEscape(file.id)+'" data-review-application="'+wizardEscape(id)+'">安全下载</button>':'<span class="muted">暂不可下载</span>')+'</td></tr>';
  }).join(''):'<tr><td colspan="4" class="muted">此申请暂无附件。</td></tr>';
  return '<div class="panel"><div class="panel-title"><h3>现场附件与证明材料</h3><button class="button button-outline button-small" data-review-attachments-refresh="'+wizardEscape(id)+'">刷新附件</button></div><p class="muted">仅展示当前申请关联的附件。待检查、拒绝或扫描异常的文件不会开放下载。</p><div class="table-wrap"><table><thead><tr><th>文件</th><th>格式与大小</th><th>安全状态</th><th>操作</th></tr></thead><tbody>'+rows+'</tbody></table></div></div>';
}
function platformReviewDetailPage(id){
  const item=platformReviewDetail;
  if(!item||item.id!==id){
    if(window.NomiApi&&platformReviewItems&&!window.__nomiReviewLoading){
      window.__nomiReviewLoading=id;
      window.NomiAdminPortal.openReview(id).then(()=>render()).catch(error=>{platformReviewError=error.message||'加载审核详情失败';render();}).finally(()=>{window.__nomiReviewLoading=null;});
    }
    return '<div class="panel"><p>正在加载真实审核详情…</p></div>';
  }
  const enterprise=(item.payload&&item.payload.steps&&item.payload.steps.enterprise)||{};
  const events=item.review_events||[];
  let actions='';
  if(item.status==='submitted')actions='<button class="button button-dark" data-review-action="start" data-review-id="'+wizardEscape(id)+'">开始审核</button>';
  if(item.status==='under_review')actions='<button class="button button-outline" data-review-action="supplement" data-review-id="'+wizardEscape(id)+'">要求补充</button><button class="button button-dark" data-review-action="approve" data-review-id="'+wizardEscape(id)+'">批准申请</button><button class="button button-outline" data-review-action="reject" data-review-id="'+wizardEscape(id)+'">拒绝申请</button>';
  return '<div class="workspace-head"><div><div class="eyebrow">APPLICATION REVIEW</div><h1>'+wizardEscape(enterprise.legal_name||'供应商入库申请')+'</h1><p>申请编号：'+wizardEscape(id)+' · 版本 R'+wizardEscape(item.revision_no||item.current_revision_no||0)+'</p></div><span class="status blue">'+wizardEscape(reviewStatusLabel(item.status))+'</span></div>'+renderReviewAttachments(id)+'<div class="panel"><div class="panel-title"><h3>企业提交资料快照</h3><span class="muted">SHA-256：'+wizardEscape(item.content_sha256||'—')+'</span></div><pre style="white-space:pre-wrap;overflow-wrap:anywhere;max-height:420px;overflow:auto">'+wizardEscape(JSON.stringify(item.payload||{},null,2))+'</pre></div><div class="panel"><h3>审核意见</h3><div class="form-field"><textarea id="review-comment" rows="3" placeholder="要求补充或拒绝时必须填写原因"></textarea></div><div class="toolbar">'+actions+'</div></div><div class="panel"><h3>审核事件</h3>'+(events.length?events.map(event=>'<div class="supplier-card"><div><strong>'+wizardEscape(event.action)+'</strong><p>'+wizardEscape(event.comment||'无备注')+'</p></div><span class="muted">'+wizardEscape(event.created_at||'')+'</span></div>').join(''):'<p class="muted">暂无审核事件。</p>')+'</div>';
}
function adminPage(id){if(id.startsWith('reviews/'))return platformReviewDetailPage(id.split('/')[1]);if(id==='suppliers')return supplierTable();if(id.startsWith('detail/'))return detail(id.split('/')[1]);const map={overview:['管理总览','运营数据、入库进度和近期活动'],invite:['邀请供应商','创建企业邀请链接，邀请工厂自主注册并提交资料'],reviews:['入库审核','查看企业提交的入库申请、认领材料与审核记录'],profiles:['企业档案','企业主体、联系人、网站与企业登记资料'],catalog:['产品与设备','产品目录、型号规格、设备档案及生产工艺'],evidence:['调查与证据','来源记录、现场照片、证明文件与核实结论'],knowledge:['AI 知识库','文档解析、事实提取、AI 推断及知识关联'],translations:['多语言管理','中文原始资料、英文翻译、待校对内容与版本'],users:['用户与权限','平台管理员、调查人员、资料人员与审核角色'],audit:['操作日志','资料修改、审核、授权、导出与 AI 操作审计']};const [title,desc]=map[id]||map.overview;let body='';if(id==='overview')body='<div class="stat-grid">'+[['潜在供应商','412'],['储备供应商','536'],['核心供应商','336'],['待审核申请','17']].map(x=>'<div class="stat"><span>'+x[0]+'</span><strong>'+x[1]+'</strong></div>').join('')+'</div><div class="panel"><div class="panel-title"><h3>近期入库动态</h3><span class="status blue">演示数据</span></div>'+suppliers.map(s=>'<div class="supplier-card"><div><h3>'+s.name+'</h3><p>'+s.area+' · '+s.industry+'</p></div><span class="status '+s.level+'">'+s.status+'</span></div>').join('')+'</div>';else if(id==='invite')body='<div class="panel"><h3>创建企业邀请</h3><div class="form-field"><label>企业名称（可选）</label><input placeholder="输入目标企业名称"></div><div class="form-field"><label>邀请联系人邮箱（可选）</label><input placeholder="contact@factory.com"></div><div class="form-field"><label>邀请说明</label><textarea class="search-input" rows="3" placeholder="介绍诺米及供应商入库流程"></textarea></div><button class="button button-dark" data-action="toast" data-message="邀请链接已生成（演示）">生成邀请链接</button><div class="notice">邀请仅引导企业自主注册和提交资料，不会自动创建已核实档案或授予核心供应商等级。</div></div>';else if(id==='reviews')body=renderPlatformReviewQueue();else body='<div class="panel"><div class="empty-state"><div style="font-size:28px;margin-bottom:12px">✧</div><b>'+title+'工作区</b><p>'+desc+'</p><span class="status blue">页面结构已规划 · 待接入业务 API</span></div></div>';return '<div class="workspace-head"><div><div class="eyebrow">NOMI ADMINISTRATION</div><h1>'+title+'</h1><p>'+desc+'</p></div></div>'+body;}
const wizardSteps=[
 {id:'enterprise',title:'企业基本信息',en:'Enterprise',fields:[['legal_name','企业法定名称','Registered legal name','text'],['country_code','国家/地区代码（两位）','Two-letter country code','text']]},
 {id:'factory',title:'工厂信息',en:'Factory',fields:[['profile_name','工厂名称','Factory name','text']]},
 {id:'products',title:'产品信息',en:'Products',fields:[['product_name','主要产品名称','Main product name','text']]},
 {id:'equipment_capacity',title:'设备与生产能力',en:'Equipment & capacity',fields:[['equipment_name','主要设备或生产工艺','Key equipment or process','text']]},
 {id:'quality_qualification',title:'质量与资质',en:'Quality & qualifications',fields:[['quality_description','质量管理体系或资质说明','Quality system or qualification description','textarea']]},
 {id:'site_media',title:'现场资料',en:'Site information',fields:[['site_description','工厂现场与生产环境说明','Factory site and production environment','textarea']]}
];
function wizardData(){if(!window.__nomiWizard)window.__nomiWizard={step:0,data:{enterprise:{},factory:{},products:{},equipment_capacity:{},quality_qualification:{},site_media:{}},attachments:[]};if(!Array.isArray(window.__nomiWizard.attachments))window.__nomiWizard.attachments=[];return window.__nomiWizard;}
function wizardValue(step,key){return wizardData().data[step]?.[key]||'';}
function wizardComplete(step){const d=wizardData().data[step]||{};const spec=wizardSteps.find(x=>x.id===step);if(!spec)return false;return spec.fields.every(f=>String(d[f[0]]||'').trim().length>0)&&(step!=='enterprise'||String(d.country_code||'').trim().length===2);}
function wizardEscape(value){return String(value||'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function wizardAttachmentPanel(){const items=wizardData().attachments||[];return '<section class="form-field"><label>现场照片与证明文件</label><p class="muted">仅支持 PDF、JPG、PNG。上传后文件先进入安全检查，检查通过前不会开放下载或用于核验。</p><div class="toolbar"><input id="site-attachment" type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" '+(companyApiConnected()?'':'disabled')+'><button class="button button-outline" type="button" data-wizard-action="upload-attachment" '+(companyApiConnected()?'':'disabled title="需要完成企业身份认证"')+'>上传文件</button></div>'+(items.length?'<ul class="attachment-list">'+items.map(item=>'<li><span>'+wizardEscape(item.file_name||'附件')+'</span><small>'+wizardEscape(item.detected_mime_type||'待检测')+' · '+wizardEscape(item.attachment_status||'')+' · '+(item.scan_status==='clean'?'安全检查通过':item.scan_status==='infected'?'检测到风险':'待安全检查')+'</small>'+(item.attachment_status==='available'&&item.scan_status==='clean'?'<button type="button" class="text-link" data-attachment-download="'+wizardEscape(item.id)+'">下载</button>':'')+'</li>').join('')+'</ul>':'<p class="muted">尚未上传现场附件。</p>')+'</section>';}
function wizardStepContent(step){if(step===6){const complete=wizardSteps.filter(x=>wizardComplete(x.id)).length;const canSubmit=companyApiConnected()&&complete===6;return '<div class="panel"><h3>申请完整性检查</h3><p>已完成 '+complete+' / 6 个资料步骤。</p><div class="notice">'+(companyApiConnected()?'草稿已连接后端服务。提交后将生成不可变申请版本并进入审核队列。':'当前为前端交互预览：资料只保存在当前页面内存，刷新页面会丢失；尚未连接身份认证或后端。')+'</div><ul>'+wizardSteps.map(x=>'<li>'+x.title+'：'+(wizardComplete(x.id)?'已填写':'待完善')+'</li>').join('')+'</ul><button class="button button-outline" data-wizard-action="back">返回修改</button><button class="button button-dark" data-wizard-action="submit" '+(canSubmit?'':'disabled title="需完成真实身份认证并填写全部资料"')+'>正式提交申请</button></div>';}const spec=wizardSteps[step];const connected=companyApiConnected();return '<div class="panel"><div class="panel-title"><h3>'+spec.title+'</h3><span class="status blue">第 '+(step+1)+' / 6 步</span></div><p class="muted">请填写企业确认的真实信息。'+(connected?'本页可保存至企业申请草稿。':'当前尚未连接身份认证，内容仅保存在当前页面内存。')+'</p>'+spec.fields.map(f=>'<div class="form-field"><label for="wizard-'+f[0]+'">'+f[1]+'</label>'+(f[3]==='textarea'?'<textarea id="wizard-'+f[0]+'" data-wizard-field="'+f[0]+'" rows="4" placeholder="'+f[2]+'">'+wizardEscape(wizardValue(spec.id,f[0]))+'</textarea>':'<input id="wizard-'+f[0]+'" data-wizard-field="'+f[0]+'" type="text" value="'+wizardEscape(wizardValue(spec.id,f[0]))+'" placeholder="'+f[2]+'">')+'</div>').join('')+(spec.id==='site_media'?wizardAttachmentPanel():'')+'<div class="toolbar"><button class="button button-outline" data-wizard-action="back" '+(step===0?'disabled':'')+'>上一步</button><button class="button button-outline" data-wizard-action="save" '+(connected?'':'disabled title="需要完成企业身份认证"')+'>保存草稿</button><button class="button button-dark" data-wizard-action="next">填写完成并继续 →</button></div>'+(companyApplicationError?'<p class="form-hint">'+wizardEscape(companyApplicationError)+'</p>':'')+'</div>';}
function companyPortal(){const w=wizardData(),done=wizardSteps.filter(x=>wizardComplete(x.id)).length,progress=Math.round(done/6*100);return '<div class="app-shell"><aside class="sidebar"><div class="side-caption">SUPPLIER PORTAL</div><a class="side-link active" href="#/company">▦ 企业入库申请</a><div class="side-caption">APPLICATION STEPS</div>'+wizardSteps.map((x,i)=>'<a class="side-link '+(w.step===i?'active':'')+'" href="#/company" data-wizard-step="'+i+'">'+String(i+1).padStart(2,'0')+' '+x.title+(wizardComplete(x.id)?' ✓':'')+'</a>').join('')+'<a class="side-link '+(w.step===6?'active':'')+'" href="#/company" data-wizard-step="6">07 提交审核</a><div class="side-bottom"><a class="side-link" href="#/">返回官方主页</a></div></aside><section class="workspace"><div class="workspace-head"><div><div class="eyebrow">COMPANY SELF-SERVICE</div><h1>企业入库申请</h1><p>按步骤填写企业、工厂、产品及生产能力资料。</p></div><span class="status '+(companyApiConnected()?'green':'gold')+'">'+(companyApiConnected()?'API 已连接 · '+wizardEscape(companyApplicationStatus):'交互预览 · 未连接身份认证')+'</span></div><div class="panel"><div class="panel-title"><h3>资料填写进度</h3><b>'+done+'/6 项 · '+progress+'%</b></div><div class="progress"><span style="width:'+progress+'%"></span></div><p class="muted" style="font-size:12px">完成六项资料后可进入提交检查。'+(companyApiConnected()?'已连接后端时草稿保存在服务器，可重新登录恢复。':'当前数据仅保存在页面内存，刷新即清空。')+'</p></div><div class="wizard-steps">'+wizardSteps.map((x,i)=>'<button type="button" class="wizard-step '+(w.step===i?'active':'')+'" data-wizard-step="'+i+'">'+String(i+1).padStart(2,'0')+' '+x.title+(wizardComplete(x.id)?' ✓':'')+'</button>').join('')+'<button type="button" class="wizard-step '+(w.step===6?'active':'')+'" data-wizard-step="6">07 提交审核</button></div>'+wizardStepContent(w.step)+'</section></div>';}
function render(){state.route=location.hash||'#/';let route=state.route.replace(/^#\/?/,'');let html;if(route===''||route.startsWith('#'))html=home();else if(route==='login'||route==='register')html=auth(route);else if(route.startsWith('factory'))html=window.NomiFactoryWorkbench.render(route);else if(route==='company')html=companyPortal();else if(route==='app'||route==='app/search')html=searchPage();else if(route.startsWith('app/')){const id=route.slice(4),section=id.split('/')[0];html=shell(section==='detail'?'suppliers':section,adminPage(id));}else html=home();$('#view').innerHTML=html;header();$$('[data-tab]').forEach(b=>b.addEventListener('click',()=>{$$('[data-tab]').forEach(x=>x.classList.remove('active'));b.classList.add('active');$('#detail-tab').innerHTML='<div class="empty-state"><b>'+b.textContent+'</b><p>此资料分区已纳入页面结构，业务数据接口待开发。</p></div>'}));$$('[data-query]').forEach(b=>b.addEventListener('click',()=>{$('#query').value=b.dataset.query;$('#query').focus()}));const img=$('#image-file'),doc=$('#doc-file');[img,doc].filter(Boolean).forEach(el=>el.addEventListener('change',()=>$('#file-name').textContent=el.files[0]?.name||''));$('#year').textContent=new Date().getFullYear();}
document.addEventListener('input',e=>{const field=e.target.closest('[data-wizard-field]');if(!field)return;const w=wizardData(),step=wizardSteps[w.step];if(step)w.data[step.id][field.dataset.wizardField]=field.value;});
document.addEventListener('click',async e=>{const stepLink=e.target.closest('[data-wizard-step]');if(stepLink){e.preventDefault();wizardData().step=Number(stepLink.dataset.wizardStep);render();return;}const action=e.target.closest('[data-wizard-action]');if(!action)return;const w=wizardData(),kind=action.dataset.wizardAction;if(kind==='upload-attachment'){if(!companyApiConnected()){toast('请先完成企业身份认证。');return;}const input=$('#site-attachment'),file=input?.files?.[0];if(!file){toast('请先选择 PDF、JPG 或 PNG 文件。');return;}action.disabled=true;try{const result=await companyApplication.uploadAttachment('site_media',file);w.attachments=result.attachments||[];input.value='';toast('附件已上传，等待安全检查。');render();}catch(error){toast('上传失败：'+(error.message||'请稍后重试'));}finally{action.disabled=false;}return;}if(kind==='back'){w.step=Math.max(0,w.step-1);render();return;}if(kind==='save'||kind==='next'){const spec=wizardSteps[w.step];if(!spec)return;if(kind==='next'&&!wizardComplete(spec.id)){toast('请先填写本步骤必填信息。');return;}if(!companyApiConnected()){if(kind==='save'){toast('尚未完成身份认证，不能保存到服务器。');return;}w.step=Math.min(6,w.step+1);render();return;}try{await companyApplication.saveStep(spec.id,w.data[spec.id],kind==='next');companyApplicationStatus='draft';if(kind==='next')w.step=Math.min(6,w.step+1);toast(kind==='save'?'草稿已保存。':'本页已保存。');render();}catch(error){toast('保存失败：'+(error.message||'请稍后重试'));}return;}if(kind==='submit'){if(!companyApiConnected()){toast('请先完成企业身份认证。');return;}if(!wizardSteps.every(x=>wizardComplete(x.id))){toast('请先完成全部六项资料。');return;}try{const result=await companyApplication.submit();companyApplicationStatus=result.status||'submitted';toast('申请已提交，已生成申请版本。');w.step=6;render();}catch(error){toast('提交失败：'+(error.message||'请检查资料'));}}});
document.addEventListener('click',async e=>{const download=e.target.closest('[data-attachment-download]');if(download){if(!companyApiConnected()){toast('请先完成企业身份认证。');return;}try{const blob=await companyApplication.downloadAttachment(download.dataset.attachmentDownload);const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download='nomi-attachment';document.body.appendChild(link);link.click();link.remove();URL.revokeObjectURL(url);}catch(error){toast('下载失败：'+(error.message||'请稍后重试'));}return;}});
document.addEventListener('click',async e=>{
  const refresh=e.target.closest('[data-review-refresh]');
  if(refresh){try{await window.NomiAdminPortal.refresh();render();}catch(error){toast('刷新失败：'+(error.message||''));}return;}
  const attachmentRefresh=e.target.closest('[data-review-attachments-refresh]');
  if(attachmentRefresh){
    try{
      const result=await window.NomiApi.review.attachments(attachmentRefresh.dataset.reviewAttachmentsRefresh);
      platformReviewAttachments=result.items||[];
      platformReviewAttachmentError='';
      render();
    }catch(error){platformReviewAttachmentError=error.message||'附件列表加载失败';render();}
    return;
  }
  const attachmentDownload=e.target.closest('[data-review-attachment-download]');
  if(attachmentDownload){
    const applicationId=attachmentDownload.dataset.reviewApplication;
    const attachmentId=attachmentDownload.dataset.reviewAttachmentDownload;
    attachmentDownload.disabled=true;
    try{
      const blob=await window.NomiApi.review.downloadAttachment(applicationId,attachmentId);
      const record=(platformReviewAttachments||[]).find(x=>x.id===attachmentId);
      const url=URL.createObjectURL(blob);
      const link=document.createElement('a');
      link.href=url;
      link.download=record?.file_name||'nomi-attachment';
      document.body.appendChild(link);link.click();link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
      toast('附件下载已开始。');
    }catch(error){toast('下载失败：'+(error.message||'请稍后重试'));}
    finally{attachmentDownload.disabled=false;}
    return;
  }
  const open=e.target.closest('[data-review-open]');
  if(open){try{await window.NomiAdminPortal.openReview(open.dataset.reviewOpen);}catch(error){toast('打开失败：'+(error.message||''));}return;}
  const action=e.target.closest('[data-review-action]');
  if(action){const comment=$('#review-comment')?.value.trim()||'';if(['supplement','reject'].includes(action.dataset.reviewAction)&&!comment){toast('请填写审核原因。');return;}try{await window.NomiAdminPortal.act(action.dataset.reviewAction,action.dataset.reviewId,comment);toast('审核操作已记录。');}catch(error){toast('操作失败：'+(error.message||''));}}
});
document.addEventListener('click',e=>{const a=e.target.closest('[data-action]');if(!a)return;if(a.dataset.action==='auth-submit')toast(t('演示模式：账号服务尚未连接，未创建真实账号。','Demo mode: authentication is not connected; no account was created.'));if(a.dataset.action==='toast')toast(a.dataset.message||'已完成（演示）');if(a.dataset.action==='run-search'){const query=$('#query')?.value.trim()||'';if(!query){toast(t('请先描述采购需求，再执行搜索。','Describe your sourcing requirement before searching.'));$('#query')?.focus();return;}const box=$('#search-results');box.classList.remove('hidden');box.innerHTML=results();box.scrollIntoView({behavior:'smooth',block:'start'});}});document.addEventListener('click',e=>{const link=e.target.closest('[data-scroll]');if(!link)return;e.preventDefault();const target=document.getElementById(link.dataset.scroll);if(target)target.scrollIntoView({behavior:'smooth',block:'start'});});document.addEventListener('click',e=>{const b=e.target.closest('#mobile-menu');if(b)$('#main-nav').classList.toggle('open')});$('#language-switch').addEventListener('click',()=>{state.lang=state.lang==='zh'?'en':'zh';localStorage.setItem('nomi-lang',state.lang);render()});window.addEventListener('hashchange',render);render();