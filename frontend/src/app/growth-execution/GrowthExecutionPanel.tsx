"use client";

// P4-M16 增长执行编排与任务闭环工作台。
// 所有数据来自真实接口：计划、任务、状态历史、跨模块关联（内容/优化/活动/平台版本/排期/发布记录）。
// 不使用 mock 数据，不伪造发布结果，也不提供任何预算修改或自动投放入口。
import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { getCurrentPayload, payloadCanAction } from "@/lib/auth";
import { useBrands } from "@/components/use-brands";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

// P4-M29：实验决策 → 执行计划 → 任务证据 → 效果复盘闭环接口
const CLOSED_LOOP_API = "/api/v1/growth-experiment-effect";

type Labels = {
  plan_status: Record<string, string>;
  task_status: Record<string, string>;
  task_type: Record<string, string>;
  priority: Record<string, string>;
};

type TaskCounts = Record<string, number> & {
  total: number;
  unassigned: number;
  overdue: number;
  completed: number;
  cancelled: number;
};

type Overview = {
  brand_id: string;
  generated_at: string;
  plans: TaskCounts & { pending_start: number; pending_review: number; in_progress: number; draft: number };
  tasks: TaskCounts & { due_soon: number; blocked: number };
  linked_decision_count: number;
  notes: string[];
  labels: Labels;
};

type DecisionRef = {
  id: string;
  decision_type: string;
  decision_type_label: string;
  target_type: string;
  target_label: string;
  recommendation: string;
  priority: string;
  confidence: string;
  status: string;
  decided_by: string | null;
  decided_at: string | null;
  evidence_snapshot: Record<string, unknown>;
};

type PlanRow = {
  id: string;
  brand_id: string;
  decision_id: string;
  campaign_id: string | null;
  campaign_name: string | null;
  plan_name: string;
  objective: string;
  execution_scope: string;
  priority: string;
  priority_label: string;
  status: string;
  status_label: string;
  start_at: string | null;
  due_at: string | null;
  overdue: boolean;
  owner_user_id: string | null;
  owner_name: string | null;
  unassigned: boolean;
  notes: string;
  decision_snapshot: Record<string, unknown>;
  decision: DecisionRef | null;
  created_by: string;
  approved_by: string | null;
  approved_at: string | null;
  completed_at: string | null;
  cancelled_at: string | null;
  cancel_reason: string;
  created_at: string;
  updated_at: string;
  task_counts: TaskCounts;
  progress: number | null;
  history?: HistoryRow[];
};

type HistoryRow = {
  id: string;
  action: string;
  from_status: string | null;
  to_status: string | null;
  actor: string;
  note: string;
  payload: Record<string, unknown>;
  created_at: string;
};

type TaskRow = {
  id: string;
  brand_id: string;
  execution_plan_id: string;
  plan_name: string | null;
  task_type: string;
  task_type_label: string;
  title: string;
  description: string;
  priority: string;
  priority_label: string;
  status: string;
  status_label: string;
  owner_user_id: string | null;
  owner_name: string | null;
  unassigned: boolean;
  due_at: string | null;
  overdue: boolean;
  content_asset_id: string | null;
  content_asset_title: string | null;
  content_version_id: string | null;
  seo_optimization_task_id: string | null;
  seo_task: { id: string; opportunity_type: string; task_status: string; priority: string } | null;
  campaign_id: string | null;
  campaign_name: string | null;
  platform_variant_id: string | null;
  platform: string | null;
  external_reference: string | null;
  completion_note: string;
  result_summary: string;
  blocked_reason: string;
  cancel_reason: string;
  template_key: string | null;
  sequence: number;
  created_by: string;
  started_at: string | null;
  completed_by: string | null;
  completed_at: string | null;
  cancelled_at: string | null;
  created_at: string;
  updated_at: string;
  history?: HistoryRow[];
};

type PlanList = { items: PlanRow[]; total: number; page: number; page_size: number };
type TaskList = { items: TaskRow[]; total: number; page: number; page_size: number; status_counts: TaskCounts };

type DecisionList = { items: DecisionRef[]; total: number };

type LinksPayload = {
  task_id: string;
  plan: { id: string; plan_name: string; status: string; due_at: string | null } | null;
  decision: {
    id: string;
    decision_type: string;
    decision_type_label: string;
    status: string;
    confidence: string;
    recommendation: string;
    evidence_snapshot: Record<string, unknown>;
    decided_by: string | null;
    decided_at: string | null;
  } | null;
  content_asset: {
    id: string;
    title: string;
    status: string;
    current_version: number;
    canonical_url: string | null;
    published_at: string | null;
  } | null;
  content_version: {
    id: string;
    asset_id: string;
    version: number;
    status: string;
    change_note: string | null;
    created_at: string;
  } | null;
  seo_task: {
    id: string;
    opportunity_type: string;
    task_status: string;
    priority: string;
    content_asset_id: string | null;
    source_page_url: string | null;
    updated_at: string;
  } | null;
  campaign: { id: string; name: string; status: string; start_at: string; end_at: string } | null;
  platform_variant: {
    id: string;
    platform: string;
    current_version: number;
    review_status: string;
  } | null;
  schedules: Array<{
    id: string;
    platform: string;
    scheduled_at: string;
    schedule_status: string;
    publish_mode: string;
    publishing_record_id: string | null;
    last_error_code: string | null;
    last_error_message: string | null;
  }>;
  publishing_records: Array<{
    id: string;
    platform: string;
    publish_mode: string;
    publish_status: string;
    external_url: string | null;
    published_at: string | null;
    last_error_code: string | null;
    last_error_message: string | null;
    attempts: number;
  }>;
  notes: string[];
};

// P4-M29：执行任务 → 实验快照 → 效果复盘
type TaskEvidence = {
  id: string;
  task_id: string;
  execution_plan_id: string;
  growth_decision_id: string;
  experiment_id: string;
  result_snapshot_id: string;
  snapshot_version: number;
  experiment_version: number;
  evidence_state: "sufficient" | "insufficient";
  review_decision: string | null;
  linked_by: string;
  created_at: string;
};

type EffectReview = {
  id: string;
  task_id: string;
  status: "computed" | "unavailable" | "insufficient";
  outcome: "success" | "failure" | "no_significant_change" | "evidence_insufficient";
  outcome_label: string;
  baseline_metrics: Record<string, unknown>;
  observed_metrics: Record<string, unknown>;
  metric_definitions: Record<string, unknown>;
  observation_window_start: string;
  observation_window_end: string;
  data_source: string;
  causality_boundary: string;
  limitations: string[];
  conclusion: string;
  reviewed_by: string;
  created_at: string;
};

const EFFECT_STATUS_LABELS: Record<string, string> = {
  computed: "已计算",
  unavailable: "数据不可用",
  insufficient: "证据不足",
};

type TabKey = "overview" | "plans" | "board" | "mine" | "links" | "history";

const TABS: Array<{ key: TabKey; label: string }> = [
  { key: "overview", label: "执行总览" },
  { key: "plans", label: "执行计划" },
  { key: "board", label: "任务看板" },
  { key: "mine", label: "我的任务" },
  { key: "links", label: "跨模块执行关联" },
  { key: "history", label: "执行历史与复盘" },
];

