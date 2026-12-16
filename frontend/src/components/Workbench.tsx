import {
  ApartmentOutlined,
  CheckCircleFilled,
  ClockCircleOutlined,
  CloseCircleFilled,
  ExperimentOutlined,
  InfoCircleOutlined,
  LoadingOutlined,
  PlayCircleOutlined,
  SafetyCertificateOutlined,
  UserSwitchOutlined,
} from '@ant-design/icons';
import { Bubble, Sender } from '@ant-design/x';
import { Button } from 'antd';
import {
  PREVIEW_DEFAULT_TASK,
  PREVIEW_PRODUCT,
  PREVIEW_SCENARIO_ORDER,
  PREVIEW_SCENARIOS,
} from '../preview';
import { canCreateRun, createRunHint } from '../domain/roles';
import { cx } from '../lib/cx';
import type {
  AgentProgressItem,
  DemoRole,
  PolicyCitation,
  PreviewApproval,
  PreviewScenario,
  PreviewScenarioId,
} from '../types';
import { ApprovalCard } from './ApprovalCard';
import { RecommendationCard } from './RecommendationCard';
import { BrandMark } from './TopBar';
import styles from './Workbench.module.css';

const PREVIEW_STATE_LABELS: Record<PreviewScenarioId, string> = {
  pending: '待审批',
  stale: '报价变更',
  rejected: '已拒绝',
  expired: '已过期',
  approved: '已通过',
};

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

function progressForStatus(status: PreviewApproval['status']): AgentProgressItem[] {
  return PREVIEW_SCENARIOS[status].progress;
}

function EmptyState({ onUseExample }: { onUseExample: () => void }) {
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
            data-testid="use-example-task"
          >
            使用示例任务
          </Button>
          <span className={styles.emptyHint}>或点击左侧示例任务，一键查看完整预览流程</span>
        </div>

        <div className={styles.exampleCard} data-testid="example-task-card">
          <div className={styles.exampleLabel}>默认示例任务</div>
          <p className={styles.exampleText}>{PREVIEW_DEFAULT_TASK}</p>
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
  onChange: (value: string) => void;
  onSend: (value: string) => void;
}

function Composer({ role, value, onChange, onSend }: ComposerProps) {
  const disabled = !canCreateRun(role);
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
            {disabled ? '当前角色只读，无法发送' : 'Enter 发送 · Shift + Enter 换行'}
          </span>
        </div>
      </div>
    </div>
  );
}

export interface WorkbenchProps {
  role: DemoRole;
  scenario: PreviewScenario | null;
  approval: PreviewApproval | null;
  requestText: string;
  localNotice: string | null;
  citations: PolicyCitation[];
  highlightedCitationId: string | null;
  composerValue: string;
  onComposerChange: (value: string) => void;
  onSend: (value: string) => void;
  onUseExample: () => void;
  onPreviewStateChange: (id: PreviewScenarioId) => void;
  onApprove: () => void;
  onReject: (reason: string) => void;
  onReconfirm: () => void;
  onNewPurchase: () => void;
  onCitationClick: (id: string) => void;
}

export function Workbench({
  role,
  scenario,
  approval,
  requestText,
  localNotice,
  citations,
  highlightedCitationId,
  composerValue,
  onComposerChange,
  onSend,
  onUseExample,
  onPreviewStateChange,
  onApprove,
  onReject,
  onReconfirm,
  onNewPurchase,
  onCitationClick,
}: WorkbenchProps) {
  const active = scenario !== null && approval !== null;
  const progressItems = active ? progressForStatus(approval.status) : [];
  const recommendationCitationIds = active
    ? scenario.citationIds.filter((id) => id !== 'policy-v1-approval')
    : [];

  return (
    <main className={styles.mainColumn} data-testid="workbench-main">
      <div className={styles.previewBanner} data-testid="preview-banner">
        <span className={styles.previewBannerLeft}>
          <InfoCircleOutlined aria-hidden="true" />
          <span>
            <strong>界面预览</strong> · 样式骨架，未连接后端
          </span>
        </span>
        <span className={styles.previewBannerRight}>仅本地状态 · 不发起网络请求</span>
      </div>

      <div className={styles.scrollArea} data-testid="workbench-scroll">
        {active ? (
          <section className={styles.flow} data-testid="task-flow" aria-label="采购任务流">
            <div className={styles.previewStateBar} data-testid="preview-state-bar">
              <div className={styles.previewStateLabel}>
                <span className={styles.previewStateTitle}>
                  <ExperimentOutlined aria-hidden="true" />
                  本地预览状态
                </span>
                <span className={styles.previewStateNote}>仅切换界面观感，不持久化</span>
              </div>
              <div className={styles.stateButtons} role="group" aria-label="切换审批预览状态">
                {PREVIEW_SCENARIO_ORDER.map((id) => {
                  const isActive = approval.status === id;
                  return (
                    <button
                      key={id}
                      type="button"
                      className={cx(styles.stateBtn, isActive && styles.stateBtnActive)}
                      aria-pressed={isActive}
                      onClick={() => onPreviewStateChange(id)}
                      data-testid={`preview-state-${id}`}
                    >
                      {PREVIEW_STATE_LABELS[id]}
                    </button>
                  );
                })}
              </div>
            </div>

            {localNotice && (
              <div className={styles.localNotice} role="status" data-testid="local-notice">
                <InfoCircleOutlined aria-hidden="true" />
                {localNotice}
              </div>
            )}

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
                <span className={styles.agentTag}>静态预览</span>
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

            <RecommendationCard
              product={{
                ...PREVIEW_PRODUCT,
                name: approval.productName,
                sku: approval.sku,
                merchantId: approval.merchantId,
                merchantName: approval.merchantName,
                unitPrice: approval.unitPrice,
                shippingFee: approval.shippingFee,
                expectedTotal: approval.expectedTotal,
                currency: approval.currency,
                qty: approval.qty,
                quoteVersion: approval.quoteVersion,
              }}
              citations={citations}
              citationIds={recommendationCitationIds}
              highlightedCitationId={highlightedCitationId}
              onCitationClick={onCitationClick}
            />

            <ApprovalCard
              approval={approval}
              role={role}
              citations={citations}
              highlightedCitationId={highlightedCitationId}
              onApprove={onApprove}
              onReject={onReject}
              onReconfirm={onReconfirm}
              onNewPurchase={onNewPurchase}
              onCitationClick={onCitationClick}
            />
          </section>
        ) : (
          <EmptyState onUseExample={onUseExample} />
        )}
      </div>

      <Composer
        role={role}
        value={composerValue}
        onChange={onComposerChange}
        onSend={onSend}
      />
    </main>
  );
}
