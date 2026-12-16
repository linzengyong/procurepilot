import { ApartmentOutlined, SafetyCertificateOutlined } from '@ant-design/icons';
import { Segmented, Tooltip } from 'antd';
import { ROLE_CAPABILITY_HINT } from '../domain/roles';
import type { DemoRole, ViewMode } from '../types';
import styles from './TopBar.module.css';

const ROLE_OPTIONS = [
  { label: '员工', value: 'employee' },
  { label: '主管', value: 'manager' },
  { label: '财务', value: 'finance' },
];

const VIEW_OPTIONS = [
  { label: '工作台', value: 'workbench' },
  { label: '评测', value: 'eval' },
];

export interface TopBarProps {
  role: DemoRole;
  view: ViewMode;
  onRoleChange: (role: DemoRole) => void;
  onViewChange: (view: ViewMode) => void;
  onOpenRightPanel: () => void;
}

export function BrandMark({ size = 28 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 28 28"
      aria-hidden="true"
      focusable="false"
      className={styles.brandMark}
    >
      <rect x="1" y="1" width="26" height="26" rx="8" fill="#0F766E" />
      <path
        d="M8 14.4l3.6 3.6 8.4-8.6"
        fill="none"
        stroke="#FFFFFF"
        strokeWidth="2.3"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="21.4" cy="7.2" r="2.5" fill="#FCD34D" />
    </svg>
  );
}

export function TopBar({ role, view, onRoleChange, onViewChange, onOpenRightPanel }: TopBarProps) {
  return (
    <header className={styles.topbar} data-testid="topbar">
      <div className={styles.left}>
        <div className={styles.brand} aria-label="ProcurePilot · 受控采购 Agent">
          <BrandMark />
          <div className={styles.brandText}>
            <span className={styles.wordmark}>ProcurePilot</span>
            <span className={styles.subtitle}>受控采购 Agent</span>
          </div>
        </div>
        <Tooltip title="当前政策版本 v1（active）· 已排除 superseded v0">
          <span className={styles.policyBadge} data-testid="policy-version-badge">
            <SafetyCertificateOutlined />
            政策 v1
          </span>
        </Tooltip>
      </div>

      <div className={styles.right}>
        <div className={styles.roleBlock}>
          <Segmented
            size="small"
            value={role}
            options={ROLE_OPTIONS}
            onChange={(next) => onRoleChange(next as DemoRole)}
            aria-label="演示角色切换"
            data-testid="role-switch"
          />
          <span className={styles.roleHint} title={ROLE_CAPABILITY_HINT}>
            {ROLE_CAPABILITY_HINT}
          </span>
        </div>

        {view === 'workbench' && (
          <button
            type="button"
            className={styles.rightToggle}
            onClick={onOpenRightPanel}
            aria-label="打开运行图与政策依据"
            data-testid="open-right-panel"
          >
            <ApartmentOutlined />
            <span>运行图</span>
          </button>
        )}

        <div className={styles.viewSwitch}>
          <Segmented
            size="small"
            value={view}
            options={VIEW_OPTIONS}
            onChange={(next) => onViewChange(next as ViewMode)}
            aria-label="视图切换"
            data-testid="view-switch"
          />
        </div>

        <Tooltip title="M5a 样式骨架：所有数据为静态预览，未连接后端">
          <span className={styles.previewBadge} data-testid="preview-badge">
            <span className={styles.previewDot} aria-hidden="true" />
            界面预览
          </span>
        </Tooltip>
      </div>
    </header>
  );
}
