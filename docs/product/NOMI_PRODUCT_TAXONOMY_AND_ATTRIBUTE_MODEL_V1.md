# NOMI 全球产品分类与产品属性模型 V1

- 状态：设计提案（Draft），非数据库实施
- 日期：2026-12-12
- 关联任务：Issue #17
- 基线：main `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`
- 依赖审查：PR #2（`design/page-inventory-v1`）仍为 Open/Draft；本设计不得假定该 PR 的代码已进入 main。
- 原则：先兼容现有模型、后增量扩展；不导入未获许可的外部标准整库；不自动认证企业申报。

> **文档地位（唯一 Source of Truth）**：本文件是 NOMI 产品分类与属性体系的唯一规范文档。PR #16（`docs/product-catalog/NOMI_PRODUCT_TAXONOMY_V1.md`）为早期历史提案；其分类口径、family key 与边界规则以本文件为准，不再作为并行规范。实现、API 契约、测试样例均以本文件编码（N01–N18）为准；如两份文件出现冲突，以本文件为准，PR #16 后续可归档或标注「已被 PR #18 取代」。

## 1. 决策摘要

NOMI 自己维护稳定的全球制造业产品分类体系。外部标准作为参考和映射来源，不作为 NOMI 的唯一主数据所有者：

| 体系 | 定位 | 使用边界 |
|---|---|---|
| NOMI taxonomy | 产品中心的主分类 | NOMI 自主编码、名称、多语言、生命周期 |
| GS1 GPC | 全球商品分类参考 | 保存经许可可用的版本化代码映射；不能把下载权限当成商业再分发许可 |
| UNSPSC | 采购商品/服务分类参考 | 用于采购映射；商业复制、再分发须先核清许可 |
| ETIM | 工业技术产品分类与属性参考 | 只在覆盖行业使用；接入时保留版本和 ODbL Attribution 1.0 署名义务 |

推荐规则：
- 一个产品必须有一个 NOMI 主分类；允许零个或多个辅助分类（如业务需要，V1 可先只开放一个主分类和辅助标签）。
- 产品分类回答「它是什么产品」；行业分类回答「企业属于什么行业」；企业可生产产品类型回答「企业声称能生产什么」；工厂工艺能力回答「工厂具备什么工艺能力」。
- 材料、用途、结构、加工工序、型号、规格是产品数据，不是分类层级。
- 不因企业申报能力自动创建产品，不因企业产品档案自动推断已核验的制造能力。
- 产品资料完整度不等于 NOMI 认证或现场核验。

## 2. 当前代码审计事实与兼容要求

### 2.1 main 基线中已经存在的模型

依据 `backend/alembic/sql/0002_002_product_catalog.sql`：

- `gnb_product_category`：已有 `scheme_code`、`scheme_version`、`category_code`、`category_name`、`parent_id`、`is_active`，且按 (scheme_code, scheme_version, category_code) 唯一。
- `enterprise_product_category`：企业自定义分类树，按 enterprise 隔离。
- `product_gnb_category`：产品与平台分类关系，已有 `is_primary`、`confirmed_by_enterprise`、`confirmed_at`，并保证每个产品最多一个主标准分类。
- `product_enterprise_category`：产品与企业自定义分类关系。
- `product`、`product_model`、`product_variant`、`product_variant_specification`、`product_moq`、`product_image`、`product_factory_relation` 已有基础结构。
- `product_variant_specification` 明确支持企业自定义属性名、值、单位。必须保留为自由规格通道，不能被模板系统替代或删除。

依据 `backend/alembic/sql/0003_003_supplier_enrollment_capability_extension.sql`：

- `gnb_process_category`、`factory_process_capability`、`factory_process_equipment` 表示工厂工艺能力及设备关联。
- `factory_capacity_record` 是产能记录，可关联产品或产品分类；不是企业可生产产品类型声明，也不是产品工艺路线。
- `factory_equipment_profile.equipment_category`、`factory_capacity_record.quantity_unit` 当前为文本字段，后续可增加受控选择但必须允许保留企业原始值。

依据 main `backend/app/api/workbench_products.py`：
- 产品 create/update payload 以 `category_name` 为入口，调用企业自定义分类写入路径。
- 产品 `material` 为自由文本。
- 产品查询主要返回企业自定义分类。
- main 中该 API 尚未体现 `product_gnb_category` 的标准分类选择写入。

### 2.2 待集成分支的额外事实

PR #2（Open/Draft，head `design/page-inventory-v1`）包含：
- `frontend/src/app/workbench/products/page.tsx`，产品页当前分类/材质控件仍为文本输入，调用 create/update API 时发送 `category_name`、`material`。
- `backend/app/api/workbench_product_configuration.py`：产品结构和商业条款分开保存，含乐观并发版本校验。
- `docs/product/PRODUCT_EDIT_API_CONTRACT_V1.md`、`PRODUCT_MEDIA_API_CONTRACT_V1.md`：记录产品结构、型号、规格、MOQ、价格、图片的现有契约。
- 图片 API 复用 file_asset、file_asset_version、扫描 clean 状态和私有读取权限。

这些文件是 PR #2 分支证据，不是 main 已集成事实。实施 PR 必须以 PR #2 最终审查/合并后的真实基线重新对账，不能并行覆盖或复制其实现。

### 2.3 入库申请与产品档案的边界

- `supplier_application_step.draft_payload` 是申请步骤 JSONB。
- products 步骤当前最低校验为至少一项产品对象且有名称。
- 提交时形成 revision snapshot。
- 申请步骤是企业申报证据快照，不是正式产品档案写入。
- 入库产品步骤可以引用同一 NOMI 分类主数据，但申请快照必须保留提交时的分类代码、版本、名称快照；申请审核/授权流程明确后才允许显式创建或关联正式产品。

## 3. NOMI 一级分类建议（V1）

以下为 NOMI 自有分类体系的一级分类建议，不声称是 GS1/UNSPSC 的官方层级或代码。一级编码固定（N01–N18），名称可多语言编辑；二三级由产品运营按实际制造产品扩展。

### 3.1 稳定编码对照表（N code ↔ English key ↔ PR #16 原 family key）

`N01–N18` 为 canonical category family code（稳定主键，不因翻译或版本变更）；每个 family 配唯一英文 key、中文名。下表同时给出 PR #16 提案原 family key 与本文件编码的一一对应，消除两套编码分叉。

