import { FileTextOutlined } from '@ant-design/icons';
import type { PolicyCitation } from '../types';
import { cx } from '../lib/cx';
import styles from './PolicyChip.module.css';

export interface PolicyChipProps {
  citation: PolicyCitation;
  active?: boolean;
  onClick?: (citationId: string) => void;
}

export function PolicyChip({ citation, active = false, onClick }: PolicyChipProps) {
  const label = citation.title.replace(/（v1）$/, '');
  return (
    <button
      type="button"
      className={cx(styles.chip, active && styles.chipActive)}
      onClick={() => onClick?.(citation.id)}
      data-testid={`policy-chip-${citation.id}`}
      aria-pressed={active ? 'true' : undefined}
      title={`查看政策引用：${citation.title}`}
    >
      <FileTextOutlined aria-hidden="true" />
      <span>
        {label} · {citation.version}
      </span>
    </button>
  );
}
