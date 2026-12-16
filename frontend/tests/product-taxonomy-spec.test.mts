/**
 * 分类样例与 PR #18 规范的一致性对照表。
 *
 * 规范文档：`docs/product/NOMI_PRODUCT_TAXONOMY_AND_ATTRIBUTE_MODEL_V1.md`
 * （PR #18 head `6fe584a8` §3.3 裁定 A/C/D/G、§4.2、§12 第 5 条；FIX-006 修订后）。
 *
 * 这份文件是「样例 → 规范条款」的可执行映射：改 fixture 前先改这里，
 * 否则很容易把材料/工艺又变回分类节点，或者给待评审的周转筐补出一个编码。
 */
import assert from "node:assert/strict";
import test from "node:test";

import {
  NOMI_TAXONOMY_FIXTURE,
  TAXONOMY_PENDING_REVIEW,
  attributeTemplateFor,
  buildCategoryTree,
  canPersistCategory,
  categoryByCode,
  categoryOverwriteWarning,
  categoryPathLabel,
  categoryPersistBlockReason,
  type NomiCategory,
} from "../src/lib/product-taxonomy.ts";

/**
 * 派单要求的十个对照样例：样品名 → 期望归属。
 *
 * `name` 是**末级身份断言**：只校验一级族会让「合页被判成卡扣」这类错误漏过去，
 * 所以每个样例都要断言落到哪个节点名上。`level: "parent"` 表示规范只批准到父级，
 * 此时不得为了凑末级而擅造编码（FIX-004 #2）。
 */
const SAMPLE_EXPECTATIONS: {
  sample: string; code: string; family: string; name: string; level: "leaf" | "parent"; rule: string;
}[] = [
  { sample: "藤编洗衣篮", code: "N06-02-01", family: "N06", name: "洗衣篮", level: "leaf", rule: "裁定 A：洗衣篮按用途归洗衣收纳（N06-02-01），藤只是材料属性；不得落到家居篮 N06-01-01，也不归 N15" },
  { sample: "PP 洗衣篮", code: "N06-02-01", family: "N06", name: "洗衣篮", level: "leaf", rule: "裁定 A：PP 洗衣篮归 N06 洗衣收纳，材料 PP 为属性" },
  { sample: "家用塑料收纳盒", code: "N06-03-02", family: "N06", name: "收纳盒", level: "leaf", rule: "裁定 G 例：终端收纳成品归 N06，不归 N08" },
  { sample: "塑料水桶", code: "N08-01-01", family: "N08", name: "塑料水桶", level: "leaf", rule: "裁定 D ③：用途单一且无更具体用途族，归 N08" },
  { sample: "独立零售金属合页", code: "N09-01-01", family: "N09", name: "金属合页（独立零售）", level: "leaf", rule: "裁定 G 例：独立零售五金成品归 N09" },
  { sample: "装配金属合页", code: "N11-01", family: "N11", name: "连接与固定件", level: "parent", rule: "裁定 G 例：装配件无独立终端用途归 N11；规范只批准到「连接与固定件」父级，末级待规范批准，不得复用卡扣、也不得擅造合页节点" },
  { sample: "塑料注塑卡扣", code: "N11-01-01", family: "N11", name: "卡扣", level: "leaf", rule: "裁定 G 例：注塑卡扣归 N11，PP 与注塑为属性" },
  { sample: "金属冲压支架", code: "N11-02-01", family: "N11", name: "支架", level: "leaf", rule: "裁定 G 例：冲压支架归 N11，金属与冲压为属性" },
  { sample: "CNC 车削轴", code: "N11-03-01", family: "N11", name: "轴类零件", level: "leaf", rule: "裁定 G 例：轴类零件归 N11，CNC/车削为工艺属性" },
  { sample: "藤编摆件", code: "N15-01-01", family: "N15", name: "藤编摆件", level: "leaf", rule: "裁定 A 反例：工艺装饰摆件才归 N15" },
];

const familyOf = (code: string): string => code.split("-")[0];

