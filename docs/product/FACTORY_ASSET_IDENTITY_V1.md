# 工厂资产身份完整性 V1.0

- 迁移：`backend/alembic/versions/0017_factory_assets.py`
- 预检脚本：`backend/scripts/audit_factory_asset_identity.sql`
- 涉及表：factory_profile_facility、factory_equipment_profile、factory_production_line、factory_process_capability、factory_process_equipment、factory_capacity_record

## 1. 数据库约束

- `factory_profile_facility` 增加 `(factory_profile_id, facility_id)` 唯一键；同一工厂—场地只保留一条关系，不再按 relation_type 重复。
- 设备与产线的 `(factory_profile_id, facility_id)` 复合外键指向该唯一键；`facility_id` 为空时不检查，非空时必须属于同一工厂。
- `factory_process_equipment` 持久化 `factory_profile_id`；复合外键分别指向工序能力与设备的 `(id, factory_profile_id)`，禁止把 A 工厂工序与 B 工厂设备关联。
- `factory_capacity_record` 的 `production_line_id` 通过 `(id, factory_profile_id)` 复合外键绑定同工厂产线。
- `factory_capacity_record.product_factory_relation_id` 持久化产品生产关系身份；复合外键 `(id, product_id, factory_profile_id)` 保证产品、工厂与关系一致。产品为空时必须同时为空，不允许只填一半。
- 写入时仍由服务层检查 `active` 状态；外键只保证身份，不保证关系当前仍 active。

## 2. 写入入口矩阵

| 入口 | 服务层校验 | 数据库保障 |
|---|---|---|
| 创建工厂/场地 | 企业 active writer；同企业关系 | factory_profile_facility 唯一键 |
| 新增/更新设备 | 企业 writer + factory access；facility 属于工厂 | equipment/facility 复合 FK |
| 新增/更新产能 | 企业 writer + factory access；产品属于企业且与工厂 active 关联 | product_factory_relation 复合 FK；产线同工厂 FK |
| 工序设备关联 | 当前无 API 入口 | 工序/设备同工厂复合 FK |
| 直接 SQL/后台任务 | 必须自行执行同等 active 检查 | 仅保证身份一致 |

## 3. 共享工厂档案边界

- `factory_profile` 是工厂事实实体，可能被多个企业通过 `enterprise_factory_relation` 引用。
- 设备、产线、工序和产能是工厂级事实，不因某一企业关联而变为该企业独占；企业能否编辑仍由 active enterprise—factory 关系和成员角色决定。
- `factory_profile_facility` 描述工厂与物理场地的关系；`enterprise_facility_relation` 描述企业与场地的关系。二者独立，不能因地址相同推断同一工厂或同一企业。
- 当前关系表唯一键包含 relation_type，结束—重建多段历史尚未建模；若需要保留多个关系期间，必须新增 episode/事件模型，不能覆盖旧行。
