// P4-M30 实验运行监控与异常治理前端专项测试。
// 断言所有监控结论来自真实 API Client，不本地计算、不伪造指标，覆盖加载/空态/错误重试/无权限/数据不足/数据不可用/重复提交/品牌切换清理。
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ExperimentMonitoringPanel from "../ExperimentMonitoringPanel";

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: unknown; headers?: Record<string, string> }>,
  inspectionRecords: new Map<string, { id: string; status: string }>(),
  inspectionFailure: "",
  inspectionInProgress: false,
  health: null as unknown,
  anomalies: [] as unknown[],
  history: [] as unknown[],
  runs: [] as unknown[],
  healthError: "",
  forbidden: false,
  inspectionStatus: "succeeded_with_anomalies",
  inspectionDeferred: false,
  resolveInspection: null as null | (() => void),
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string; headers?: Record<string, string> }) => {
    const method = options?.method || "GET";
    const body = options?.body ? JSON.parse(options.body) : undefined;
    const headers = options?.headers || {};
    state.calls.push({ url, method, body, headers });
    if (state.forbidden) throw Object.assign(new Error("无访问权限"), { status: 403 });
    if (url.includes("/health")) {
      if (state.healthError) throw new Error(state.healthError);
      return state.health;
    }
    if (url.includes("/history")) return { items: state.history, total: state.history.length };
    if (url.includes("/anomalies")) return { items: state.anomalies, total: state.anomalies.length };
    if (url.includes("/inspection-runs")) return { items: state.runs, total: state.runs.length };
    if (url.endsWith("/inspections") && method === "POST") {
      if (state.inspectionFailure) throw new Error(state.inspectionFailure);
      const key = headers["Idempotency-Key"];
      if (!key) throw new Error("缺少 Idempotency-Key");
      const existing = state.inspectionRecords.get(key);
      if (existing) return { ...existing, idempotent_replay: true };
      if (state.inspectionDeferred) {
        await new Promise<void>((resolve) => { state.resolveInspection = resolve; });
      }
      if (state.inspectionInProgress) {
        return { id: "inspection-running", status: "running", in_progress: true, idempotent_replay: false };
      }
      const created = { id: `inspection-${state.inspectionRecords.size + 1}`, status: state.inspectionStatus };
      state.inspectionRecords.set(key, created);
      return created;
    }
    if (method === "POST") return { id: "anomaly-1", status: "acknowledged" };
    return { items: [], total: 0 };
  }),
}));

const BASE_HEALTH = {
  status: "warning",
  brand_id: "brand-1",
  experiment_id: "exp-1",
  experiment_status: "running",
  rule_version: "M30-R1",
  last_inspection_at: "2026-12-24T09:00:00+00:00",
  unresolved_anomaly_count: 1,
  detected_codes: ["SRM_CHI_SQUARE"],
  limitations: ["监控结果不构成因果证明"],
  srm: {
    applicable: true,
    sufficient: true,
    anomaly: true,
    total_assignments: 250,
    chi_square: 60,
    p_value: 0.000001,
    df: 1,
  },
  metrics: {
    experiment_status: "running",
    started_at: "2026-12-24T08:00:00+00:00",
    running_duration_minutes: 60,
    exposure: { event_count: 250, valid_distinct_visitors: 250, window_event_count: 40, last_event_at: "2026-12-24T09:00:00+00:00" },
    conversion: { event_count: 40, distinct_visitors: 40, conversion_rate: 0.16, state: "observed" },
    data_quality: { collection_state: "available", freshness_minutes: 2, ingestion_delay_minutes: 1, sample_sufficient: true, invalid_exposure_event_count: 0 },
    variants: [
      { variant_id: "v-1", variant_name: "对照组", expected_ratio: 0.5, actual_ratio: 0.98, assigned_visitors: 245, exposed_visitors: 240, conversion_events: 40, converted_visitors: 40, conversion_rate: 0.1667, conversion_state: "observed" },
      { variant_id: "v-2", variant_name: "实验组", expected_ratio: 0.5, actual_ratio: 0.02, assigned_visitors: 5, exposed_visitors: 5, conversion_events: 0, converted_visitors: 0, conversion_rate: 0, conversion_state: "unverified" },
    ],
  },
};

const BASE_ANOMALY = {
  id: "anomaly-1",
  anomaly_type: "sample_ratio",
  anomaly_code: "SRM_CHI_SQUARE",
  severity: "critical",
  status: "open",
  first_detected_at: "2026-12-24T09:00:00+00:00",
  last_detected_at: "2026-12-24T09:00:00+00:00",
  description: "样本比例异常：仅标记风险，不直接判定实验无效",
  occurrence_count: 2,
  resolution_note: "",
};

