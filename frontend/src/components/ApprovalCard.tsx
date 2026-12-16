import { useEffect, useState } from 'react';
import {
  CheckCircleFilled,
  CheckOutlined,
  ClockCircleOutlined,
  CloseCircleFilled,
  CloseOutlined,
  EnvironmentOutlined,
  FileTextOutlined,
  InfoCircleOutlined,
  PlusOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons';
import { Button, Input } from 'antd';
import {
  approvalDisabledHint,
  canApprove,
  canReconfirm,
  canReject,
  reconfirmHint,
} from '../domain/roles';
import { cx } from '../lib/cx';
import type {
  ActionKind,
  ApprovalView,
  AuditUiStatus,
  DemoRole,
  PolicyCitation,
} from '../types';
import { PolicyChip } from './PolicyChip';
import styles from './ApprovalCard.module.css';

export interface ApprovalCardProps {
  approval: ApprovalView;
  role: DemoRole;
  citations: PolicyCitation[];
  highlightedCitationId?: string | null;
  auditStatus?: AuditUiStatus;
  auditCount?: number;
  actionBusy?: ActionKind | null;
  onApprove: () => void;
  onReject: (reason: string) => void;
  onReconfirm: () => void;
  onNewPurchase?: () => void;
  onCitationClick?: (citationId: string) => void;
}

function quoteText(approval: ApprovalView): string {
  const version = approval.quoteVersion !== null ? String(approval.quoteVersion) : '—';
  if (approval.status === 'stale' && approval.newQuoteVersion) {
    return `quote_version ${version} → ${approval.newQuoteVersion}`;
  }
  return `quote_version ${version}`;
}

function formatRemaining(seconds: number): string {
  const bounded = Math.max(0, Math.floor(seconds));
  const mm = String(Math.floor(bounded / 60)).padStart(2, '0');
  const ss = String(bounded % 60).padStart(2, '0');
  return `${mm}:${ss}`;
}

function useCountdown(approval: ApprovalView): { expired: boolean; label: string } {
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    if (approval.status !== 'pending') {
      return;
    }
    setNowMs(Date.now());
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [approval.status, approval.approvalId, approval.expiresAt]);
  if (approval.status !== 'pending') {
    return { expired: false, label: '' };
  }
  if (!approval.expiresAt) {
    return { expired: false, label: '有效期未提供' };
  }
  const remaining = approval.expiresAt - nowMs / 1000;
  if (remaining <= 0) {
    return { expired: true, label: '已过期，默认拒绝' };
  }
  return { expired: false, label: `剩余 ${formatRemaining(remaining)}` };
}

function ApprovalSummary({ approval }: { approval: ApprovalView }) {
  return (
    <div className={styles.summaryStrip} data-testid="approval-summary">
      <div className={styles.summaryInfo}>
        <div className={styles.itemName}>{approval.productName}</div>
        <div className={styles.itemMeta}>
          SKU <span className="mono">{approval.sku}</span> · 数量{' '}
          {approval.qty !== null ? approval.qty : '—'} · {approval.merchantName}
          {approval.merchantId && approval.merchantId !== approval.merchantName
            ? `（${approval.merchantId}）`
            : ''}
        </div>
      </div>
      <div className={styles.summaryAmount}>
        <div className={`${styles.amount} mono`}>¥{approval.expectedTotal}</div>
        <div className={styles.amountMeta}>
          {approval.currency} · <span className="mono">{quoteText(approval)}</span>
        </div>
      </div>
    </div>
  );
}

function ApprovalCitations({
  approval,
  citations,
  highlightedCitationId,
  onCitationClick,
}: {
  approval: ApprovalView;
  citations: PolicyCitation[];
  highlightedCitationId?: string | null;
  onCitationClick?: (citationId: string) => void;
}) {
  const relevant = approval.citationIds
    .map((id) => citations.find((item) => item.id === id))
    .filter((item): item is PolicyCitation => Boolean(item));
  if (relevant.length === 0) {
    return null;
  }
  return (
    <div className={styles.citationRow}>
      <span className={styles.citationLabel}>审批依据</span>
      <div className={styles.chips}>
        {relevant.map((citation) => (
          <PolicyChip
            key={citation.id}
            citation={citation}
            active={highlightedCitationId === citation.id}
            onClick={onCitationClick}
          />
        ))}
      </div>
    </div>
  );
}

