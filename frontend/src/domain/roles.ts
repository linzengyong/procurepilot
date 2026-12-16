import type { ApprovalStatus, DemoRole } from '../types';

export const DEMO_ROLES: DemoRole[] = ['employee', 'manager', 'finance'];

export const ROLE_LABELS: Record<DemoRole, string> = {
  employee: '员工',
  manager: '主管',
  finance: '财务',
};

export const ROLE_CAPABILITY_HINT =
  '员工：发起采购与重新确认 · 主管：审批 · 财务：只读';

export const ROLE_SUMMARY: Record<DemoRole, string> = {
  employee: '员工：发起采购与重新确认',
  manager: '主管：审批采购订单',
  finance: '财务：只读查看，不参与审批',
};

export function canCreateRun(role: DemoRole): boolean {
  return role === 'employee';
}

export function canApprove(role: DemoRole, status: ApprovalStatus): boolean {
  return role === 'manager' && status === 'pending';
}

export function canReject(role: DemoRole, status: ApprovalStatus): boolean {
  return role === 'manager' && status === 'pending';
}

export function canReconfirm(role: DemoRole, status: ApprovalStatus): boolean {
  return role === 'employee' && status === 'stale';
}

export function canResume(role: DemoRole, taskState: string): boolean {
  return role === 'employee' && taskState === 'paused_budget';
}

export function createRunHint(role: DemoRole): string | null {
  if (canCreateRun(role)) {
    return null;
  }
  return `当前角色为“${ROLE_LABELS[role]}”，切换为“员工”后发起采购`;
}

export function approvalDisabledHint(role: DemoRole, status: ApprovalStatus): string | null {
  if (status !== 'pending' || canApprove(role, status)) {
    return null;
  }
  if (role === 'employee') {
    return '切换为“主管”后审批';
  }
  if (role === 'finance') {
    return '审批由主管完成（财务只读）';
  }
  return null;
}

export function reconfirmHint(role: DemoRole, status: ApprovalStatus): string | null {
  if (status !== 'stale' || canReconfirm(role, status)) {
    return null;
  }
  return '仅“员工”可重新确认报价';
}

export function resumeHint(role: DemoRole, taskState: string): string | null {
  if (taskState !== 'paused_budget' || canResume(role, taskState)) {
    return null;
  }
  return '仅“员工”可继续执行';
}
