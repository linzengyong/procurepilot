import { useState } from 'react';
import { App as AntdApp, ConfigProvider } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { EvalView } from './components/EvalView';
import { LeftSidebar } from './components/LeftSidebar';
import { RightPanel } from './components/RightPanel';
import { TopBar } from './components/TopBar';
import { Workbench } from './components/Workbench';
import {
  PREVIEW_DEFAULT_TASK,
  PREVIEW_POLICY_CITATIONS,
  PREVIEW_SCENARIOS,
  buildPreviewPolicyAnswer,
} from './preview';
import { canApprove, canCreateRun, canReconfirm, canReject } from './domain/roles';
import { cx } from './lib/cx';
import { appTheme } from './theme';
import type {
  DemoRole,
  PreviewApproval,
  PreviewScenarioId,
  RightTab,
  ViewMode,
} from './types';
import styles from './App.module.css';

function ProcurePilotApp() {
  const [role, setRole] = useState<DemoRole>('employee');
  const [view, setView] = useState<ViewMode>('workbench');
  const [scenarioId, setScenarioId] = useState<PreviewScenarioId | null>(null);
  const [approval, setApproval] = useState<PreviewApproval | null>(null);
  const [requestText, setRequestText] = useState<string>(PREVIEW_DEFAULT_TASK);
  const [localNotice, setLocalNotice] = useState<string | null>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [rightPanelOpen, setRightPanelOpen] = useState(false);
  const [rightTab, setRightTab] = useState<RightTab>('graph');
  const [highlightedCitationId, setHighlightedCitationId] = useState<string | null>(null);
  const [composerValue, setComposerValue] = useState<string>(PREVIEW_DEFAULT_TASK);

  const activeScenario = scenarioId ? PREVIEW_SCENARIOS[scenarioId] : null;

  const loadScenario = (id: PreviewScenarioId, options?: { requestText?: string }) => {
    const scenario = PREVIEW_SCENARIOS[id];
    setScenarioId(id);
    setApproval({ ...scenario.approval });
    const nextText = options?.requestText?.trim();
    setRequestText(nextText ? nextText : scenario.requestText);
    setComposerValue('');
    setLocalNotice(null);
  };

  const handleNewPurchase = () => {
    setScenarioId(null);
    setApproval(null);
    setRequestText(PREVIEW_DEFAULT_TASK);
    setLocalNotice(null);
    setComposerValue(PREVIEW_DEFAULT_TASK);
  };

  const handleSend = (value: string) => {
    if (!canCreateRun(role)) {
      return;
    }
    const trimmed = value.trim();
    loadScenario('pending', { requestText: trimmed || PREVIEW_DEFAULT_TASK });
  };

  const handleApprove = () => {
    if (!approval || !canApprove(role, approval.status)) {
      return;
    }
    setApproval({
      ...approval,
      status: 'approved',
      approvedBy: 'demo:manager',
      decidedAtLabel: '刚刚（预览）',
      orderId: approval.orderId ?? 'ORD-20261216-0001',
    });
    setLocalNotice('已批准（本地预览）：订单已创建，等待人工付款；ProcurePilot 不执行支付。');
  };

  const handleReject = (reason: string) => {
    if (!approval || !canReject(role, approval.status)) {
      return;
    }
    const trimmed = reason.trim();
    setApproval({
      ...approval,
      status: 'rejected',
      reason: trimmed || '未填写拒绝理由',
      approvedBy: 'demo:manager',
      decidedAtLabel: '刚刚（预览）',
    });
    setLocalNotice('已拒绝（本地预览）：未创建订单，且不会自动重跑。');
  };

  const handleReconfirm = () => {
    if (!approval || !canReconfirm(role, approval.status)) {
      return;
    }
    const nextVersion = approval.newQuoteVersion ?? approval.quoteVersion + 1;
    setApproval({
      ...approval,
      status: 'pending',
      quoteVersion: nextVersion,
      newQuoteVersion: undefined,
      staleNote: undefined,
    });
    setLocalNotice(
      `已重新确认报价（本地预览）：生成 quote_version ${nextVersion} 的新待审批卡，需主管审批。`,
    );
  };

  const handleCitationClick = (citationId: string) => {
    setHighlightedCitationId(citationId);
    setRightTab('policy');
    setRightPanelOpen(true);
  };

  const handlePreviewStateChange = (id: PreviewScenarioId) => {
    loadScenario(id);
  };

  const runTimeline = approval ? PREVIEW_SCENARIOS[approval.status].timeline : null;
  const runCitations =
    activeScenario && approval
      ? activeScenario.citationIds
          .map((id) => PREVIEW_POLICY_CITATIONS.find((item) => item.id === id))
          .filter((item): item is (typeof PREVIEW_POLICY_CITATIONS)[number] => Boolean(item))
      : [];

  return (
    <div className={styles.app}>
      <TopBar
        role={role}
        view={view}
        onRoleChange={setRole}
        onViewChange={setView}
        onOpenRightPanel={() => setRightPanelOpen(true)}
      />

      {view === 'eval' ? (
        <EvalView />
      ) : (
        <div className={styles.workbenchBody}>
          <div
            className={cx(styles.workbenchGrid, sidebarCollapsed && styles.sidebarCollapsed)}
            data-testid="workbench-grid"
          >
            <LeftSidebar
              collapsed={sidebarCollapsed}
              activeScenarioId={scenarioId}
              onToggleCollapsed={() => setSidebarCollapsed((value) => !value)}
              onNewPurchase={handleNewPurchase}
              onSelectScenario={(id) => loadScenario(id)}
            />
            <Workbench
              role={role}
              scenario={activeScenario}
              approval={approval}
              requestText={requestText}
              localNotice={localNotice}
              citations={PREVIEW_POLICY_CITATIONS}
              highlightedCitationId={highlightedCitationId}
              composerValue={composerValue}
              onComposerChange={setComposerValue}
              onSend={handleSend}
              onUseExample={() => loadScenario('pending')}
              onPreviewStateChange={handlePreviewStateChange}
              onApprove={handleApprove}
              onReject={handleReject}
              onReconfirm={handleReconfirm}
              onNewPurchase={handleNewPurchase}
              onCitationClick={handleCitationClick}
            />
            {rightPanelOpen && (
              <div
                className={styles.backdrop}
                onClick={() => setRightPanelOpen(false)}
                data-testid="right-backdrop"
                aria-hidden="true"
              />
            )}
            <RightPanel
              tab={rightTab}
              open={rightPanelOpen}
              timeline={runTimeline}
              hasActiveRun={approval !== null}
              citations={runCitations}
              highlightedCitationId={highlightedCitationId}
              onTabChange={setRightTab}
              onClose={() => setRightPanelOpen(false)}
              resolvePolicyAnswer={buildPreviewPolicyAnswer}
            />
          </div>
        </div>
      )}
    </div>
  );
}

export default function App() {
  return (
    <ConfigProvider theme={appTheme} locale={zhCN}>
      <AntdApp>
        <ProcurePilotApp />
      </AntdApp>
    </ConfigProvider>
  );
}
