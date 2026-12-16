import {
  Component,
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ErrorInfo,
  type ReactNode,
} from 'react';
import {
  CheckCircleFilled,
  ClockCircleOutlined,
  CloseCircleFilled,
  LoadingOutlined,
  PauseCircleOutlined,
  PlayCircleOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
  StepBackwardOutlined,
  StepForwardOutlined,
  StopOutlined,
  UnorderedListOutlined,
  ApartmentOutlined,
} from '@ant-design/icons';
import { Button } from 'antd';
import {
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
  type NodeTypes,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import {
  GRAPH_MAIN_ORDER,
  GRAPH_NODE_META,
  NODE_STATUS_LABELS,
  formatDuration,
  resolveGraphNodes,
} from '../domain/graph';
import { cx } from '../lib/cx';
import type { GraphNodeId, GraphTimelineStep, NodeStatus, ResolvedGraphNode } from '../types';
import styles from './RunGraph.module.css';

export const READONLY_FLOW_FLAGS = {
  nodesDraggable: false,
  nodesConnectable: false,
  elementsSelectable: false,
  edgesFocusable: false,
  nodesFocusable: false,
  connectOnClick: false,
  panOnDrag: false,
  zoomOnScroll: false,
  zoomOnPinch: false,
  zoomOnDoubleClick: false,
  deleteKeyCode: null,
  selectionKeyCode: null,
  multiSelectionKeyCode: null,
} as const;

const STATUS_META: Record<
  NodeStatus,
  { label: string; icon: ReactNode; iconClass: string; pillClass: string }
> = {
  pending: {
    label: NODE_STATUS_LABELS.pending,
    icon: <ClockCircleOutlined />,
    iconClass: styles.iconPending ?? '',
    pillClass: styles.pillPending ?? '',
  },
  running: {
    label: NODE_STATUS_LABELS.running,
    icon: <LoadingOutlined />,
    iconClass: styles.iconRunning ?? '',
    pillClass: styles.pillRunning ?? '',
  },
  done: {
    label: NODE_STATUS_LABELS.done,
    icon: <CheckCircleFilled />,
    iconClass: styles.iconDone ?? '',
    pillClass: styles.pillDone ?? '',
  },
  policy_rejected: {
    label: NODE_STATUS_LABELS.policy_rejected,
    icon: <StopOutlined />,
    iconClass: styles.iconDanger ?? '',
    pillClass: styles.pillDanger ?? '',
  },
  awaiting_approval: {
    label: NODE_STATUS_LABELS.awaiting_approval,
    icon: <SafetyCertificateOutlined />,
    iconClass: styles.iconAmber ?? '',
    pillClass: styles.pillAmber ?? '',
  },
  failed: {
    label: NODE_STATUS_LABELS.failed,
    icon: <CloseCircleFilled />,
    iconClass: styles.iconDanger ?? '',
    pillClass: styles.pillDanger ?? '',
  },
  stale: {
    label: NODE_STATUS_LABELS.stale,
    icon: <ReloadOutlined />,
    iconClass: styles.iconAmber ?? '',
    pillClass: styles.pillAmber ?? '',
  },
  rejected: {
    label: NODE_STATUS_LABELS.rejected,
    icon: <CloseCircleFilled />,
    iconClass: styles.iconDanger ?? '',
    pillClass: styles.pillDanger ?? '',
  },
  expired: {
    label: NODE_STATUS_LABELS.expired,
    icon: <ClockCircleOutlined />,
    iconClass: styles.iconAmber ?? '',
    pillClass: styles.pillAmber ?? '',
  },
  paused: {
    label: NODE_STATUS_LABELS.paused,
    icon: <PauseCircleOutlined />,
    iconClass: styles.iconAmber ?? '',
    pillClass: styles.pillAmber ?? '',
  },
};

function statusClass(status: NodeStatus): string {
  switch (status) {
    case 'running':
      return styles.nodeRunning ?? '';
    case 'done':
      return styles.nodeDone ?? '';
    case 'awaiting_approval':
    case 'stale':
    case 'expired':
    case 'paused':
      return styles.nodeAmber ?? '';
    case 'policy_rejected':
    case 'failed':
    case 'rejected':
      return styles.nodeDanger ?? '';
    default:
      return styles.nodePending ?? '';
  }
}

interface RunNodeData extends Record<string, unknown> {
  node: ResolvedGraphNode;
  isCurrent: boolean;
  isSelected: boolean;
  onSelect: (id: GraphNodeId) => void;
}

type RunGraphNode = Node<RunNodeData, 'runNode'>;

function RunNodeView({ data }: NodeProps<RunGraphNode>) {
  const { node, isCurrent, isSelected, onSelect } = data;
  const meta = STATUS_META[node.status];
  return (
    <div
      className={cx(
        styles.node,
        statusClass(node.status),
        isCurrent && styles.nodeCurrent,
        isSelected && styles.nodeSelected,
      )}
      data-testid={`graph-node-${node.id}`}
      data-status={node.status}
      role="button"
      tabIndex={0}
      aria-label={`${node.name} ${node.label}，${meta.label}`}
      onClick={(event) => {
        event.stopPropagation();
        onSelect(node.id);
      }}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onSelect(node.id);
        }
      }}
    >
      <Handle type="target" position={Position.Top} id="in" isConnectable={false} className={styles.handle} />
      <Handle type="source" position={Position.Bottom} id="out" isConnectable={false} className={styles.handle} />
      {node.id === 'plan' && (
        <Handle
          type="target"
          position={Position.Right}
          id="in-right"
          isConnectable={false}
          className={styles.handle}
        />
      )}
      {node.id === 'verify' && (
        <Handle
          type="source"
          position={Position.Right}
          id="out-right"
          isConnectable={false}
          className={styles.handle}
        />
      )}
      {node.id === 'recover' && (
        <>
          <Handle
            type="target"
            position={Position.Left}
            id="in-left"
            isConnectable={false}
            className={styles.handle}
          />
          <Handle
            type="source"
            position={Position.Top}
            id="out-top"
            isConnectable={false}
            className={styles.handle}
          />
        </>
      )}
      <div className={styles.nodeTop}>
        <span className={cx(styles.nodeIcon, meta.iconClass)} aria-hidden="true">
          {meta.icon}
        </span>
        <span className={styles.nodeName}>{node.name}</span>
        <span className={cx(styles.nodeDuration, 'mono')}>{formatDuration(node.durationMs)}</span>
      </div>
      <div className={styles.nodeBottom}>
        <span className={styles.nodeLabel}>{node.label}</span>
        <span className={styles.nodeSep}>·</span>
        <span className={styles.nodeStatus}>{meta.label}</span>
      </div>
    </div>
  );
}

