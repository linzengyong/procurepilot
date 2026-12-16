import {
  ApartmentOutlined,
  CheckCircleFilled,
  ClockCircleOutlined,
  CloseCircleFilled,
  InfoCircleOutlined,
  LoadingOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  SafetyCertificateOutlined,
  UserSwitchOutlined,
} from '@ant-design/icons';
import { Bubble, Sender } from '@ant-design/x';
import { Button } from 'antd';
import {
  canCreateRun,
  canResume,
  createRunHint,
  resumeHint,
} from '../domain/roles';
import { DEFAULT_SAMPLE_TASK } from '../domain/sampleTasks';
import {
  buildProgressItems,
  failedRunMessage,
  runStateLabel,
} from '../domain/runView';
import { cx } from '../lib/cx';
import type {
  ActionKind,
  AgentProgressItem,
  ApprovalView,
  AuditUiStatus,
  DemoRole,
  PolicyCitation,
  ProductView,
  RunErrorInfo,
  RunSnapshot,
  RunStreamStatus,
  StepRecord,
} from '../types';
import { ApprovalCard } from './ApprovalCard';
import { RecommendationCard } from './RecommendationCard';
import { BrandMark } from './TopBar';
import styles from './Workbench.module.css';

function progressIcon(tone: AgentProgressItem['tone']) {
  switch (tone) {
    case 'done':
    case 'success':
      return <CheckCircleFilled />;
    case 'active':
      return <LoadingOutlined />;
    case 'danger':
      return <CloseCircleFilled />;
    default:
      return <ClockCircleOutlined />;
  }
}

function EmptyState({
  role,
  creating,
  onUseExample,
}: {
  role: DemoRole;
  creating: boolean;
  onUseExample: () => void;
}) {
  const allowed = canCreateRun(role);
  const hint = createRunHint(role);
  return (
    <section className={styles.empty} data-testid="empty-state">
      <div className={styles.emptyInner}>
        <div className={styles.emptyEyebrow}>
          <span className={styles.eyebrowDot} aria-hidden="true" />
          受控采购 Agent · 政策 v1
        </div>
        <h1 className={styles.emptyTitle}>受控的企业采购 Agent</h1>
        <p className={styles.emptyLead}>
          在政策约束下比价、校验、申请审批并创建待付款订单。每一步都可见、可追溯，审批前不会产生任何订单。
        </p>
        <div className={styles.emptyActions}>
          <Button
            type="primary"
            size="large"
            icon={<PlayCircleOutlined />}
            onClick={onUseExample}
            disabled={!allowed || creating}
            data-testid="use-example-task"
          >
            {creating ? '正在创建采购运行…' : '使用示例任务'}
          </Button>
          <span className={styles.emptyHint}>
            或点击左侧示例任务，将提示词填入输入框
          </span>
        </div>
        {hint && (
          <p className={styles.emptyRoleHint} role="note" data-testid="empty-role-hint">
            <InfoCircleOutlined aria-hidden="true" />
            {hint}
          </p>
        )}

        <div className={styles.exampleCard} data-testid="example-task-card">
          <div className={styles.exampleLabel}>默认示例任务</div>
          <p className={styles.exampleText}>{DEFAULT_SAMPLE_TASK}</p>
          <div className={styles.exampleMeta}>
            预算 ≤ ¥4,000.00 · 数量 1 · 品牌白名单 · 保修 ≥ 12 个月 · 需主管审批
          </div>
        </div>

        <div className={styles.emptyCapabilities}>
          <span className={styles.capability}>
            <SafetyCertificateOutlined aria-hidden="true" />
            确定性政策校验
          </span>
          <span className={styles.capability}>
            <UserSwitchOutlined aria-hidden="true" />
            主管审批门
          </span>
          <span className={styles.capability}>
            <ApartmentOutlined aria-hidden="true" />
            只读运行图与引用
          </span>
        </div>
      </div>
    </section>
  );
}

interface ComposerProps {
  role: DemoRole;
  value: string;
  creating: boolean;
  onChange: (value: string) => void;
  onSend: (value: string) => void;
}

function Composer({ role, value, creating, onChange, onSend }: ComposerProps) {
  const disabled = !canCreateRun(role) || creating;
  const roleHint = createRunHint(role);
  return (
    <div className={styles.composerDock} data-testid="composer">
      <div className={styles.composerInner}>
        {roleHint && (
          <div className={styles.composerRoleHint} role="note" data-testid="composer-role-hint">
            <InfoCircleOutlined aria-hidden="true" />
            {roleHint}
          </div>
        )}
        <div className={styles.senderWrap}>
          <Sender
            value={value}
            onChange={(next) => onChange(next)}
            onSubmit={(message) => {
              if (!disabled) {
                onSend(typeof message === 'string' ? message : value);
              }
            }}
            placeholder="描述采购需求，例如：为新同事采购一台 4000 元以内的手机…"
            disabled={disabled}
            autoSize={{ minRows: 1, maxRows: 4 }}
            className={styles.sender}
          />
        </div>
        <div className={styles.composerMeta}>
          <span>演示环境 · 不执行支付</span>
          <span className={styles.composerMetaRight}>
            {creating
              ? '正在创建采购运行…'
              : disabled
                ? '当前角色只读，无法发送'
                : 'Enter 发送 · Shift + Enter 换行'}
          </span>
        </div>
      </div>
    </div>
  );
}