| N code | Canonical English key | 中文名 | PR #16 原 family key | 典型二级方向 |
|---|---|---|---|---|
| N01 | TEXTILE | 纺织与面料 | TEXTILE | 纱线、针织面料、梭织面料、无纺布 |
| N02 | APPAREL | 服装与服饰 | APPAREL | 上衣、下装、外套、连体服、工作服、运动服、服饰配件 |
| N03 | FOOTWEAR_BAGS | 鞋靴与箱包 | FOOTWEAR_BAGS | 鞋靴、鞋材、背包、旅行箱、皮具 |
| N04 | HOME_TEXTILE | 家纺与家居纺织 | HOME_TEXTILE | 床品、窗帘、毛巾、地毯、靠垫 |
| N05 | FURNITURE | 家具 | FURNITURE | 桌、椅、床、柜、沙发、货架 |
| N06 | HOME_STORAGE | 家居与收纳用品 | HOME_STORAGE | 收纳篮、洗衣篮、储物箱、收纳盒、购物篮 |
| N07 | KITCHEN | 厨房与餐饮用品 | KITCHEN | 餐具、厨具、食品容器、厨房工具 |
| N08 | PLASTICS | 塑料与橡胶制品 | PLASTICS | 注塑日用件、吹塑件、塑料管材/管件、橡胶件（容器类先按用途归 N06/N07/N14） |
| N09 | METALWORK | 金属与五金制品 | METALWORK | 紧固件、冲压件、钣金件、焊接件、铸锻件、五金件 |
| N10 | MACHINERY | 机械与设备 | MACHINERY | 加工设备、包装设备、输送设备、纺织/食品机械 |
| N11 | MECHANICAL_PARTS | 机械零部件 | MECHANICAL_PARTS | 轴承、齿轮、传动件、泵阀、机加工件 |
| N12 | ELECTRICAL | 电气与电子产品 | ELECTRICAL | 电机、电源、控制器、传感器、电子元件 |
| N13 | BUILDING | 建筑与装饰材料 | BUILDING | 门窗、地板、瓷砖、卫浴、建筑五金 |
| N14 | PACKAGING | 纸品与包装 | PACKAGING | 纸箱、纸袋、彩盒、包装膜、标签、托盘 |
| N15 | BAMBOO_WOOD | 竹木藤与工艺制品 | BAMBOO_WOOD | 竹木制品、藤编摆件、装饰工艺品（成品） |
| N16 | CHEMICALS | 化工与材料 | CHEMICALS | 树脂、涂料、胶粘剂、工业原料、初级材料 |
| N17 | MEDICAL_LAB | 医疗与实验室用品 | MEDICAL_LAB | 医疗器械、实验室耗材、医疗/实验室专用防护用品 |
| N18 | SPORTS_OUTDOOR | 运动、户外与休闲用品 | SPORTS_OUTDOOR | 体育器材、户外用品、露营装备 |

### 3.2 各 family 纳入 / 排除边界

- **N01 TEXTILE 纺织与面料**：纳入未做成服装/成品的面料、纱线、无纺布；排除已裁剪缝制为成衣的产品（归 N02）、已做成家居纺织成品的产品（归 N04）。
- **N02 APPAREL 服装与服饰**：纳入可穿着的成品服装、服饰配件；排除面料原料（N01）、鞋靴箱包（N03）；医疗/实验室专用防护服的归属见 3.3-裁定 B。
- **N03 FOOTWEAR_BAGS 鞋靴与箱包**：纳入鞋靴、箱、包、皮具成品；排除面料/皮革原料（N01/N16）。
- **N04 HOME_TEXTILE 家纺与家居纺织**：纳入床品、窗帘、毛巾、地毯等家居纺织成品；排除服装（N02）、面料坯布（N01）。
- **N05 FURNITURE 家具**：纳入供室内外使用的家具成品；材料只作属性；排除仓储/物流器具（见 N06/N14）、家具零部件（归 N11 或对应零部件族）。
- **N06 HOME_STORAGE 家居与收纳用品**：纳入终端家庭/个人使用的收纳、储物、购物篮具成品；纯材料/原料不进本族；工业周转物流器具见 3.3-裁定 C。
- **N07 KITCHEN 厨房与餐饮用品**：纳入餐饮厨具、餐具、食品容器等家用/餐饮成品；排除食品原料、包装材料（N14）。
- **N08 PLASTICS 塑料与橡胶制品**：仅收以塑料/橡胶为主体、可独立采购、用途单一、且无更具体用途族可归的材料型成品（如塑料衣架、塑料水桶）；凡已能归入家居收纳（N06）、厨房餐饮（N07）、家具（N05）、包装（N14）、电气（N12）等用途族的成品，一律先归用途族，材料只作属性，不在本族重复建节点；装配进上游产品、无独立终端用途的零部件归 N11；原材料/初级料归 N16。材料与工艺归属、用途族优先判定顺序见 3.3-裁定 D。
- **N09 METALWORK 金属与五金制品**：仅收以金属为主体、可独立采购、用途单一、且无更具体用途族可归的五金成品与独立五金耗材（如金属衣架、零售紧固件包）；独立零售、直接安装于门体/家具成品的金属门锁合页归本族；装配进上游产品、无独立终端用途的五金连接件归 N11；金属原材料/板材/型材归 N16；已归入用途族的成品不重复归入本族。
- **N10 MACHINERY 机械与设备**：纳入整机设备；排除设备零部件（N11）、设备加工服务（见 3.3-裁定 E）。
- **N11 MECHANICAL_PARTS 机械零部件**：仅收装配进上游产品、无独立终端用途的部件（轴承、齿轮、传动件、泵阀、机加工装配件）；独立销售、有独立终端用途的成品归用途族，不进本族。
- **N12 ELECTRICAL 电气与电子产品**：纳入电机、电源、控制器、传感器、电子元件等；带电机/电控的复合部件按主要功能判定（见 3.3-裁定 F）。
- **N13 BUILDING 建筑与装饰材料**：纳入建筑/装饰用成品材料；排除可移动家具（N05）、五金零部件（N09）。
- **N14 PACKAGING 纸品与包装**：纳入运输/销售包装成品（纸箱、纸袋、彩盒、包装膜、标签、托盘、一次性缓冲包装）；可重复使用物流周转器具的归属见 3.3-裁定 C；排除终端收纳成品（N06）、容器零部件（按零部件规则判定）。
- **N15 BAMBOO_WOOD 竹木藤与工艺制品**：纳入以竹/木/藤为主体、商品身份即为工艺装饰品的成品摆件；纯竹/木/藤原材料与初级料归 N16；普通家居收纳编织成品归 N06（见 3.3-裁定 A）；装配零部件归 N11。
- **N16 CHEMICALS 化工与材料**：纳入未加工或初级加工的原材料、树脂、涂料、胶粘剂、金属板材/型材、藤条/原竹等通用材料件；已成型成品按身份归用途族或材料型成品族，不在本族重复建节点。
- **N17 MEDICAL_LAB 医疗与实验室用品**：纳入医疗器械、实验室耗材、医疗/实验室专用防护用品；排除普通工业工装（归 N02）。
- **N18 SPORTS_OUTDOOR 运动、户外与休闲用品**：纳入体育器材、户外露营与休闲成品；排除其零部件、面料与加工服务。

### 3.3 跨族边界裁定（审计 P2 落地）

