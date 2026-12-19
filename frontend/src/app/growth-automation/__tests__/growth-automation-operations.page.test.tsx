// P4-M25 /growth-automation/operations 运维工作台测试。
// 边界：apiFetch 换成可计数桩，断言工作台使用真实运维接口数据、
// 健康等级与不可用原因正确展示、不同实体分别统计、失败分类与死信可见、
// 链路未关联时明确提示、重试原因必填、恢复按钮按后端权限载荷展示。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { storeAuth } from "@/lib/auth";
import GrowthAutomationOperationsPanel from "../operations/GrowthAutomationOperationsPanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: Record<string, unknown> }>,
  brands: [{ id: "brand-1", name: "测试品牌" }],
  level: "degraded",
  canRetry: true,
  traceLinked: true,
  retried: false,
  resolved: "",
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string }) => {
    const method = options?.method || "GET";
    state.calls.push({ url, method, body: options?.body ? JSON.parse(options.body) : undefined });
    if (url.startsWith("/api/v1/brands")) {
      return { items: state.brands, total: state.brands.length };
    }
    if (url.includes("/operations/overview")) return overviewPayload();
    if (url.includes("/operations/workers")) {
      return { items: workerRows(), summary: { total: 2, running: 1, stale: 1, stopped: 0 } };
    }
    if (url.includes("/operations/queues")) {
      return {
        entities: {
          arq_queue: { status: "ok", waiting: 3 },
          outbox_events: { pending: 2 },
          automation_runs: { failed: 1 },
          governance_runs: { failed: 1 },
        },
        workers: { total: 2 },
        timeouts: { total_stale_running: 1 },
        note: "ARQ 队列任务 / Outbox 事件 / M17 运行实例 / M16 执行任务 / M24 巡检执行属于不同实体，分别统计，不做总量相加。",
      };
    }
    if (url.includes("/operations/outbox")) return outboxPayload();
    if (/\/operations\/failures\/[^/]+\/retry$/.test(url)) {
      state.retried = true;
      return { result: { status_after: "pending" } };
    }
    if (/\/operations\/failures\/[^/]+\/resolve$/.test(url)) {
      state.resolved = String((options?.body ? JSON.parse(options.body) : {}).action || "");
      return { result: { recovery_state: "recovered" } };
    }
    if (url.includes("/operations/dead-letters")) {
      return { items: [failureRow({ failure_id: "dead-1", task_type: "governance_run", retry_count: 3 })] };
    }
    if (url.includes("/operations/failures")) {
      return { items: failureRows(), total: 2, permissions: { can_retry: state.canRetry, can_view: true } };
    }
    if (url.includes("/operations/traces/")) return tracePayload();
    if (url.includes("/operations/recovery-history")) {
      return {
        items: [
          {
            id: "rec-1",
            entity_type: "automation_run",
            entity_id: "run-1",
            action: "retry",
            status_before: "failed",
            status_after: "pending",
            result: "succeeded",
            reason: "瞬时故障已恢复",
            operator_user_id: "user:1",
            created_at: "2026-12-19T02:00:00+00:00",
          },
        ],
      };
    }
    throw new Error(`unexpected url ${url}`);
  }),
}));

function overviewPayload() {
  const unavailable = state.level === "unavailable";
  return {
    level: state.level,
    checked_at: "2026-12-19T02:00:00+00:00",
    evidence: {
      critical: state.level === "critical" ? ["失败任务 12 条超过阈值"] : [],
      degraded: state.level === "degraded" ? ["1 个 Worker 疑似失联"] : [],
      unavailable: unavailable ? ["Redis 队列指标不可用：连接失败"] : [],
    },
    workers: unavailable ? null : { total: 2, running: 1, stale: 1, stopped: 0 },
    queue: unavailable
      ? { status: "unavailable", reason: "Redis 连接失败" }
      : {
          status: "ok",
          waiting: 3,
          by_function: { "app.worker.tasks.publish": 2 },
          oldest_enqueued_at: "2026-12-19T01:40:00+00:00",
          oldest_wait_seconds: 1200,
          wait_distribution: { lt_1m: 1, "1m_5m": 1, "5m_30m": 1, gt_30m: 0 },
          note: "ARQ 队列指标",
        },
    outbox: {
      status: "ok",
      total: 20,
      pending: 2,
      claimed: 1,
      delivered: 15,
      skipped: 0,
      failed: 2,
      max_wait_seconds: 900,
      retry_distribution: { "0": 14, "1": 3, "2": 2, "3+": 1 },
      over_retry_limit: 1,
      by_event_type: { "content.published": { pending: 2, processed: 12, failed: 2 } },
    },
    failures: { total: 2, dead_letters: 1 },
    timeouts: {
      stale_running_threshold_seconds: 900,
      automation_runs: { stale_running: 1, lease_expired: 1, lease_seconds: 300 },
      governance_runs: { stale_running: 0, lease_expired: 0, lease_seconds: 300 },
      outbox_events: { lease_expired: 1, lease_seconds: 300 },
      total_stale_running: 1,
      total_lease_expired: 2,
    },
    recent_failures: failureRows(),
    recent_recoveries: [],
    data_collection: { database: true, redis: !unavailable, workers: true },
  };
}