function BudgetPausedCard({
  role,
  run,
  busy,
  onResume,
}: {
  role: DemoRole;
  run: RunSnapshot | null;
  busy: ActionKind | null;
  onResume: () => void;
}) {
  const taskState = run?.task_state ?? 'paused_budget';
  const hint = resumeHint(role, taskState);
  const allowed = canResume(role, taskState);
  const submitting = busy === 'resume';
  return (
    <section
      className={cx(styles.stateCard, styles.budgetCard)}
      data-testid="budget-paused-card"
      data-status="paused_budget"
      aria-label="预算暂停卡"
    >
      <header className={styles.stateCardHeader}>
        <div className={styles.stateCardTitleRow}>
          <span className={cx(styles.stateCardIcon, styles.stateCardIconAmber)} aria-hidden="true">
            <ClockCircleOutlined />
          </span>
          <div>
            <div className={styles.stateCardKicker}>安全暂停</div>
            <h2 className={styles.stateCardTitle}>预算窗口已用尽，已暂停</h2>
          </div>
        </div>
        <span className={cx(styles.statePill, styles.statePillAmber)}>已暂停</span>
      </header>
      <div className={styles.stateCardBody}>
        <p className={styles.stateCardText}>
          运行在安全点暂停，未创建任何订单。继续执行将开启新的预算窗口并重新观察商城。
        </p>
        <div className={styles.stateMetaGrid}>
          <div className={styles.stateMetaCell}>
            <span className={styles.stateMetaLabel}>停止原因</span>
            <span className={cx(styles.stateMetaValue, 'mono')}>
              {run?.stop_reason ?? 'budget_exhausted'}
            </span>
          </div>
          <div className={styles.stateMetaCell}>
            <span className={styles.stateMetaLabel}>任务状态</span>
            <span className={cx(styles.stateMetaValue, 'mono')}>
              {run?.task_state ?? 'paused_budget'}
            </span>
          </div>
        </div>
        <div className={styles.stateCardActions}>
          <Button
            type="primary"
            icon={<PlayCircleOutlined />}
            disabled={!allowed || busy !== null}
            onClick={onResume}
            data-testid="resume-button"
          >
            {submitting ? '正在继续执行…' : '继续执行'}
          </Button>
          {hint && (
            <p className={styles.stateRoleHint} role="note">
              <InfoCircleOutlined aria-hidden="true" />
              {hint}
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

function FailedCard({
  run,
  error,
  onNewPurchase,
}: {
  run: RunSnapshot | null;
  error: RunErrorInfo | null;
  onNewPurchase: () => void;
}) {
  return (
    <section
      className={cx(styles.stateCard, styles.failedCard)}
      data-testid="failed-card"
      data-status="failed"
      aria-label="运行失败卡"
    >
      <header className={styles.stateCardHeader}>
        <div className={styles.stateCardTitleRow}>
          <span className={cx(styles.stateCardIcon, styles.stateCardIconDanger)} aria-hidden="true">
            <CloseCircleFilled />
          </span>
          <div>
            <div className={styles.stateCardKicker}>执行失败</div>
            <h2 className={styles.stateCardTitle}>运行失败，未创建订单</h2>
          </div>
        </div>
        <span className={cx(styles.statePill, styles.statePillDanger)}>失败</span>
      </header>
      <div className={styles.stateCardBody}>
        <div className={styles.stateErrorBox} role="alert">
          <div className={styles.stateMetaLabel}>错误说明</div>
          <p className={styles.stateErrorText}>
            {failedRunMessage(error, run?.stop_reason ?? null)}
          </p>
          <div className={styles.stateErrorMeta}>
            <span>
              类型 <span className="mono">{error?.error_type ?? run?.stop_reason ?? 'failed'}</span>
            </span>
            <span>
              可重试：<span className="mono">{error?.retryable ? '是' : '否'}</span>
            </span>
          </div>
        </div>
        <div className={styles.stateCardActions}>
          <Button
            icon={<PlusOutlined />}
            onClick={onNewPurchase}
            data-testid="new-purchase-from-result"
          >
            新建采购
          </Button>
        </div>
      </div>
    </section>
  );
}

export interface WorkbenchProps {
  role: DemoRole;
  runId: string | null;
  task: string;
  run: RunSnapshot | null;
  steps: StepRecord[];
  approval: ApprovalView | null;
  product: ProductView | null;
  citations: PolicyCitation[];
  highlightedCitationId: string | null;
  streamStatus: RunStreamStatus;
  runError: RunErrorInfo | null;
  actionBusy: ActionKind | null;
  actionError: string | null;
  createError: string | null;
  loadError: string | null;
  creating: boolean;
  composerValue: string;
  auditStatus: AuditUiStatus;
  auditCount?: number;
  onComposerChange: (value: string) => void;
  onSend: (value: string) => void;
  onUseExample: () => void;
  onApprove: () => void;
  onReject: (reason: string) => void;
  onReconfirm: () => void;
  onResume: () => void;
  onNewPurchase: () => void;
  onCitationClick: (id: string) => void;
}

export function Workbench({
  role,
  runId,
  task,
  run,
  steps,
  approval,
  product,
  citations,
  highlightedCitationId,
  streamStatus,
  runError,
  actionBusy,
  actionError,
  createError,
  loadError,
  creating,
  composerValue,
  auditStatus,
  auditCount,
  onComposerChange,
  onSend,
  onUseExample,
  onApprove,
  onReject,
  onReconfirm,
  onResume,
  onNewPurchase,
  onCitationClick,
}: WorkbenchProps) {
  const hasFlow =
    runId !== null || run !== null || steps.length > 0 || approval !== null;
  const progressItems = buildProgressItems(run, steps, streamStatus);
  const requestText = run?.task || task;
  const errorMessage = createError ?? actionError;
  const agentStateLabel = run ? runStateLabel(run.task_state) : '连接中';
  const showLoadErrorState = loadError !== null && run === null && steps.length === 0;
  const citationIds = citations.map((citation) => citation.id);

  return (
    <main className={styles.mainColumn} data-testid="workbench-main">
      <div className={styles.scrollArea} data-testid="workbench-scroll">
        {errorMessage && (
          <div className={styles.actionError} role="alert" data-testid="action-error">
            <InfoCircleOutlined aria-hidden="true" />
            <span>{errorMessage}</span>
          </div>
        )}

        {streamStatus === 'reconnecting' && (
          <div className={styles.reconnectBanner} role="status" data-testid="reconnect-banner">
            <LoadingOutlined aria-hidden="true" />
            <span>连接中断，正在从上次事件续传…</span>
          </div>
        )}

        {showLoadErrorState ? (
          <section className={styles.errorState} data-testid="run-error-state" role="alert">
            <div className={styles.errorStateTitle}>运行无法加载</div>
            <p className={styles.errorStateText}>{loadError}</p>
            <div className={styles.errorStateActions}>
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={onNewPurchase}
                data-testid="new-purchase-from-error"
              >
                新建采购
              </Button>
            </div>
          </section>
        ) : hasFlow ? (
          <section className={styles.flow} data-testid="task-flow" aria-label="采购任务流">
            <div className={styles.userRow} data-testid="user-request">
              <div className={styles.userMeta}>你的请求 · 员工</div>
              <Bubble
                placement="end"
                shape="corner"
                variant="filled"
                content={requestText}
                className={styles.userBubble}
              />
            </div>

            <div className={styles.agentBlock} data-testid="agent-progress">
              <div className={styles.agentHeader}>
                <span className={styles.agentAvatar} aria-hidden="true">
                  <BrandMark size={20} />
                </span>
                <span className={styles.agentName}>ProcurePilot Agent</span>
                <span className={styles.agentTag} data-testid="agent-state-tag">
                  {agentStateLabel}
                </span>
              </div>
              <ul className={styles.progressList} aria-label="Agent 进展">
                {progressItems.map((item) => (
                  <li
                    key={item.id}
                    className={cx(styles.progressItem, styles[`tone_${item.tone}`])}
                    data-testid={`progress-item-${item.id}`}
                  >
                    <span className={styles.progressIcon} aria-hidden="true">
                      {progressIcon(item.tone)}
                    </span>
                    <div className={styles.progressText}>
                      <span className={styles.progressTitle}>{item.title}</span>
                      {item.detail && (
                        <span className={styles.progressDetail}>{item.detail}</span>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </div>

            {product !== null && (
              <RecommendationCard
                product={product}
                citations={citations}
                citationIds={citationIds}
                highlightedCitationId={highlightedCitationId}
                onCitationClick={onCitationClick}
              />
            )}

            {run?.task_state === 'paused_budget' ? (
              <BudgetPausedCard
                role={role}
                run={run}
                busy={actionBusy}
                onResume={onResume}
              />
            ) : run?.task_state === 'failed' ? (
              <FailedCard
                run={run}
                error={runError}
                onNewPurchase={onNewPurchase}
              />
            ) : approval !== null ? (
              <ApprovalCard
                approval={approval}
                role={role}
                citations={citations}
                highlightedCitationId={highlightedCitationId}
                auditStatus={auditStatus}
                auditCount={auditCount}
                actionBusy={actionBusy}
                onApprove={onApprove}
                onReject={onReject}
                onReconfirm={onReconfirm}
                onNewPurchase={onNewPurchase}
                onCitationClick={onCitationClick}
              />
            ) : null}
          </section>
        ) : (
          <EmptyState role={role} creating={creating} onUseExample={onUseExample} />
        )}
      </div>

      <Composer
        role={role}
        value={composerValue}
        creating={creating}
        onChange={onComposerChange}
        onSend={onSend}
      />
    </main>
  );
}
