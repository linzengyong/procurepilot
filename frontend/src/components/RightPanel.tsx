import { ApartmentOutlined, CloseOutlined, ReadOutlined } from '@ant-design/icons';
import { cx } from '../lib/cx';
import type { GraphTimelineStep, PolicyAskResult, PolicyCitation, RightTab } from '../types';
import { PolicyPanel } from './PolicyPanel';
import { RunGraph } from './RunGraph';
import styles from './RightPanel.module.css';

export interface RightPanelProps {
  tab: RightTab;
  open: boolean;
  timeline: GraphTimelineStep[] | null;
  hasActiveRun: boolean;
  citations: PolicyCitation[];
  highlightedCitationId: string | null;
  onTabChange: (tab: RightTab) => void;
  onClose: () => void;
  resolvePolicyAnswer: (question: string) => PolicyAskResult;
}

export function RightPanel({
  tab,
  open,
  timeline,
  hasActiveRun,
  citations,
  highlightedCitationId,
  onTabChange,
  onClose,
  resolvePolicyAnswer,
}: RightPanelProps) {
  return (
    <aside
      className={cx(styles.panel, open && styles.panelOpen)}
      data-testid="right-panel"
      aria-label="运行详情"
    >
      <div className={styles.header}>
        <div className={styles.tabs} role="tablist" aria-label="运行详情标签">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'graph'}
            className={cx(styles.tab, tab === 'graph' && styles.tabActive)}
            onClick={() => onTabChange('graph')}
            data-testid="right-tab-graph"
          >
            <ApartmentOutlined aria-hidden="true" />
            运行图
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'policy'}
            className={cx(styles.tab, tab === 'policy' && styles.tabActive)}
            onClick={() => onTabChange('policy')}
            data-testid="right-tab-policy"
          >
            <ReadOutlined aria-hidden="true" />
            政策依据
          </button>
        </div>
        <button
          type="button"
          className={styles.closeBtn}
          onClick={onClose}
          aria-label="关闭右栏"
          data-testid="close-right-panel"
        >
          <CloseOutlined />
        </button>
      </div>

      <div className={styles.body}>
        <div
          className={styles.pane}
          hidden={tab !== 'graph'}
          role="tabpanel"
          aria-label="运行图"
          data-testid="graph-pane"
        >
          <RunGraph timeline={timeline} hasActiveRun={hasActiveRun} />
        </div>
        <div
          className={styles.pane}
          hidden={tab !== 'policy'}
          role="tabpanel"
          aria-label="政策依据"
          data-testid="policy-pane"
        >
          <PolicyPanel
            citations={citations}
            highlightedCitationId={highlightedCitationId}
            resolveAnswer={resolvePolicyAnswer}
          />
        </div>
      </div>
    </aside>
  );
}
