"use client";

import { Alert, Input, Select, Space, Typography } from "antd";

import type { AttributeTemplate, ProductAttributeDefinition } from "@/lib/product-taxonomy";

interface ProductAttributeTemplateProps {
  template: AttributeTemplate | null;
  values: Record<string, string>;
  onChange: (attributeCode: string, value: string) => void;
  disabled?: boolean;
  /** 后端属性模板保存接口未就绪时为 true：字段可编辑但明确标注不会提交。 */
  pendingBackend?: boolean;
  categoryLabel?: string;
}

function rangeParts(raw: string): [string, string] {
  const [min = "", max = ""] = (raw || "").split("~");
  return [min, max];
}

function AttributeField({
  definition,
  value,
  onChange,
  disabled,
  inputId,
}: {
  definition: ProductAttributeDefinition;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  inputId: string;
}) {
  if (definition.data_type === "boolean") {
    return (
      <label className="inline-checkbox">
        <input id={inputId} type="checkbox" checked={value === "true"} disabled={disabled}
          onChange={(event) => onChange(event.target.checked ? "true" : "false")} />
        <span>是</span>
      </label>
    );
  }
  if (definition.data_type === "single_select") {
    return (
      <Select id={inputId} style={{ width: "100%" }} value={value || undefined} allowClear disabled={disabled}
        placeholder="请选择" options={definition.options || []}
        onChange={(next: string | undefined) => onChange(next || "")} />
    );
  }
  if (definition.data_type === "multi_select") {
    return (
      <Select id={inputId} mode="multiple" style={{ width: "100%" }} value={value ? value.split(",").filter(Boolean) : []}
        allowClear disabled={disabled} placeholder="可多选" options={definition.options || []}
        onChange={(next: string[]) => onChange(next.join(","))} />
    );
  }
  if (definition.data_type === "range") {
    const [min, max] = rangeParts(value);
    return (
      <Space.Compact style={{ width: "100%" }}>
        <Input id={inputId} type="number" value={min} disabled={disabled} placeholder="下限"
          onChange={(event) => onChange(`${event.target.value}~${max}`)} />
        <Input type="number" value={max} disabled={disabled} placeholder="上限"
          aria-label={`${definition.label}上限`}
          onChange={(event) => onChange(`${min}~${event.target.value}`)} />
      </Space.Compact>
    );
  }
  if (definition.data_type === "decimal" || definition.data_type === "integer" || definition.data_type === "measurement") {
    return (
      <Space.Compact style={{ width: "100%" }}>
        <Input id={inputId} type="number" value={value} disabled={disabled}
          step={definition.data_type === "integer" ? 1 : "any"}
          onChange={(event) => onChange(event.target.value)} />
        {definition.unit && <Input style={{ width: 90 }} value={definition.unit} disabled aria-label={`${definition.label}单位`} />}
      </Space.Compact>
    );
  }
  return (
    <Input id={inputId} value={value} disabled={disabled} maxLength={240}
      placeholder={definition.description || "企业原始填写"} onChange={(event) => onChange(event.target.value)} />
  );
}

/**
 * 按分类渲染属性模板字段。
 * 模板来自契约样例或平台接口；后端保存接口未就绪时只做本地草稿，不伪造保存成功。
 */
export function ProductAttributeTemplate({
  template,
  values,
  onChange,
  disabled,
  pendingBackend = true,
  categoryLabel,
}: ProductAttributeTemplateProps) {
  if (!template) {
    return (
      <Alert type="info" showIcon
        message="该分类尚未配置属性模板"
        description="NOMI 尚未为主分类发布属性模板；不会自动生成字段，也不会把材料/工序混进分类层级。" />
    );
  }
  return (
    <div className="product-attribute-template">
      {pendingBackend && (
        <Alert type="warning" showIcon
          message="属性模板保存接口尚未就绪"
          description="本区块为本地草稿预览，不会写入服务端；接口（PUT /workbench/products/{id}/attributes）就绪前请勿据此认为属性已保存。" />
      )}
      {template.inherited && (
        <Typography.Paragraph className="page-note">
          当前分类未单独配置模板，以下字段继承自上级分类（占位示例，最终以平台配置为准）。
        </Typography.Paragraph>
      )}
      <div className="attr-grid">
        {template.items.map((definition) => (
          <div className="invite-field" key={definition.attribute_code}>
            <label htmlFor={`attr-${template.category_code}-${definition.attribute_code}`}>
              <Typography.Text>
                {definition.label}
                {definition.required ? <Typography.Text type="danger"> *</Typography.Text> : null}
                {definition.unit ? <Typography.Text type="secondary">（{definition.unit}）</Typography.Text> : null}
              </Typography.Text>
            </label>
            <AttributeField
              definition={definition}
              value={values[definition.attribute_code] || ""}
              disabled={disabled}
              inputId={`attr-${template.category_code}-${definition.attribute_code}`}
              onChange={(next) => onChange(definition.attribute_code, next)}
            />
            {definition.description && <Typography.Text className="page-note">{definition.description}</Typography.Text>}
          </div>
        ))}
        {!template.items.length && <Typography.Text type="secondary">该分类模板为空。</Typography.Text>}
      </div>
      {categoryLabel && <Typography.Text className="page-note">适用分类：{categoryLabel}</Typography.Text>}
    </div>
  );
}
