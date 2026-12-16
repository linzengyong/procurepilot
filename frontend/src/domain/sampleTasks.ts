import type { PolicyQuestion, SampleTask } from '../types';

export const DEFAULT_SAMPLE_TASK =
  '为新同事采购一台 4000 元以内的手机，优先考虑续航与保修。';

export const SAMPLE_TASKS: SampleTask[] = [
  {
    id: 'budget',
    title: '为新同事采购一台 4000 元以内的手机',
    prompt: DEFAULT_SAMPLE_TASK,
    hint: '标准流程 · 需要主管审批',
  },
  {
    id: 'reconfirm',
    title: '报价变更后的采购处理',
    prompt: '为新同事采购一台 4000 元以内的手机；如果报价变化请重新确认。',
    hint: '重新确认报价 · 仅员工可操作',
  },
  {
    id: 'approval',
    title: '主管拒绝后的采购处理',
    prompt: '为市场部采购一台备用手机并提交主管审批。',
    hint: '拒绝后不自动重跑',
  },
];

export const POLICY_QUESTIONS: PolicyQuestion[] = [
  {
    id: 'budget',
    question: '单笔预算上限是多少？',
    hint: '有依据回答',
  },
  {
    id: 'travel',
    question: '员工出差住宿报销标准是多少？',
    hint: '无依据拒答',
  },
];