**裁定 A — 藤 / 竹 / 编织家居篮的归属**
- 成品按用途/身份归 **N06 HOME_STORAGE**（家居收纳），藤、竹、PP 等只作为材料属性记录。
- 纯藤/竹/木原材料或初级料才进入 **N16 CHEMICALS/材料**；竹/木/藤主体的装饰摆件、工艺成品归 **N15 BAMBOO_WOOD**。
- 反例：一只藤编洗衣篮 → N06，材料属性记「藤编」；一捆原藤条（未加工）→ N16；一个藤编装饰花瓶摆件 → N15。
- 规则：不得因主体材料是竹/木/藤就把家居收纳成品归入 N15；用途成品优先归用途族。

**裁定 B — 防护服 / 隔离服的归属**
- 普通工业工装、制服、工作服归 **N02 APPAREL**。
- 明确医疗/实验室专用、用于无菌或医疗防护场景的防护服、隔离服、医用隔离衣归 **N17 MEDICAL_LAB**。
- 优先规则：先看合规用途与场景（医疗/实验室专用 → N17）；无法证明医疗专用的工装类 → N02。判定依据须在产品记录中留存用途说明；歧义样例进待分类队列，不强制归类。

**裁定 C — 包装 / 容器 / 周转器具的归属**
- **运输销售包装**（纸箱、彩盒、纸袋、包装膜、标签、托盘、一次性缓冲包装）→ **N14 PACKAGING**。
- **终端收纳成品**（家庭/个人储物箱、收纳盒、洗衣篮）→ **N06 HOME_STORAGE**。
- **可重复使用物流周转器具**（工业塑料周转筐、金属周转筐、物料箱）：与一次性销售包装性质不同，V1 在 N14 下仅设**待运营评审占位子类**，**不分配正式 N 编码、不作为可检索主分类、不纳入种子目录**；待运营/目录评审通过后，再确定正式归入 N14 或单设物流器具族。评审结论落地前，此类产品进待分类队列，不得把占位子类当确定分类编码写入产品档案。现有 `gnb_product_category` 仅以 `is_active` 表达启用/停用，无独立 placeholder / review-pending 状态字段或 API 过滤语义；在正式状态字段、运营审批与过滤实现前，占位节点不得 seed 为 active、不得进入可检索主目录、不得供企业入库选择。
- **容器零部件**（单独销售的桶盖、提手、密封圈）按零部件规则归 N11 或对应材料成品族；不按容器外形直接归包装族。
- 材料不决定主分类：塑料周转筐不因塑料材质归 N08，而按用途归物流容器。

**裁定 D — 材料族 / 材料型成品 / 装配零部件的收录边界**

按对象身份分三类处理，N08/N09/N15/N16 与 N11 三处口径一致：

1. **原材料 / 初级加工材料 / 通用材料件**：未加工或初级加工料、材料牌号颗粒、树脂、金属板材/型材、藤条/原竹等，归 **N16**；不在用途族或材料型成品族重复建节点。
2. **独立销售的材料型成品**：先按用途族优先顺序判定，再决定是否归入材料型成品族，禁止按材质直接分流。判定顺序：① 是否为可独立销售/采购/使用的成品；否 → 原材料归 N16、装配零部件归 N11、加工服务不进产品分类；② 成品是否有更具体的用途族可归（服装 N02、家居收纳 N06、厨房餐饮 N07、家具 N05、包装 N14、电气 N12 等）；有 → 归用途族，材料只作属性；③ 仅当成品以材料型身份独立采购、用途单一、且无更具体用途族可归时，才归入 N08/N09/N15。典型：塑料衣架、塑料水桶归 N08；金属门锁合页（独立零售门体五金成品）、金属衣架、零售紧固件包归 N09；竹/木/藤工艺摆件归 N15。家用塑料收纳盒是终端收纳成品，归 N06，不归 N08；不得仅因主体材料就把家居收纳（N06）、厨房用品（N07）、家具（N05）等用途成品重复归入材料族。独立零售与进入装配的区分、用途与装配用途须由企业在产品记录中提供上下文；上下文缺失或冲突时进人工待分类队列，后端 V1 不自动推断。
3. **无独立终端用途的装配零部件**：装配进上游产品、无独立终端用途的部件一律归 **N11**；材料与工艺（注塑/冲压/CNC/车削）只作属性，不归 N08/N09/N15。

双向归属约束：材料本身进 N16；由该材料制成的成品按上述三类归位，材料作为成品属性；同一对象只允许一个主分类，不得在用途族与材料族之间获得两个互相竞争的主分类。

**裁定 E — 成品 / 零部件 / 原材料 / 加工服务 / 工厂工艺能力边界**
- **成品**：可独立销售、有独立终端用途。
- **零部件**：装配进上游产品、无独立终端用途；归 N11 或对应零部件族。
- **原材料**：未加工或初级加工料；归 N16。
- **加工服务**：CNC 加工、表面处理、缝制代工等是工艺/服务能力，**不得放进产品分类节点**；只挂工厂工艺能力或企业能力声明。
- **工厂工艺能力**（`gnb_process_category`/`factory_process_capability`）与产品实际工艺路线（`product_process_step`）是不同事实，不得互相自动复制；工艺字典不作为分类节点，也不反推产品分类。

**裁定 F — 零部件 / 复合件 / 套装判定**
- **零部件判定信号**：装配进上游产品、无独立终端用途 → 零部件族；独立销售、终端可用 → 用途成品族。
- **复合部件**：带电机/电控的复合部件（电动泵、电控总成）按主要功能或主件归属；主要功能为机械传动归 N11，主要功能为电气控制归 N12；无法判定时进待分类队列。
- **套装/组合产品**：按主要价值件或首要用途选一个主分类；子件可关联明细清单；不强制拆成多个子产品，也不按最次要组件归类。

**裁定 G — N08 / N09 / N11 零部件归属决策矩阵**

N08（塑料/橡胶）、N09（金属/五金）、N11（机械零部件）三者存在材料与工艺交叉。主分类只按**产品身份 + 装配/功能**判定，材料（塑料/金属）与工艺（注塑/冲压/CNC/车削）只能作为属性或标签，不能单独决定主分类。

| 情形 | 判定 | 归属 |
|---|---|---|
| 可独立销售、有独立终端用途的成品 | 按主要功能/用途 | 用途族（N02/N05/N06/N07/N12 等） |
| 独立销售、用途单一、且无更具体用途族可归的材料型成品 | 先排除用途族（N02/N05/N06/N07/N12 等），无更具体用途族后再按材料主体归材料型成品族；材料为属性，不得由材质单独决定 | N08 / N09 / N15 |
| 未加工或初级加工材料、原料、通用材料件 | 材料身份 | N16 CHEMICALS/材料 |
| 装配进上游设备/产品、无独立终端用途的机械装配件 | 按装配功能 | N11 MECHANICAL_PARTS |
| 仅按加工工艺称呼的机加工件 | 仍按装配功能归零件族，工艺记为属性 | N11 MECHANICAL_PARTS |