const BOARD_COLUMNS = ["pending", "assigned", "in_progress", "blocked", "review_required", "completed"];

const TASK_TYPES = [
  "content_research",
  "content_create",
  "content_revise",
  "seo_optimize",
  "geo_optimize",
  "content_review",
  "platform_adapt",
  "publish_prepare",
  "publish_execute",
  "analytics_review",
  "other",
];

const FALLBACK_LABELS: Labels = {
  plan_status: {
    draft: "草稿",
    pending_review: "待启动确认",
    in_progress: "进行中",
    completed: "已完成",
    cancelled: "已取消",
  },
  task_status: {
    pending: "待分派",
    assigned: "已分派",
    in_progress: "进行中",
    blocked: "阻塞",
    review_required: "待审核",
    completed: "已完成",
    cancelled: "已取消",
  },
  task_type: {
    content_research: "内容研究",
    content_create: "内容生产",
    content_revise: "内容修改",
    seo_optimize: "SEO 优化",
    geo_optimize: "GEO 优化",
    content_review: "内容审核",
    platform_adapt: "平台适配",
    publish_prepare: "发布准备",
    publish_execute: "发布执行",
    analytics_review: "数据复盘",
    other: "其他",
  },
  priority: { high: "高", medium: "中", low: "低" },
};

type ActionForm = { taskId: string; action: "block" | "cancel" | "complete" | "review_hold"; note: string };

function isoDay(offset: number): string {
  const date = new Date();
  date.setDate(date.getDate() + offset);
  return date.toISOString().slice(0, 10);
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  return new Date(value).toLocaleString("zh-CN");
}