function workerRows() {
  return [
    {
      instance_id: "host-a:1234:boot1",
      hostname: "host-a",
      pid: 1234,
      queue_name: "arq:queue",
      state: "running",
      started_at: "2026-12-19T01:00:00+00:00",
      last_heartbeat_at: "2026-12-19T01:59:00+00:00",
      last_activity_at: "2026-12-19T01:58:00+00:00",
      stopped_at: null,
      jobs_started: 10,
      jobs_succeeded: 8,
      jobs_failed: 2,
      last_error: "投递超时",
    },
    {
      instance_id: "host-b:5678:boot1",
      hostname: "host-b",
      pid: 5678,
      queue_name: "arq:queue",
      state: "stale",
      started_at: "2026-12-19T00:00:00+00:00",
      last_heartbeat_at: "2026-12-19T00:30:00+00:00",
      last_activity_at: "2026-12-19T00:29:00+00:00",
      stopped_at: null,
      jobs_started: 4,
      jobs_succeeded: 2,
      jobs_failed: 2,
      last_error: null,
    },
  ];
}

function outboxPayload() {
  const overview = overviewPayload();
  return {
    summary: overview.outbox,
    recent_failures: [
      {
        event_id: "event-1",
        event_type: "content.published",
        object_type: "content",
        object_id: "content-1",
        retry_count: 3,
        last_error: "目标服务 500",
      },
    ],
  };
}

function failureRow(overrides: Record<string, unknown> = {}) {
  return {
    failure_id: "run-1",
    entity_type: "automation_run",
    entity_id: "run-1",
    brand_id: "brand-1",
    task_type: "自动化运行",
    status: "failed",
    retry_count: 1,
    failure_class: "transient",
    error_summary: "模拟失败",
    last_error_at: "2026-12-19T01:50:00+00:00",
    finished_at: "2026-12-19T01:50:00+00:00",
    retryable: true,
    classification: "retryable",
    classification_reason: "可安全重试",
    recovery_state: null,
    related: {},
    ...overrides,
  };
}

function failureRows() {
  return [
    failureRow(),
    failureRow({
      failure_id: "gov-1",
      entity_type: "governance_run",
      entity_id: "gov-1",
      task_type: "巡检执行",
      retry_count: 3,
      retryable: false,
      classification: "manual_review",
      classification_reason: "已达重试上限，需人工确认执行结果",
      recovery_state: "pending_review",
    }),
  ];
}

function tracePayload() {
  if (!state.traceLinked) {
    return {
      trace_id: "run-1",
      root_kind: null,
      linked: false,
      unlinked_reason: "未找到与该 trace_id 关联的执行记录（不通过标题/创建人/时间猜测关联）",
      nodes: [],
    };
  }
  return {
    trace_id: "run-1",
    root_kind: "automation_run",
    linked: true,
    nodes: [
      { kind: "outbox_event", id: "event-1", status: "processed" },
      { kind: "automation_run", id: "run-1", status: "failed" },
    ],
    links: {
      business_entity: { object_type: "content", object_id: "content-1" },
      worker_id: "host-a:1234:boot1",
      worker_linked: true,
      arq_job_id: { linked: false, reason: "现有执行模型未持久化 ARQ job id" },
      idempotent_key: "m25-key-1",
    },
    attempts: 2,
    started_at: "2026-12-19T01:40:00+00:00",
    finished_at: "2026-12-19T01:50:00+00:00",
    final_status: "failed",
    recovery_actions: [],
  };
}

function loginAs(role: string) {
  const header = btoa(JSON.stringify({ alg: "none", typ: "JWT" }));
  const payload = btoa(
    JSON.stringify({
      sub: "1",
      role_code: role,
      is_super_admin: role === "super_admin",
      exp: Math.floor(Date.now() / 1000) + 3600,
    }),
  );
  storeAuth(`${header}.${payload}.sig`, "refresh");
}

function urlCalls(fragment: string) {
  return state.calls.filter((c) => c.url.includes(fragment));
}