零部件边界样例：
- **塑料注塑卡扣**：装配进壳体/总成起卡扣固定作用、无独立终端用途 → N11；材料 PP 为属性，注塑为工艺属性，不归 N08。
- **金属冲压支架**：装配进设备或家具起支撑、安装作用 → N11；金属为属性，冲压为工艺属性，不归 N09。
- **CNC 车削轴**：装配进传动机构或设备的轴类零件 → N11；CNC/车削为工艺属性，加工服务本身不进产品分类。
- **标准紧固件（螺栓/螺母/螺钉）**：作为进入某产品装配的连接连接件 → N11；若作为独立五金耗材零售、不进入特定产品装配，可归 N09。判定信号为「是否进入某产品装配」。
- **塑料外壳**：注塑成型后仅作为壳体半成品装配进整机 → N11；若作为可独立采购的终端外壳/套件成品销售，按其用途归用途族。材料塑料为属性，注塑为工艺属性。

独立销售材料型成品逐例裁定（与零部件、用途族区分）：
- **家用塑料收纳盒**：终端家庭储物/收纳用途 → N06 HOME_STORAGE；塑料为材料属性，不归 N08。
- **塑料水桶**：盛水家用容器，不属收纳（N06）、厨房餐饮（N07）或包装（N14），用途单一且无更具体用途族 → N08；塑料为材料属性。
- **金属门锁合页（独立零售）**：作为独立五金耗材、直接安装于门体/家具成品的五金成品 → N09；金属为材料属性。
- **金属合页（装配件）**：装配进家具/门窗上游产品、无独立终端用途的连接件 → N11；金属为属性，冲压/铆接为工艺属性，不归 N09。
- **塑料衣架**：独立零售、可直接挂衣使用、无更具体用途族 → N08；塑料为材料属性，注塑为工艺属性。
- 上述成品不得同时作为零部件归入 N11；同一对象只保留一个主分类，材质不单独决定主分类。

### 分类判断规则

1. 按产品本身的功能/用途和稳定产品身份分类，而不是按制造企业行业或材料分类。
2. 同一产品不同材料通常保持同一分类：棉 T 恤与涤纶 T 恤仍是 T 恤。
3. 同形异用产品可分到不同分类：家居装饰篮、洗衣篮、工业周转筐不能只按「篮子」外形合并。
4. 产品成品与零部件分开；产品与加工服务分开；CNC 加工是工艺/服务能力，不是零件分类。
5. 分类树不能用「材质—工艺—用途」多维属性拼接成树，否则会造成同一产品多处重复。
6. 不确定分类时允许进入「待分类/需人工整理」工作队列，不允许模型臆造分类代码。
7. 分类所需的用途、销售形态（独立零售 / 进入装配）、装配用途等上下文由企业在产品记录中提供；上下文缺失或相互冲突时进入人工待分类队列，后端 V1 不按材料、外形或所属行业自动推断分类。

### 3.4 分类 scheme/version 与树完整性发布规则

复用 `gnb_product_category` 承载 NOMI 分类节点时，以下为发布级规则，实施时必须落到约束与负向测试：

- **父子同版本**：父子节点必须属于同一 `scheme_code` + `scheme_version`；禁止跨版本、跨 scheme 挂接父子。
- **祖先环禁止**：禁止自环（parent_id 指向自身）与任意长度祖先环。数据库外键与唯一约束不能单独证明不存在任意长度环，必须在事务内锁定节点、递归向上校验祖先链无环，并配套环/自环负向测试。
- **最大深度**：一级为 N01–N18；建议目录最大深度 4 级（一级族 → 二级 → 三级 → 四级），超出深度需目录评审。
- **停用父节点策略**：父节点停用后禁止新建子节点与新关联；已有子节点、历史产品与申请快照保留，不级联删除、不级联停用。
- **版本发布不可变**：已发布 scheme/version 的节点名称、编码、层级语义不得原地改写；分类变更通过新版本或迁移映射完成，旧产品与入库申请快照保留提交时的原始 code/version/name，不随分类更新回改。
- **主分类确认状态**：主分类只能在企业明确确认后生效；未确认的分类保持待确认草稿/候选状态，不作为已生效主分类参与跨企业检索。
- **租户读取约束**：标准分类关系读取始终经 `product.enterprise_id` 做租户授权；若做 enterprise_id 冗余，必须以复合 FK 保证与 product 所属企业一致。平台分类写入仅平台治理权限可执行，普通企业用户只可提交分类申请或选择。

## 4. 分类样例与属性模板

### 4.1 服装

分类示例：
- 服装 / 上衣 / T 恤、衬衫、Polo 衫
- 服装 / 外套 / 夹克、大衣、风衣
- 服装 / 下装 / 长裤、短裤、裙装
- 服装 / 连体服装 / 连衣裙、连体工作服
- 服装 / 工作服 / 工装、制服（普通工装）；医疗专用防护服归 N17

建议属性：面料成分、面料类型（针织/梭织/其他）、克重、版型、领型、袖型、适用人群、季节、尺码体系。属性是否必填由具体子类配置。

### 4.2 篮子与收纳

分类示例：
- 家居收纳 / 家居篮 / 藤篮、编织篮、装饰篮（N06）
- 家居收纳 / 洗衣收纳 / 洗衣篮、脏衣篮（N06）
- 家居收纳 / 储物容器 / 储物箱、收纳盒（N06）
- 工业物流容器 / 周转筐 / 塑料周转筐、金属周转筐（非正式待运营评审占位子类：禁止分配正式编码、禁止 seed 为 active、禁止检索、禁止供企业入库选择；现有分类表仅 is_active，无独立占位/待评审状态；见 3.3-裁定 C 与 §12 第 5 条）
- 购物收纳 / 购物篮 / 手提购物篮（N06）

建议属性：材料、编织/成型方式、结构（有盖/无盖/可折叠）、容量、承重、尺寸、是否可叠放、使用环境。材料可以是 PP、PE、藤、竹、金属等；不因材料改变产品身份。

### 4.3 家具

分类示例：家具 / 椅类 / 餐椅、办公椅、休闲椅；桌类 / 餐桌、办公桌、茶几；柜类 / 衣柜、文件柜、储物柜；架类 / 置物架、展示架、仓储货架。

建议属性：主材质、表面处理、结构方式、承重、尺寸、可拆装、使用场景、适用空间。

### 4.4 塑料、五金和机械

- 塑料制品：材料牌号、成型方式、颜色、尺寸、壁厚、耐温/耐化学性（适用时）。
- 金属五金：基材、牌号、表面处理、尺寸、公差、强度等级（适用时）。
- 机械设备：设备类型、加工对象、加工范围、速度/产能（注明单位与周期）、功率、电压、控制方式、外形尺寸。

上述属性是建议模板；必须由真实产品类目负责人审核后配置，不能把示例全部设成强制字段。

## 5. 属性模板的逻辑模型（新增前必须确认缺口）

优先在现有 `gnb_product_category` 和产品表上扩展；不得新建另一套平行产品分类树。

建议的逻辑实体：