function formatProgress(value: number | null | undefined): string {
  if (value === null || value === undefined) return "未开始";
  return `${(Number(value) * 100).toFixed(0)}%`;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function isForbidden(error: unknown): boolean {
  const message = errorMessage(error);
  return message.includes("403") || message.includes("无权限") || message.includes("RBAC");
}

export default function GrowthExecutionPanel() {
  const { brands, brandId, setBrandId, loading: brandsLoading, error: brandsError } = useBrands();
  const [tab, setTab] = useState<TabKey>("overview");
  const [range, setRange] = useState({ start: isoDay(-30), end: isoDay(30) });

  const [overview, setOverview] = useState<Overview | null>(null);
  const [plans, setPlans] = useState<PlanList | null>(null);
  const [tasks, setTasks] = useState<TaskList | null>(null);
  const [myTasks, setMyTasks] = useState<TaskList | null>(null);
  const [decisions, setDecisions] = useState<DecisionList | null>(null);

  const [planStatus, setPlanStatus] = useState("");
  const [planOwner, setPlanOwner] = useState("");
  const [planOverdue, setPlanOverdue] = useState(false);
  const [planPage, setPlanPage] = useState(1);

  const [taskStatus, setTaskStatus] = useState("");
  const [taskType, setTaskType] = useState("");
  const [taskOwner, setTaskOwner] = useState("");
  const [taskOverdue, setTaskOverdue] = useState(false);
  const [taskPage, setTaskPage] = useState(1);
  const [mineOverdue, setMineOverdue] = useState(false);
  const [mineUnassigned, setMineUnassigned] = useState(false);

  const [links, setLinks] = useState<LinksPayload | null>(null);
  const [linkTaskId, setLinkTaskId] = useState("");
  // P4-M29 闭环：任务证据与效果复盘
  const [taskEvidence, setTaskEvidence] = useState<TaskEvidence[]>([]);
  const [effectReview, setEffectReview] = useState<EffectReview | null>(null);
  const [evidenceLoading, setEvidenceLoading] = useState(false);
  const [evidenceError, setEvidenceError] = useState("");
  const [effectMessage, setEffectMessage] = useState("");
  const [effectSubmitting, setEffectSubmitting] = useState(false);
  const [effectWindowDays, setEffectWindowDays] = useState("7");
  const [historyPlan, setHistoryPlan] = useState<PlanRow | null>(null);
  const [historyTask, setHistoryTask] = useState<TaskRow | null>(null);

  const [actionForm, setActionForm] = useState<ActionForm | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [forbidden, setForbidden] = useState(false);
  const [loading, setLoading] = useState(false);

  const [planForm, setPlanForm] = useState({
    decision_id: "",
    plan_name: "",
    objective: "",
    execution_scope: "content",
    priority: "high",
    start_at: isoDay(0),
    due_at: isoDay(30),
    apply_template: true,
  });
  const [taskForm, setTaskForm] = useState({
    execution_plan_id: "",
    task_type: "content_create",
    title: "",
    description: "",
    priority: "medium",
    due_at: isoDay(7),
    content_asset_id: "",
    seo_optimization_task_id: "",
  });

  const canEdit = payloadCanAction("generate_content");
  const canApprove = payloadCanAction("publish_content");
  const currentUserId = getCurrentPayload()?.sub || "";
  const labels = overview?.labels || FALLBACK_LABELS;

  const planQuery = useMemo(() => {
    const params = new URLSearchParams({
      brand_id: brandId,
      page: String(planPage),
      page_size: "10",
      sort: "created_at",
      direction: "desc",
    });
    if (planStatus) params.set("status", planStatus);
    if (planOwner) params.set("owner", planOwner);
    if (planOverdue) params.set("overdue", "true");
    if (range.start && range.end) {
      params.set("date_from", range.start);
      params.set("date_to", range.end);
    }
    return params.toString();
  }, [brandId, planPage, planStatus, planOwner, planOverdue, range.start, range.end]);

  const taskQuery = useMemo(() => {
    const params = new URLSearchParams({
      brand_id: brandId,
      page: String(taskPage),
      page_size: "30",
      sort: "due_at",
      direction: "asc",
    });
    if (taskStatus) params.set("status", taskStatus);
    if (taskType) params.set("task_type", taskType);
    if (taskOwner) params.set("owner", taskOwner);
    if (taskOverdue) params.set("overdue", "true");
    return params.toString();
  }, [brandId, taskPage, taskStatus, taskType, taskOwner, taskOverdue]);

  const loadOverview = useCallback(async () => {
    if (!brandId) return;
    const query = new URLSearchParams({ brand_id: brandId });
    if (range.start && range.end) {
      query.set("date_from", range.start);
      query.set("date_to", range.end);
    }
    const data = await apiFetch<Overview>(`/api/v1/growth-execution/overview?${query.toString()}`);
    setOverview(data);
  }, [brandId, range.start, range.end]);

  const loadPlans = useCallback(async () => {
    if (!brandId) return;
    const data = await apiFetch<PlanList>(`/api/v1/growth-execution/plans?${planQuery}`);
    setPlans(data);
  }, [brandId, planQuery]);

  const loadTasks = useCallback(async () => {
    if (!brandId) return;
    const data = await apiFetch<TaskList>(`/api/v1/growth-execution/tasks?${taskQuery}`);
    setTasks(data);
  }, [brandId, taskQuery]);

  const loadMyTasks = useCallback(async () => {
    if (!brandId) return;
    const params = new URLSearchParams({
      brand_id: brandId,
      page: "1",
      page_size: "50",
      sort: "due_at",
      direction: "asc",
      owner: mineUnassigned ? "unassigned" : "me",
    });
    if (mineOverdue) params.set("overdue", "true");
    const data = await apiFetch<TaskList>(`/api/v1/growth-execution/tasks?${params.toString()}`);
    setMyTasks(data);
  }, [brandId, mineOverdue, mineUnassigned]);

  const refreshAll = useCallback(async () => {
    setLoading(true);
    setError("");
    setForbidden(false);
    try {
      await Promise.all([loadOverview(), loadPlans(), loadTasks(), loadMyTasks()]);
    } catch (err) {
      if (isForbidden(err)) {
        setForbidden(true);
      } else {
        setError(errorMessage(err));
      }
    } finally {
      setLoading(false);
    }
  }, [loadOverview, loadPlans, loadTasks, loadMyTasks]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  const loadDecisions = async () => {
    if (!brandId || decisions) return;
    try {
      const data = await apiFetch<DecisionList>(
        `/api/v1/growth-performance/decisions?brand_id=${brandId}&status=approved&page_size=100`,
      );
      setDecisions(data);
    } catch (err) {
      setMessage(`已批准决策加载失败：${errorMessage(err)}`);
    }
  };

  const createPlan = async () => {
    if (!brandId) return;
    setMessage("");
    if (!planForm.decision_id) {
      setMessage("请选择一个已批准的增长决策");
      return;
    }
    if (!planForm.plan_name.trim()) {
      setMessage("请填写计划名称");
      return;
    }
    try {
      const result = await apiFetch<{ plan: PlanRow; tasks: TaskRow[]; template_applied: boolean }>(
        "/api/v1/growth-execution/plans",
        {
          method: "POST",
          body: JSON.stringify({
            brand_id: brandId,
            decision_id: planForm.decision_id,
            plan_name: planForm.plan_name,
            objective: planForm.objective,
            execution_scope: planForm.execution_scope,
            priority: planForm.priority,
            start_at: `${planForm.start_at}T00:00:00+00:00`,
            due_at: `${planForm.due_at}T00:00:00+00:00`,
            apply_template: planForm.apply_template,
          }),
        },
      );
      setMessage(
        result.template_applied
          ? `执行计划已创建（草稿），并生成 ${result.tasks.length} 条建议任务`
          : "执行计划已创建（草稿）",
      );
      setPlanForm((prev) => ({ ...prev, plan_name: "", objective: "" }));
      await refreshAll();
    } catch (err) {
      setMessage(`创建计划失败：${errorMessage(err)}`);
    }
  };

  const createTask = async () => {
    if (!brandId) return;
    setMessage("");
    if (!taskForm.execution_plan_id) {
      setMessage("请选择执行计划");
      return;
    }
    if (!taskForm.title.trim()) {
      setMessage("请填写任务标题");
      return;
    }
    try {
      await apiFetch("/api/v1/growth-execution/tasks", {
        method: "POST",
        body: JSON.stringify({
          brand_id: brandId,
          execution_plan_id: taskForm.execution_plan_id,
          task_type: taskForm.task_type,
          title: taskForm.title,
          description: taskForm.description,
          priority: taskForm.priority,
          due_at: taskForm.due_at ? `${taskForm.due_at}T00:00:00+00:00` : null,
          content_asset_id: taskForm.content_asset_id || null,
          seo_optimization_task_id: taskForm.seo_optimization_task_id || null,
        }),
      });
      setMessage("任务已创建");
      setTaskForm((prev) => ({ ...prev, title: "", description: "" }));
      await refreshAll();
    } catch (err) {
      setMessage(`创建任务失败：${errorMessage(err)}`);
    }
  };

  const planAction = async (planId: string, action: string) => {
    setMessage("");
    try {
      await apiFetch(`/api/v1/growth-execution/plans/${planId}/${action}`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      setMessage("执行计划状态已更新");
      await refreshAll();
      if (historyPlan?.id === planId) {
        await openPlanHistory(planId);
      }
    } catch (err) {
      setMessage(`计划操作失败：${errorMessage(err)}`);
    }
  };

  const taskAction = async (taskId: string, action: string, body?: Record<string, unknown>) => {
    setMessage("");
    try {
      await apiFetch(`/api/v1/growth-execution/tasks/${taskId}/${action}`, {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
      setActionForm(null);
      setMessage("任务状态已更新");
      await Promise.all([loadOverview(), loadTasks(), loadMyTasks()]);
    } catch (err) {
      setMessage(`任务操作失败：${errorMessage(err)}`);
    }
  };

  const submitActionForm = async () => {
    if (!actionForm) return;
    const note = actionForm.note.trim();
    if (actionForm.action === "block" || actionForm.action === "cancel") {
      if (!note) {
        setMessage("阻塞或取消任务必须填写原因");
        return;
      }
    }
    if (actionForm.action === "block") {
      await taskAction(actionForm.taskId, "block", { note, hold_status: "blocked" });
    } else if (actionForm.action === "review_hold") {
      if (!note) {
        setMessage("转待审核必须填写说明");
        return;
      }
      await taskAction(actionForm.taskId, "block", { note, hold_status: "review_required" });
    } else if (actionForm.action === "cancel") {
      await taskAction(actionForm.taskId, "cancel", { note });
    } else {
      await taskAction(actionForm.taskId, "complete", {
        completion_note: note,
        result_summary: note,
      });
    }
  };

  const openPlanHistory = async (planId: string) => {
    setMessage("");
    try {
      const detail = await apiFetch<PlanRow>(`/api/v1/growth-execution/plans/${planId}`);
      setHistoryPlan(detail);
      setHistoryTask(null);
    } catch (err) {
      setMessage(`计划历史加载失败：${errorMessage(err)}`);
    }
  };

  const openTaskHistory = async (taskId: string) => {
    setMessage("");
    try {
      const detail = await apiFetch<TaskRow>(`/api/v1/growth-execution/tasks/${taskId}`);
      setHistoryTask(detail);
      setHistoryPlan(null);
    } catch (err) {
      setMessage(`任务历史加载失败：${errorMessage(err)}`);
    }
  };

  const openLinks = async (taskId: string) => {
    setMessage("");
    setTaskEvidence([]);
    setEffectReview(null);
    setEvidenceError("");
    setEffectMessage("");
    if (!taskId) {
      setLinks(null);
      return;
    }
    try {
      const data = await apiFetch<LinksPayload>(`/api/v1/growth-execution/tasks/${taskId}/links`);
      setLinks(data);
    } catch (err) {
      setMessage(`关联信息加载失败：${errorMessage(err)}`);
    }
    void loadTaskEvidence(taskId);
  };

  // P4-M29：读取任务绑定的实验证据快照与已有复盘结果（均由服务端校验品牌归属）
  const loadTaskEvidence = async (taskId: string) => {
    setEvidenceLoading(true);
    setEvidenceError("");
    try {
      const [evidence, reviews] = await Promise.all([
        apiFetch<{ items?: TaskEvidence[] }>(`${CLOSED_LOOP_API}/tasks/${taskId}/evidence`),
        apiFetch<{ items?: EffectReview[] }>(`${CLOSED_LOOP_API}/effect-reviews?task_id=${taskId}`),
      ]);
      setTaskEvidence(Array.isArray(evidence?.items) ? evidence.items : []);
      const items = Array.isArray(reviews?.items) ? reviews.items : [];
      setEffectReview(items.length > 0 ? items[0] : null);
    } catch (err) {
      setEvidenceError(`实验证据加载失败：${errorMessage(err)}`);
    } finally {
      setEvidenceLoading(false);
    }
  };

  // P4-M29：提交效果复盘。缺少数据时后端返回 unavailable/insufficient，前端只如实展示。
  const submitEffectReview = async () => {
    if (!linkTaskId || effectSubmitting) return;
    const days = Number(effectWindowDays);
    if (!Number.isFinite(days) || days < 1 || days > 90) {
      setEffectMessage("观测窗口需为 1-90 天");
      return;
    }
    setEffectSubmitting(true);
    setEffectMessage("");
    try {
      const review = await apiFetch<EffectReview>(`${CLOSED_LOOP_API}/tasks/${linkTaskId}/effect-review`, {
        method: "POST",
        body: JSON.stringify({ window_days: days }),
      });
      setEffectReview(review);
      setEffectMessage(`效果复盘已生成：${review.outcome_label}`);
    } catch (err) {
      setEffectMessage(`效果复盘失败：${errorMessage(err)}`);
    } finally {
      setEffectSubmitting(false);
    }
  };

  const boardGroups = useMemo(() => {
    const groups: Record<string, TaskRow[]> = {};
    for (const key of BOARD_COLUMNS) groups[key] = [];
    for (const task of tasks?.items || []) {
      if (groups[task.status]) groups[task.status].push(task);
    }
    return groups;
  }, [tasks]);

  if (brandsLoading) return <LoadingState label="品牌加载中…" />;
  if (brandsError) return <ErrorState message={brandsError} onRetry={() => void refreshAll()} />;
  if (brands.length === 0) {
    return <EmptyState label="还没有可访问的品牌" hint="请先创建品牌后再编排增长执行" />;
  }
  if (forbidden) {
    return <EmptyState label="无访问权限" hint="当前账号没有该品牌的执行工作台查看权限（需要 content.view）" />;
  }
  if (error) return <ErrorState message={error} onRetry={() => void refreshAll()} />;

  const renderTaskActions = (task: TaskRow) => {
    if (!canEdit) return <span className="text-[11px] text-slate-400">只读权限</span>;
    const buttons: Array<{ label: string; onClick: () => void }> = [];
    if (task.status === "pending") {
      buttons.push({ label: "领取", onClick: () => void taskAction(task.id, "claim") });
      if (currentUserId) {
        buttons.push({
          label: "分派给我",
          onClick: () => void taskAction(task.id, "assign", { owner_user_id: currentUserId }),
        });
      }
    }
    if (task.status === "assigned") {
      buttons.push({ label: "开始", onClick: () => void taskAction(task.id, "start") });
    }
    if (task.status === "in_progress") {
      buttons.push({
        label: "完成",
        onClick: () => setActionForm({ taskId: task.id, action: "complete", note: "" }),
      });
      buttons.push({
        label: "阻塞",
        onClick: () => setActionForm({ taskId: task.id, action: "block", note: "" }),
      });
      buttons.push({
        label: "转待审核",
        onClick: () => setActionForm({ taskId: task.id, action: "review_hold", note: "" }),
      });
    }
    if (task.status === "blocked" || task.status === "review_required") {
      buttons.push({ label: "恢复", onClick: () => void taskAction(task.id, "resume") });
      buttons.push({
        label: "完成",
        onClick: () => setActionForm({ taskId: task.id, action: "complete", note: "" }),
      });
    }
    if (task.status !== "completed" && task.status !== "cancelled") {
      buttons.push({
        label: "取消",
        onClick: () => setActionForm({ taskId: task.id, action: "cancel", note: "" }),
      });
    }
    return (
      <div className="flex flex-wrap gap-1">
        {buttons.map((button) => (
          <button key={button.label} className="btn-ghost" onClick={button.onClick}>
            {button.label}
          </button>
        ))}
        <button className="btn-ghost" onClick={() => void openTaskHistory(task.id)}>
          历史
        </button>
        <button
          className="btn-ghost"
          onClick={() => {
            setLinkTaskId(task.id);
            setTab("links");
            void openLinks(task.id);
          }}
        >
          关联
        </button>
      </div>
    );
  };

  const renderActionForm = (task: TaskRow) => {
    if (!actionForm || actionForm.taskId !== task.id) return null;
    const title =
      actionForm.action === "complete"
        ? "填写完成说明"
        : actionForm.action === "cancel"
          ? "填写取消原因（必填）"
          : "填写处理说明（必填）";
    return (
      <div className="mt-2 space-y-1 rounded-lg bg-slate-50 p-2">
        <textarea
          className="input w-full"
          rows={2}
          placeholder={title}
          aria-label={title}
          value={actionForm.note}
          onChange={(event) => setActionForm({ ...actionForm, note: event.target.value })}
        />
        <div className="flex gap-2">
          <button className="btn" onClick={() => void submitActionForm()}>
            确认
          </button>
          <button className="btn-ghost" onClick={() => setActionForm(null)}>
            取消
          </button>
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-4">
      <header className="card">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold">增长执行编排与任务闭环</h1>
            <p className="text-xs text-slate-500 mt-1">
              已批准决策 → 执行计划 → 执行任务 → 内容生产/优化 → 审核 → 发布 → 复盘；不自动改预算、不自动投放、不伪造发布结果。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              className="input w-48"
              value={brandId}
              onChange={(event) => {
                // P4-M29：切换品牌必须清理上一品牌的关联与证据/复盘数据，避免串品牌展示
                setBrandId(event.target.value);
                setLinks(null);
                setLinkTaskId("");
                setTaskEvidence([]);
                setEffectReview(null);
                setEffectMessage("");
              }}
              aria-label="选择品牌"
            >
              {brands.map((brand) => (
                <option key={brand.id} value={brand.id}>
                  {brand.name}
                </option>
              ))}
            </select>
            <input
              type="date"
              className="input w-40"
              value={range.start}
              onChange={(event) => setRange((prev) => ({ ...prev, start: event.target.value }))}
              aria-label="开始日期"
            />
            <input
              type="date"
              className="input w-40"
              value={range.end}
              onChange={(event) => setRange((prev) => ({ ...prev, end: event.target.value }))}
              aria-label="结束日期"
            />
            <button className="btn-ghost" onClick={() => void refreshAll()} disabled={loading}>
              刷新
            </button>
          </div>
        </div>
        {message && <p className="mt-2 text-xs text-brand break-all">{message}</p>}
      </header>

      <nav className="flex flex-wrap gap-2">
        {TABS.map((item) => (
          <button
            key={item.key}
            onClick={() => {
              setTab(item.key);
              if (item.key === "plans") void loadDecisions();
            }}
            className={`rounded-lg px-3 py-1.5 text-sm border ${
              tab === item.key
                ? "bg-brand text-white border-brand"
                : "bg-white text-slate-600 border-slate-300 hover:bg-slate-100"
            }`}
          >
            {item.label}
          </button>
        ))}
      </nav>

      {loading && <LoadingState label="执行数据加载中…" />}

      {!loading && tab === "overview" && (
        <section className="space-y-3">
          {!overview ? (
            <EmptyState label="暂无执行总览数据" hint="创建执行计划后这里会显示真实统计" />
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                {[
                  { label: "执行计划总数", value: overview.plans.total },
                  { label: "待启动计划", value: overview.plans.pending_start },
                  { label: "进行中计划", value: overview.plans.in_progress },
                  { label: "已完成计划", value: overview.plans.completed },
                  { label: "逾期任务", value: overview.tasks.overdue },
                  { label: "阻塞任务", value: overview.tasks.blocked },
                  { label: "未分派任务", value: overview.tasks.unassigned },
                  { label: "关联决策数", value: overview.linked_decision_count },
                ].map((item) => (
                  <div key={item.label} className="card">
                    <div className="text-xs text-slate-500">{item.label}</div>
                    <div className="text-2xl font-bold">{item.value}</div>
                  </div>
                ))}
              </div>
              <div className="card">
                <h2 className="text-sm font-semibold">任务状态分布</h2>
                <div className="mt-2 flex flex-wrap gap-3 text-xs text-slate-600">
                  {Object.entries(labels.task_status).map(([key, label]) => (
                    <span key={key}>
                      {label}：{overview.tasks[key] ?? 0}
                    </span>
                  ))}
                  <span>即将到期（3 天内）：{overview.tasks.due_soon}</span>
                </div>
                <p className="mt-2 text-[11px] text-slate-400">
                  数据更新时间：{formatDate(overview.generated_at)}
                </p>
                <ul className="mt-2 list-disc pl-5 text-[11px] text-slate-500">
                  {overview.notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              </div>
            </>
          )}
        </section>
      )}

      {!loading && tab === "plans" && (
        <section className="space-y-3">
          {canEdit ? (
            <div className="card space-y-2">
              <h2 className="text-sm font-semibold">从已批准决策创建执行计划</h2>
              <div className="grid gap-2 md:grid-cols-2">
                <select
                  className="input"
                  value={planForm.decision_id}
                  onChange={(event) => setPlanForm((prev) => ({ ...prev, decision_id: event.target.value }))}
                  aria-label="选择已批准决策"
                >
                  <option value="">选择已批准决策</option>
                  {(decisions?.items || []).map((decision) => (
                    <option key={decision.id} value={decision.id}>
                      {decision.decision_type_label} · {decision.target_label || decision.recommendation.slice(0, 20)}
                    </option>
                  ))}
                </select>
                <input
                  className="input"
                  placeholder="计划名称"
                  aria-label="计划名称"
                  value={planForm.plan_name}
                  onChange={(event) => setPlanForm((prev) => ({ ...prev, plan_name: event.target.value }))}
                />
                <input
                  className="input"
                  placeholder="执行目标"
                  aria-label="执行目标"
                  value={planForm.objective}
                  onChange={(event) => setPlanForm((prev) => ({ ...prev, objective: event.target.value }))}
                />
                <select
                  className="input"
                  value={planForm.execution_scope}
                  onChange={(event) => setPlanForm((prev) => ({ ...prev, execution_scope: event.target.value }))}
                  aria-label="执行范围"
                >
                  <option value="content">内容</option>
                  <option value="seo_geo">SEO/GEO</option>
                  <option value="data">数据核查</option>
                  <option value="mixed">混合</option>
                </select>
                <select
                  className="input"
                  value={planForm.priority}
                  onChange={(event) => setPlanForm((prev) => ({ ...prev, priority: event.target.value }))}
                  aria-label="计划优先级"
                >
                  {Object.entries(labels.priority).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
                <label className="flex items-center gap-2 text-xs text-slate-600">
                  <input
                    type="checkbox"
                    checked={planForm.apply_template}
                    onChange={(event) => setPlanForm((prev) => ({ ...prev, apply_template: event.target.checked }))}
                  />
                  按决策类型生成建议任务（可再编辑/删除）
                </label>
                <input
                  type="date"
                  className="input"
                  value={planForm.start_at}
                  onChange={(event) => setPlanForm((prev) => ({ ...prev, start_at: event.target.value }))}
                  aria-label="计划开始日期"
                />
                <input
                  type="date"
                  className="input"
                  value={planForm.due_at}
                  onChange={(event) => setPlanForm((prev) => ({ ...prev, due_at: event.target.value }))}
                  aria-label="计划截止日期"
                />
              </div>
              <button className="btn" onClick={() => void createPlan()}>
                创建执行计划
              </button>
            </div>
          ) : (
            <p className="text-xs text-slate-500">当前账号没有创建执行计划的权限（需要 content.edit）。</p>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <select
              className="input w-40"
              value={planStatus}
              onChange={(event) => {
                setPlanStatus(event.target.value);
                setPlanPage(1);
              }}
              aria-label="计划状态筛选"
            >
              <option value="">全部状态</option>
              {Object.entries(labels.plan_status).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
            <select
              className="input w-44"
              value={planOwner}
              onChange={(event) => {
                setPlanOwner(event.target.value);
                setPlanPage(1);
              }}
              aria-label="计划负责人筛选"
            >
              <option value="">全部负责人</option>
              <option value="me">我的计划</option>
              <option value="unassigned">未分派</option>
            </select>
            <label className="flex items-center gap-2 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={planOverdue}
                onChange={(event) => {
                  setPlanOverdue(event.target.checked);
                  setPlanPage(1);
                }}
              />
              只看逾期计划
            </label>
            <span className="text-xs text-slate-400">共 {plans?.total ?? 0} 个计划</span>
          </div>

          {canEdit && (
            <div className="card space-y-2">
              <h2 className="text-sm font-semibold">新增执行任务</h2>
              <div className="grid gap-2 md:grid-cols-2">
                <select
                  className="input"
                  value={taskForm.execution_plan_id}
                  onChange={(event) => setTaskForm((prev) => ({ ...prev, execution_plan_id: event.target.value }))}
                  aria-label="选择执行计划"
                >
                  <option value="">选择执行计划</option>
                  {(plans?.items || [])
                    .filter((plan) => plan.status !== "completed" && plan.status !== "cancelled")
                    .map((plan) => (
                      <option key={plan.id} value={plan.id}>
                        {plan.plan_name}
                      </option>
                    ))}
                </select>
                <select
                  className="input"
                  value={taskForm.task_type}
                  onChange={(event) => setTaskForm((prev) => ({ ...prev, task_type: event.target.value }))}
                  aria-label="任务类型"
                >
                  {TASK_TYPES.map((value) => (
                    <option key={value} value={value}>
                      {labels.task_type[value] || value}
                    </option>
                  ))}
                </select>
                <input
                  className="input"
                  placeholder="任务标题"
                  aria-label="任务标题"
                  value={taskForm.title}
                  onChange={(event) => setTaskForm((prev) => ({ ...prev, title: event.target.value }))}
                />
                <input
                  className="input"
                  placeholder="任务说明"
                  aria-label="任务说明"
                  value={taskForm.description}
                  onChange={(event) => setTaskForm((prev) => ({ ...prev, description: event.target.value }))}
                />
                <input
                  className="input"
                  placeholder="关联内容资产 ID（可选）"
                  aria-label="关联内容资产"
                  value={taskForm.content_asset_id}
                  onChange={(event) => setTaskForm((prev) => ({ ...prev, content_asset_id: event.target.value }))}
                />
                <input
                  className="input"
                  placeholder="关联 SEO/GEO 优化任务 ID（可选）"
                  aria-label="关联优化任务"
                  value={taskForm.seo_optimization_task_id}
                  onChange={(event) =>
                    setTaskForm((prev) => ({ ...prev, seo_optimization_task_id: event.target.value }))
                  }
                />
                <input
                  type="date"
                  className="input"
                  value={taskForm.due_at}
                  onChange={(event) => setTaskForm((prev) => ({ ...prev, due_at: event.target.value }))}
                  aria-label="任务截止日期"
                />
                <select
                  className="input"
                  value={taskForm.priority}
                  onChange={(event) => setTaskForm((prev) => ({ ...prev, priority: event.target.value }))}
                  aria-label="任务优先级"
                >
                  {Object.entries(labels.priority).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
              <button className="btn" onClick={() => void createTask()}>
                创建任务
              </button>
            </div>
          )}

          {!plans || plans.items.length === 0 ? (
            <EmptyState
              label="该范围内没有执行计划"
              hint="先从「增长表现 → 资源决策」批准一条决策，再回到这里创建执行计划"
            />
          ) : (
            <div className="card overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-xs text-slate-500 text-left">
                  <tr>
                    <th className="py-2 pr-3">计划</th>
                    <th className="py-2 pr-3">来源决策</th>
                    <th className="py-2 pr-3">目标活动</th>
                    <th className="py-2 pr-3">负责人</th>
                    <th className="py-2 pr-3">时间范围</th>
                    <th className="py-2 pr-3">进度</th>
                    <th className="py-2 pr-3">状态</th>
                    <th className="py-2">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {plans.items.map((plan) => (
                    <tr key={plan.id} className="border-t border-slate-100 align-top">
                      <td className="py-2 pr-3">
                        <div className="font-medium">{plan.plan_name}</div>
                        <div className="text-[11px] text-slate-400">
                          {plan.objective || "未填写执行目标"} · 优先级 {plan.priority_label}
                        </div>
                      </td>
                      <td className="py-2 pr-3">
                        {plan.decision ? (
                          <>
                            <div>{plan.decision.decision_type_label}</div>
                            <div className="text-[11px] text-slate-400">
                              可信度 {plan.decision.confidence}
                            </div>
                          </>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="py-2 pr-3">{plan.campaign_name || "未关联活动"}</td>
                      <td className="py-2 pr-3">
                        {plan.owner_user_id ? plan.owner_name || plan.owner_user_id.slice(0, 8) : "未分派"}
                      </td>
                      <td className="py-2 pr-3 text-xs">
                        {formatDate(plan.start_at)} ~ {formatDate(plan.due_at)}
                        {plan.overdue && <span className="ml-1 text-red-600">已逾期</span>}
                      </td>
                      <td className="py-2 pr-3">
                        {formatProgress(plan.progress)}
                        <div className="text-[11px] text-slate-400">
                          {plan.task_counts.completed}/{plan.task_counts.total} 完成，{plan.task_counts.overdue} 逾期
                        </div>
                      </td>
                      <td className="py-2 pr-3">{plan.status_label}</td>
                      <td className="py-2">
                        <div className="flex flex-wrap gap-1">
                          {canEdit && plan.status === "draft" && (
                            <button className="btn-ghost" onClick={() => void planAction(plan.id, "submit")}>
                              提交
                            </button>
                          )}
                          {canApprove && (plan.status === "draft" || plan.status === "pending_review") && (
                            <button className="btn-ghost" onClick={() => void planAction(plan.id, "start")}>
                              启动
                            </button>
                          )}
                          {canApprove && plan.status === "in_progress" && (
                            <button className="btn-ghost" onClick={() => void planAction(plan.id, "complete")}>
                              完成
                            </button>
                          )}
                          {canApprove && plan.status !== "completed" && plan.status !== "cancelled" && (
                            <button className="btn-ghost" onClick={() => void planAction(plan.id, "cancel")}>
                              取消
                            </button>
                          )}
                          <button className="btn-ghost" onClick={() => void openPlanHistory(plan.id)}>
                            历史
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="mt-2 flex items-center gap-2 text-xs text-slate-500">
                <button
                  className="btn-ghost"
                  disabled={planPage <= 1}
                  onClick={() => setPlanPage((page) => Math.max(1, page - 1))}
                >
                  上一页
                </button>
                <span>
                  第 {plans.page} 页 / 共 {plans.total} 条
                </span>
                <button
                  className="btn-ghost"
                  disabled={planPage * plans.page_size >= plans.total}
                  onClick={() => setPlanPage((page) => page + 1)}
                >
                  下一页
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {!loading && (tab === "board" || tab === "mine") && (
        <section className="space-y-3">
          {tab === "board" ? (
            <div className="flex flex-wrap items-center gap-2">
              <select
                className="input w-36"
                value={taskStatus}
                onChange={(event) => {
                  setTaskStatus(event.target.value);
                  setTaskPage(1);
                }}
                aria-label="任务状态筛选"
              >
                <option value="">全部状态</option>
                {Object.entries(labels.task_status).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
              <select
                className="input w-40"
                value={taskType}
                onChange={(event) => {
                  setTaskType(event.target.value);
                  setTaskPage(1);
                }}
                aria-label="任务类型筛选"
              >
                <option value="">全部类型</option>
                {TASK_TYPES.map((value) => (
                  <option key={value} value={value}>
                    {labels.task_type[value] || value}
                  </option>
                ))}
              </select>
              <select
                className="input w-40"
                value={taskOwner}
                onChange={(event) => {
                  setTaskOwner(event.target.value);
                  setTaskPage(1);
                }}
                aria-label="任务负责人筛选"
              >
                <option value="">全部负责人</option>
                <option value="me">我的任务</option>
                <option value="unassigned">未分派</option>
              </select>
              <label className="flex items-center gap-2 text-xs text-slate-600">
                <input
                  type="checkbox"
                  checked={taskOverdue}
                  onChange={(event) => {
                    setTaskOverdue(event.target.checked);
                    setTaskPage(1);
                  }}
                />
                只看逾期任务
              </label>
              <span className="text-xs text-slate-400">共 {tasks?.total ?? 0} 个任务</span>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-2 text-xs text-slate-600">
                <input
                  type="checkbox"
                  checked={mineOverdue}
                  onChange={(event) => setMineOverdue(event.target.checked)}
                />
                只看逾期
              </label>
              <label className="flex items-center gap-2 text-xs text-slate-600">
                <input
                  type="checkbox"
                  checked={mineUnassigned}
                  onChange={(event) => setMineUnassigned(event.target.checked)}
                />
                查看待领取任务
              </label>
              <span className="text-xs text-slate-400">共 {myTasks?.total ?? 0} 个任务</span>
            </div>
          )}

          {tab === "board" && tasks && (
            <div className="flex flex-wrap gap-2 text-[11px] text-slate-500">
              {Object.entries(tasks.status_counts).map(([key, value]) => (
                <span key={key} className="rounded bg-slate-100 px-2 py-1">
                  {(labels.task_status[key] || key)}：{value}
                </span>
              ))}
            </div>
          )}

          {tab === "board" ? (
            !tasks || tasks.items.length === 0 ? (
              <EmptyState label="没有符合条件的任务" hint="调整筛选条件，或先在执行计划里创建任务" />
            ) : (
              <div className="grid gap-3 md:grid-cols-3">
                {BOARD_COLUMNS.map((column) => (
                  <div key={column} className="card space-y-2">
                    <h3 className="text-sm font-semibold">
                      {labels.task_status[column] || column}（{boardGroups[column]?.length || 0}）
                    </h3>
                    {(boardGroups[column] || []).length === 0 ? (
                      <p className="text-xs text-slate-400">暂无任务</p>
                    ) : (
                      boardGroups[column].map((task) => (
                        <div key={task.id} className="rounded-lg border border-slate-200 p-2">
                          <div className="text-sm font-medium">{task.title}</div>
                          <div className="text-[11px] text-slate-400">
                            {task.task_type_label} · {task.plan_name || "未关联计划"}
                          </div>
                          <div className="mt-1 text-[11px] text-slate-500">
                            {task.owner_user_id ? task.owner_name || "已分派" : "未分派"} · 截止{" "}
                            {formatDate(task.due_at)}
                            {task.overdue && <span className="ml-1 text-red-600">已逾期</span>}
                          </div>
                          <div className="mt-1">{renderTaskActions(task)}</div>
                          {renderActionForm(task)}
                        </div>
                      ))
                    )}
                  </div>
                ))}
              </div>
            )
          ) : !myTasks || myTasks.items.length === 0 ? (
            <EmptyState
              label={mineUnassigned ? "没有待领取任务" : "当前没有分配给你的任务"}
              hint="可以在任务看板中领取待分派任务"
            />
          ) : (
            <div className="card overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-xs text-slate-500 text-left">
                  <tr>
                    <th className="py-2 pr-3">任务</th>
                    <th className="py-2 pr-3">类型</th>
                    <th className="py-2 pr-3">状态</th>
                    <th className="py-2 pr-3">负责人</th>
                    <th className="py-2 pr-3">截止</th>
                    <th className="py-2">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {myTasks.items.map((task) => (
                    <tr key={task.id} className="border-t border-slate-100 align-top">
                      <td className="py-2 pr-3">
                        <div className="font-medium">{task.title}</div>
                        <div className="text-[11px] text-slate-400">{task.plan_name || "未关联计划"}</div>
                      </td>
                      <td className="py-2 pr-3">{task.task_type_label}</td>
                      <td className="py-2 pr-3">{task.status_label}</td>
                      <td className="py-2 pr-3">{task.owner_user_id ? task.owner_name || "已分派" : "未分派"}</td>
                      <td className="py-2 pr-3 text-xs">
                        {formatDate(task.due_at)}
                        {task.overdue && <span className="ml-1 text-red-600">已逾期</span>}
                      </td>
                      <td className="py-2">
                        {renderTaskActions(task)}
                        {renderActionForm(task)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {tab === "board" && tasks && tasks.items.length > 0 && (
            <div className="flex items-center gap-2 text-xs text-slate-500">
              <button
                className="btn-ghost"
                disabled={taskPage <= 1}
                onClick={() => setTaskPage((page) => Math.max(1, page - 1))}
              >
                上一页
              </button>
              <span>
                第 {tasks.page} 页 / 共 {tasks.total} 条
              </span>
              <button
                className="btn-ghost"
                disabled={taskPage * tasks.page_size >= tasks.total}
                onClick={() => setTaskPage((page) => page + 1)}
              >
                下一页
              </button>
            </div>
          )}
        </section>
      )}

      {!loading && tab === "links" && (
        <section className="space-y-3">
          <div className="card flex flex-wrap items-center gap-2">
            <select
              className="input w-96"
              value={linkTaskId}
              onChange={(event) => {
                setLinkTaskId(event.target.value);
                void openLinks(event.target.value);
              }}
              aria-label="选择执行任务"
            >
              <option value="">选择执行任务查看关联</option>
              {(tasks?.items || []).map((task) => (
                <option key={task.id} value={task.id}>
                  {task.title}（{task.status_label}）
                </option>
              ))}
            </select>
            <button className="btn-ghost" onClick={() => void openLinks(linkTaskId)}>
              加载关联
            </button>
          </div>

          {!links ? (
            <EmptyState label="尚未选择任务" hint="选择任务后展示内容资产、优化任务、活动、平台版本、排期与发布记录" />
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              <div className="card space-y-1">
                <h2 className="text-sm font-semibold">来源决策（只读）</h2>
                {links.decision ? (
                  <>
                    <p className="text-sm">
                      {links.decision.decision_type_label} · 状态 {links.decision.status} · 可信度{" "}
                      {links.decision.confidence}
                    </p>
                    <p className="text-xs text-slate-500">{links.decision.recommendation}</p>
                    <pre className="max-h-32 overflow-auto rounded bg-slate-50 p-2 text-[11px]">
                      {JSON.stringify(links.decision.evidence_snapshot, null, 2)}
                    </pre>
                    <p className="text-[11px] text-slate-400">证据快照在创建计划时固化，不可修改。</p>
                  </>
                ) : (
                  <p className="text-xs text-slate-400">未关联决策</p>
                )}
              </div>

              <div className="card space-y-2" data-testid="task-evidence-card">
                <h2 className="text-sm font-semibold">实验证据与效果复盘</h2>
                {evidenceError && (
                  <ErrorState message={evidenceError} onRetry={() => void loadTaskEvidence(linkTaskId)} />
                )}
                {evidenceLoading && <LoadingState label="实验证据加载中…" />}
                {!evidenceLoading && !evidenceError && taskEvidence.length === 0 && (
                  <EmptyState
                    label="该任务尚未绑定实验证据"
                    hint="只有从实验决策创建的计划任务才能追溯实验快照"
                  />
                )}
                {!evidenceLoading && taskEvidence.length > 0 && (
                  <ul className="space-y-1 text-xs text-slate-600" data-testid="task-evidence-list">
                    {taskEvidence.map((item) => (
                      <li key={item.id} className="rounded border border-slate-100 p-2">
                        实验 {item.experiment_id} · 快照 {item.result_snapshot_id} v{item.snapshot_version}
                        {" · "}实验版本 v{item.experiment_version}
                        <div className="text-slate-500">
                          证据状态：{item.evidence_state === "sufficient" ? "充分" : "不足"}
                          {" · "}复核结论：{item.review_decision || "—"}
                          {" · "}关联人 {item.linked_by} · {formatDate(item.created_at)}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}

                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <label>
                    观测窗口（天）
                    <input
                      className="input w-20 ml-1"
                      aria-label="观测窗口天数"
                      value={effectWindowDays}
                      onChange={(event) => setEffectWindowDays(event.target.value)}
                    />
                  </label>
                  <button
                    className="btn-ghost"
                    disabled={effectSubmitting || taskEvidence.length === 0}
                    data-testid="effect-review-submit"
                    onClick={() => void submitEffectReview()}
                  >
                    {effectSubmitting ? "复盘中…" : effectReview ? "重新复盘" : "生成效果复盘"}
                  </button>
                </div>
                {effectMessage && (
                  <p className="text-xs text-slate-600" data-testid="effect-review-message">{effectMessage}</p>
                )}

                {effectReview && (
                  <div className="space-y-1 text-xs" data-testid="effect-review-panel">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className="rounded border border-slate-200 px-2 py-0.5"
                        data-testid="effect-review-status"
                      >{EFFECT_STATUS_LABELS[effectReview.status] || effectReview.status}</span>
                      <span
                        className="rounded border border-slate-200 px-2 py-0.5"
                        data-testid="effect-review-outcome"
                      >{effectReview.outcome_label}</span>
                    </div>
                    <p data-testid="effect-review-conclusion">{effectReview.conclusion}</p>
                    <p className="text-slate-500">
                      观测窗口：{formatDate(effectReview.observation_window_start)} →{" "}
                      {formatDate(effectReview.observation_window_end)} · 数据来源：{effectReview.data_source}
                    </p>
                    <pre className="max-h-40 overflow-auto rounded bg-slate-50 p-2 text-[11px]">
                      {JSON.stringify({ baseline: effectReview.baseline_metrics, observed: effectReview.observed_metrics, definitions: effectReview.metric_definitions }, null, 2)}
                    </pre>
                    <p className="text-[11px] text-slate-500" data-testid="effect-review-causality">
                      {effectReview.causality_boundary}
                    </p>
                    {effectReview.limitations.length > 0 && (
                      <ul className="list-disc pl-4 text-slate-500">
                        {effectReview.limitations.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </div>

              <div className="card space-y-1">
                <h2 className="text-sm font-semibold">内容资产与版本</h2>
                {links.content_asset ? (
                  <>
                    <p className="text-sm">{links.content_asset.title}</p>
                    <p className="text-xs text-slate-500">
                      状态 {links.content_asset.status} · 当前版本 v{links.content_asset.current_version}
                    </p>
                    <p className="text-xs text-slate-500">
                      发布 URL：{links.content_asset.canonical_url || "未记录"}
                    </p>
                  </>
                ) : (
                  <p className="text-xs text-slate-400">未关联内容资产</p>
                )}
                {links.content_version ? (
                  <p className="text-xs text-slate-500">
                    关联版本 v{links.content_version.version}（{links.content_version.status}）
                  </p>
                ) : (
                  <p className="text-xs text-slate-400">未关联内容版本</p>
                )}
              </div>

              <div className="card space-y-1">
                <h2 className="text-sm font-semibold">SEO/GEO 优化任务（M13）</h2>
                {links.seo_task ? (
                  <>
                    <p className="text-sm">
                      {links.seo_task.opportunity_type} · 状态 {links.seo_task.task_status}
                    </p>
                    <p className="text-xs text-slate-500">
                      页面：{links.seo_task.source_page_url || "未记录"} · 优先级 {links.seo_task.priority}
                    </p>
                    <p className="text-[11px] text-slate-400">
                      优化任务状态由 M13 独立维护，本任务状态不会覆盖它。
                    </p>
                  </>
                ) : (
                  <p className="text-xs text-slate-400">未关联优化任务</p>
                )}
              </div>

              <div className="card space-y-1">
                <h2 className="text-sm font-semibold">活动与平台版本</h2>
                <p className="text-xs text-slate-500">
                  活动：{links.campaign ? `${links.campaign.name}（${links.campaign.status}）` : "未关联"}
                </p>
                <p className="text-xs text-slate-500">
                  平台版本：
                  {links.platform_variant
                    ? `${links.platform_variant.platform} v${links.platform_variant.current_version}（审核 ${links.platform_variant.review_status}）`
                    : "未关联"}
                </p>
              </div>

              <div className="card space-y-1">
                <h2 className="text-sm font-semibold">发布排期（M10）</h2>
                {links.schedules.length === 0 ? (
                  <p className="text-xs text-slate-400">暂无排期记录</p>
                ) : (
                  <ul className="space-y-1 text-xs text-slate-600">
                    {links.schedules.map((item) => (
                      <li key={item.id}>
                        {item.platform} · {formatDate(item.scheduled_at)} · {item.schedule_status} ·{" "}
                        {item.publish_mode}
                        {item.last_error_code && (
                          <span className="text-red-600">（失败 {item.last_error_code}）</span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="card space-y-1">
                <h2 className="text-sm font-semibold">发布记录（M07）</h2>
                {links.publishing_records.length === 0 ? (
                  <p className="text-xs text-slate-400">暂无发布记录</p>
                ) : (
                  <ul className="space-y-1 text-xs text-slate-600">
                    {links.publishing_records.map((item) => (
                      <li key={item.id}>
                        {item.platform} · {item.publish_status} · 尝试 {item.attempts} 次
                        {item.external_url && <> · {item.external_url}</>}
                        {item.last_error_message && (
                          <div className="text-red-600">失败原因：{item.last_error_message}</div>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="md:col-span-2">
                <ul className="list-disc pl-5 text-[11px] text-slate-500">
                  {links.notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}
        </section>
      )}

      {!loading && tab === "history" && (
        <section className="space-y-3">
          <div className="card flex flex-wrap items-center gap-2">
            <select
              className="input w-96"
              value={historyPlan?.id || ""}
              onChange={(event) => void openPlanHistory(event.target.value)}
              aria-label="选择执行计划查看历史"
            >
              <option value="">选择执行计划</option>
              {(plans?.items || []).map((plan) => (
                <option key={plan.id} value={plan.id}>
                  {plan.plan_name}
                </option>
              ))}
            </select>
            <select
              className="input w-96"
              value={historyTask?.id || ""}
              onChange={(event) => void openTaskHistory(event.target.value)}
              aria-label="选择执行任务查看历史"
            >
              <option value="">选择执行任务</option>
              {(tasks?.items || []).map((task) => (
                <option key={task.id} value={task.id}>
                  {task.title}
                </option>
              ))}
            </select>
          </div>

          {(historyPlan || historyTask) && (
            <div className="card space-y-2">
              <h2 className="text-sm font-semibold">
                {historyPlan ? `计划历史：${historyPlan.plan_name}` : `任务历史：${historyTask?.title}`}
              </h2>
              {historyPlan && (
                <div className="text-xs text-slate-500">
                  决策：{historyPlan.decision?.decision_type_label || "—"} · 进度{" "}
                  {formatProgress(historyPlan.progress)} · 状态 {historyPlan.status_label}
                  {historyPlan.approved_by && <> · 启动人 {historyPlan.approved_by}</>}
                </div>
              )}
              {historyTask && (
                <div className="text-xs text-slate-500">
                  完成说明：{historyTask.completion_note || "—"} · 执行结果：
                  {historyTask.result_summary || "—"} · 阻塞原因：{historyTask.blocked_reason || "—"}
                </div>
              )}
              {((historyPlan?.history || historyTask?.history) || []).length === 0 ? (
                <p className="text-xs text-slate-400">暂无历史记录</p>
              ) : (
                <ul className="space-y-1 text-xs text-slate-600">
                  {(historyPlan?.history || historyTask?.history || []).map((item) => (
                    <li key={item.id} className="rounded border border-slate-100 p-2">
                      <span className="font-medium">{item.action}</span>
                      {" · "}
                      {item.from_status || "—"} → {item.to_status || "—"}
                      {" · "}
                      {item.actor}
                      {" · "}
                      {formatDate(item.created_at)}
                      {item.note && <div className="text-slate-500">说明：{item.note}</div>}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
