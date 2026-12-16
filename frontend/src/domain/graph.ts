import type {
  GraphNodeId,
  GraphNodeMeta,
  GraphTimelineStep,
  NodeStatus,
  ResolvedGraphNode,
} from '../types';

export const GRAPH_MAIN_ORDER: GraphNodeId[] = [
  'observe',
  'plan',
  'validate',
  'act',
  'verify',
  'finish',
  'approval_gate',
];

export const GRAPH_NODE_ORDER: GraphNodeId[] = [...GRAPH_MAIN_ORDER, 'recover'];

export const GRAPH_NODE_META: Record<GraphNodeId, GraphNodeMeta> = {
  observe: {
    id: 'observe',
    name: 'Observe',
    label: '观察',
    description: '只读观察白名单商城中的商品、价格、库存与保修；页面内容按不可信数据处理。',
  },
  plan: {
    id: 'plan',
    name: 'Plan',
    label: '规划',
    description: '结合任务与 active v1 政策引用生成采购计划，并记录安全模型调用元数据。',
  },
  validate: {
    id: 'validate',
    name: 'Validate',
    label: '校验',
    description: '确定性 PolicyEngine 校验预算、品牌白名单、保修、数量与商户边界。',
  },
  act: {
    id: 'act',
    name: 'Act',
    label: '执行',
    description: '创建商城草稿并准备一次性审批绑定；不可逆提交必须经过审批门。',
  },
  verify: {
    id: 'verify',
    name: 'Verify',
    label: '验证',
    description: '只读复检草稿或订单（金额、报价版本、payload 绑定）；异常时走 Recover 旁路。',
  },
  finish: {
    id: 'finish',
    name: 'Finish',
    label: '收尾',
    description: '汇总推荐卡、审批卡与结果摘要；审批通过后交接为 awaiting_payment。',
  },
  approval_gate: {
    id: 'approval_gate',
    name: 'Approval Gate',
    label: '审批门',
    description: 'LangGraph interrupt() 挂起等待主管审批；未获得有效审批不会创建订单，超时默认拒绝。',
  },
  recover: {
    id: 'recover',
    name: 'Recover',
    label: '恢复',
    description: '旁路恢复：模型或验证失败时记录安全错误并按策略回到规划；不绕过审批门。',
  },
};

export const NODE_STATUS_LABELS: Record<NodeStatus, string> = {
  pending: '待执行',
  running: '执行中',
  done: '已完成',
  policy_rejected: '政策拒绝',
  awaiting_approval: '待审批',
  failed: '失败',
  stale: '待确认',
  rejected: '已拒绝',
  expired: '已过期',
};

export function formatDuration(ms: number | null): string {
  if (ms === null) {
    return '—';
  }
  if (ms < 1000) {
    return `${ms} ms`;
  }
  return `${(ms / 1000).toFixed(2)} s`;
}

export function resolveGraphNodes(
  timeline: GraphTimelineStep[],
  stepIndex: number,
  extraNodeStatuses?: Partial<Record<GraphNodeId, NodeStatus>>,
): ResolvedGraphNode[] {
  const bounded = Math.max(0, Math.min(stepIndex, timeline.length));
  return GRAPH_NODE_ORDER.map((nodeId) => {
    const meta = GRAPH_NODE_META[nodeId];
    const step = timeline.find((item) => item.nodeId === nodeId);
    const stepPosition = timeline.findIndex((item) => item.nodeId === nodeId);
    if (!step || stepPosition === -1 || stepPosition >= bounded) {
      return {
        ...meta,
        status: extraNodeStatuses?.[nodeId] ?? 'pending',
        durationMs: null,
        toolCall: '未调用',
        summary: meta.description,
      };
    }
    const isLatest = stepPosition === bounded - 1;
    return {
      ...meta,
      status: isLatest ? step.status : 'done',
      durationMs: step.durationMs,
      toolCall: step.toolCall,
      summary: step.summary,
    };
  });
}

export function activeTimelineNodeIds(timeline: GraphTimelineStep[], stepIndex: number): GraphNodeId[] {
  const bounded = Math.max(0, Math.min(stepIndex, timeline.length));
  return timeline.slice(0, bounded).map((step) => step.nodeId);
}