beforeEach(() => {
  state.calls = [];
  state.inspectionRecords = new Map();
  state.inspectionFailure = "";
  state.inspectionInProgress = false;
  state.health = BASE_HEALTH;
  state.anomalies = [BASE_ANOMALY];
  state.history = [
    { id: "h-1", action: "detected", from_status: null, to_status: "open", actor: "system", note: "首次发现", created_at: "2026-12-24T09:00:00+00:00" },
  ];
  state.runs = [{ id: "r-1", status: "succeeded_with_anomalies", trigger: "manual", finished_at: "2026-12-24T09:00:00+00:00" }];
  state.healthError = "";
  state.forbidden = false;
  state.inspectionStatus = "succeeded_with_anomalies";
  state.inspectionDeferred = false;
  state.resolveInspection = null;
});

function renderPanel(brandId = "brand-1", experimentId = "exp-1", canWrite = true) {
  return render(<ExperimentMonitoringPanel brandId={brandId} experimentId={experimentId} canWrite={canWrite} />);
}

describe("P4-M30 实验运行监控与异常工作台", () => {
  it("使用真实监控 API 展示健康度、曝光转化、SRM 提示与变体分布", async () => {
    renderPanel();
    await waitFor(() => expect(screen.getByTestId("m30-health-summary")).toBeInTheDocument());
    expect(screen.getByText("告警")).toBeInTheDocument();
    expect(screen.getByTestId("m30-overview")).toHaveTextContent("曝光事件：250");
    expect(screen.getByTestId("m30-overview")).toHaveTextContent("转化率：0.1600");
    expect(screen.getByTestId("m30-traffic-distribution")).toHaveTextContent("检出样本比例异常（仅风险提示）");
    expect(screen.getByTestId("m30-traffic-distribution")).toHaveTextContent("98.0%");
    expect(state.calls.some((c) => c.url === "/api/v1/growth-experiment-monitoring/experiments/exp-1/health")).toBe(true);
    expect(state.calls.some((c) => c.url.includes("/anomalies?brand_id=brand-1&experiment_id=exp-1"))).toBe(true);
  });

  it("数据不可用与样本不足如实展示，不伪装为零值", async () => {
    state.health = { ...BASE_HEALTH, status: "unavailable", detected_codes: [], limitations: ["尚无事件"] };
    renderPanel();
    await waitFor(() => expect(screen.getByTestId("m30-unavailable")).toBeInTheDocument());
    expect(screen.getByTestId("m30-unavailable")).toHaveTextContent("不将未知数据解释为实验表现差");
  });

  it("样本不足时展示后端返回的 SRM 不适用解释", async () => {
    state.health = {
      ...BASE_HEALTH,
      status: "insufficient_data",
      srm: { applicable: false, sufficient: false, anomaly: false, total_assignments: 10, reason: "样本不足：需总分配 >= 200" },
    };
    renderPanel();
    await waitFor(() => expect(screen.getByTestId("m30-insufficient")).toBeInTheDocument());
    expect(screen.getByTestId("m30-traffic-distribution")).toHaveTextContent("样本不足：需总分配 >= 200");
  });

  it("支持筛选、确认/调查/解决动作与完整历史追溯", async () => {
    renderPanel();
    await waitFor(() => expect(screen.getByTestId("m30-anomaly-anomaly-1")).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText("严重等级筛选"), { target: { value: "critical" } });
    await waitFor(() => expect(state.calls.some((c) => c.url.includes("severity=critical"))).toBe(true));
    fireEvent.click(screen.getByTestId("m30-history-btn-anomaly-1"));
    await waitFor(() => expect(screen.getByTestId("m30-history-anomaly-1")).toHaveTextContent("首次发现"));
    fireEvent.click(screen.getByTestId("m30-ack-anomaly-1"));
    await waitFor(() => expect(state.calls.some((c) => c.method === "POST" && c.url.endsWith("/anomalies/anomaly-1/acknowledge"))).toBe(true));
    fireEvent.click(screen.getByTestId("m30-investigate-anomaly-1"));
    await waitFor(() => expect(state.calls.some((c) => c.method === "POST" && c.url.endsWith("/anomalies/anomaly-1/investigate"))).toBe(true));
    fireEvent.click(screen.getByTestId("m30-resolve-anomaly-1"));
    await waitFor(() => expect(state.calls.some((c) => c.method === "POST" && c.url.endsWith("/anomalies/anomaly-1/resolve"))).toBe(true));
  });

  it("手动巡检调用真实 API 并防止重复提交", async () => {
    state.inspectionDeferred = true;
    renderPanel();
    await waitFor(() => expect(screen.getByTestId("m30-manual-inspection")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    await waitFor(() => expect(screen.getByTestId("m30-manual-inspection")).toBeDisabled());
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    expect(state.calls.filter((c) => c.method === "POST" && c.url.endsWith("/inspections"))).toHaveLength(1);
    await act(async () => { state.resolveInspection?.(); });
    await waitFor(() => expect(screen.getByTestId("m30-action-message")).toHaveTextContent("巡检完成"));
  });

  it("只读用户不显示写操作入口", async () => {
    renderPanel("brand-1", "exp-1", false);
    await waitFor(() => expect(screen.getByTestId("m30-health-summary")).toBeInTheDocument());
    expect(screen.queryByTestId("m30-manual-inspection")).not.toBeInTheDocument();
    expect(screen.queryByTestId("m30-ack-anomaly-1")).not.toBeInTheDocument();
  });

  it("加载错误与重试、403 无权限、空态", async () => {
    state.healthError = "监控服务暂时不可用";
    renderPanel();
    await waitFor(() => expect(screen.getByText("监控服务暂时不可用")).toBeInTheDocument());
    state.healthError = "";
    fireEvent.click(screen.getByRole("button", { name: /重试/ }));
    await waitFor(() => expect(screen.getByTestId("m30-health-summary")).toBeInTheDocument());

    state.anomalies = [];
    fireEvent.click(screen.getByRole("button", { name: "刷新" }));
    await waitFor(() => expect(screen.getByText("当前筛选条件下无异常")).toBeInTheDocument());
  });

  it("403 展示无权限视图", async () => {
    state.forbidden = true;
    renderPanel();
    await waitFor(() => expect(screen.getByTestId("m30-monitoring-forbidden")).toBeInTheDocument());
  });

  it("切换品牌/实验时清理旧数据并重新请求", async () => {
    const { rerender } = renderPanel("brand-1", "exp-1");
    await waitFor(() => expect(screen.getByTestId("m30-health-summary")).toBeInTheDocument());
    state.anomalies = [];
    await act(async () => {
      rerender(<ExperimentMonitoringPanel brandId="brand-2" experimentId="exp-2" canWrite />);
    });
    await waitFor(() => expect(state.calls.some((c) => c.url.includes("experiments/exp-2/health"))).toBe(true));
    expect(state.calls.some((c) => c.url.includes("brand_id=brand-2&experiment_id=exp-2"))).toBe(true);
    await waitFor(() => expect(screen.getByText("当前筛选条件下无异常")).toBeInTheDocument());
  });

  it("R1: 同一操作失败后重试复用原幂等键，成功后清理状态", async () => {
    state.inspectionFailure = "网络中断";
    renderPanel();
    await waitFor(() => expect(screen.getByTestId("m30-manual-inspection")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    await waitFor(() => expect(screen.getByTestId("m30-action-message")).toHaveTextContent("巡检失败"));
    const first = state.calls.filter((c) => c.method === "POST" && c.url.endsWith("/inspections"));
    expect(first).toHaveLength(1);
    const firstKey = first[0].headers?.["Idempotency-Key"];
    expect(firstKey).toBeTruthy();
    expect(screen.getByTestId("m30-manual-inspection")).toHaveTextContent("重试巡检");
    expect(screen.getByTestId("m30-manual-inspection")).toHaveAttribute("data-idempotency-key", firstKey!);

    state.inspectionFailure = "";
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    await waitFor(() => expect(screen.getByTestId("m30-action-message")).toHaveTextContent("巡检完成"));
    const all = state.calls.filter((c) => c.method === "POST" && c.url.endsWith("/inspections"));
    expect(all).toHaveLength(2);
    expect(all[1].headers?.["Idempotency-Key"]).toBe(firstKey);
    expect(state.inspectionRecords.size).toBe(1);
    expect(screen.getByTestId("m30-manual-inspection")).toHaveTextContent("手动巡检");
    expect(screen.getByTestId("m30-manual-inspection")).toHaveAttribute("data-idempotency-key", "");
  });

  it("R1: 新的用户操作生成新幂等键，重复提交不会产生第二次请求", async () => {
    renderPanel();
    await waitFor(() => expect(screen.getByTestId("m30-manual-inspection")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    await waitFor(() => expect(screen.getByTestId("m30-action-message")).toHaveTextContent("巡检完成"));
    const first = state.calls.filter((c) => c.method === "POST" && c.url.endsWith("/inspections"));
    expect(first).toHaveLength(1);

    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    await waitFor(() => expect(state.inspectionRecords.size).toBe(2));
    const all = state.calls.filter((c) => c.method === "POST" && c.url.endsWith("/inspections"));
    expect(all).toHaveLength(2);
    expect(all[1].headers?.["Idempotency-Key"]).not.toBe(all[0].headers?.["Idempotency-Key"]);
  });

  it("R2: in_progress=true 时保留幂等键并复用，终态后清理与新操作生成新键", async () => {
    state.inspectionInProgress = true;
    renderPanel();
    await waitFor(() => expect(screen.getByTestId("m30-manual-inspection")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    await waitFor(() => expect(screen.getByTestId("m30-action-message")).toHaveTextContent("原巡检仍在处理中"));
    const posts = () => state.calls.filter((c) => c.method === "POST" && c.url.endsWith("/inspections"));
    expect(posts()).toHaveLength(1);
    const key1 = posts()[0].headers?.["Idempotency-Key"];
    expect(key1).toBeTruthy();
    const button = screen.getByTestId("m30-manual-inspection");
    expect(button).toBeEnabled();
    expect(button).toHaveTextContent("重试巡检");
    expect(button).toHaveAttribute("data-idempotency-key", key1!);
    expect(state.inspectionRecords.size).toBe(0);

    // 处理中再次点击：必须使用完全相同的 Idempotency-Key，不创建新任务
    fireEvent.click(button);
    await waitFor(() => expect(posts()).toHaveLength(2));
    expect(posts()[1].headers?.["Idempotency-Key"]).toBe(key1);
    expect(screen.getByTestId("m30-manual-inspection")).toHaveTextContent("重试巡检");
    expect(screen.getByTestId("m30-manual-inspection")).toHaveAttribute("data-idempotency-key", key1!);

    // 服务端转终态：沿用原键完成本次操作，随后清理键与状态
    state.inspectionInProgress = false;
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    await waitFor(() => expect(screen.getByTestId("m30-action-message")).toHaveTextContent("巡检完成"));
    expect(posts()).toHaveLength(3);
    expect(posts()[2].headers?.["Idempotency-Key"]).toBe(key1);
    expect(state.inspectionRecords.size).toBe(1);
    expect(screen.getByTestId("m30-manual-inspection")).toHaveTextContent("手动巡检");
    expect(screen.getByTestId("m30-manual-inspection")).toHaveAttribute("data-idempotency-key", "");

    // 新的独立操作生成新键
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    await waitFor(() => expect(state.inspectionRecords.size).toBe(2));
    expect(posts()).toHaveLength(4);
    expect(posts()[3].headers?.["Idempotency-Key"]).toBeTruthy();
    expect(posts()[3].headers?.["Idempotency-Key"]).not.toBe(key1);
  });

  it("R2: pending/running 状态即使未携带 in_progress 标识也保留幂等键", async () => {
    state.inspectionStatus = "pending";
    renderPanel();
    await waitFor(() => expect(screen.getByTestId("m30-manual-inspection")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    await waitFor(() => expect(screen.getByTestId("m30-action-message")).toHaveTextContent("原巡检仍在处理中"));
    const posts = state.calls.filter((c) => c.method === "POST" && c.url.endsWith("/inspections"));
    expect(posts).toHaveLength(1);
    expect(screen.getByTestId("m30-manual-inspection")).toHaveAttribute(
      "data-idempotency-key",
      posts[0].headers?.["Idempotency-Key"]!,
    );
  });

  it("R2: 网络失败重试复用原键，进行中重复点击仅发出一次请求", async () => {
    state.inspectionFailure = "网络中断";
    renderPanel();
    await waitFor(() => expect(screen.getByTestId("m30-manual-inspection")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    await waitFor(() => expect(screen.getByTestId("m30-action-message")).toHaveTextContent("巡检失败"));
    const posts = () => state.calls.filter((c) => c.method === "POST" && c.url.endsWith("/inspections"));
    expect(posts()).toHaveLength(1);
    const failedKey = posts()[0].headers?.["Idempotency-Key"];
    expect(screen.getByTestId("m30-manual-inspection")).toHaveAttribute("data-idempotency-key", failedKey!);

    state.inspectionFailure = "";
    state.inspectionDeferred = true;
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    fireEvent.click(screen.getByTestId("m30-manual-inspection"));
    await waitFor(() => expect(screen.getByTestId("m30-manual-inspection")).toBeDisabled());
    expect(posts()).toHaveLength(2);
    expect(posts()[1].headers?.["Idempotency-Key"]).toBe(failedKey);
    await act(async () => { state.resolveInspection?.(); });
    await waitFor(() => expect(screen.getByTestId("m30-action-message")).toHaveTextContent("巡检完成"));
    expect(state.inspectionRecords.size).toBe(1);
    expect(screen.getByTestId("m30-manual-inspection")).toHaveAttribute("data-idempotency-key", "");
  });
});