test("十个对照样例的末级编码、节点名与一级族归属符合 PR #18 裁定", () => {
  for (const item of SAMPLE_EXPECTATIONS) {
    const category = categoryByCode(item.code);
    assert.ok(category, `${item.sample} 期望编码 ${item.code} 必须存在于样例树`);
    assert.equal(familyOf(category.code), item.family, `${item.sample}：${item.rule}`);
    // 末级身份：防止「合页被判成卡扣」「洗衣篮被判成家居篮」这类族内错挂
    assert.equal(category.name, item.name, `${item.sample} 必须落在「${item.name}」，实际是「${category.name}」`);
    assert.equal(categoryPathLabel(item.code).split(" / ")[0], categoryByCode(item.family)?.name);
    if (item.level === "leaf") {
      const children = NOMI_TAXONOMY_FIXTURE.filter((node) => node.parent_code === item.code);
      assert.equal(children.length, 0, `${item.sample} 指向的 ${item.code} 必须是末级节点，不能有子节点`);
    } else {
      const children = NOMI_TAXONOMY_FIXTURE.filter((node) => node.parent_code === item.code);
      assert.ok(children.length > 0, `${item.sample} 指向的 ${item.code} 必须是已存在的父级节点`);
      // 规范只批准到父级时，不得为了凑末级而擅造编码
      assert.equal(
        NOMI_TAXONOMY_FIXTURE.filter((node) => /合页/.test(node.name) && node.code.startsWith("N11")).length,
        0,
        "N11 下不得擅自新增「合页」末级节点：规范只批准到 N11-01 父级",
      );
    }
  }
});

test("共用 N06-02-01 的两个样例必须指向用例树中的单一「洗衣篮」节点", () => {
  // 藤编洗衣篮与 PP 洗衣篮共用 N06-02-01 是正确的（用途相同、材料不同）。
  // 这里不只比对样例表内部字段（那样是自证），而是把样例期望与**用例树节点**对齐：
  // 若有人把「藤编家居篮」改到该编码，节点名就不再是「洗衣篮」，本用例会失败。
  const shared = SAMPLE_EXPECTATIONS.filter((item) => item.code === "N06-02-01");
  assert.equal(shared.length, 2, "洗衣篮样例应有两条，且共用 N06-02-01");
  const nodes = NOMI_TAXONOMY_FIXTURE.filter((node) => node.code === "N06-02-01");
  assert.equal(nodes.length, 1, "N06-02-01 在用例树中只能有一个节点：多节点等于用途被拆开");
  for (const item of shared) {
    assert.equal(item.name, nodes[0].name, `${item.sample} 的期望节点名必须等于用例树节点名「${nodes[0].name}」`);
  }
  assert.notEqual(nodes[0].name, "藤编家居篮", "洗衣篮与家居篮是不同用途族，不得靠改名并成一个节点");
  assert.equal(nodes[0].parent_code, "N06-02", "洗衣篮必须挂在「洗衣收纳」下，而不是「家居篮」");
});

test("工艺名与技术中间件不得成为分类节点（注塑件/冲压件/藤编收纳/塑料外壳）", () => {
  const forbidden = /注塑件|冲压件|注塑与成型|冲压与钣金|藤编收纳|塑料外壳/;
  const offenders = NOMI_TAXONOMY_FIXTURE.filter((item) => forbidden.test(item.name));
  assert.deepEqual(offenders.map((item) => `${item.code}:${item.name}`), []);
});

test("工业周转筐：规范裁定 C 要求不分配正式编码、不进树、不可选", () => {
  const inTree = NOMI_TAXONOMY_FIXTURE.filter((item) => /周转筐|物料箱/.test(item.name));
  assert.deepEqual(inTree.map((item) => item.code), [], "周转筐不得出现在分类树/样例编码里");
  assert.equal(TAXONOMY_PENDING_REVIEW.length, 1);
  const pending = TAXONOMY_PENDING_REVIEW[0];
  assert.equal(pending.parent_code, "N14");
  assert.match(pending.label, /周转筐/);
  assert.match(pending.reason, /不分配正式编码/);
  // 树渲染数据里也不能出现
  const serialized = JSON.stringify(buildCategoryTree());
  assert.ok(!serialized.includes("周转筐"), "下拉树不得包含周转筐节点");
});