### 5.1 `product_attribute_definition`

- `id`
- `attribute_code`（稳定、不可因翻译变更）
- `data_type`：text / decimal / integer / boolean / single_select / multi_select / measurement / range / structured
- `default_label`、`description`
- `unit_dimension`（长度、质量、体积、面积、功率等，适用时）
- `is_active`
- `created_at`、`updated_at`

### 5.2 `product_category_attribute`（分类属性模板，不可变版本）

将某一版本分类与属性定义关联；模板必须带不可变版本标识：
- `category_id` → `gnb_product_category.id`
- `attribute_definition_id`
- `template_version`（模板不可变版本号；发布后禁止原地改写字段、必填、选项、单位等配置）
- `is_required`、`is_searchable`、`is_filterable`、`sort_order`
- `validation_config JSONB`（范围、精度、长度等受控配置）
- `default_unit_code`（适用时）
- `is_variant_level`（属性适用于产品主档还是型号/规格）
- `valid_from` / `valid_to`

版本规则：模板修改一律新增 `template_version`，不覆盖已发布版本；产品属性值必须记录所依据的模板版本或发布快照，模板后续改版不回改历史值。

### 5.3 `product_attribute_option`

用于 single_select / multi_select：
- `attribute_definition_id`（外键，选项归属唯一属性定义）
- `option_code`（在所属定义内唯一、稳定）
- `sort_order`、`is_active`
- 多语言名称单独维护。

选项有效性：single/multi-select 的属性值必须引用同一属性定义下当前有效的 `option_code`；已停用选项不得被新值引用，历史值保留。

### 5.4 `product_attribute_value`

以产品或型号/变体为作用对象，避免无约束 EAV：
- `product_id`
- 可选 `model_id` / `variant_id`，复合 FK 校验归属：variant 必须属于指定 model，model/variant 必须属于同一 product。
- `attribute_definition_id`、`template_version`（取值所依据的模板版本）
- 强类型值列：按 `data_type` 存入对应规范化列（numeric / boolean / text / JSONB），并由 DB CHECK 保证值列与 `data_type` 一致，不能全部只存字符串。
- `unit_code`（测量类）；`unit_code` 必须与 `unit_dimension` 一致；measurement 定义规范化存储单位与换算精度。
- `source_kind`：enterprise_entered / imported / derived
- `created_at`、`updated_at`

归属与唯一性：同一属性在同一作用层级（产品 / 型号 / 变体）不可重复；复合外键保证值只挂在当前企业产品、正确型号/变体下。

继承与覆盖规则：取值层级为 产品级 → 型号级 → 变体级；下层可继承上层，也可在本层级整条覆盖；禁止三个层级对同一属性静默冲突。继承/覆盖的判定与回退顺序必须在 API 契约中显式定义。

保留现有 `product_variant_specification` 自由规格通道；历史自由值不得静默迁移、改写或丢弃。


### 5.5 选项和多语言

- 属性代码和选项代码稳定；显示名称按语言翻译。
- 不把翻译文本作为机器匹配键。
- 企业自定义属性允许自由名称、值、单位；建议保留现有 `product_variant_specification` 作为兼容入口，并逐步提供「模板属性 + 自定义属性」并存的接口。
- 不允许将未映射的企业自定义属性静默丢弃或自动改写。

## 6. 产品材料与工艺路线

### 材料

V1 保留 `product.material` 原文本作为历史兼容和摘要展示；后续可增加多材料明细：
- material code/name（受控材料主数据，可空）
- 企业原始材料名称/牌号
- 主材/辅材角色
- 成分/比例（仅在企业愿意提供时）
- 表面处理/热处理作为独立字段或属性，不混为材料类别
- source_kind 和 disclosure_scope

材料主数据不能把特殊牌号强制归入少量固定选项；必须支持企业补充原始名称。

### 产品实际工艺路线

建议新增产品工序步骤实体（逻辑名 `product_process_step`）：
- `product_id`，可选 `model_id`（仅在型号工艺不同的情况下）
- `step_order`
- `process_name`（企业填写，必填）
- `process_description`（选填）
- 可选图片/文件资产引用（复用现有私有文件资产流程）
- `created_at`、`updated_at`

行为：逐项新增、删除、排序；不强制选择 `gnb_process_category`。可以额外提供可选标签帮助检索，但企业输入原文必须保留。工厂工艺能力与产品工艺路线是不同事实，不得互相自动复制。

## 7. 企业可生产产品类型（独立能力声明）

### 7.1 现有声明 / 证据 / 核验体系（main `57ae9a9`，0004 SQL）

- `capability_claim`：`enterprise_id` / `factory_profile_id` / `product_id` 三选一（XOR 单目标）；`claim_code` + `claim_value JSONB`；`declaration_source`；`verification_status`（unverified / pending / verified / rejected / expired）；`valid_from` / `valid_until`；`created_by`；`source_record_id`。
- `capability_claim_evidence`：声明 ↔ `evidence_record` 关联，`relation_type` 为 supports / contradicts / context。
- `capability_claim_verification_event`：核验历史事件（reviewer、method、result、notes、verified_at、valid_until）。

### 7.2 唯一模型决策（对齐 PR #19 实现）

**现有 claim 体系结构事实**（main `57ae9a9`，0004 SQL，[S]）：
- `capability_claim`：`enterprise_id` / `factory_profile_id` / `product_id` 三选一 XOR（`num_nonnulls(...)=1` 单目标）；`claim_code` + `claim_value JSONB`；`declaration_source`；`verification_status`（unverified / pending / verified / rejected / expired）。
- `capability_claim_evidence` 与 `capability_claim_verification_event` 以 `claim_id` 外键强绑定到 claim。

**为何不复用 claim 作为主表（结构性理由，不是「优先评估」）**：
1. **目标基数不匹配**：claim 是三选一的单目标事实断言；企业可生产类别声明是「企业 + 分类节点 + 零到多工厂」的多目标关系。现有 XOR 无法表达一条声明关联多个工厂，扩展必须改造 XOR 约束并新增 claim-to-factory 关联表。
2. **核验链强绑定**：evidence / verification_event 通过 `claim_id` 强外键挂在 claim 上；claim 没有分类目标与工厂关联。在 claim 上叠加企业级类别声明，会把研究/核验台账语义与新声明语义混杂，迁移与兼容风险高。
3. **实现已落地**：PR #19（HEAD `9aef395c544a40beedbc06c4a76190cead575cd0`，migration `0025_nomi_product_taxonomy_v1`）已新增独立表 `enterprise_product_capability` 与工厂关联表 `enterprise_product_capability_factory`，方案 B 已成型；本设计与之保持一致。

**最终选型 B：独立声明父表 + 工厂关联表**，与 PR #19 一致。关联键、事务与状态规则如下：

