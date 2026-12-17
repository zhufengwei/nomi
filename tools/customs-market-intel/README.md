# NOMI Customs Trade Query (Prototype)

本目录是独立的本地查询原型，不接入 NOMI 现有业务数据库，不修改现有前后端。

## 功能
- 通过 UN Comtrade Public Preview API 查询年度商品贸易统计。
- 默认贸易伙伴为中国（partnerCode=156）。
- 可选择报告国家、年份、进口/出口方向及 HS 商品编码。
- 展示返回记录、贸易金额、净重和明细，并导出 CSV。
- Python 标准库提供本地静态页面和同源 API 代理，避免浏览器直接跨域请求。

## 本地运行
要求 Python 3.9+，无需额外 pip 依赖。

```bash
cd tools/customs-market-intel
python server.py
```

浏览器打开：

```
http://127.0.0.1:8765
```

停止服务：终端按 Ctrl+C。

## API 说明
页面服务端代理到：

`https://comtradeapi.un.org/public/v1/preview/C/A/HS`

使用参数：
- `reporterCode`：报告国/地区代码
- `period`：年份
- `partnerCode=156`：中国
- `flowCode=M|X`：进口/出口
- `cmdCode=TOTAL` 或 HS 2–6 位编码
- `mot=0`、`aggregateBy=6`、`breakdownMode=classic`、`includeDesc=true`

本原型使用公开预览接口，不需要 API Key。若后续改用注册用户 API，应将 API Key 放在服务端环境变量中，不能写进前端代码。

## 重要边界
1. UN Comtrade 是国家级贸易统计，不是逐票海关申报/提单数据库。
2. 该接口不会返回进口商公司名称、联系人、电话或邮箱。
3. HS 编码必须依据产品材质、结构、功能、用途及目标国归类规则核实。本原型不预设水泥毯、矿灯充电器、洗靴机、锚杆的最终编码。
4. 公开预览 API 有数据覆盖、调用频率和返回数量限制；空结果不能证明没有贸易。
5. 金额按 API 返回的 primaryValue 汇总；净重按 netWgt 汇总。缺失字段不代表数值为零。
6. 本原型未做正式生产级认证、账号权限、持久化存储或自动定时采集。

## 明日 Claude 本地验收建议
- 启动服务，确认页面可打开。
- 分别查询澳大利亚/南非/智利，使用 TOTAL 验证 API 连通性。
- 选一个已核实 HS 编码，检查金额、净重、描述与 UN Comtrade 页面一致。
- 验证 CSV 中文编码、移动端布局、异常网络提示。
- 检查 API 当前可用参数及 preview 的最新配额说明；如有差异再调整。