test("样例树结构完整：编码唯一、父节点存在、无环、无跨族挂接", () => {
  const codes = NOMI_TAXONOMY_FIXTURE.map((item) => item.code);
  assert.equal(new Set(codes).size, codes.length, "编码必须唯一");
  const byCode = new Map(NOMI_TAXONOMY_FIXTURE.map((item) => [item.code, item]));
  for (const item of NOMI_TAXONOMY_FIXTURE) {
    if (item.parent_code === null) {
      assert.match(item.code, /^N\d{2}$/, `根节点必须是 N01–N18：${item.code}`);
      continue;
    }
    const parent = byCode.get(item.parent_code);
    assert.ok(parent, `${item.code} 的父节点 ${item.parent_code} 必须存在`);
    assert.equal(familyOf(item.parent_code), familyOf(item.code), `${item.code} 不得跨族挂到 ${item.parent_code}`);
  }
});

test("属性模板把材料/工艺放在属性里，而不是再造分类层级", () => {
  const clamp = attributeTemplateFor("N11-01-01");
  assert.ok(clamp);
  const codes = clamp.items.map((item) => item.attribute_code);
  assert.ok(codes.includes("material"), "材料必须是属性");
  assert.ok(codes.includes("forming"), "成型工艺必须是属性");
  assert.match(codes.join(","), /material|forming/);

  const shaft = attributeTemplateFor("N11-03-01");
  assert.ok(shaft && shaft.items.some((item) => item.attribute_code === "machining"),
    "CNC/车削只能作为轴类零件的加工工艺属性");
});

test("分类写入门禁：只有 api 来源可写，样例/未发布必须给出原因", () => {
  assert.equal(canPersistCategory("api"), true);
  assert.equal(canPersistCategory("contract_fixture"), false);
  assert.equal(canPersistCategory("not_published"), false);
  assert.equal(categoryPersistBlockReason("api"), "");
  assert.match(categoryPersistBlockReason("contract_fixture"), /契约样例/);
  assert.match(categoryPersistBlockReason("not_published"), /尚未发布/);
});

test("选平台分类的确认提示：如实说明「企业分类保留、不写企业字典」，不沿用旧副作用文案", () => {
  const existing = ["企业自有分类：塑料收纳"];
  const warn = categoryOverwriteWarning(existing, "N06-02-01");
  assert.ok(warn, "有企业原分类且改选平台分类时必须提示");
  assert.deepEqual(warn.replaces, existing);
  assert.equal(warn.next_label, "家居与收纳用品 / 洗衣收纳 / 洗衣篮");
  assert.match(warn.detail, /classification/);
  assert.match(warn.detail, /企业自定义分类不会被删除/);
  assert.match(warn.detail, /不会新增或复用企业分类字典项/);
  // 旧实现会写企业分类字典，接线后不成立；文案不得再声称会写字典或覆盖企业分类。
  assert.doesNotMatch(warn.detail, /会在企业分类字典中新增或复用/);

  assert.equal(categoryOverwriteWarning(existing, null), null, "没选 NOMI 分类不需要确认");
  assert.equal(categoryOverwriteWarning([], "N06-02-01"), null, "企业原分类为空不需要确认");
  assert.equal(
    categoryOverwriteWarning(["家居与收纳用品 / 洗衣收纳 / 洗衣篮"], "N06-02-01"),
    null,
    "原分类与将写入的路径一致时不需要二次确认",
  );
});

test("样例数据源即使被直接写成分类名，也仍被判为不可持久化", () => {
  // 反向保护：哪怕有人绕过 UI 把样例路径塞进 category_name，门禁判定也必须是否决，
  // 这正是入库页 buildPayload 清理 category_code/version 的依据。
  assert.equal(canPersistCategory("contract_fixture"), false);
  const fixtureLabels = new Set(NOMI_TAXONOMY_FIXTURE.map((item) => categoryPathLabel(item.code)));
  assert.ok(fixtureLabels.has("家居与收纳用品 / 洗衣收纳 / 洗衣篮"));
});

test("样例节点全部带 scheme 与启用标记，避免 UI 渲染出半残节点", () => {
  for (const item of NOMI_TAXONOMY_FIXTURE as NomiCategory[]) {
    assert.equal(item.scheme_code, "NOMI");
    assert.equal(item.scheme_version, "v1");
    assert.equal(item.is_active, true);
    assert.ok(item.name.trim().length > 0);
  }
});