beforeEach(() => {
  state.calls = [];
  state.brands = [{ id: "brand-1", name: "测试品牌" }];
  state.level = "degraded";
  state.canRetry = true;
  state.traceLinked = true;
  state.retried = false;
  state.resolved = "";
  loginAs("super_admin");
});

afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe("P4-M25 执行运维工作台", () => {
  it("使用真实运维接口渲染健康等级与指标", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getByTestId("operations-health-level")).toBeTruthy());
    expect(screen.getByTestId("operations-health-level").textContent).toContain("降级");
    const metrics = screen.getByTestId("operations-metrics");
    expect(within(metrics).getByText("失败任务")).toBeTruthy();
    expect(within(metrics).getByText("死信")).toBeTruthy();
    expect(urlCalls("/operations/overview?brand_id=brand-1").length).toBe(1);
    expect(urlCalls("/operations/queues?brand_id=brand-1").length).toBe(1);
  });

  it("展示健康证据与数据采集完整性", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getByTestId("operations-evidence")).toBeTruthy());
    const evidence = screen.getByTestId("operations-evidence");
    expect(within(evidence).getByText(/1 个 Worker 疑似失联/)).toBeTruthy();
    const collection = screen.getByTestId("operations-collection");
    expect(within(collection).getByText(/redis: 已采集/)).toBeTruthy();
  });

  it("数据不可用时显示 unavailable 与原因，不显示为健康", async () => {
    state.level = "unavailable";
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getByTestId("operations-unavailable")).toBeTruthy());
    expect(screen.getByTestId("operations-health-level").textContent).toContain("数据不可用");
    expect(screen.getByTestId("operations-unavailable").textContent).toContain("Redis 队列指标不可用");
    const metrics = screen.getByTestId("operations-metrics");
    expect(within(metrics).getAllByText("不可用").length).toBeGreaterThan(0);
  });

  it("Worker 列表区分在线与疑似失联并展示任务计数", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getAllByTestId("worker-item").length).toBe(2));
    const items = screen.getAllByTestId("worker-item");
    expect(within(items[0]).getByText("在线")).toBeTruthy();
    expect(within(items[0]).getByText("10/8/2")).toBeTruthy();
    expect(within(items[1]).getByText("疑似失联")).toBeTruthy();
  });

  it("队列按实体分别统计，不做总量相加", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getByTestId("operations-queues-json")).toBeTruthy());
    const raw = screen.getByTestId("operations-queues-json").textContent || "";
    expect(raw).toContain("arq_queue");
    expect(raw).toContain("outbox_events");
    expect(raw).toContain("governance_runs");
    expect(raw).toContain("不做总量相加");
    expect(Object.keys(JSON.parse(raw))).toEqual(["entities", "workers", "timeouts", "note"]);
  });

  it("Outbox 展示重试分布与最近投递失败", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getByTestId("operations-outbox-retry")).toBeTruthy());
    expect(screen.getByTestId("operations-outbox-retry").textContent).toContain("3+ 次：1");
    expect(screen.getByTestId("operations-outbox-by-type").textContent).toContain("content.published");
    const failures = screen.getByTestId("operations-outbox-failures");
    expect(failures.textContent).toContain("目标服务 500");
  });

  it("失败任务展示可重试性与恢复状态", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getAllByTestId("failure-item").length).toBe(2));
    const items = screen.getAllByTestId("failure-item");
    expect(within(items[0]).getByText("可安全重试")).toBeTruthy();
    expect(within(items[1]).getByText("需人工确认")).toBeTruthy();
    expect(within(items[1]).getByText("待复核")).toBeTruthy();
  });

  it("死信任务列表可见", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getByTestId("dead-letter-item")).toBeTruthy());
    expect(screen.getByTestId("dead-letter-item").textContent).toContain("governance_run");
    expect(screen.getByTestId("dead-letter-item").textContent).toContain("失败 3 次");
  });

  it("选择失败任务后加载链路并展示强引用关联", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getAllByTestId("failure-item").length).toBe(2));
    fireEvent.click(within(screen.getAllByTestId("failure-item")[0]).getByTestId("failure-select"));
    await waitFor(() => expect(screen.getByTestId("trace-links")).toBeTruthy());
    expect(urlCalls("/operations/traces/run-1?brand_id=brand-1").length).toBe(1);
    const links = screen.getByTestId("trace-links").textContent || "";
    expect(links).toContain("host-a:1234:boot1");
    expect(links).toContain("未持久化 ARQ job id");
    expect(screen.getByTestId("trace-nodes").textContent).toContain("outbox_event");
  });

  it("链路无法关联时明确提示，不猜测", async () => {
    state.traceLinked = false;
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getAllByTestId("failure-item").length).toBe(2));
    fireEvent.click(within(screen.getAllByTestId("failure-item")[0]).getByTestId("failure-select"));
    await waitFor(() => expect(screen.getByTestId("trace-unlinked")).toBeTruthy());
    expect(screen.getByTestId("trace-unlinked").textContent).toContain("不通过标题/创建人/时间猜测关联");
  });

  it("重试原因为空时不发起请求", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getAllByTestId("failure-item").length).toBe(2));
    fireEvent.click(within(screen.getAllByTestId("failure-item")[0]).getByTestId("failure-select"));
    await waitFor(() => expect(screen.getByTestId("recovery-retry")).toBeTruthy());
    fireEvent.click(screen.getByTestId("recovery-retry"));
    await waitFor(() => expect(screen.getByTestId("recovery-error")).toBeTruthy());
    expect(screen.getByTestId("recovery-error").textContent).toContain("请填写重试原因（审计要求）");
    expect(state.retried).toBe(false);
    expect(urlCalls("/retry").length).toBe(0);
  });

  it("填写原因后提交重试并携带品牌与实体类型", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getAllByTestId("failure-item").length).toBe(2));
    fireEvent.click(within(screen.getAllByTestId("failure-item")[0]).getByTestId("failure-select"));
    await waitFor(() => expect(screen.getByTestId("recovery-reason")).toBeTruthy());
    fireEvent.change(screen.getByTestId("recovery-reason"), { target: { value: "瞬时故障已恢复" } });
    fireEvent.click(screen.getByTestId("recovery-retry"));
    await waitFor(() => expect(state.retried).toBe(true));
    const call = urlCalls("/failures/run-1/retry")[0];
    expect(call).toBeDefined();
    expect(call.body).toMatchObject({
      brand_id: "brand-1",
      entity_type: "automation_run",
      reason: "瞬时故障已恢复",
    });
    await waitFor(() => expect(screen.getByTestId("recovery-message")).toBeTruthy());
  });

  it("人工处置提交真实动作字段", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getAllByTestId("failure-item").length).toBe(2));
    fireEvent.click(within(screen.getAllByTestId("failure-item")[0]).getByTestId("failure-select"));
    await waitFor(() => expect(screen.getByTestId("recovery-reason")).toBeTruthy());
    fireEvent.change(screen.getByTestId("recovery-reason"), { target: { value: "人工确认已恢复" } });
    fireEvent.click(screen.getByTestId("recovery-mark-recovered"));
    await waitFor(() => expect(state.resolved).toBe("mark_recovered"));
  });

  it("后端权限载荷为 false 时不展示恢复按钮", async () => {
    state.canRetry = false;
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getAllByTestId("failure-item").length).toBe(2));
    fireEvent.click(within(screen.getAllByTestId("failure-item")[0]).getByTestId("failure-select"));
    await waitFor(() => expect(screen.getByTestId("recovery-readonly")).toBeTruthy());
    expect(screen.queryByTestId("recovery-retry")).toBeNull();
    expect(screen.queryByTestId("recovery-mark-recovered")).toBeNull();
    expect(screen.getByTestId("recovery-readonly").textContent).toContain("服务端同样会校验");
  });

  it("只读角色即使载荷允许也不展示恢复按钮", async () => {
    loginAs("viewer");
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getAllByTestId("failure-item").length).toBe(2));
    fireEvent.click(within(screen.getAllByTestId("failure-item")[0]).getByTestId("failure-select"));
    await waitFor(() => expect(screen.getByTestId("recovery-readonly")).toBeTruthy());
    expect(screen.queryByTestId("recovery-retry")).toBeNull();
  });

  it("恢复操作历史展示操作人、原因与状态变化", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getByTestId("recovery-history-item")).toBeTruthy());
    const row = screen.getByTestId("recovery-history-item");
    expect(row.textContent).toContain("user:1");
    expect(row.textContent).toContain("瞬时故障已恢复");
    expect(row.textContent).toContain("failed → pending");
  });

  it("刷新按钮重新拉取全部运维接口", async () => {
    render(<GrowthAutomationOperationsPanel />);
    await waitFor(() => expect(screen.getByTestId("operations-health-level")).toBeTruthy());
    const before = state.calls.length;
    fireEvent.click(screen.getByTestId("operations-refresh"));
    await waitFor(() => expect(state.calls.length).toBeGreaterThan(before));
    expect(urlCalls("/operations/overview").length).toBeGreaterThanOrEqual(2);
  });
});