const nodeTypes = { runNode: RunNodeView } as unknown as NodeTypes;

class GraphErrorBoundary extends Component<
  { fallback: ReactNode; children: ReactNode },
  { hasError: boolean }
> {
  state = { hasError: false };

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Fallback list view is rendered by the boundary; no user-facing stack traces.
  }

  render() {
    if (this.state.hasError) {
      return this.props.fallback;
    }
    return this.props.children;
  }
}

export interface GraphListViewProps {
  nodes: ResolvedGraphNode[];
  currentId?: GraphNodeId | null;
  selectedNodeId?: GraphNodeId | null;
  onSelect?: (id: GraphNodeId) => void;
}

export function GraphListView({
  nodes,
  currentId = null,
  selectedNodeId = null,
  onSelect,
}: GraphListViewProps) {
  return (
    <ol className={styles.listView} data-testid="graph-list-view" aria-label="运行图列表视图">
      {nodes.map((node, index) => {
        const meta = STATUS_META[node.status];
        const isCurrent = currentId === node.id;
        const isSelected = selectedNodeId === node.id;
        const isBypass = node.id === 'recover';
        return (
          <li key={node.id}>
            <button
              type="button"
              className={cx(
                styles.listItem,
                isCurrent && styles.listItemCurrent,
                isSelected && styles.listItemSelected,
              )}
              onClick={() => onSelect?.(node.id)}
              data-testid={`graph-list-node-${node.id}`}
              aria-label={`${index + 1}. ${node.name} ${node.label}，${meta.label}`}
            >
              <span className={styles.listIndex}>{index + 1}</span>
              <span className={styles.listBody}>
                <span className={styles.listTop}>
                  <span className={styles.listName}>{node.name}</span>
                  <span className={styles.listLabel}>
                    {node.label}
                    {isBypass ? ' · 旁路' : ''}
                  </span>
                  <span className={cx(styles.listPill, meta.pillClass)}>{meta.label}</span>
                  <span className={cx(styles.listDuration, 'mono')}>
                    {formatDuration(node.durationMs)}
                  </span>
                </span>
                <span className={cx(styles.listTool, 'mono')}>{node.toolCall}</span>
                <span className={styles.listSummary}>{node.summary}</span>
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

export interface RunGraphProps {
  timeline: GraphTimelineStep[] | null;
  hasActiveRun: boolean;
}

const MAIN_NODE_WIDTH = 196;
const RECOVER_NODE_WIDTH = 104;
const NODE_GAP = 56;
const RECOVER_X = 240;
const MAIN_X = 4;

export function RunGraph({ timeline, hasActiveRun }: RunGraphProps) {
  const graphTimeline = timeline ?? [];
  const timelineKey = graphTimeline.map((step) => `${step.nodeId}:${step.status}`).join('|');
  const total = graphTimeline.length;

  const [stepIndex, setStepIndex] = useState(total);
  const [selectedNodeId, setSelectedNodeId] = useState<GraphNodeId | null>(
    hasActiveRun && total > 0 ? graphTimeline[total - 1].nodeId : null,
  );
  const [playing, setPlaying] = useState(false);
  const [viewMode, setViewMode] = useState<'graph' | 'list'>('graph');

  useEffect(() => {
    const nextTotal = graphTimeline.length;
    setStepIndex(nextTotal);
    setSelectedNodeId(
      hasActiveRun && nextTotal > 0 ? graphTimeline[nextTotal - 1].nodeId : null,
    );
    setPlaying(false);
    // Reset playback only when the underlying persisted timeline changes.
  }, [timelineKey, hasActiveRun]);

  useEffect(() => {
    if (!playing || !hasActiveRun) {
      return;
    }
    if (stepIndex >= total) {
      setPlaying(false);
      return;
    }
    const timer = window.setTimeout(() => {
      const next = Math.min(total, stepIndex + 1);
      setStepIndex(next);
      setSelectedNodeId(graphTimeline[next - 1]?.nodeId ?? null);
      if (next >= total) {
        setPlaying(false);
      }
    }, 850);
    return () => window.clearTimeout(timer);
  }, [playing, hasActiveRun, stepIndex, total, graphTimeline]);

  const nodes = useMemo(
    () => resolveGraphNodes(graphTimeline, stepIndex),
    [graphTimeline, stepIndex],
  );

  const currentId: GraphNodeId | null = useMemo(() => {
    if (!hasActiveRun || stepIndex <= 0 || total === 0) {
      return null;
    }
    return graphTimeline[Math.min(stepIndex, total) - 1]?.nodeId ?? null;
  }, [graphTimeline, hasActiveRun, stepIndex, total]);

  const reachedIds = useMemo(
    () => graphTimeline.slice(0, stepIndex).map((step) => step.nodeId),
    [graphTimeline, stepIndex],
  );

  const handleSelectNode = useCallback((id: GraphNodeId) => {
    setPlaying(false);
    setSelectedNodeId(id);
  }, []);

  const moveToStep = useCallback(
    (next: number) => {
      setPlaying(false);
      const bounded = Math.max(0, Math.min(total, next));
      setStepIndex(bounded);
      setSelectedNodeId(bounded > 0 ? (graphTimeline[bounded - 1]?.nodeId ?? null) : null);
    },
    [graphTimeline, total],
  );

  const togglePlay = useCallback(() => {
    if (!hasActiveRun || total === 0) {
      return;
    }
    if (playing) {
      setPlaying(false);
      return;
    }
    if (stepIndex >= total) {
      setStepIndex(0);
      setSelectedNodeId(null);
    }
    setPlaying(true);
  }, [hasActiveRun, playing, stepIndex, total]);

  const resetReplay = useCallback(() => {
    setPlaying(false);
    setStepIndex(0);
    setSelectedNodeId(null);
  }, []);

  const rfNodes = useMemo<RunGraphNode[]>(
    () =>
      nodes.map((node) => {
        const mainIndex = GRAPH_MAIN_ORDER.indexOf(node.id);
        const isRecover = node.id === 'recover';
        const position = isRecover
          ? { x: RECOVER_X, y: 4 * NODE_GAP }
          : { x: MAIN_X, y: (mainIndex < 0 ? 0 : mainIndex) * NODE_GAP };
        return {
          id: node.id,
          type: 'runNode',
          position,
          draggable: false,
          connectable: false,
          selectable: false,
          style: { width: isRecover ? RECOVER_NODE_WIDTH : MAIN_NODE_WIDTH },
          data: {
            node,
            isCurrent: currentId === node.id,
            isSelected: selectedNodeId === node.id,
            onSelect: handleSelectNode,
          },
        };
      }),
    [nodes, currentId, selectedNodeId, handleSelectNode],
  );

  const rfEdges = useMemo<Edge[]>(() => {
    const reachedSet = new Set(reachedIds);
    const isEdgeActive = (source: GraphNodeId, target: GraphNodeId) => {
      return reachedSet.has(source) && reachedSet.has(target);
    };
    const makeEdge = (
      id: string,
      source: GraphNodeId,
      target: GraphNodeId,
      options: {
        sourceHandle?: string;
        targetHandle?: string;
        type?: 'straight' | 'smoothstep';
        label?: string;
      } = {},
    ): Edge => {
      const active = isEdgeActive(source, target);
      const color = active ? '#0F766E' : '#D4D4CE';
      return {
        id,
        source,
        target,
        sourceHandle: options.sourceHandle ?? 'out',
        targetHandle: options.targetHandle ?? 'in',
        type: options.type ?? 'straight',
        label: options.label,
        animated: false,
        selectable: false,
        deletable: false,
        focusable: false,
        labelStyle: options.label
          ? { fontSize: 9, fill: active ? '#0F766E' : '#8A9199', fontWeight: 500 }
          : undefined,
        labelBgStyle: options.label ? { fill: '#FFFFFF', fillOpacity: 1 } : undefined,
        labelBgPadding: options.label ? [2, 2] : undefined,
        labelBgBorderRadius: options.label ? 4 : undefined,
        style: { stroke: color, strokeWidth: active ? 1.8 : 1.2 },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color,
          width: 14,
          height: 14,
        },
      };
    };

    const edges: Edge[] = [];
    for (let index = 0; index < GRAPH_MAIN_ORDER.length - 1; index += 1) {
      const source = GRAPH_MAIN_ORDER[index];
      const target = GRAPH_MAIN_ORDER[index + 1];
      edges.push(makeEdge(`edge-${source}-${target}`, source, target));
    }
    edges.push(
      makeEdge('edge-verify-recover', 'verify', 'recover', {
        sourceHandle: 'out-right',
        targetHandle: 'in-left',
        type: 'smoothstep',
      }),
    );
    edges.push(
      makeEdge('edge-recover-plan', 'recover', 'plan', {
        sourceHandle: 'out-top',
        targetHandle: 'in-right',
        type: 'smoothstep',
        label: '回到规划',
      }),
    );
    return edges;
  }, [reachedIds]);

  const selectedNode = selectedNodeId
    ? (nodes.find((node) => node.id === selectedNodeId) ?? null)
    : null;
  const selectedStatusMeta = selectedNode ? STATUS_META[selectedNode.status] : null;

  const listView = (
    <GraphListView
      nodes={nodes}
      currentId={currentId}
      selectedNodeId={selectedNodeId}
      onSelect={handleSelectNode}
    />
  );

  return (
    <div className={styles.root} data-testid="run-graph" data-readonly="true">
      <div className={styles.toolbar}>
        <span className={styles.readonlyBadge}>
          <SafetyCertificateOutlined aria-hidden="true" />
          只读 · 固定流程
        </span>
        <div className={styles.viewToggle} role="group" aria-label="运行图视图切换">
          <button
            type="button"
            className={cx(styles.toggleBtn, viewMode === 'graph' && styles.toggleBtnActive)}
            onClick={() => setViewMode('graph')}
            aria-pressed={viewMode === 'graph'}
            data-testid="graph-view-graph"
          >
            <ApartmentOutlined aria-hidden="true" />
            运行图
          </button>
          <button
            type="button"
            className={cx(styles.toggleBtn, viewMode === 'list' && styles.toggleBtnActive)}
            onClick={() => setViewMode('list')}
            aria-pressed={viewMode === 'list'}
            data-testid="graph-view-list"
          >
            <UnorderedListOutlined aria-hidden="true" />
            列表视图
          </button>
        </div>
      </div>

      {viewMode === 'graph' ? (
        <div className={styles.graphCanvas} data-testid="graph-canvas">
          <GraphErrorBoundary fallback={listView}>
            <ReactFlow
              nodes={rfNodes}
              edges={rfEdges}
              nodeTypes={nodeTypes}
              fitView
              fitViewOptions={{ padding: 0.06, maxZoom: 1 }}
              minZoom={0.6}
              maxZoom={1.1}
              proOptions={{ hideAttribution: true }}
              nodesDraggable={READONLY_FLOW_FLAGS.nodesDraggable}
              nodesConnectable={READONLY_FLOW_FLAGS.nodesConnectable}
              elementsSelectable={READONLY_FLOW_FLAGS.elementsSelectable}
              edgesFocusable={READONLY_FLOW_FLAGS.edgesFocusable}
              nodesFocusable={READONLY_FLOW_FLAGS.nodesFocusable}
              connectOnClick={READONLY_FLOW_FLAGS.connectOnClick}
              panOnDrag={READONLY_FLOW_FLAGS.panOnDrag}
              zoomOnScroll={READONLY_FLOW_FLAGS.zoomOnScroll}
              zoomOnPinch={READONLY_FLOW_FLAGS.zoomOnPinch}
              zoomOnDoubleClick={READONLY_FLOW_FLAGS.zoomOnDoubleClick}
              deleteKeyCode={READONLY_FLOW_FLAGS.deleteKeyCode}
              selectionKeyCode={READONLY_FLOW_FLAGS.selectionKeyCode}
              multiSelectionKeyCode={READONLY_FLOW_FLAGS.multiSelectionKeyCode}
              preventScrolling={false}
            />
          </GraphErrorBoundary>
        </div>
      ) : (
        <div className={styles.listWrap} data-testid="graph-list-wrap">
          {listView}
        </div>
      )}

      {hasActiveRun && total > 0 ? (
        <div className={styles.playback} data-testid="replay-controls">
          <div className={styles.playbackButtons}>
            <Button
              size="small"
              icon={<StepBackwardOutlined />}
              onClick={() => moveToStep(stepIndex - 1)}
              disabled={stepIndex <= 0}
              aria-label="上一步"
              data-testid="replay-prev"
            >
              上一步
            </Button>
            <Button
              size="small"
              icon={playing ? <PauseCircleOutlined /> : <PlayCircleOutlined />}
              onClick={togglePlay}
              aria-label={playing ? '暂停' : '播放'}
              data-testid="replay-play"
            >
              {playing ? '暂停' : '播放'}
            </Button>
            <Button
              size="small"
              icon={<StepForwardOutlined />}
              onClick={() => moveToStep(stepIndex + 1)}
              disabled={stepIndex >= total}
              aria-label="下一步"
              data-testid="replay-next"
            >
              下一步
            </Button>
            <Button
              size="small"
              icon={<ReloadOutlined />}
              onClick={resetReplay}
              aria-label="重置回放"
              data-testid="replay-reset"
            >
              重置
            </Button>
          </div>
          <span className={styles.stepLabel} data-testid="replay-step">
            步骤 {stepIndex}/{total}
          </span>
        </div>
      ) : (
        <p className={styles.emptyHint} data-testid="graph-empty-hint">
          固定 LangGraph 流程 · 发起采购后将在这里逐步点亮。
        </p>
      )}

      <div className={styles.detail} data-testid="node-detail">
        {selectedNode && selectedStatusMeta ? (
          <>
            <div className={styles.detailHeader}>
              <div className={styles.detailTitle}>
                <span className={styles.detailName}>{selectedNode.name}</span>
                <span className={styles.detailLabel}>{selectedNode.label}</span>
              </div>
              <span className={cx(styles.detailPill, selectedStatusMeta.pillClass)}>
                {selectedStatusMeta.label}
              </span>
            </div>
            <dl className={styles.detailGrid}>
              <div>
                <dt>耗时</dt>
                <dd className="mono">{formatDuration(selectedNode.durationMs)}</dd>
              </div>
              <div>
                <dt>工具调用</dt>
                <dd className="mono">{selectedNode.toolCall}</dd>
              </div>
            </dl>
            <p className={styles.detailSummary}>{selectedNode.summary}</p>
          </>
        ) : (
          <p className={styles.detailEmpty}>
            点击节点查看安全摘要（状态、耗时、工具调用与校验/审批中断说明）。
          </p>
        )}
      </div>

      {!hasActiveRun && (
        <p className={styles.metaNote}>
          节点：{Object.values(GRAPH_NODE_META).map((item) => item.name).join(' → ')}
        </p>
      )}
    </div>
  );
}
