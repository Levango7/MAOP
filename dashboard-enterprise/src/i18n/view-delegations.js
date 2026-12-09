export const messages = {
  en: {
    // ── List ──────────────────────────────────────────────────────
    'view.delegations.list.title': 'Delegation Chains',
    'view.delegations.list.empty': 'No delegations yet',
    'view.delegations.list.emptyHint': 'Delegations compiled via POST /api/engine/delegate appear here with their authorization chain.',
    'view.delegations.list.failedLoad': 'Failed to load delegations',
    'view.delegations.list.refresh': 'Refresh',

    // ── Columns ───────────────────────────────────────────────────
    'view.delegations.col.id': 'Delegation',
    'view.delegations.col.route': 'Delegator → Delegatee',
    'view.delegations.col.task': 'Task',
    'view.delegations.col.scopes': 'Scopes',
    'view.delegations.col.approval': 'Approval',
    'view.delegations.col.status': 'Status',
    'view.delegations.col.created': 'Created',
    'view.delegations.col.actions': 'Actions',

    // ── Status ────────────────────────────────────────────────────
    'view.delegations.status.compiled': 'Compiled',
    'view.delegations.status.dispatched': 'Dispatched',
    'view.delegations.status.completed': 'Completed',
    'view.delegations.status.failed': 'Failed',
    'view.delegations.status.unknown': 'Unknown',

    // ── Approval ──────────────────────────────────────────────────
    'view.delegations.approval.not_required': 'Not required',
    'view.delegations.approval.pending': 'Pending',
    'view.delegations.approval.approved': 'Approved',
    'view.delegations.approval.unknown': '—',

    // ── DAG ───────────────────────────────────────────────────────
    'view.delegations.dag.badge': 'DAG',
    'view.delegations.dag.node': 'Node',
    'view.delegations.detail.section.dag': 'Delegation DAG',
    'view.delegations.detail.dag.id': 'DAG ID',
    'view.delegations.detail.dag.failedLoad': 'Failed to load DAG nodes',

    // ── Actions ───────────────────────────────────────────────────
    'view.delegations.action.chain': 'Chain',
    'view.delegations.action.approve': 'Approve',
    'view.delegations.action.reject': 'Reject',
    'view.delegations.action.approving': 'Approving…',
    'view.delegations.action.rejecting': 'Rejecting…',
    'view.delegations.action.approveSuccess': 'Delegation approved and dispatched',
    'view.delegations.action.rejectSuccess': 'Delegation rejected',
    'view.delegations.action.failed': 'Action failed',
    'view.delegations.action.confirmReject': 'Reject this delegation? This cannot be undone.',

    // ── Detail drawer ─────────────────────────────────────────────
    'view.delegations.detail.title': 'Delegation Detail',
    'view.delegations.detail.failedLoad': 'Failed to load delegation',
    'view.delegations.detail.section.info': 'Spec',
    'view.delegations.detail.section.chain': 'Authorization Chain',
    'view.delegations.detail.section.events': 'Lifecycle Events',
    'view.delegations.detail.field.delegator': 'Delegator',
    'view.delegations.detail.field.delegatee': 'Delegatee',
    'view.delegations.detail.field.task': 'Task',
    'view.delegations.detail.field.scopes': 'Scopes',
    'view.delegations.detail.field.approval': 'Approval',
    'view.delegations.detail.field.status': 'Status',
    'view.delegations.detail.field.artifactOwner': 'Artifact owner',
    'view.delegations.detail.field.artifactId': 'Artifact hash',
    'view.delegations.detail.field.tenant': 'Tenant',
    'view.delegations.detail.field.usage': 'Usage (tokens)',
    'view.delegations.detail.field.cost': 'Cost (USD)',
    'view.delegations.detail.unpriced': 'Not priced',
    'view.delegations.detail.field.traceId': 'Trace ID',
    'view.delegations.detail.field.created': 'Created',
    'view.delegations.detail.field.updated': 'Updated',
    'view.delegations.detail.chain.root': 'root',
    'view.delegations.detail.chain.current': 'current',
    'view.delegations.detail.events.empty': 'No lifecycle events recorded',
    'view.delegations.detail.events.failedLoad': 'Failed to load events',
  },
  zh: {
    // ── List ──────────────────────────────────────────────────────
    'view.delegations.list.title': '委托链',
    'view.delegations.list.empty': '暂无委托',
    'view.delegations.list.emptyHint': '通过 POST /api/engine/delegate 编译的委托会连同其授权链显示在这里。',
    'view.delegations.list.failedLoad': '委托加载失败',
    'view.delegations.list.refresh': '刷新',

    // ── Columns ───────────────────────────────────────────────────
    'view.delegations.col.id': '委托',
    'view.delegations.col.route': '委托方 → 受托方',
    'view.delegations.col.task': '任务',
    'view.delegations.col.scopes': '授权范围',
    'view.delegations.col.approval': '审批',
    'view.delegations.col.status': '状态',
    'view.delegations.col.created': '创建时间',
    'view.delegations.col.actions': '操作',

    // ── Status ────────────────────────────────────────────────────
    'view.delegations.status.compiled': '已编译',
    'view.delegations.status.dispatched': '已派发',
    'view.delegations.status.completed': '已完成',
    'view.delegations.status.failed': '失败',
    'view.delegations.status.unknown': '未知',

    // ── Approval ──────────────────────────────────────────────────
    'view.delegations.approval.not_required': '无需审批',
    'view.delegations.approval.pending': '待审批',
    'view.delegations.approval.approved': '已批准',
    'view.delegations.approval.unknown': '—',

    // ── DAG ───────────────────────────────────────────────────────
    'view.delegations.dag.badge': 'DAG',
    'view.delegations.dag.node': '节点',
    'view.delegations.detail.section.dag': '委托 DAG',
    'view.delegations.detail.dag.id': 'DAG ID',
    'view.delegations.detail.dag.failedLoad': 'DAG 节点加载失败',

    // ── Actions ───────────────────────────────────────────────────
    'view.delegations.action.chain': '授权链',
    'view.delegations.action.approve': '批准',
    'view.delegations.action.reject': '拒绝',
    'view.delegations.action.approving': '批准中…',
    'view.delegations.action.rejecting': '拒绝中…',
    'view.delegations.action.approveSuccess': '委托已批准并派发',
    'view.delegations.action.rejectSuccess': '委托已拒绝',
    'view.delegations.action.failed': '操作失败',
    'view.delegations.action.confirmReject': '确认拒绝该委托？此操作不可撤销。',

    // ── Detail drawer ─────────────────────────────────────────────
    'view.delegations.detail.title': '委托详情',
    'view.delegations.detail.failedLoad': '委托加载失败',
    'view.delegations.detail.section.info': '委托规格',
    'view.delegations.detail.section.chain': '授权链',
    'view.delegations.detail.section.events': '生命周期事件',
    'view.delegations.detail.field.delegator': '委托方',
    'view.delegations.detail.field.delegatee': '受托方',
    'view.delegations.detail.field.task': '任务',
    'view.delegations.detail.field.scopes': '授权范围',
    'view.delegations.detail.field.approval': '审批',
    'view.delegations.detail.field.status': '状态',
    'view.delegations.detail.field.artifactOwner': '产物归属',
    'view.delegations.detail.field.artifactId': '产物哈希',
    'view.delegations.detail.field.tenant': '租户',
    'view.delegations.detail.field.usage': '用量（tokens）',
    'view.delegations.detail.field.cost': '成本（USD）',
    'view.delegations.detail.unpriced': '未计价',
    'view.delegations.detail.field.traceId': '追踪 ID',
    'view.delegations.detail.field.created': '创建时间',
    'view.delegations.detail.field.updated': '更新时间',
    'view.delegations.detail.chain.root': '根',
    'view.delegations.detail.chain.current': '当前',
    'view.delegations.detail.events.empty': '暂无生命周期事件',
    'view.delegations.detail.events.failedLoad': '事件加载失败',
  },
};