| 维度 | 规则 |
|---|---|
| 声明主体 | `enterprise_product_capability`：`enterprise_id` → enterprise，`category_id` → gnb_product_category；一条声明指向一个 NOMI 类别 |
| 工厂关联 | `enterprise_product_capability_factory`：`(capability_id, enterprise_id)` 复合 FK → 声明表；`(enterprise_factory_relation_id, enterprise_id)` 复合 FK → enterprise_factory_relation，跨企业工厂关联在 DB 层拒绝；零到多工厂，企业级声明可不绑定工厂 |
| 桥接键与基数 | V1 声明表不登记为 capability_claim；未来平台核验时，在声明表上新增可空 `capability_claim_id`，FK → `capability_claim(id)`，并对非空值加 UNIQUE：每条声明最多桥接一个 claim，一个 claim 只对应一条声明，不被多条声明共享。该外键是声明到 claim 的稳定关联键；§7.3 的复合 FK 只保证声明与企业/分类/工厂关系归属，不是到 claim 的关联键。现有 claim 为三选一单目标 XOR，只能指向 enterprise、factory_profile 或 product 之一；在一声明最多一 claim 的前提下，只有单工厂声明可直接桥接工厂 claim，多工厂声明不得被表述为一个 claim 覆盖全部工厂。逐工厂核验若需支持，列为未来独立的声明—claim 多对多桥接实体设计，不在本次放宽现有 XOR 约束 |
| 类别编码承载 | claim 表无结构化 category_id 外键；桥接时声明的 `category_id` / `category_code` / `scheme_code` / `scheme_version` 承载于 `claim_value` JSONB（并在 `claim_code` 标识声明类型），不假设 claim 侧存在分类外键。校验以声明表当前类别为准；claim 记录桥接时点的分类 code/version/name 快照，分类后续改版不回改 claim。若未来需要结构化类别关联，另建桥接实体，不在 claim 表默默新增 category 外键 |
| 目标对齐（企业级 / 工厂级） | 企业级声明（零工厂）桥接 claim 用 enterprise 目标：claim.enterprise_id 非空，factory_profile_id / product_id 为空，与声明 enterprise_id 对齐。工厂级声明桥接 claim 用 factory 目标：claim.factory_profile_id 非空，enterprise_id / product_id 为空；工厂归属不读取也不比对 claim.enterprise_id，而是经声明工厂链接的 `enterprise_factory_relation_id` 解析出 `factory_profile_id`，复合 FK 已在 DB 层保证该 relation 属于声明 enterprise，claim.factory_profile_id 必须与解析结果一致。两个目标列遵循现有 XOR，不得同时要求非空；跨企业工厂或目标不匹配在 DB / 事务层拒绝。声明不复制 claim 目标，桥接时对齐校验声明主体与工厂链接 |
| 与 claim 体系桥接 | 证据复用 `capability_claim_evidence`，核验历史复用 `capability_claim_verification_event`；声明表不复制证据链、不复制核验历史 |
| 唯一核验状态源 | 核验结论唯一取自 `capability_claim.verification_status` 与 `capability_claim_verification_event`；声明表不另立第二套核验/认证状态。`active` 仅表示企业当前声明有效，不代表平台认证 |
| 事务一致性 | 声明行 `SELECT ... FOR UPDATE` 锁定后，工厂链接与未来 `capability_claim_id` 关联在同一事务内校验/建立；核验事件随 claim 在同一事务留痕；并发撤回返回 409；撤回为软删，声明行与历史工厂链接保留，withdrawn 不可再更新 |
| 证据来源 | `source_kind` 固定 `enterprise_declared`；企业补充说明记 declaration_note；证据未来经桥接 claim 挂 evidence，不在声明表复制证据链 |
| 撤回历史 | 撤回声明不硬删 claim / evidence / verification_event 历史；声明行、工厂链接历史保留，后续 relation 状态变化作为历史快照，不回写历史声明，也不删除历史证据 |
| V1 核验边界 | V1 无 claim 关联、无平台核验：声明表不允许承载任何核验字段或状态（无 verification_status、无核验结论、无核验人/核验时间列），API 不输出认证结论；若 V1 永不支持平台核验，本声明表同样不得新增核验状态列。平台核验必须经上述 claim 桥接进行 |

**与 PR #19 兼容说明**：PR #19 0025 实际字段为 `enterprise_id`、`category_id`、`capability_scope`、`declaration_note`、`source_kind`、`status(draft / active / withdrawn)`、`declared_at`、`updated_at`，工厂关联走复合 FK 到 `enterprise_factory_relation`；API 未写入现有 evidence / verification_event 链路，与本节 V1 决策一致。类别内容、声明时分类快照为后续切片，不在本 PR 范围。

### 7.3 能力声明实体（对齐 PR #19 0025 实现）

`enterprise_product_capability` 字段与 PR #19 migration `0025_nomi_product_taxonomy_v1` 保持一致：
- `id`
- `enterprise_id` → enterprise（复合唯一 `(id, enterprise_id)`）
- `category_id` → gnb_product_category（当前有效的 NOMI / v1 类别）
- 工厂集合：经 `enterprise_product_capability_factory` 关联，零到多；每条链接记录声明时所引用的 `enterprise_factory_relation_id`，允许不指定工厂的企业级声明
- `capability_scope`：self_performed / outsourced / partner_supported / mixed
- `declaration_note`
- `source_kind` 固定 `enterprise_declared`（客户端不可设置）
- `status`：draft / active / withdrawn（业务声明状态；平台核验状态见 §7.2，不复刻为认证）。当前 API 创建固定为 active、更新不接收 status、无 draft 转换入口；draft 为预留未开放状态，不视为 API 已支持。未来若开放草稿，需补 draft → active → withdrawn 的状态转换与对应校验，属后续切片，不在 PR #19 本次范围
- `declared_at`、`updated_at`
- 本表不含任何核验字段或状态：无 `verification_status`、无核验结论、无核验人/核验时间列；未来到 `capability_claim` 的桥接键、基数与目标对齐规则见 §7.2

规则：
- 多分类、多条能力声明；工厂关联逐一授权、可撤回，保留历史关系快照。
- 允许企业自定义补充说明；若分类不存在，走分类申请/整理流程，不创建新的平台标准分类。
- 工厂关联可选，不强制绑定；企业级声明不等于某一具体工厂已具备该能力。
- 不自动创建 product；不自动写入 factory_process_capability 或 factory_capacity_record；不从产能记录反向推断已申报类别。
- 如平台未来提供核查，必须经 §7.2 桥接复用现有 evidence / verification_event 链路留痕，不在声明表复制第二套证据或核验状态，不能覆盖企业原始声明；桥接时一条声明最多对应一个 claim，工厂级 claim 以 factory_profile_id 为目标、经 relation 解析比对，不读取 claim.enterprise_id，多工厂声明不得由单一 claim 覆盖全部工厂，撤回声明不删除 claim / evidence / event 历史。


## 8. 分类外部映射与版本

已有 `gnb_product_category.scheme_code/scheme_version/category_code` 可容纳不同分类方案版本；实施前需确认同一表是否能同时承担 NOMI taxonomy 与外部 reference taxonomy。

