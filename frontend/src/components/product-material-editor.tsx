"use client";

import { Alert, Button, Input, Select, Space, Tag, Typography } from "antd";

export interface MaterialDraft {
  material_name: string;
  material_role: "main" | "auxiliary";
  note?: string;
}

interface ProductMaterialEditorProps {
  legacyMaterial?: string | null;
  materials: MaterialDraft[];
  onChange: (materials: MaterialDraft[]) => void;
  disabled?: boolean;
  pendingBackend?: boolean;
}

/**
 * 产品材料：兼容旧的单一 `product.material` 文本，同时提供主材/辅材多项录入。
 * 后端 materials[] 未就绪时不提交、不伪造保存；材料不是分类层级。
 */
export function ProductMaterialEditor({ legacyMaterial, materials, onChange, disabled, pendingBackend = true }: ProductMaterialEditorProps) {
  function update(index: number, patch: Partial<MaterialDraft>) {
    onChange(materials.map((item, i) => (i === index ? { ...item, ...patch } : item)));
  }

  return (
    <div className="product-material-editor">
      {pendingBackend && (
        <Alert type="warning" showIcon
          message="材料明细接口尚未就绪"
          description="当前仅能保存旧的单一 material 文本字段；本区块的主材/辅材为本地草稿，不会提交，也不会覆盖旧字段。" />
      )}
      <div className="panel-toolbar">
        <Typography.Text strong>材料明细（主材 / 辅材）</Typography.Text>
        <Button size="small" disabled={disabled}
          onClick={() => onChange([...materials, { material_name: "", material_role: materials.length ? "auxiliary" : "main", note: "" }])}>
          添加材料
        </Button>
      </div>
      <div className="invite-field">
        <Typography.Text>历史材料字段（只读兼容展示）</Typography.Text>
        <Space wrap>
          {legacyMaterial ? <Tag color="default">{legacyMaterial}</Tag> : <Typography.Text type="secondary">未填写</Typography.Text>}
          <Typography.Text className="page-note">旧字段保留原样，不因明细拆分而被清空。</Typography.Text>
        </Space>
      </div>
      {materials.map((item, index) => (
        <div className="material-row" key={`material-${index}`}>
          <Input value={item.material_name} disabled={disabled} maxLength={160}
            aria-label={`材料 ${index + 1} 名称`} placeholder="材料名称/牌号（企业原始写法）"
            onChange={(event) => update(index, { material_name: event.target.value })} />
          <Select value={item.material_role} disabled={disabled} aria-label={`材料 ${index + 1} 角色`}
            options={[{ value: "main", label: "主材" }, { value: "auxiliary", label: "辅材" }]}
            onChange={(value: MaterialDraft["material_role"]) => update(index, { material_role: value })} />
          <Input value={item.note || ""} disabled={disabled} maxLength={200}
            aria-label={`材料 ${index + 1} 备注`} placeholder="备注（可选，如比例/表面处理）"
            onChange={(event) => update(index, { note: event.target.value })} />
          <Button danger type="link" size="small" disabled={disabled} aria-label={`删除材料 ${index + 1}`}
            onClick={() => onChange(materials.filter((_, i) => i !== index))}>删除</Button>
        </div>
      ))}
      {!materials.length && <Typography.Text type="secondary">尚未添加材料明细；旧材料字段仍会按原值展示。</Typography.Text>}
    </div>
  );
}
