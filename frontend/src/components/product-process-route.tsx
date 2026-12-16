"use client";

import { Alert, Button, Input, Space, Typography } from "antd";

import { moveProcessStep, validateProcessSteps, type ProcessStep } from "@/lib/product-taxonomy";

interface ProductProcessRouteProps {
  steps: ProcessStep[];
  onChange: (steps: ProcessStep[]) => void;
  disabled?: boolean;
  /** 后端工艺路线保存接口未就绪时为 true：只做本地草稿。 */
  pendingBackend?: boolean;
}

/**
 * 产品实际工艺路线：企业自由填写工序名，逐项增删、排序、说明可选。
 * 不强制从 gnb_process_category 工艺字典选择；工序路线也不等于工厂工艺能力。
 */
export function ProductProcessRoute({ steps, onChange, disabled, pendingBackend = true }: ProductProcessRouteProps) {
  const errors = validateProcessSteps(steps);

  function update(index: number, patch: Partial<ProcessStep>) {
    onChange(steps.map((step, i) => (i === index ? { ...step, ...patch } : step)));
  }

  return (
    <div className="product-process-route">
      {pendingBackend && (
        <Alert className="process-route-unsupported" type="warning" showIcon
          message="暂不支持：工艺路线无法保存"
          description="PR #19 / #21 / #22 三个 HEAD 都没有工序字段或端点（product 结构里没有 process_steps）。本区块仅作展示与草稿整理，不会提交，也不会显示保存成功。" />
      )}
      <div className="panel-toolbar">
        <Typography.Text strong>工序顺序（按当前排列保存 step_order）</Typography.Text>
        <Button size="small" disabled={disabled} onClick={() => onChange([...steps, { process_name: "", process_description: "" }])}>
          添加工序
        </Button>
      </div>
      {steps.map((step, index) => (
        <div className="process-step-row" key={`process-step-${index}`}>
          <div className="process-step-order">{index + 1}</div>
          <div className="process-step-fields">
            <Input value={step.process_name} disabled={disabled} maxLength={120}
              aria-label={`第 ${index + 1} 道工序名称`}
              placeholder="工序名称（企业填写，如：裁剪、缝制、质检）"
              onChange={(event) => update(index, { process_name: event.target.value })} />
            <Input value={step.process_description || ""} disabled={disabled} maxLength={300}
              aria-label={`第 ${index + 1} 道工序说明`}
              placeholder="工序说明（可选）"
              onChange={(event) => update(index, { process_description: event.target.value })} />
          </div>
          <Space size={2} wrap>
            <Button size="small" disabled={disabled || index === 0} aria-label={`上移第 ${index + 1} 道工序`}
              onClick={() => onChange(moveProcessStep(steps, index, index - 1))}>上移</Button>
            <Button size="small" disabled={disabled || index === steps.length - 1} aria-label={`下移第 ${index + 1} 道工序`}
              onClick={() => onChange(moveProcessStep(steps, index, index + 1))}>下移</Button>
            <Button size="small" danger type="link" disabled={disabled} aria-label={`删除第 ${index + 1} 道工序`}
              onClick={() => onChange(steps.filter((_, i) => i !== index))}>删除</Button>
          </Space>
        </div>
      ))}
      {!steps.length && <Typography.Text type="secondary">尚未添加工序。工序由企业逐项填写，不需要从固定字典选择。</Typography.Text>}
      {errors.length > 0 && steps.length > 0 && (
        <ul className="process-step-errors">
          {errors.map((item) => <li key={item}><Typography.Text type="warning">{item}</Typography.Text></li>)}
        </ul>
      )}
    </div>
  );
}
