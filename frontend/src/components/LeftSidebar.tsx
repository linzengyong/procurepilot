import {
  FileTextOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  PlusOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { Tooltip } from 'antd';
import { SAMPLE_TASKS } from '../domain/sampleTasks';
import { cx } from '../lib/cx';
import type { RecentRunView } from '../types';
import styles from './LeftSidebar.module.css';

export interface LeftSidebarProps {
  collapsed: boolean;
  activeRunId: string | null;
  recentRuns: RecentRunView[];
  recentRunsStatus: 'loading' | 'ready' | 'error';
  onToggleCollapsed: () => void;
  onNewPurchase: () => void;
  onFillSampleTask: (prompt: string) => void;
  onSelectRecentRun: (runId: string) => void;
}

function toneClass(tone: 'amber' | 'red' | 'green' | 'neutral'): string {
  switch (tone) {
    case 'amber':
      return styles.toneAmber ?? '';
    case 'green':
      return styles.toneGreen ?? '';
    case 'red':
      return styles.toneRed ?? '';
    default:
      return styles.toneNeutral ?? '';
  }
}

export function LeftSidebar({
  collapsed,
  activeRunId,
  recentRuns,
  recentRunsStatus,
  onToggleCollapsed,
  onNewPurchase,
  onFillSampleTask,
  onSelectRecentRun,
}: LeftSidebarProps) {
  const collapseLabel = collapsed ? '展开左栏' : '收起左栏';
  return (
    <aside
      className={styles.sidebar}
      data-testid="left-sidebar"
      data-collapsed={collapsed ? 'true' : 'false'}
      aria-label="任务导航"
    >
      <div className={styles.sidebarTop}>
        <Tooltip title={collapseLabel} placement="right">
          <button
            type="button"
            className={styles.collapseBtn}
            onClick={onToggleCollapsed}
            aria-label={collapseLabel}
            data-testid="sidebar-toggle"
          >
            {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            <span className={styles.sidebarLabel}>{collapsed ? '展开' : '收起导航'}</span>
          </button>
        </Tooltip>
      </div>

      <Tooltip title="新建采购">
        <button
          type="button"
          className={styles.newButton}
          onClick={onNewPurchase}
          aria-label="新建采购"
          data-testid="new-purchase"
        >
          <PlusOutlined />
          <span className={styles.sidebarLabel}>新建采购</span>
        </button>
      </Tooltip>

      <nav className={styles.section} aria-label="示例任务">
        <div className={styles.sectionTitle}>
          <span className={styles.sidebarLabel}>示例任务</span>
        </div>
        <ul className={styles.list}>
          {SAMPLE_TASKS.map((task) => (
            <li key={task.id}>
              <Tooltip title={`${task.title} · ${task.hint}`} placement="right">
                <button
                  type="button"
                  className={styles.sampleItem}
                  onClick={() => onFillSampleTask(task.prompt)}
                  aria-label={`示例任务：${task.title}`}
                  data-testid={`sample-task-${task.id}`}
                >
                  <span className={styles.sampleIcon} aria-hidden="true">
                    <ThunderboltOutlined />
                  </span>
                  <span className={styles.sampleBody}>
                    <span className={styles.sampleTitle}>{task.title}</span>
                    <span className={styles.sampleHint}>{task.hint}</span>
                  </span>
                </button>
              </Tooltip>
            </li>
          ))}
        </ul>
      </nav>

      <nav className={styles.section} aria-label="最近运行">
        <div className={styles.sectionTitle}>
          <span className={styles.sidebarLabel}>最近运行</span>
        </div>
        {recentRunsStatus === 'error' && (
          <div className={styles.recentError} role="status" data-testid="recent-runs-error">
            <span className={styles.sidebarLabel}>最近运行加载失败</span>
          </div>
        )}
        {recentRunsStatus === 'loading' && recentRuns.length === 0 && (
          <div className={styles.recentEmpty} data-testid="recent-runs-loading">
            <span className={styles.sidebarLabel}>加载中…</span>
          </div>
        )}
        {recentRunsStatus === 'ready' && recentRuns.length === 0 && (
          <div className={styles.recentEmpty} data-testid="recent-runs-empty">
            <span className={styles.sidebarLabel}>暂无运行记录</span>
          </div>
        )}
        <ul className={styles.list}>
          {recentRuns.map((run) => {
            const active = activeRunId === run.runId;
            return (
              <li key={run.runId}>
                <Tooltip
                  title={`${run.title} · ${run.statusLabel} · ${run.timeLabel}`}
                  placement="right"
                >
                  <button
                    type="button"
                    className={cx(styles.runItem, active && styles.runActive)}
                    onClick={() => onSelectRecentRun(run.runId)}
                    aria-label={`${run.title}，${run.statusLabel}，${run.timeLabel}`}
                    aria-current={active ? 'true' : undefined}
                    data-testid={`recent-run-${run.runId}`}
                  >
                    <span
                      className={cx(styles.statusDot, toneClass(run.statusTone))}
                      aria-hidden="true"
                    />
                    <span className={styles.runBody}>
                      <span className={styles.runTitle}>{run.title}</span>
                      <span className={styles.runMeta}>
                        {run.statusLabel} · {run.timeLabel}
                      </span>
                    </span>
                  </button>
                </Tooltip>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className={styles.footerNote}>
        <FileTextOutlined />
        <span className={styles.sidebarLabel}>受控采购 · 不执行支付</span>
      </div>
    </aside>
  );
}