function auditSummary(
  auditStatus: AuditUiStatus | undefined,
  auditCount?: number,
): { pill: string; pillClass: string; badge: string; text: string; ok: boolean } {
  if (auditStatus === 'valid') {
    return {
      pill: '审计校验通过',
      pillClass: styles.pillSuccess ?? '',
      badge: '审计校验通过',
      text: `后端 /api/audit/verify 校验通过${
        typeof auditCount === 'number' ? ` · 审计链共 ${auditCount} 条记录` : ''
      } · 仅创建 1 笔订单`,
      ok: true,
    };
  }
  if (auditStatus === 'invalid') {
    return {
      pill: '审计校验未通过',
      pillClass: styles.pillDanger ?? '',
      badge: '审计校验未通过',
      text: '后端 /api/audit/verify 返回审计链异常，请勿据此确认结果',
      ok: false,
    };
  }
  if (auditStatus === 'unavailable') {
    return {
      pill: '审计待校验',
      pillClass: styles.pillAmber ?? '',
      badge: '审计待校验',
      text: '暂未取得后端审计校验结果，请稍后重试或刷新',
      ok: false,
    };
  }
  return {
    pill: '审计待校验',
    pillClass: styles.pillAmber ?? '',
    badge: '审计待校验',
    text: '正在等待后端 /api/audit/verify 校验结果',
    ok: false,
  };
}