推荐：
- NOMI 自有分类：`scheme_code = NOMI`，`scheme_version = v1`。
- 外部映射单独实体逻辑名 `product_category_external_mapping`：
  - `nomi_category_id`
  - `external_scheme`（GS1_GPC / UNSPSC / ETIM）
  - `external_version`
  - `external_code`
  - `external_name_snapshot`
  - `mapping_type`（exact / broader / narrower / related）
  - `confidence`（人工确认/机器建议必须区分）
  - `license_status`、`source_url`、`source_checksum`、`attribution_text`
  - `reviewed_by`、`reviewed_at`

映射规则：
- 一条 NOMI 类别可以有零到多个外部映射。
- 不能假定不同体系层级一一对应。
- 保留原始外部 code/version；升级标准版本时新增映射版本或新记录，不覆盖历史。
- 机器建议只能标为 proposed，人工确认后才成为 approved。
- 未授权数据仅存最小必要标识/链接，具体字段和描述复制须先由法务/许可审核。

### 8.1 外部映射发布门禁（可执行条件）

一条外部映射必须**同时**满足以下条件，才允许批量导入、在公开目录/检索中对外显示、或对外导出；任一不满足即阻断：

1. **许可确认**：`license_status` 已由法务/获授权管理员确认，许可范围覆盖拟用的内部/商业用途与再分发；自由下载不等于再分发权利。
2. **来源与版本齐全**：`external_scheme`、`external_version`、`external_code`、`source_url` 均不为空；`source_checksum` 已记录下载文件校验值。
3. **署名齐备**：`attribution_text` 按对应标准署名义务（如 ETIM ODbL Attribution 1.0）填写并随映射保留。
4. **映射状态 approved**：`confidence` 经人工复核为 approved；`mapping_type` 明确，不得仅凭名称相似匹配。
5. **证据可追溯**：`reviewed_by`、`reviewed_at` 与许可审查记录留痕。

**proposed 状态约束**：机器建议或未人工确认的映射（proposed）仅在内部后台可见，禁止进入公开目录、跨企业检索、对外展示与批量导出；许可未确认、版本缺失、checksum 缺失、未署名的映射一律不得对外暴露。

## 9. API 合同建议（非现有接口承诺）

先保持旧接口兼容，新增字段均为可选，完成双读/双写迁移后再计划弃用 category_name：

- `GET /platform/product-categories?parent_id=&scheme_code=&scheme_version=&q=&locale=`
  - 返回分类树/分页节点、稳定 code、父节点、版本、可选属性模板摘要。
- `GET /platform/product-categories/{category_id}/attributes?locale=`
  - 返回属性定义、类型、选项、单位、必填/搜索标记、作用层级。
- `POST /workbench/products`
  - 兼容旧 `category_name`；新增可选 `primary_category_id`、`additional_category_ids[]`、`category_confirmed`、`attributes[]`、`materials[]`。
  - 新字段未提供时保持旧行为，不清空既有企业分类。
- `PUT /workbench/products/{id}/classification`
  - 更新平台分类关系和企业自定义分类关系；校验 category scheme/version active，主分类唯一，企业确认语义清晰。
- `PUT /workbench/products/{id}/attributes`
  - 按分类模板校验类型/选项/单位；保留自定义规格通道。
- `PUT /workbench/products/{id}/process-steps`
  - 接受有序工序列表；process_name 必填；排序稳定；整批保存具备乐观并发控制。
- `GET/POST/PUT/DELETE /workbench/enterprise-product-capabilities`
  - 管理企业能力声明，支持可选 factory_id 和撤回；不得联动创建产品。
- 入库申请 products step 只引用分类并保存版本化快照；提交快照不因分类更新而变化。

错误语义：未知分类/停用分类 422；跨企业资源 404 或统一权限错误；版本冲突 409；模板不匹配 422；未经许可的外部标准导入由后台数据治理流程阻止，不向普通企业 API 暴露写入能力。

## 10. 字典与主数据治理清单

不要建设一个包揽所有自由文本的「万能字典」。按以下类别治理：

| 类型 | 推荐处理 |
|---|---|
| 国家/行政区 | 统一参考主数据，记录标准/版本 |
| 语言 | BCP 47 语言标签 |
| 币种 | ISO 4217 代码；金额仍需明确精度 |
| 计量单位 | UCUM 或明确选择的单位代码体系；单位维度和换算规则集中管理 |
| 产品分类 | NOMI taxonomy + 外部映射 |
| 行业分类 | 独立行业方案和版本 |
| 材料 | 受控材料词表 + 企业原始材料/牌号 |
| 属性数据类型 | 系统枚举，不让管理员任意改写底层类型 |
| 属性选项 | 按属性定义配置，支持多语言 |
| 包装类型 | 受控选项 + 企业补充 |
| 工厂工艺能力 | 继续使用 `gnb_process_category`，允许后续版本化 |
| 产品实际工序 | 企业自由填写的步骤，不是字典强制选择 |
| 设备类别 | 受控建议值 + 自由补充原始名称 |
| 产能单位/周期 | 单位主数据 + 周期枚举，保留历史原始值 |
| 产品型号/规格 | 企业自定义，不设平台全局字典 |
| 品牌/产品名称 | 企业原始数据，不强制统一字典 |
| 质量/认证类型 | 独立资质/标准主数据，必须区分证书类型与证书事实 |

对 main 当前是否存在通用 sys_dict 表的结论只能写「本轮代码搜索未命中 sys_dict/dict_type 的建表定义」，不能将搜索零命中等同于全仓库不存在字典能力。实施前需按迁移文件、seed、API、UI 做全量盘点。

## 11. 推荐实施顺序

### Gate 0 — 基线冻结
- 等 PR #2 完成独立审查/集成决策。
- 在实际合并后的 main SHA 重新核对产品 API、配置 API、产品页、媒体 API。
- 导出当前分类、产品关系和企业自定义分类数量；备份并确认回滚策略。
- 本 Gate 未通过，不开始迁移。

### Gate 1 — 分类主数据
- 建立 NOMI scheme/version。
- 准备 18 个一级类及审核后的二/三级目录。
- 建立多语言名称、有效状态、父子关系、稳定编码。
- 先以 seed/导入预览方式验收，不在生产自动覆盖。

### Gate 2 — 属性模板
- 建立属性定义、分类关联、选项、多语言、单位/维度、属性值。
- 先上线服装、篮子/收纳、家具、塑料、五金、机械六类模板。
- 旧 product.material 和 product_variant_specification 保持可读写。

### Gate 3 — 能力声明与工艺路线
- 增加企业可生产产品类型声明。
- 增加产品实际工艺路线。
- 明确能力、产品、工艺、产能之间没有自动互转。

### Gate 4 — API/UI
- 分类树选择替代纯文本分类输入，但保留企业自定义分类。
- 分类变化时加载对应模板。
- 支持企业自定义属性、材料、工序步骤。
- 入库申请复用分类选择器，但仍保存独立申请快照。
- 不改变现有图片 upload-intent、扫描 clean、资产版本和权限流程。

