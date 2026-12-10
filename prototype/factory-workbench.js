(function attachNomiFactoryWorkbench(global) {
  'use strict';

  const state = {
    authenticated: false,
    account: null,
    enterpriseId: null,
    currentEnterprise: null,
    organizations: [],
    directoryProfile: null,
    partners: [],
    relationships: [],
    results: [],
    total: 0,
    query: '',
    entityType: 'all',
    loading: false,
    error: '',
    messages: [],
    messagesLoaded: false,
    messagesLoading: false,
    messageBox: 'inbox',
    messageError: '',
    activeConversation: null,
    conversationLoading: false,
    composeTarget: null,
    factories: [],
    factoriesLoaded: false,
    factoriesLoading: false,
    factoryError: '',
    activeFactory: null,
    factoryEquipment: [],
    factoryCapacity: [],
    factoryDetailLoading: false,
    showFactoryForm: false,
    products: [],
    productsLoaded: false,
    productsLoading: false,
    productError: '',
    activeProduct: null,
    productDetailLoading: false,
    showProductForm: false,
    showProductEdit: false,
    summary: null,
    summaryLoaded: false,
    summaryLoading: false,
    summaryError: ''
  };

  const modules = [
    ['home', '工作台首页', 'layout-dashboard'],
    ['search', '企业搜索', 'search'],
    ['products', '产品中心', 'package'],
    ['messages', '合作消息', 'inbox'],
    ['group-production', '生产拼单', 'combine'],
    ['factories', '工厂档案', 'factory'],
    ['partners', '客户与合作伙伴', 'handshake'],
    ['files', '资料与文件', 'files'],
    ['organization', '组织管理', 'users']
  ];

  function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, char => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[char]);
  }

  function notify(message) {
    const node = document.getElementById('toast');
    if (node) {
      node.textContent = message;
      node.classList.add('show');
      setTimeout(() => node.classList.remove('show'), 2400);
    }
  }

  function shell(active, content) {
    return '<div class="factory-workbench-shell">' +
      '<aside class="factory-workbench-sidebar">' +
        '<a class="factory-workbench-brand" href="#/factory/home"><span class="brand-mark">N</span><span><b>NOMI</b><small>FACTORY WORKBENCH</small></span></a>' +
        '<div class="factory-workbench-context"><small>当前企业</small><strong>' +
          escapeHtml(state.currentEnterprise && state.currentEnterprise.legal_name || '尚未选择企业') +
        '</strong><small>' + escapeHtml(state.currentEnterprise && state.currentEnterprise.membership_role || '') + '</small>' +
        '<button class="text-link" type="button" data-factory-action="switch-enterprise">切换企业</button></div>' +
        '<div class="side-caption">工厂工作台</div>' +
        modules.map(([id, label]) => '<a class="side-link ' + (active === id ? 'active' : '') +
          '" href="#/factory/' + id + '">' + escapeHtml(label) + '</a>').join('') +
        '<div class="side-bottom"><a class="side-link" href="#/" data-factory-action="sign-out">退出工作台</a></div>' +
      '</aside><section class="factory-workbench-main">' +
        '<header class="factory-workbench-header"><div><div class="eyebrow">NOMI FACTORY WORKBENCH</div><strong>' +
          escapeHtml((modules.find(item => item[0] === active) || modules[0])[1]) +
        '</strong></div><span class="status green">平台内部工作区</span></header>' +
        content +
      '</section></div>';
  }

  function authRequired() {
    return '<div class="factory-workbench-empty"><h2>需要企业身份认证</h2>' +
      '<p>工厂工作台仅向已登录且拥有有效企业成员身份的用户开放。当前仓库尚未配置 OIDC 登录回调；认证完成后由身份回调调用 NomiFactoryWorkbench.authenticate(token, enterpriseId)。</p>' +
      '<a class="button button-outline" href="#/">返回首页</a></div>';
  }

  function selectEnterprisePage() {
    return '<div class="factory-workbench-locked"><div class="factory-workbench-empty"><h2>选择当前企业</h2><p>此账户加入了多个企业。请选择本次要使用的企业身份，工作台数据和操作权限将按该企业成员关系确定。</p>' +
      (state.organizations.length ? state.organizations.map(item =>
        '<button class="factory-enterprise-choice" type="button" data-factory-action="select-enterprise" data-enterprise-id="' +
        escapeHtml(item.enterprise_id) + '"><strong>' + escapeHtml(item.legal_name) +
        '</strong><span>' + escapeHtml(item.membership_role) + ' · ' + escapeHtml(item.business_types || '未设置业务类型') +
        '</span></button>').join('') : '<p>当前账户没有已生效的企业成员关系，请先完成企业入驻和成员授权。</p>') +
      '</div></div>';
  }

  function homePage() {
    const summary = state.summary;
    const stats = summary ? [
      ['产品档案', summary.product_count, 'products'],
      ['生产工厂', summary.factory_count, 'factories'],
      ['待处理合作请求', summary.incoming_request_count, 'messages'],
      ['未读合作会话', summary.unread_conversation_count, 'messages'],
      ['收藏合作企业', summary.partner_count, 'partners']
    ] : [];
    const statHtml = state.summaryLoading ? '<div class="factory-workbench-empty">正在加载真实经营数据…</div>' :
      state.summaryError ? '<div class="factory-workbench-empty error">' + escapeHtml(state.summaryError) + '</div>' :
      summary ? '<div class="factory-dashboard-stats">' + stats.map(([label, value, target]) =>
        '<a href="#/factory/' + target + '" class="factory-dashboard-stat"><small>' + escapeHtml(label) +
        '</small><strong>' + escapeHtml(value) + '</strong></a>').join('') + '</div>' :
      '<div class="factory-workbench-empty">暂无经营统计数据。</div>';
    return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">FACTORY OPERATIONS</div><h1>工厂工作台</h1><p>管理产品、寻找上下游合作伙伴，并处理诺米平台内部业务消息。</p></div></div>' +
      statHtml + '<div class="factory-workbench-module-grid">' +
      modules.slice(1).map(([id, label]) => '<a class="factory-workbench-module" href="#/factory/' + id + '"><strong>' +
        escapeHtml(label) + '</strong><span>打开模块 →</span></a>').join('') +
      '</div><div class="factory-workbench-note">首页统计来自当前企业的真实数据库记录，并按当前成员身份和企业范围计算；不会使用模拟数字。</div></div>';
  }

  function searchPage() {
    const resultHtml = state.loading ? '<div class="factory-workbench-empty">正在搜索诺米平台企业资料…</div>' :
      state.error ? '<div class="factory-workbench-empty error">' + escapeHtml(state.error) + '</div>' :
      state.results.length ? '<div class="factory-search-results"><div class="panel-title"><strong>搜索结果</strong><span>' + state.total + ' 条</span></div>' +
        state.results.map(item => '<article class="factory-search-result"><div><span class="status blue">' +
          escapeHtml(({enterprise:'企业',factory:'工厂',product:'产品'})[item.entity_type] || item.entity_type) +
          '</span><h3>' + escapeHtml(item.name) + '</h3><p>' + escapeHtml(item.enterprise_name || '') +
          (item.location ? ' · ' + escapeHtml(item.location) : '') + '</p><small>' + escapeHtml(item.summary || '') +
          '</small></div><button class="button button-outline button-small" data-factory-action="bookmark" data-enterprise-id="' +
          escapeHtml(item.enterprise_id) + '">收藏企业</button></article>').join('') + '</div>' :
      '<div class="factory-workbench-empty"><strong>暂无搜索结果</strong><p>请尝试其他企业名称、产品名称或工厂所在地。只搜索已在诺米平台登记且允许平台内搜索的企业资料。</p></div>';

    return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">INTERNAL ENTERPRISE DIRECTORY</div><h1>企业搜索</h1><p>搜索诺米平台内部企业、工厂和产品，主动寻找上下游合作伙伴。</p></div><a class="text-link" href="#/factory/directory">企业搜索展示设置 →</a></div>' +
      '<form class="factory-search-form" data-factory-search><input name="q" type="search" minlength="2" maxlength="160" required value="' +
      escapeHtml(state.query) + '" placeholder="搜索企业名称、产品、工厂或所在地">' +
      '<select name="entity_type"><option value="all"' + (state.entityType === 'all' ? ' selected' : '') + '>全部类型</option>' +
      '<option value="enterprise"' + (state.entityType === 'enterprise' ? ' selected' : '') + '>企业</option>' +
      '<option value="factory"' + (state.entityType === 'factory' ? ' selected' : '') + '>工厂</option>' +
      '<option value="product"' + (state.entityType === 'product' ? ' selected' : '') + '>产品</option></select>' +
      '<button class="button button-dark" type="submit" ' + (state.loading ? 'disabled' : '') + '>搜索</button></form>' +
      '<div class="factory-workbench-note">搜索范围：诺米平台内部登记资料。企业未授权平台内展示的资料不会出现在其他企业的搜索结果中；互联网搜索情报不会混入此处。</div>' +
      resultHtml + '</div>';
  }

  function messagesPage() {
    if (state.composeTarget) {
      return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">NEW COOPERATION REQUEST</div><h1>发起合作请求</h1><p>收件方：' +
        escapeHtml(state.composeTarget.name) + '</p></div></div><form class="factory-message-compose" data-factory-compose>' +
        '<label>消息主题<input name="subject" maxlength="240" required placeholder="例如：寻求长期供货合作"></label>' +
        '<label>合作说明<textarea name="body" rows="6" maxlength="10000" required placeholder="介绍企业、合作目的和具体需求。"></textarea></label>' +
        '<div class="toolbar"><button class="button button-outline" type="button" data-factory-action="cancel-compose">取消</button><button class="button button-dark" type="submit">发送合作请求</button></div></form></div>';
    }
    if (state.activeConversation) {
      const conversation = state.activeConversation;
      return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">COOPERATION MESSAGE</div><h1>' +
        escapeHtml(conversation.subject) + '</h1><p>' + escapeHtml(conversation.counterparty_name || '') +
        ' · ' + escapeHtml(conversation.status || 'open') + '</p></div><button class="button button-outline" data-factory-action="back-to-inbox">返回收件箱</button></div>' +
        '<div class="factory-message-thread">' + (conversation.messages || []).map(message =>
          '<article class="factory-message-bubble ' + (message.sender_enterprise_id === state.enterpriseId ? 'mine' : '') + '"><div class="factory-message-meta">' +
          escapeHtml(message.sender_name || '平台用户') + ' · ' + escapeHtml(message.created_at || '') + '</div><p>' +
          escapeHtml(message.body) + '</p></article>').join('') + '</div>' +
        (conversation.box === 'inbox' && conversation.status === 'open' ? '<div class="factory-message-decisions"><strong>处理合作请求</strong><button class="button button-dark" data-factory-action="accept-request">接受合作</button><button class="button button-outline" data-factory-action="decline-request">暂不合作</button></div>' : '') +
        '<form class="factory-message-reply" data-factory-reply><textarea name="body" rows="3" maxlength="10000" required placeholder="输入回复内容…"></textarea><button class="button button-dark" type="submit">发送回复</button></form></div>';
    }
    const list = state.messagesLoading ? '<div class="factory-workbench-empty">正在加载平台内部消息…</div>' :
      state.messageError ? '<div class="factory-workbench-empty error">' + escapeHtml(state.messageError) + '</div>' :
      state.messages.length ? '<div class="factory-message-list">' + state.messages.map(item =>
        '<button type="button" class="factory-message-row ' + (item.unread ? 'unread' : '') +
        '" data-factory-action="open-message" data-conversation-id="' + escapeHtml(item.id) + '">' +
        '<span class="factory-message-row-main"><strong>' + escapeHtml(item.subject) + '</strong><small>' +
        escapeHtml(item.counterparty_name || '') + ' · ' + escapeHtml(item.last_message_body || '') +
        '</small></span><span class="factory-message-row-meta">' + (item.unread ? '<em>未读</em>' : '') +
        '<small>' + escapeHtml(item.last_message_at || '') + '</small></span></button>').join('') + '</div>' :
      '<div class="factory-workbench-empty"><strong>暂无平台内部消息</strong><p>当诺米平台内其他企业向本企业发起合作请求、采购询价或寻源合作时，消息会出现在这里。</p></div>';
    return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">INTERNAL COOPERATION INBOX</div><h1>合作消息</h1><p>仅展示诺米平台内部真实业务消息，不包含互联网搜索推测信息。</p></div></div>' +
      '<div class="factory-message-tabs"><button class="' + (state.messageBox === 'inbox' ? 'active' : '') +
      '" data-factory-action="message-box" data-box="inbox">收件箱</button><button class="' +
      (state.messageBox === 'sent' ? 'active' : '') + '" data-factory-action="message-box" data-box="sent">已发送</button><button class="' +
      (state.messageBox === 'all' ? 'active' : '') + '" data-factory-action="message-box" data-box="all">全部</button></div>' +
      list + '</div>';
  }

  function factoryPage() {
    if (state.factoryDetailLoading) {
      return '<div class="factory-workbench-page"><div class="factory-workbench-empty">正在加载工厂档案…</div></div>';
    }
    if (state.activeFactory) {
      const factory = state.activeFactory;
      const facilityOptions = (factory.facilities || []).map(item =>
        '<option value="' + escapeHtml(item.facility_id) + '">' +
        escapeHtml(item.facility_name || item.city) + '</option>').join('');
      return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">FACTORY PROFILE</div><h1>' +
        escapeHtml(factory.profile_name) + '</h1><p>' + escapeHtml((factory.facilities || []).map(x => [x.city, x.country_code].filter(Boolean).join(', ')).join(' / ')) +
        '</p></div><button class="button button-outline" data-factory-action="back-to-factories">返回工厂列表</button></div>' +
        '<div class="factory-detail-grid"><section class="factory-detail-panel"><h2>设备登记</h2><p>登记设备基本资料，不根据设备数量推算实际产能。</p>' +
        (state.factoryEquipment.length ? '<div class="factory-data-list">' + state.factoryEquipment.map(item =>
          '<div><strong>' + escapeHtml(item.equipment_name) + '</strong><small>' +
          escapeHtml([item.brand, item.model, '数量 ' + item.quantity, item.equipment_status].filter(Boolean).join(' · ')) +
          '</small></div>').join('') + '</div>' : '<div class="muted">暂无设备登记</div>') +
        '<form class="factory-inline-form" data-factory-equipment-form><h3>登记设备</h3><input name="equipment_category" required placeholder="设备类别，如 CNC 加工"><input name="equipment_name" required placeholder="设备名称"><input name="brand" placeholder="品牌（选填）"><input name="model" placeholder="型号（选填）"><input name="quantity" type="number" min="0.01" step="0.01" required placeholder="数量"><select name="equipment_status"><option value="in_use">使用中</option><option value="idle">闲置</option><option value="stopped">停用</option><option value="unknown">未知</option></select>' +
        '<select name="facility_id"><option value="">不指定场地</option>' + facilityOptions + '</select><button class="button button-dark" type="submit">保存设备</button></form></section>' +
        '<section class="factory-detail-panel"><h2>生产能力申报</h2><p>企业自主申报本工厂产能，记录统计周期和更新时间。</p>' +
        (state.factoryCapacity.length ? '<div class="factory-data-list">' + state.factoryCapacity.map(item =>
          '<div><strong>' + escapeHtml(item.product_name || '未关联具体产品') + ' · ' + escapeHtml(item.quantity) + ' ' + escapeHtml(item.quantity_unit) + '</strong><small>' +
          escapeHtml(item.period_type) + ' · ' + escapeHtml(item.statistic_date) + ' · ' + escapeHtml(item.capacity_type) +
          '</small></div>').join('') + '</div>' : '<div class="muted">暂无产能申报记录</div>') +
        '<form class="factory-inline-form" data-factory-capacity-form><h3>申报产能</h3><input name="quantity" type="number" min="0" step="0.0001" required placeholder="产能数量"><input name="quantity_unit" required placeholder="单位，如 件"><select name="period_type"><option value="month">每月</option><option value="day">每日</option><option value="year">每年</option><option value="period">指定周期</option></select><label>统计日期<input name="statistic_date" type="date" required></label><label>周期开始<input name="period_start" type="date"></label><label>周期结束<input name="period_end" type="date"></label><button class="button button-dark" type="submit">保存产能申报</button></form></section></div></div>';
    }
    const list = state.factoriesLoading ? '<div class="factory-workbench-empty">正在加载工厂档案…</div>' :
      state.factoryError ? '<div class="factory-workbench-empty error">' + escapeHtml(state.factoryError) + '</div>' :
      state.factories.length ? '<div class="factory-factory-list">' + state.factories.map(factory =>
        '<button type="button" class="factory-factory-row" data-factory-action="open-factory" data-factory-id="' +
        escapeHtml(factory.factory_id) + '"><span><strong>' + escapeHtml(factory.profile_name) +
        '</strong><small>' + escapeHtml((factory.facilities || []).map(x => [x.city, x.country_code].filter(Boolean).join(', ')).join(' / ')) +
        '</small></span><span><small>' + escapeHtml(factory.equipment_count) + ' 台设备</small><small>' +
        escapeHtml(factory.capacity_record_count) + ' 条产能记录</small></span></button>').join('') + '</div>' :
      '<div class="factory-workbench-empty"><strong>尚未建立工厂档案</strong><p>请先登记真实生产场地，再维护设备、产品和产能信息。</p></div>';
    return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">FACTORY REGISTRY</div><h1>工厂档案</h1><p>一个企业可以关联多个工厂，各工厂的设备和产能独立管理。</p></div><button class="button button-dark" data-factory-action="new-factory">＋ 新建工厂</button></div>' +
      (state.showFactoryForm ? '<form class="factory-inline-form factory-create-form" data-factory-create><h2>新建工厂档案</h2><input name="profile_name" required placeholder="工厂名称"><textarea name="profile_description" rows="3" placeholder="工厂简介（选填）"></textarea><div class="factory-form-grid"><input name="facility_name" placeholder="生产场地名称"><input name="country_code" value="CN" maxlength="2" required placeholder="国家代码"><input name="admin_area_1" placeholder="省/州"><input name="city" required placeholder="城市"><input name="address_line" required placeholder="详细地址"><select name="relation_type"><option value="owner">自有工厂</option><option value="operator">运营管理</option><option value="authorized_manager">授权管理</option><option value="partner">合作工厂</option><option value="other">其他关系</option></select><select name="production_status"><option value="operating">正常生产</option><option value="temporarily_stopped">暂时停产</option><option value="under_construction">建设中</option><option value="closed">已关闭</option><option value="unknown">未知</option></select></div><div class="toolbar"><button type="button" class="button button-outline" data-factory-action="cancel-new-factory">取消</button><button class="button button-dark" type="submit">创建工厂档案</button></div></form>' : '') +
      list + '</div>';
  }

  function productPage() {
    if (state.productDetailLoading) {
      return '<div class="factory-workbench-page"><div class="factory-workbench-empty">正在加载产品档案…</div></div>';
    }
    if (state.activeProduct) {
      const product = state.activeProduct;
      const models = (product.models || []).map(model =>
        '<section class="product-model-detail"><h3>' + escapeHtml([model.model_code, model.model_name].filter(Boolean).join(' · ') || '未命名型号') +
        '</h3>' + (model.variants || []).map(variant =>
          '<div class="product-variant-detail"><strong>' + escapeHtml([variant.variant_code, variant.variant_name].filter(Boolean).join(' · ') || '规格组合') +
          '</strong>' + ((variant.specifications || []).length ? '<ul>' + variant.specifications.map(spec =>
            '<li>' + escapeHtml(spec.attribute_name) + '：' + escapeHtml(spec.attribute_value) + ' ' + escapeHtml(spec.unit_code || '') +
            '</li>').join('') + '</ul>' : '<small>暂无动态参数</small>') + '</div>').join('') +
        '</section>').join('') || '<div class="muted">尚未添加产品型号</div>';
      const moqs = (product.moqs || []).map(item =>
        '<div class="product-data-row">' + escapeHtml(item.minimum_quantity) + ' ' + escapeHtml(item.unit_code) +
        (item.note ? ' · ' + escapeHtml(item.note) : '') + '</div>').join('') || '<div class="muted">未设置 MOQ</div>';
      const tiers = (product.price_tiers || []).map(item =>
        '<div class="product-data-row">' + escapeHtml(item.minimum_quantity) + '–' +
        escapeHtml(item.maximum_quantity || '以上') + ' · ' + escapeHtml(item.currency_code) + ' ' +
        escapeHtml(item.price_amount) + ' / ' + escapeHtml(item.price_unit_code) +
        ' · ' + escapeHtml(item.visibility_scope) + '</div>').join('') || '<div class="muted">未设置价格阶梯</div>';
      return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">PRODUCT PROFILE</div><h1>' +
        escapeHtml(product.product_name) + '</h1><p>' + escapeHtml((product.categories || []).map(x => x.category_name).join(' / ')) +
        '</p></div><div class="toolbar"><button class="button button-outline" data-factory-action="back-to-products">返回产品列表</button><button class="button button-dark" data-factory-action="edit-product">编辑产品</button></div></div>' +
        (state.showProductEdit ? '<form class="factory-inline-form" data-product-edit><h2>编辑产品资料</h2><input name="product_name" required value="' + escapeHtml(product.product_name) +
        '" placeholder="产品名称"><input name="category_name" value="' + escapeHtml((product.categories || []).map(x => x.category_name)[0] || '') +
        '" placeholder="产品分类"><input name="material" value="' + escapeHtml(product.material || '') +
        '" placeholder="材质"><input name="brand_name" value="' + escapeHtml(product.brand_name || '') +
        '" placeholder="品牌"><textarea name="description" rows="3" placeholder="产品描述">' + escapeHtml(product.description || '') +
        '</textarea><div class="toolbar"><button type="button" class="button button-outline" data-factory-action="cancel-product-edit">取消</button><button class="button button-dark" type="submit">保存修改</button></div></form>' : '') +
        '<div class="product-detail-grid"><section class="factory-detail-panel"><h2>产品资料</h2><div class="product-data-row">材质：' + escapeHtml(product.material || '未填写') +
        '</div><div class="product-data-row">品牌：' + escapeHtml(product.brand_name || '未填写') + '</div><p>' +
        escapeHtml(product.description || '暂无产品描述') + '</p><h2>实际生产工厂</h2>' +
        (product.factories || []).map(f => '<div class="product-data-row">' + escapeHtml(f.factory_name) + ' · ' + escapeHtml(f.production_relation_type) + '</div>').join('') +
        '<h2>产品图片</h2><div class="muted">' + (product.images || []).length + ' 张图片 · 图片上传接口尚未接入</div></section>' +
        '<section class="factory-detail-panel"><h2>型号与规格</h2>' + models + '<h2>最小起订量</h2>' + moqs +
        '<h2>价格阶梯</h2>' + tiers + '</section></div></div>';
    }
    const list = state.productsLoading ? '<div class="factory-workbench-empty">正在加载产品目录…</div>' :
      state.productError ? '<div class="factory-workbench-empty error">' + escapeHtml(state.productError) + '</div>' :
      state.products.length ? '<div class="factory-product-list">' + state.products.map(product =>
        '<button type="button" class="factory-product-row" data-factory-action="open-product" data-product-id="' +
        escapeHtml(product.product_id) + '"><span><strong>' + escapeHtml(product.product_name) +
        '</strong><small>' + escapeHtml(product.category_name || '未分类') + ' · ' +
        escapeHtml(product.material || '材质未填写') + '</small></span><span><small>' +
        escapeHtml(product.factories.length) + ' 个生产工厂</small><small>' +
        escapeHtml(product.model_count) + ' 个型号 · ' + escapeHtml(product.moq_count) + ' 条 MOQ</small></span></button>').join('') + '</div>' :
      '<div class="factory-workbench-empty"><strong>产品目录还是空的</strong><p>先登记工厂，再建立产品档案并关联实际生产工厂。</p></div>';
    const factoryOptions = state.factories.map(factory =>
      '<option value="' + escapeHtml(factory.factory_id) + '">' + escapeHtml(factory.profile_name) + '</option>').join('');
    const form = state.showProductForm ? '<form class="factory-inline-form factory-product-form" data-product-create><h2>新增产品</h2>' +
      '<input name="product_name" required maxlength="300" placeholder="产品名称">' +
      '<input name="category_name" placeholder="产品分类（企业自定义）">' +
      '<input name="material" placeholder="材质（选填）"><input name="brand_name" placeholder="品牌（选填）">' +
      '<textarea name="description" rows="3" placeholder="产品用途、功能和特点"></textarea>' +
      '<label>实际生产工厂（可多选）<select name="factory_ids" multiple required size="4">' + factoryOptions + '</select></label>' +
      '<div class="product-models-editor"><div class="toolbar"><strong>产品型号与规格</strong><button type="button" class="button button-outline button-small" data-factory-action="add-product-model">＋ 添加型号</button></div>' +
      '<div data-product-models><div class="product-model-entry"><div class="factory-form-grid"><input data-model-code placeholder="型号编码"><input data-model-name placeholder="型号名称"></div>' +
      '<div data-product-variants><div class="product-variant-entry"><div class="factory-form-grid"><input data-variant-code placeholder="规格编码"><input data-variant-name placeholder="规格名称"></div>' +
      '<div data-product-specs><div class="product-spec-entry"><div class="factory-form-grid"><input data-spec-name placeholder="参数名称，如直径"><input data-spec-value placeholder="参数值"><input data-spec-unit placeholder="单位，如 mm"></div></div></div>' +
      '<button type="button" class="text-link" data-factory-action="add-product-spec">＋ 添加参数</button></div></div>' +
      '<button type="button" class="text-link" data-factory-action="add-product-variant">＋ 添加规格组合</button></div></div>' +
      '<div class="factory-form-grid"><input name="moq_quantity" type="number" min="0.0001" step="0.0001" placeholder="MOQ 数量（选填）"><input name="moq_unit" placeholder="MOQ 单位"></div>' +
      '<div class="factory-form-grid"><input name="price_minimum" type="number" min="0.0001" step="0.0001" placeholder="价格阶梯起订量"><input name="price_maximum" type="number" min="0.0001" step="0.0001" placeholder="价格阶梯最大数量"></div>' +
      '<div class="factory-form-grid"><input name="currency_code" value="USD" maxlength="3" placeholder="币种"><input name="price_amount" type="number" min="0.0001" step="0.0001" placeholder="单价"></div>' +
      '<div class="factory-form-grid"><input name="price_unit_code" value="piece" placeholder="计价单位"><select name="price_visibility"><option value="private">价格仅本企业可见</option><option value="platform">允许平台内展示</option><option value="selected_partners">仅指定合作伙伴</option></select></div>' +
      '<div class="toolbar"><button type="button" class="button button-outline" data-factory-action="cancel-new-product">取消</button><button class="button button-dark" type="submit">保存产品</button></div></form>' : '';
    if (!state.factories.length && !state.factoriesLoading) {
      return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">PRODUCT CATALOG</div><h1>产品中心</h1><p>管理企业产品目录、型号规格、MOQ 和价格阶梯。</p></div></div><div class="factory-workbench-empty"><strong>请先建立工厂档案</strong><p>产品必须关联真实生产工厂，不能把企业产品目录误认为企业自有生产能力。</p><a class="button button-outline" href="#/factory/factories">前往工厂档案</a></div></div>';
    }
    return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">PRODUCT CATALOG</div><h1>产品中心</h1><p>管理企业产品、型号、动态规格、MOQ、价格阶梯及实际生产工厂。</p></div><button class="button button-dark" data-factory-action="new-product">＋ 新增产品</button></div>' +
      form + list + '</div>';
  }

  function directoryPage() {
    const profile = state.directoryProfile || {
      visibility_scope: 'private',
      searchable_fields: ['name']
    };
    const fields = [
      ['name', '企业与工厂名称'],
      ['business_types', '企业业务类型'],
      ['location', '所在地'],
      ['products', '产品名称']
    ];
    return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">DIRECTORY VISIBILITY</div><h1>企业搜索展示设置</h1><p>企业自主决定哪些资料可以在诺米平台内部搜索中展示。</p></div></div>' +
      '<form class="factory-directory-form" data-factory-directory-form><input type="hidden" name="enterprise_id" value="' + escapeHtml(state.enterpriseId) + '">' +
      '<label>搜索可见范围<select name="visibility_scope"><option value="private"' + (profile.visibility_scope === 'private' ? ' selected' : '') + '>仅本企业可见</option><option value="platform"' + (profile.visibility_scope === 'platform' ? ' selected' : '') + '>允许诺米平台内企业搜索</option></select></label>' +
      '<fieldset><legend>允许被搜索的资料</legend>' + fields.map(([key, label]) =>
        '<label class="factory-checkbox"><input type="checkbox" name="searchable_fields" value="' + key + '"' +
        ((profile.searchable_fields || []).includes(key) ? ' checked' : '') + '> ' + label + '</label>').join('') +
      '</fieldset><p class="factory-workbench-note">平台内展示至少需要开放企业名称。此设置不会公开合同、客户名单、价格、保密产能或其他未授权资料。</p>' +
      '<button class="button button-dark" type="submit">保存展示设置</button></form></div>';
  }

  function partnersPage() {
    const relationships = state.relationships.length ? '<section class="factory-search-results"><div class="panel-title"><strong>已建立合作关系</strong><span>' +
      state.relationships.length + ' 家</span></div>' + state.relationships.map(item =>
      '<article class="factory-search-result"><div><h3>' + escapeHtml(item.legal_name) + '</h3><p>' +
      escapeHtml([item.country_code, item.registered_city].filter(Boolean).join(' · ')) +
      '</p><small>' + escapeHtml(item.relationship_type) + ' · ' + escapeHtml(item.direction) + '</small></div></article>').join('') + '</section>' :
      '<div class="factory-workbench-note">还没有已接受的合作关系。</div>';
    const list = state.partners.length ? '<div class="factory-search-results"><div class="panel-title"><strong>收藏的合作企业</strong><span>' +
      state.partners.length + ' 家</span></div>' + state.partners.map(item =>
      '<article class="factory-search-result"><div><h3>' + escapeHtml(item.legal_name) + '</h3><p>' +
      escapeHtml([item.country_code, item.registered_city].filter(Boolean).join(' · ')) +
      '</p><small>' + escapeHtml(item.note || '已收藏的合作企业') + '</small></div><button class="button button-outline button-small" data-factory-action="remove-partner" data-enterprise-id="' +
      escapeHtml(item.enterprise_id) + '">取消收藏</button></article>').join('') + '</div>' :
      '<div class="factory-workbench-empty"><strong>还没有收藏的合作企业</strong><p>可以先通过企业搜索寻找上下游合作伙伴。</p><a class="button button-outline" href="#/factory/search">去搜索企业</a></div>';
    return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">CUSTOMERS & PARTNERS</div><h1>客户与合作伙伴</h1><p>区分已建立合作关系的企业与尚在关注的潜在合作对象。</p></div></div>' + relationships + list + '</div>';
  }

  function placeholderPage(id) {
    const item = modules.find(entry => entry[0] === id) || modules[0];
    return '<div class="factory-workbench-page"><div class="workspace-head"><div><div class="eyebrow">FACTORY WORKBENCH</div><h1>' +
      escapeHtml(item[1]) + '</h1></div></div><div class="factory-workbench-empty"><strong>此模块尚未完成真实业务接入</strong><p>当前不会展示模拟记录或提供无效操作。该模块将在后续开发阶段连接真实数据库、授权 API 和自动化测试后开放。</p></div></div>';
  }

  function render(route) {
    if (!state.authenticated) return '<div class="factory-workbench-locked">' + authRequired() + '</div>';
    if (!state.enterpriseId) return selectEnterprisePage();
    const routeParts = (route || 'factory/home').split('/');
    const id = routeParts[1] || 'home';
    if (id === 'home') {
      if (!state.summaryLoaded && !state.summaryLoading) loadSummary();
      return shell('home', homePage());
    }
    if (id === 'search') return shell('search', searchPage());
    if (id === 'products') {
      if (!state.factoriesLoaded && !state.factoriesLoading) loadFactories();
      if (routeParts[2]) {
        if (!state.productDetailLoading && (!state.activeProduct || state.activeProduct.product_id !== routeParts[2])) loadProduct(routeParts[2]);
      } else if (!state.productsLoaded && !state.productsLoading) loadProducts();
      return shell('products', productPage());
    }
    if (id === 'messages') {
      if (!state.messagesLoaded && !state.messagesLoading) loadMessages(state.messageBox);
      return shell('messages', messagesPage());
    }
    if (id === 'directory') return shell('search', directoryPage());
    if (id === 'partners') return shell('partners', partnersPage());
    if (id === 'factories') {
      if (routeParts[2]) {
        if (!state.factoryDetailLoading && (!state.activeFactory || state.activeFactory.factory_id !== routeParts[2])) loadFactory(routeParts[2]);
      } else if (!state.factoriesLoaded && !state.factoriesLoading) loadFactories();
      return shell('factories', factoryPage());
    }
    return shell(id, placeholderPage(id));
  }

  function refresh() {
    const view = document.getElementById('view');
    if (view && (location.hash || '').startsWith('#/factory')) {
      const route = (location.hash || '#/factory/home').replace(/^#\/?/, '');
      view.innerHTML = render(route);
    }
  }

  async function activateEnterprise(enterpriseId) {
    const selected = state.organizations.find(item => item.enterprise_id === enterpriseId);
    if (!selected) throw new Error('当前账户没有该企业的有效成员权限');
    state.enterpriseId = enterpriseId;
    state.currentEnterprise = selected;
    state.directoryProfile = await global.NomiApi.workbench.directoryProfile(enterpriseId);
    const partnerData = await global.NomiApi.workbench.partners.list(enterpriseId);
    state.partners = partnerData.items || [];
    state.relationships = partnerData.relationships || [];
    state.results = [];
    state.query = '';
    state.error = '';
    state.messages = [];
    state.messagesLoaded = false;
    state.messagesLoading = false;
    state.activeConversation = null;
    state.composeTarget = null;
    state.factories = [];
    state.factoriesLoaded = false;
    state.factoriesLoading = false;
    state.factoryError = '';
    state.activeFactory = null;
    state.factoryEquipment = [];
    state.factoryCapacity = [];
    state.factoryDetailLoading = false;
    state.showFactoryForm = false;
    state.products = [];
    state.productsLoaded = false;
    state.productsLoading = false;
    state.productError = '';
    state.activeProduct = null;
    state.productDetailLoading = false;
    state.showProductForm = false;
    state.showProductEdit = false;
    state.summary = null;
    state.summaryLoaded = false;
    state.summaryLoading = false;
    state.summaryError = '';
    refresh();
    return selected;
  }

  async function authenticate(verifiedAccessToken, enterpriseId) {
    if (!global.NomiApi) throw new Error('NOMI API client is unavailable');
    global.NomiApi.setAccessToken(verifiedAccessToken);
    try {
      state.account = await global.NomiApi.currentAccount();
      const result = await global.NomiApi.workbench.organizations();
      state.organizations = result.items || [];
      if (!state.organizations.length) {
        state.authenticated = true;
        state.enterpriseId = null;
        state.currentEnterprise = null;
        refresh();
        return { account: state.account, organizations: [] };
      }
      state.authenticated = true;
      if (enterpriseId) await activateEnterprise(enterpriseId);
      else if (state.organizations.length === 1) await activateEnterprise(state.organizations[0].enterprise_id);
      else refresh();
      return { account: state.account, organizations: state.organizations, enterpriseId: state.enterpriseId };
    } catch (error) {
      global.NomiApi.clearAccessToken();
      state.authenticated = false;
      state.account = null;
      state.enterpriseId = null;
      state.currentEnterprise = null;
      state.organizations = [];
      throw error;
    }
  }

  function signOut() {
    if (global.NomiApi) global.NomiApi.clearAccessToken();
    state.authenticated = false;
    state.account = null;
    state.enterpriseId = null;
    state.currentEnterprise = null;
    state.organizations = [];
    state.directoryProfile = null;
    state.partners = [];
    state.relationships = [];
    state.results = [];
    state.messages = [];
    state.messagesLoaded = false;
    state.activeConversation = null;
    state.composeTarget = null;
    location.hash = '#/';
  }

  async function search(form) {
    const data = new FormData(form);
    state.query = String(data.get('q') || '').trim();
    state.entityType = String(data.get('entity_type') || 'all');
    state.loading = true;
    state.error = '';
    state.results = [];
    refresh();
    try {
      const result = await global.NomiApi.workbench.search({
        enterpriseId: state.enterpriseId,
        q: state.query,
        entityType: state.entityType
      });
      state.results = result.items || [];
      state.total = result.total || 0;
    } catch (error) {
      state.error = error.message || '企业搜索失败';
    } finally {
      state.loading = false;
      refresh();
    }
  }

  async function saveDirectoryProfile(form) {
    const data = new FormData(form);
    const fields = data.getAll('searchable_fields').map(String);
    const result = await global.NomiApi.workbench.updateDirectoryProfile({
      enterprise_id: state.enterpriseId,
      visibility_scope: String(data.get('visibility_scope') || 'private'),
      searchable_fields: fields
    });
    state.directoryProfile = result;
    notify('企业搜索展示设置已保存。');
    refresh();
  }

  async function loadSummary() {
    state.summaryLoading = true;
    state.summaryError = '';
    refresh();
    try {
      state.summary = await global.NomiApi.workbench.summary(state.enterpriseId);
      state.summaryLoaded = true;
    } catch (error) {
      state.summaryError = error.message || '工作台统计加载失败';
      state.summaryLoaded = true;
    } finally {
      state.summaryLoading = false;
      refresh();
    }
  }

  async function loadProducts() {
    state.productsLoading = true;
    state.productError = '';
    refresh();
    try {
      const result = await global.NomiApi.workbench.products.list(state.enterpriseId);
      state.products = result.items || [];
      state.productsLoaded = true;
    } catch (error) {
      state.productError = error.message || '产品目录加载失败';
      state.productsLoaded = true;
    } finally {
      state.productsLoading = false;
      refresh();
    }
  }

  async function loadProduct(productId) {
    state.productDetailLoading = true;
    state.activeProduct = null;
    refresh();
    try {
      state.activeProduct = await global.NomiApi.workbench.products.get(productId, state.enterpriseId);
    } catch (error) {
      state.productError = error.message || '产品详情加载失败';
      state.activeProduct = null;
    } finally {
      state.productDetailLoading = false;
      refresh();
    }
  }

  async function createProduct(form) {
    const data = new FormData(form);
    const factoryIds = Array.from(form.querySelector('[name="factory_ids"]').selectedOptions).map(option => option.value);
    const models = Array.from(form.querySelectorAll('.product-model-entry')).map(model => {
      const variants = Array.from(model.querySelectorAll('.product-variant-entry')).map(variant => ({
        variant_code: variant.querySelector('[data-variant-code]').value.trim() || null,
        variant_name: variant.querySelector('[data-variant-name]').value.trim() || null,
        specifications: Array.from(variant.querySelectorAll('.product-spec-entry')).map(spec => ({
          attribute_name: spec.querySelector('[data-spec-name]').value.trim(),
          attribute_value: spec.querySelector('[data-spec-value]').value.trim(),
          unit_code: spec.querySelector('[data-spec-unit]').value.trim() || null
        })).filter(spec => spec.attribute_name && spec.attribute_value)
      }));
      return {
        model_code: model.querySelector('[data-model-code]').value.trim() || null,
        model_name: model.querySelector('[data-model-name]').value.trim() || null,
        variants: variants.filter(variant => variant.variant_code || variant.variant_name || variant.specifications.length)
      };
    }).filter(model => model.model_code || model.model_name || model.variants.length);
    const moqs = [];
    if (data.get('moq_quantity')) moqs.push({
      minimum_quantity: Number(data.get('moq_quantity')),
      unit_code: String(data.get('moq_unit') || 'pieces')
    });
    const priceTiers = [];
    if (data.get('price_amount')) priceTiers.push({
      minimum_quantity: Number(data.get('price_minimum') || 1),
      maximum_quantity: data.get('price_maximum') ? Number(data.get('price_maximum')) : null,
      currency_code: String(data.get('currency_code') || 'USD').toUpperCase(),
      price_amount: Number(data.get('price_amount')),
      price_unit_code: String(data.get('price_unit_code') || 'piece'),
      visibility_scope: String(data.get('price_visibility') || 'private')
    });
    const created = await global.NomiApi.workbench.products.create({
      enterprise_id: state.enterpriseId,
      product_name: String(data.get('product_name') || '').trim(),
      category_name: String(data.get('category_name') || '').trim() || null,
      description: String(data.get('description') || '').trim() || null,
      material: String(data.get('material') || '').trim() || null,
      brand_name: String(data.get('brand_name') || '').trim() || null,
      factory_relations: factoryIds.map(factoryId => ({
        factory_id: factoryId,
        production_relation_type: 'self_manufactured'
      })),
      models,
      moqs,
      price_tiers: priceTiers
    });
    state.showProductForm = false;
    state.productsLoaded = false;
    await loadProducts();
    notify('产品档案已保存。');
    if (created.product_id) location.hash = '#/factory/products/' + created.product_id;
  }

  async function updateProduct(form) {
    const data = new FormData(form);
    const result = await global.NomiApi.workbench.products.update(state.activeProduct.product_id, {
      enterprise_id: state.enterpriseId,
      product_name: String(data.get('product_name') || '').trim(),
      category_name: String(data.get('category_name') || '').trim() || null,
      description: String(data.get('description') || '').trim() || null,
      material: String(data.get('material') || '').trim() || null,
      brand_name: String(data.get('brand_name') || '').trim() || null
    });
    state.showProductEdit = false;
    await loadProduct(result.product_id);
    state.productsLoaded = false;
    await loadProducts();
    notify('产品资料已更新。');
  }

  async function loadFactories() {
    state.factoriesLoading = true;
    state.factoryError = '';
    refresh();
    try {
      const result = await global.NomiApi.workbench.factories.list(state.enterpriseId);
      state.factories = result.items || [];
      state.factoriesLoaded = true;
    } catch (error) {
      state.factoryError = error.message || '工厂档案加载失败';
      state.factoriesLoaded = true;
    } finally {
      state.factoriesLoading = false;
      refresh();
    }
  }

  async function loadFactory(factoryId) {
    state.factoryDetailLoading = true;
    state.activeFactory = null;
    refresh();
    try {
      const [factory, equipment, capacity] = await Promise.all([
        global.NomiApi.workbench.factories.get(factoryId, state.enterpriseId),
        global.NomiApi.workbench.factories.equipment.list(factoryId, state.enterpriseId),
        global.NomiApi.workbench.factories.capacity.list(factoryId, state.enterpriseId)
      ]);
      state.activeFactory = factory;
      state.factoryEquipment = equipment.items || [];
      state.factoryCapacity = capacity.items || [];
    } catch (error) {
      state.factoryError = error.message || '工厂档案加载失败';
      state.activeFactory = null;
    } finally {
      state.factoryDetailLoading = false;
      refresh();
    }
  }

  async function createFactory(form) {
    const data = new FormData(form);
    const payload = Object.fromEntries(data.entries());
    payload.enterprise_id = state.enterpriseId;
    const created = await global.NomiApi.workbench.factories.create(payload);
    state.showFactoryForm = false;
    state.factoriesLoaded = false;
    await loadFactories();
    if (created.factory_id) location.hash = '#/factory/factories/' + created.factory_id;
    notify('工厂档案已创建。');
  }

  async function createEquipment(form) {
    const data = new FormData(form);
    const payload = Object.fromEntries(data.entries());
    payload.enterprise_id = state.enterpriseId;
    payload.quantity = Number(payload.quantity);
    if (!payload.facility_id) delete payload.facility_id;
    await global.NomiApi.workbench.factories.equipment.create(state.activeFactory.factory_id, payload);
    const result = await global.NomiApi.workbench.factories.equipment.list(
      state.activeFactory.factory_id, state.enterpriseId
    );
    state.factoryEquipment = result.items || [];
    refresh();
    notify('设备登记已保存。');
  }

  async function createCapacity(form) {
    const data = new FormData(form);
    const payload = Object.fromEntries(data.entries());
    payload.enterprise_id = state.enterpriseId;
    payload.quantity = Number(payload.quantity);
    for (const key of ['period_start', 'period_end']) if (!payload[key]) delete payload[key];
    await global.NomiApi.workbench.factories.capacity.create(state.activeFactory.factory_id, payload);
    const result = await global.NomiApi.workbench.factories.capacity.list(
      state.activeFactory.factory_id, state.enterpriseId
    );
    state.factoryCapacity = result.items || [];
    refresh();
    notify('产能申报已保存。');
  }

  async function loadPartners() {
    const result = await global.NomiApi.workbench.partners.list(state.enterpriseId);
    state.partners = result.items || [];
    state.relationships = result.relationships || [];
    refresh();
  }

  async function loadMessages(box) {
    state.messageBox = box || state.messageBox;
    state.messagesLoading = true;
    state.messageError = '';
    state.messagesLoaded = false;
    refresh();
    try {
      const result = await global.NomiApi.workbench.messages.list({
        enterpriseId: state.enterpriseId,
        box: state.messageBox
      });
      state.messages = result.items || [];
      state.messagesLoaded = true;
    } catch (error) {
      state.messageError = error.message || '消息加载失败';
      state.messagesLoaded = true;
    } finally {
      state.messagesLoading = false;
      refresh();
    }
  }

  async function openConversation(conversationId) {
    state.conversationLoading = true;
    state.messageError = '';
    state.activeConversation = null;
    refresh();
    try {
      state.activeConversation = await global.NomiApi.workbench.messages.get(
        conversationId, state.enterpriseId
      );
      await global.NomiApi.workbench.messages.markRead(conversationId, state.enterpriseId);
      await loadMessages(state.messageBox);
    } catch (error) {
      state.messageError = error.message || '消息详情加载失败';
    } finally {
      state.conversationLoading = false;
      refresh();
    }
  }

  async function sendConversation(form) {
    const data = new FormData(form);
    const result = await global.NomiApi.workbench.messages.create({
      enterprise_id: state.enterpriseId,
      recipient_enterprise_id: state.composeTarget.enterpriseId,
      conversation_type: 'cooperation_request',
      subject: String(data.get('subject') || '').trim(),
      body: String(data.get('body') || '').trim()
    });
    state.composeTarget = null;
    state.messageBox = 'sent';
    state.activeConversation = null;
    notify('合作请求已发送。');
    await loadMessages('sent');
    if (result.id) await openConversation(result.id);
  }

  async function decideConversation(decision) {
    if (!state.activeConversation) return;
    const result = await global.NomiApi.workbench.messages.decide(
      state.activeConversation.id,
      { enterprise_id: state.enterpriseId, decision }
    );
    state.activeConversation.status = result.status;
    await loadPartners();
    state.summaryLoaded = false;
    await loadSummary();
    notify(decision === 'accept' ? '已接受合作请求，双方已建立合作关系。' : '已拒绝合作请求。');
    refresh();
  }

  async function sendReply(form) {
    if (!state.activeConversation) return;
    const data = new FormData(form);
    await global.NomiApi.workbench.messages.reply(state.activeConversation.id, {
      enterprise_id: state.enterpriseId,
      body: String(data.get('body') || '').trim()
    });
    state.activeConversation = await global.NomiApi.workbench.messages.get(
      state.activeConversation.id, state.enterpriseId
    );
    await loadMessages(state.messageBox);
    refresh();
  }

  document.addEventListener('submit', event => {
    const productCreateForm = event.target.closest('[data-product-create]');
    if (productCreateForm) {
      event.preventDefault();
      createProduct(productCreateForm).catch(error => notify('产品保存失败：' + (error.message || '请稍后重试')));
      return;
    }
    const productEditForm = event.target.closest('[data-product-edit]');
    if (productEditForm) {
      event.preventDefault();
      updateProduct(productEditForm).catch(error => notify('产品更新失败：' + (error.message || '请稍后重试')));
      return;
    }
  });

  document.addEventListener('submit', event => {
    const createForm = event.target.closest('[data-factory-create]');
    if (createForm) {
      event.preventDefault();
      createFactory(createForm).catch(error => notify('创建工厂失败：' + (error.message || '请稍后重试')));
      return;
    }
    const equipmentForm = event.target.closest('[data-factory-equipment-form]');
    if (equipmentForm) {
      event.preventDefault();
      createEquipment(equipmentForm).catch(error => notify('设备登记失败：' + (error.message || '请稍后重试')));
      return;
    }
    const capacityForm = event.target.closest('[data-factory-capacity-form]');
    if (capacityForm) {
      event.preventDefault();
      createCapacity(capacityForm).catch(error => notify('产能申报失败：' + (error.message || '请稍后重试')));
      return;
    }
  });

  document.addEventListener('submit', event => {
    const composeForm = event.target.closest('[data-factory-compose]');
    if (composeForm) {
      event.preventDefault();
      sendConversation(composeForm).catch(error => notify('发送失败：' + (error.message || '请稍后重试')));
      return;
    }
    const replyForm = event.target.closest('[data-factory-reply]');
    if (replyForm) {
      event.preventDefault();
      sendReply(replyForm).catch(error => notify('回复失败：' + (error.message || '请稍后重试')));
      return;
    }
  });

  document.addEventListener('submit', event => {
    const searchForm = event.target.closest('[data-factory-search]');
    if (searchForm) {
      event.preventDefault();
      search(searchForm);
      return;
    }
    const directoryForm = event.target.closest('[data-factory-directory-form]');
    if (directoryForm) {
      event.preventDefault();
      saveDirectoryProfile(directoryForm).catch(error => notify('保存失败：' + (error.message || '请稍后重试')));
    }
  });

  document.addEventListener('click', event => {
    const action = event.target.closest('[data-factory-action]');
    if (!action) return;
    const kind = action.dataset.factoryAction;
    if (kind === 'new-product') {
      state.showProductForm = true;
      refresh();
      return;
    }
    if (kind === 'cancel-new-product') {
      state.showProductForm = false;
      refresh();
      return;
    }
    if (kind === 'open-product') {
      state.activeProduct = null;
      state.productDetailLoading = false;
      location.hash = '#/factory/products/' + action.dataset.productId;
      return;
    }
    if (kind === 'back-to-products') {
      state.activeProduct = null;
      state.productDetailLoading = false;
      location.hash = '#/factory/products';
      refresh();
      return;
    }
    if (kind === 'edit-product') {
      state.showProductEdit = true;
      refresh();
      return;
    }
    if (kind === 'cancel-product-edit') {
      state.showProductEdit = false;
      refresh();
      return;
    }
    if (kind === 'add-product-model') {
      const models = document.querySelector('[data-product-models]');
      if (models) {
        const template = models.querySelector('.product-model-entry');
        if (template) {
          const clone = template.cloneNode(true);
          clone.querySelectorAll('input').forEach(input => { input.value = ''; });
          models.appendChild(clone);
        }
      }
      return;
    }
    if (kind === 'add-product-variant') {
      const model = action.closest('.product-model-entry');
      const variants = model && model.querySelector('[data-product-variants]');
      const template = variants && variants.querySelector('.product-variant-entry');
      if (variants && template) {
        const clone = template.cloneNode(true);
        clone.querySelectorAll('input').forEach(input => { input.value = ''; });
        variants.appendChild(clone);
      }
      return;
    }
    if (kind === 'add-product-spec') {
      const variant = action.closest('.product-variant-entry');
      const specs = variant && variant.querySelector('[data-product-specs]');
      const template = specs && specs.querySelector('.product-spec-entry');
      if (specs && template) {
        const clone = template.cloneNode(true);
        clone.querySelectorAll('input').forEach(input => { input.value = ''; });
        specs.appendChild(clone);
      }
      return;
    }
    if (kind === 'new-factory') {
      state.showFactoryForm = true;
      refresh();
      return;
    }
    if (kind === 'cancel-new-factory') {
      state.showFactoryForm = false;
      refresh();
      return;
    }
    if (kind === 'open-factory') {
      state.activeFactory = null;
      state.factoryDetailLoading = false;
      location.hash = '#/factory/factories/' + action.dataset.factoryId;
      return;
    }
    if (kind === 'back-to-factories') {
      state.activeFactory = null;
      state.factoryDetailLoading = false;
      location.hash = '#/factory/factories';
      refresh();
      return;
    }
    if (kind === 'contact') {
      state.composeTarget = {
        enterpriseId: action.dataset.enterpriseId,
        name: action.dataset.enterpriseName || '合作企业'
      };
      state.activeConversation = null;
      location.hash = '#/factory/messages';
      refresh();
      return;
    }
    if (kind === 'cancel-compose') {
      state.composeTarget = null;
      location.hash = '#/factory/search';
      refresh();
      return;
    }
    if (kind === 'accept-request') {
      decideConversation('accept').catch(error => notify('操作失败：' + (error.message || '请稍后重试')));
      return;
    }
    if (kind === 'decline-request') {
      decideConversation('decline').catch(error => notify('操作失败：' + (error.message || '请稍后重试')));
      return;
    }
    if (kind === 'message-box') {
      state.activeConversation = null;
      loadMessages(action.dataset.box || 'inbox');
      return;
    }
    if (kind === 'open-message') {
      openConversation(action.dataset.conversationId);
      return;
    }
    if (kind === 'back-to-inbox') {
      state.activeConversation = null;
      refresh();
      return;
    }
    if (kind === 'switch-enterprise') {
      state.enterpriseId = null;
      state.currentEnterprise = null;
      state.directoryProfile = null;
      state.partners = [];
      state.relationships = [];
      state.messages = [];
      state.messagesLoaded = false;
      state.activeConversation = null;
      state.composeTarget = null;
      refresh();
      return;
    }
    if (kind === 'select-enterprise') {
      action.disabled = true;
      activateEnterprise(action.dataset.enterpriseId).catch(error => notify('切换企业失败：' + (error.message || '请稍后重试')))
        .finally(() => { action.disabled = false; });
      return;
    }
    if (kind === 'sign-out') {
      event.preventDefault();
      signOut();
      return;
    }
    if (kind === 'bookmark') {
      action.disabled = true;
      global.NomiApi.workbench.partners.create({
        enterprise_id: state.enterpriseId,
        target_enterprise_id: action.dataset.enterpriseId
      }).then(() => {
        notify('已收藏合作企业。');
        return loadPartners();
      }).catch(error => notify('收藏失败：' + (error.message || '请稍后重试')))
        .finally(() => { action.disabled = false; });
      return;
    }
    if (kind === 'remove-partner') {
      action.disabled = true;
      global.NomiApi.workbench.partners.remove(state.enterpriseId, action.dataset.enterpriseId)
        .then(() => {
          notify('已取消收藏。');
          return loadPartners();
        }).catch(error => notify('操作失败：' + (error.message || '请稍后重试')))
        .finally(() => { action.disabled = false; });
    }
  });

  global.NomiFactoryWorkbench = Object.freeze({
    authenticate,
    signOut,
    render,
    refresh,
    loadPartners,
    isAuthenticated: () => state.authenticated
  });
})(window);