export function ApprovalCard({
  approval,
  role,
  citations,
  highlightedCitationId = null,
  auditStatus,
  auditCount,
  actionBusy = null,
  onApprove,
  onReject,
  onReconfirm,
  onNewPurchase,
  onCitationClick,
}: ApprovalCardProps) {
  const [rejectOpen, setRejectOpen] = useState(false);
  const [reason, setReason] = useState('');
  const countdown = useCountdown(approval);
  const busy = actionBusy !== null;

  useEffect(() => {
    setRejectOpen(false);
    setReason('');
  }, [approval.approvalId, approval.status, approval.quoteVersion, role]);

  if (approval.status === 'approved') {
    const audit = auditSummary(auditStatus, auditCount);
    return (
      <section
        className={cx(styles.card, styles.approved)}
        data-testid="result-card"
        data-status="approved"
        aria-label="审批结果卡"
      >
        <header className={cx(styles.header, styles.headerApproved)}>
          <div className={styles.headerMain}>
            <span className={cx(styles.iconTile, styles.iconTileSuccess)} aria-hidden="true">
              <CheckCircleFilled />
            </span>
            <div className={styles.headerText}>
              <div className={styles.kicker}>审批通过 · 执行结果</div>
              <h2 className={styles.title}>订单已创建 · 等待人工付款</h2>
            </div>
          </div>
          <span className={cx(styles.statusPill, audit.pillClass)}>{audit.pill}</span>
        </header>

        <div className={styles.body}>
          <div className={styles.orderHero}>
            <div className={styles.orderCell}>
              <span className={styles.metaLabel}>订单号</span>
              <span className={`${styles.orderId} mono`}>{approval.orderId ?? '—'}</span>
              <span className={styles.orderSub}>
                {approval.productName} · SKU <span className="mono">{approval.sku}</span> · 数量{' '}
                {approval.qty !== null ? approval.qty : '—'}
              </span>
            </div>
            <div className={styles.orderAmountCell}>
              <span className={styles.metaLabel}>订单金额</span>
              <span className={`${styles.orderAmount} mono`}>¥{approval.expectedTotal}</span>
              <span className={styles.orderSub}>
                {approval.currency} · <span className="mono">{quoteText(approval)}</span>
              </span>
            </div>
          </div>

          <div className={styles.noPaymentBox} data-testid="no-payment-notice">
            <div className={styles.noPaymentTitle}>
              <InfoCircleOutlined aria-hidden="true" />
              ProcurePilot 不执行支付
            </div>
            <p className={styles.noPaymentText}>
              订单已交接为待付款（awaiting_payment），请由员工或财务人工完成付款。
            </p>
          </div>

          <div className={styles.metaGrid}>
            <div className={styles.metaCell}>
              <span className={styles.metaLabel}>商户</span>
              <span className={styles.metaValue}>
                {approval.merchantName}
                {approval.merchantId && approval.merchantId !== approval.merchantName
                  ? `（${approval.merchantId}）`
                  : ''}
              </span>
            </div>
            <div className={styles.metaCell}>
              <span className={styles.metaLabel}>审批人（会话）</span>
              <span className={cx(styles.metaValue, 'mono')}>
                {approval.approvedBy ?? '—'}
              </span>
            </div>
            <div className={styles.metaCell}>
              <span className={styles.metaLabel}>审批时间</span>
              <span className={cx(styles.metaValue, 'mono')}>
                {approval.decidedAtLabel ?? '—'}
              </span>
            </div>
            <div className={styles.metaCell}>
              <span className={styles.metaLabel}>请求人</span>
              <span className={cx(styles.metaValue, 'mono')}>{approval.requestedBy || '—'}</span>
            </div>
          </div>

          <div className={styles.auditLine} data-testid="audit-result-line" data-audit-valid={audit.ok ? 'true' : 'false'}>
            <span className={styles.auditBadge}>
              {audit.ok ? <CheckCircleFilled aria-hidden="true" /> : <InfoCircleOutlined aria-hidden="true" />}{' '}
              {audit.badge}
            </span>
            <span className={styles.auditText}>{audit.text}</span>
          </div>
        </div>
      </section>
    );
  }

  if (approval.status === 'rejected') {
    return (
      <section
        className={cx(styles.card, styles.rejected)}
        data-testid="approval-card"
        data-status="rejected"
        aria-label="审批卡"
      >
        <header className={cx(styles.header, styles.headerRejected)}>
          <div className={styles.headerMain}>
            <span className={cx(styles.iconTile, styles.iconTileDanger)} aria-hidden="true">
              <CloseCircleFilled />
            </span>
            <div className={styles.headerText}>
              <div className={styles.kicker}>审批结果</div>
              <h2 className={styles.title}>已拒绝，未创建订单</h2>
            </div>
          </div>
          <span className={cx(styles.statusPill, styles.pillDanger)}>已拒绝</span>
        </header>

        <div className={styles.body}>
          <ApprovalSummary approval={approval} />
          <div className={styles.reasonBox}>
            <span className={styles.metaLabel}>拒绝理由</span>
            <p className={styles.reasonText}>
              {approval.reason?.trim() ? approval.reason : '未填写拒绝理由'}
            </p>
            <div className={styles.reasonMeta}>
              <span>
                拒绝人：<span className="mono">{approval.approvedBy ?? '—'}</span>
              </span>
              {approval.decidedAtLabel && (
                <span>
                  {' '}
                  · 决定时间：<span className="mono">{approval.decidedAtLabel}</span>
                </span>
              )}
            </div>
          </div>
          <div className={styles.stopNote}>
            <InfoCircleOutlined aria-hidden="true" />
            <span>
              拒绝后不会自动重跑；未创建订单。如需继续采购，请显式点击“新建采购”重新发起。
            </span>
          </div>
          {onNewPurchase && (
            <div className={styles.actions}>
              <Button icon={<PlusOutlined />} onClick={onNewPurchase} data-testid="new-purchase-from-result">
                新建采购
              </Button>
            </div>
          )}
        </div>
      </section>
    );
  }

  if (approval.status === 'expired') {
    return (
      <section
        className={cx(styles.card, styles.expired)}
        data-testid="approval-card"
        data-status="expired"
        aria-label="审批卡"
      >
        <header className={cx(styles.header, styles.headerExpired)}>
          <div className={styles.headerMain}>
            <span className={cx(styles.iconTile, styles.iconTileAmber)} aria-hidden="true">
              <ClockCircleOutlined />
            </span>
            <div className={styles.headerText}>
              <div className={styles.kicker}>审批结果</div>
              <h2 className={styles.title}>审批已过期，默认拒绝</h2>
            </div>
          </div>
          <span className={cx(styles.statusPill, styles.pillAmber)}>已过期</span>
        </header>

        <div className={styles.body}>
          <ApprovalSummary approval={approval} />
          <div className={styles.expiryBox}>
            <div className={styles.expiryRow}>
              <span className={styles.metaLabel}>有效期至</span>
              <span className={cx(styles.metaValue, 'mono')}>{approval.expiresAtLabel}</span>
            </div>
            <div className={styles.expiryRow}>
              <span className={styles.metaLabel}>当前状态</span>
              <span className={styles.expiryExpired}>审批已过期 · 默认拒绝</span>
            </div>
          </div>
          <div className={styles.stopNote}>
            <InfoCircleOutlined aria-hidden="true" />
            <span>
              审批超时后系统按策略默认拒绝（approval_expired），未创建订单。如需继续采购，请重新发起审批。
            </span>
          </div>
          {onNewPurchase && (
            <div className={styles.actions}>
              <Button icon={<PlusOutlined />} onClick={onNewPurchase} data-testid="new-purchase-from-result">
                新建采购
              </Button>
            </div>
          )}
        </div>
      </section>
    );
  }

  if (approval.status === 'stale') {
    return (
      <section
        className={cx(styles.card, styles.pendingCard)}
        data-testid="approval-card"
        data-status="stale"
        aria-label="审批卡"
      >
        <header className={cx(styles.header, styles.headerAmber)}>
          <div className={styles.headerMain}>
            <span className={cx(styles.iconTile, styles.iconTileAmber)} aria-hidden="true">
              <ReloadOutlined />
            </span>
            <div className={styles.headerText}>
              <div className={styles.kicker}>审批门 · 报价变更</div>
              <h2 className={styles.title}>报价已变更，需要重新确认</h2>
            </div>
          </div>
          <span className={cx(styles.statusPill, styles.pillAmber)}>待确认</span>
        </header>

        <div className={styles.body}>
          <ApprovalSummary approval={approval} />
          <div className={styles.actionArea}>
            <div className={styles.actionRow}>
              <div className={styles.actions}>
                <Button
                  type="primary"
                  icon={<ReloadOutlined />}
                  disabled={!canReconfirm(role, approval.status) || busy}
                  onClick={onReconfirm}
                  data-testid="reconfirm-button"
                >
                  {actionBusy === 'reconfirm' ? '正在重新确认…' : '重新确认报价'}
                </Button>
              </div>
              {reconfirmHint(role, approval.status) && (
                <p className={styles.roleHint} role="note">
                  <InfoCircleOutlined aria-hidden="true" />
                  {reconfirmHint(role, approval.status)}
                </p>
              )}
            </div>
            <p className={styles.helperText}>
              重新确认后将生成新的待审批卡；旧报价不会用于提交订单。
            </p>
          </div>
          <div className={styles.staleBox}>
            <span className={styles.metaLabel}>变化说明</span>
            <p className={styles.staleText}>
              {approval.staleNote ??
                '商城报价版本已更新，旧审批已失效；需要员工重新确认报价后生成新的审批卡。'}
            </p>
          </div>
          <div className={styles.metaGrid}>
            <div className={styles.metaCell}>
              <span className={styles.metaLabel}>报价版本</span>
              <span className={cx(styles.metaValue, 'mono')}>{quoteText(approval)}</span>
            </div>
            <div className={styles.metaCell}>
              <span className={styles.metaLabel}>请求人</span>
              <span className={cx(styles.metaValue, 'mono')}>{approval.requestedBy || '—'}</span>
            </div>
          </div>
          <ApprovalCitations
            approval={approval}
            citations={citations}
            highlightedCitationId={highlightedCitationId}
            onCitationClick={onCitationClick}
          />
        </div>
      </section>
    );
  }

  const pendingHint = approvalDisabledHint(role, approval.status);
  const approveAllowed = canApprove(role, approval.status);
  const rejectAllowed = canReject(role, approval.status);

  const confirmReject = () => {
    if (!rejectAllowed || busy) {
      return;
    }
    onReject(reason.trim());
  };

  return (
    <section
      className={cx(styles.card, styles.pendingCard)}
      data-testid="approval-card"
      data-status="pending"
      aria-label="审批卡"
    >
      <header className={cx(styles.header, styles.headerAmber)}>
        <div className={styles.headerMain}>
          <span className={cx(styles.iconTile, styles.iconTileAmber)} aria-hidden="true">
            <SafetyCertificateOutlined />
          </span>
          <div className={styles.headerText}>
            <div className={styles.kicker}>需要主管审批</div>
            <h2 className={styles.title}>{approval.actionLabel}</h2>
          </div>
        </div>
        <span className={cx(styles.statusPill, styles.pillAmber)}>
          {countdown.expired ? '已过期' : '待审批'}
        </span>
      </header>

      <div className={styles.body}>
        <ApprovalSummary approval={approval} />

        <div className={styles.actionArea}>
          <div className={styles.actionRow}>
            <div className={styles.actions}>
              <Button
                type="primary"
                icon={<CheckOutlined />}
                disabled={!approveAllowed || busy}
                onClick={onApprove}
                data-testid="approve-button"
              >
                {actionBusy === 'approve' ? '正在批准…' : '批准'}
              </Button>
              <Button
                danger
                icon={<CloseOutlined />}
                disabled={!rejectAllowed || busy}
                onClick={() => setRejectOpen(true)}
                data-testid="reject-button"
              >
                拒绝
              </Button>
            </div>
            {pendingHint && (
              <p className={styles.roleHint} role="note">
                <InfoCircleOutlined aria-hidden="true" />
                {pendingHint}
              </p>
            )}
          </div>
          {rejectOpen && rejectAllowed && (
            <div className={styles.rejectForm} data-testid="reject-form">
              <Input.TextArea
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                placeholder="拒绝理由（可选），例如：当前需求暂缓，暂不采购。"
                aria-label="拒绝理由（可选）"
                autoSize={{ minRows: 2, maxRows: 4 }}
                maxLength={500}
              />
              <div className={styles.rejectFormActions}>
                <Button
                  danger
                  onClick={confirmReject}
                  disabled={busy}
                  data-testid="confirm-reject"
                >
                  {actionBusy === 'reject' ? '正在拒绝…' : '确认拒绝'}
                </Button>
                <Button
                  onClick={() => setRejectOpen(false)}
                  disabled={busy}
                  data-testid="cancel-reject"
                >
                  取消
                </Button>
              </div>
            </div>
          )}
        </div>

        <div className={styles.metaGrid}>
          <div className={styles.metaCell}>
            <span className={styles.metaLabel}>报价版本</span>
            <span className={cx(styles.metaValue, 'mono')}>
              {quoteText(approval)}
              {approval.quoteVersion !== null && (
                <span className={styles.versionBadge}>v{approval.quoteVersion}</span>
              )}
            </span>
          </div>
          <div className={styles.metaCell}>
            <span className={styles.metaLabel}>请求人</span>
            <span className={cx(styles.metaValue, 'mono')}>{approval.requestedBy || '—'}</span>
          </div>
          <div className={styles.metaCell}>
            <span className={styles.metaLabel}>有效期至</span>
            <span className={cx(styles.metaValue, 'mono')}>{approval.expiresAtLabel}</span>
            <span className={styles.metaSub}>{countdown.label}</span>
          </div>
          <div className={styles.metaCell}>
            <span className={styles.metaLabel}>审批人（会话）</span>
            <span className={cx(styles.metaValue, 'mono')}>manager · 主管</span>
          </div>
        </div>

        <div className={styles.redactedGrid}>
          <div className={styles.redactedItem}>
            <span className={styles.metaLabel}>
              <EnvironmentOutlined aria-hidden="true" /> 收货信息（已脱敏）
            </span>
            <span className={styles.redactedValue}>{approval.shippingSummary}</span>
          </div>
          <div className={styles.redactedItem}>
            <span className={styles.metaLabel}>
              <FileTextOutlined aria-hidden="true" /> 发票信息（已脱敏）
            </span>
            <span className={styles.redactedValue}>{approval.invoiceSummary}</span>
          </div>
        </div>

        {(approval.sideEffects.length > 0 || approval.sideEffectNote) && (
          <div className={styles.sideEffectBox}>
            <div className={styles.sideEffectHeader}>
              <span className={styles.metaLabel}>副作用</span>
              <span className={styles.effectPills}>
                {approval.sideEffects.map((effect) => (
                  <span key={effect} className={styles.effectPill}>
                    {effect}
                  </span>
                ))}
              </span>
            </div>
            {approval.sideEffectNote && (
              <p className={styles.sideEffectNote}>{approval.sideEffectNote}</p>
            )}
          </div>
        )}

        {approval.expectedResult && (
          <div className={styles.expectedBox}>
            <span className={styles.metaLabel}>预期结果</span>
            <p className={styles.expectedText}>{approval.expectedResult}</p>
          </div>
        )}

        <ApprovalCitations
          approval={approval}
          citations={citations}
          highlightedCitationId={highlightedCitationId}
          onCitationClick={onCitationClick}
        />
      </div>
    </section>
  );
}