### Gate 5 — 数据迁移和验收
- 先 dry-run 统计历史 category_name 到 NOMI 类别的匹配。
- 只自动迁移高置信、无歧义映射；其他进入人工确认。
- 保留原 category_name 和企业分类关系，禁止破坏性清洗。
- PostgreSQL 16 集成测试、租户隔离测试、API contract、前端交互和 E2E 全通过后再申请合并。
- 生产迁移、部署必须单独审批。

## 12. 验收场景（边界样例）

必须覆盖以下产品/企业案例（≥15 个边界样例）：

1. 棉 T 恤与涤纶 T 恤：同一产品分类，不同材料属性（N02）。
2. 针织 T 恤与梭织衬衫：分类和属性模板不同（N02/N01 区分）。
3. 藤编家居篮：按用途归 N06，藤为材料属性；不按材质归入 N15。
4. PP 洗衣篮：归 N06，材料 PP 为属性；与家居装饰篮同用途族。
5. 塑料工业周转筐：可重复使用物流器具，V1 为待运营评审占位子类，不分配正式编码、不进种子目录（裁定 C）；按用途不按材料，不与家居收纳混用。
6. 塑料储物容器（家用）：归 N06；与工业周转筐用途区分。
7. 木餐椅与金属办公椅：家具子类/用途区分，材料为属性（N05）。
8. 注塑零件（OEM 零部件）：装配进上游产品、无独立终端用途 → N11；与塑料储物篮成品身份不同。
9. 普通工业工装/制服：归 N02；与医疗专用防护服区分（裁定 B）。
10. 医疗专用防护服/隔离服：归 N17；不以面料或外形归入 N02。
11. CNC 加工服务：作为工序/工厂工艺能力，不进入产品分类（裁定 E）。
12. 金属紧固件成品：归 N09；单独销售的机加工零部件归 N11。
13. 厨具套装（锅具 + 铲勺组合）：按主要价值件/首要用途选主分类，子件关联明细（裁定 F）。
14. 带电机复合部件（电动泵）：按主要功能归 N11 或 N12，无法判定进待分类队列（裁定 F）。
15. 一家企业可申报多种可生产类别，不上传产品档案也可完成能力声明。
16. 一项能力声明可不绑定工厂，也可选择关联工厂。
17. 企业新增工序名称、拖动排序、删除步骤；原文不被字典替换。
18. 企业自定义规格与模板属性并存，不丢失旧数据；分类版本更新后历史申请快照仍保留原始 code/version/name。
19. 跨企业产品、工厂、型号、属性值 ID 访问被拒绝。
20. 未授权外部分类数据不会进入公开目录或被批量导出；proposed 映射不对外暴露。
21. 图片继续走既有私有资产、扫描、版本和访问控制。
22. 塑料注塑卡扣：装配进总成、无独立终端用途 → N11；材料与注塑工艺为属性（裁定 G）。
23. 金属冲压支架：装配支撑安装作用 → N11；金属与冲压为属性（裁定 G）。
24. CNC 车削轴：装配进传动/设备的轴类零件 → N11；CNC 为工艺属性（裁定 G）。
25. 标准紧固件：进入产品装配的连接件 → N11；独立五金耗材零售可归 N09（裁定 G）。
26. 塑料外壳：装配进整机的壳体半成品 → N11；可独立采购的终端外壳成品按用途归类（裁定 G）。
27. 家用塑料收纳盒：终端储物/收纳用途 → N06；塑料为材料属性，不归 N08（裁定 D / G）。
28. 塑料水桶：盛水家用容器，不属收纳/厨房/包装，用途单一无更具体用途族 → N08；塑料为材料属性（裁定 D / G）。
29. 金属门锁合页（独立零售）：独立五金耗材、安装于门体/家具成品 → N09；金属为材料属性（裁定 D / G）。
30. 金属合页（装配件）：装配进家具/门窗上游产品、无独立终端用途 → N11；金属为属性（裁定 D / G）。

## 13. 当前明确不做

- 不在本设计 PR 中添加 Alembic migration。
- 不自动导入 GS1/UNSPSC/ETIM 全量数据。
- 不将产品属性模板做成企业可随意修改底层 schema 的动态 SQL。
- 不强制企业填写所有技术参数。
- 不用工厂工艺能力字典代替产品工艺路线。
- 不自动由能力声明生成产品。
- 不把企业申报描述为 NOMI 认证。
- 不改变图片文件资产、安全扫描和授权逻辑。
- 不合并 PR #2 或修改 main。
- 不建立第二套并行分类编码体系。

## 14. 需要审查人确认的决策点

1. 是否接受 `gnb_product_category` 继续作为 NOMI 与外部分类方案的统一分类节点表，NOMI 使用独立 scheme_code/version；还是外部标准只在 mapping 表保存？
2. 产品 V1 是否严格只允许一个主分类，辅助分类是否暂缓？
3. 产品属性值是否采用强类型列 + attribute_definition，而不是纯 JSONB EAV？
4. 企业可生产产品类型是否允许关联多个工厂、并支持不关联工厂？
5. 产品工艺路线是否允许按型号覆盖产品默认路线？
6. 外部标准数据许可审查由谁批准、如何记录证据？

这些决策必须在实施 PR 前明确；未决时采用保守兼容默认值，不阻断现有产品创建流程。

## 15. 默认决策（用于推进实施，不阻塞后续工作）

在没有相反审查意见前，采用以下保守默认值：

1. **分类主数据：** 继续复用 `gnb_product_category`，NOMI 自有分类使用 `scheme_code=NOMI`、`scheme_version=v1`；外部标准只通过独立 mapping 关联，避免把外部标准节点混入 NOMI 主树。
2. **主分类数量：** V1 一个产品严格一个主分类；辅助分类先保留数据库能力但暂不开放 UI，避免采购筛选歧义。
3. **属性值存储：** 使用属性定义 + 强类型值列（text / numeric / boolean / jsonb）并通过 CHECK/服务层校验类型；不采用完全无约束的单列 JSONB EAV。
4. **企业能力工厂关系：** 一个企业能力声明可关联零个或多个工厂；零工厂表示企业级声明，不能据此声称每个工厂均具备该能力。
5. **工艺路线继承：** 产品级路线作为默认路线；型号可选择继承或提供覆盖路线；变体级暂不单独维护路线，除非实际业务证明必要。
6. **外部标准许可治理：** 平台数据治理责任人登记来源/许可/版本，法务或获授权管理员确认商业使用范围；未确认许可状态的映射只保存最小必要代码和来源链接，不复制描述、属性或批量发布。

这些默认决策用于形成实施 PR 的设计输入，不代表已经批准生产数据导入、商业再分发、数据库生产迁移或正式上线。若审查发现现有表结构/权限体系不支持，实施 PR 必须先提交兼容调整和测试证据。
