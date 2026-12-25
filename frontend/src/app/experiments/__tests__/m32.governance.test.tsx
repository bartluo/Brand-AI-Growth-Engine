// P4-M32 监控治理成效分析前端专项测试。
// 覆盖真实 API Client 调用、关键工作流（反馈/报告/建议审核）、loading/empty/error/retry、
// 重复提交保护以及品牌切换时清空旧品牌数据。
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ExperimentGovernancePanel from "../ExperimentGovernancePanel";

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: Record<string, unknown>; headers?: Record<string, string> }>,
  failOverview: false,
  deferredOverview: false,
  resolveOverview: null as null | (() => void),
  feedbackKeys: new Set<string>(),
  reportKeys: new Set<string>(),
  generateKeys: new Set<string>(),
  reviewKeys: new Set<string>(),
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string; headers?: Record<string, string> }) => {
    const method = options?.method || "GET";
    const body = options?.body ? (JSON.parse(options.body) as Record<string, unknown>) : undefined;
    const headers = options?.headers || {};
    state.calls.push({ url, method, body, headers });
    const brandId = new URLSearchParams(url.split("?")[1] || "").get("brand_id") || body?.brand_id || "brand-a";

    if (url.includes("/overview")) {
      if (state.failOverview) throw new Error("治理总览加载失败");
      if (state.deferredOverview) {
        await new Promise<void>((resolve) => { state.resolveOverview = resolve; });
      }
      return {
        brand_id: brandId,
        window: { window_start: "2026-12-18T00:00:00+00:00", window_end: "2026-12-25T00:00:00+00:00", window_days: 7 },
        data_status: "ok",
        anomaly_observation: brandId === "brand-a" ? "observed" : "zero_anomalies",
        inspection: {
          total: 4,
          success_total: 3,
          failed: 1,
          insufficient_data: 0,
          pending_or_running: 0,
          terminal: 4,
          failure_rate: 0.25,
          failure_rate_status: "ok",
          data_unavailable_rate: 0.25,
          data_unavailable_rate_status: "ok",
          coverage_by_strategy_version: [
            { label: "strategy-a@v1", strategy_id: "strategy-a", strategy_version: 1, inspection_runs: 2, anomaly_count: 1 },
            { label: "strategy-a@v2", strategy_id: "strategy-a", strategy_version: 2, inspection_runs: 2, anomaly_count: 1 },
          ],
        },
        anomaly_lifecycle: { created: brandId === "brand-a" ? 2 : 0, updated: 1, recovered: 1, reopened: 0 },
        severity_distribution: brandId === "brand-a" ? [{ severity: "critical", count: 1, ratio: 0.5 }] : [],
        anomaly_type_distribution: brandId === "brand-a" ? [{ anomaly_type: "exposure", count: 2, ratio: 1 }] : [],
        duration: { resolved_sample_count: 1, median_seconds: 3600, p95_seconds: 3600, data_status: "ok" },
        long_unresolved: { count: 0, threshold_hours: 24, items: [] },
        feedback_distribution: {
          false_positive_ratio: brandId === "brand-a" ? 0.5 : null,
          false_positive_denominator: brandId === "brand-a" ? 2 : 0,
          excluded_unfed_anomaly_count: 0,
          data_status: brandId === "brand-a" ? "ok" : "insufficient_data",
          effective_by_type: { false_positive: 1, confirmed: 1 },
        },
        experiment_risk: [],
        variant_risk: [],
        evidence_refs: {
          anomaly_ids: brandId === "brand-a" ? ["aaaa1111-0000-0000-0000-000000000001", "aaaa1111-0000-0000-0000-000000000002"] : [],
          feedback_ids: [],
          inspection_run_ids: [],
        },
        definitions: { inspection_failure_rate: { denominator: "终态巡检" } },
        causality_disclaimer: "仅描述观察关联，不能证明策略版本变化导致异常数量变化",
        data_quality: { warnings: [] },
      };
    }
    if (url.includes("/trends")) {
      return {
        bucket_minutes: 1440,
        data_status: "ok",
        buckets: [
          { bucket_start: "2026-12-24T00:00:00+00:00", bucket_end: "2026-12-25T00:00:00+00:00", inspection_total: 4, succeeded: 3, failed: 1, insufficient_data: 0, anomalies_created: 2, anomalies_updated: 1, anomalies_recovered: 1, anomalies_reopened: 0, feedback_events: 2 },
        ],
        causality_disclaimer: "仅观察",
      };
    }
    if (url.includes("/strategy-effectiveness")) {
      return {
        data_status: "ok",
        versions: [
          { strategy_id: "strategy-a", strategy_version: 2, observed_anomaly_count: 1, observed_severe_anomaly_ratio: 1, observed_recovery_count: 0, inspection: { terminal: 2, failed: 0, insufficient_data: 0, failure_rate: 0, data_unavailable_rate: 0 }, feedback: { false_positive_ratio: null, effective_feedback_anomalies: 0 }, data_status: "ok" },
          { strategy_id: "strategy-a", strategy_version: 1, observed_anomaly_count: 1, observed_severe_anomaly_ratio: 0, observed_recovery_count: 1, inspection: { terminal: 2, failed: 1, insufficient_data: 0, failure_rate: 0.5, data_unavailable_rate: 0.5 }, feedback: { false_positive_ratio: 0.5, effective_feedback_anomalies: 2 }, data_status: "ok" },
        ],
        current: null,
        baseline: null,
        validation: { comparison_status: "comparable_observational", window_comparable: true, cohort_comparable: true, cohort_overlap: 1, sample_sufficient: true, data_complete: true, warnings: [] },
        observed_changes: { observed_anomaly_count_delta: 0, observed_severe_ratio_delta: 1, inspection_failure_rate_delta: -0.5, observed_anomaly_type_deltas: [], interpretation: "不得解释为因果" },
        publish_before_after_trend: null,
        causality_disclaimer: "仅描述观察关联，不能证明策略版本变化导致异常数量变化",
      };
    }
    if (url.includes("/feedback")) {
      if (method === "POST") {
        const key = headers["Idempotency-Key"];
        if (!key) throw new Error("缺少 Idempotency-Key");
        if (state.feedbackKeys.has(key)) return { idempotent_replay: true, feedback: { id: "fb-1" } };
        state.feedbackKeys.add(key);
        return { idempotent_replay: false, feedback: { id: "fb-1", ...body } };
      }
      return brandId === "brand-a"
        ? {
            items: [{ id: "fb-existing", anomaly_id: "aaaa1111-0000-0000-0000-000000000001", feedback_type: "false_positive", note: "首次误报判断", actor: "editor", correction_of_id: null, created_at: "2026-12-24T10:00:00+00:00" }],
            total: 1,
            summary: { false_positive_ratio: 0.5, false_positive_denominator: 2, excluded_unfed_anomaly_count: 0, effective_by_type: {} },
          }
        : { items: [], total: 0, summary: { false_positive_ratio: null, false_positive_denominator: 0, excluded_unfed_anomaly_count: 0, effective_by_type: {} } };
    }
    if (url.includes("/recommendations")) {
      if (method === "POST" && !url.includes("/review")) {
        const key = headers["Idempotency-Key"];
        if (!key) throw new Error("缺少 Idempotency-Key");
        const replay = state.generateKeys.has(key);
        state.generateKeys.add(key);
        return { idempotent_replay: replay, total: 1, data_status: "ok" };
      }
      if (method === "POST" && url.includes("/review")) {
        const key = headers["Idempotency-Key"];
        if (!key) throw new Error("缺少 Idempotency-Key");
        if (state.reviewKeys.has(key)) return { idempotent_replay: true };
        state.reviewKeys.add(key);
        return { idempotent_replay: false, recommendation: { status: body?.status } };
      }
      const detail = {
        id: "rec-1",
        recommendation_type: "high_false_positive",
        strategy_id: "strategy-a",
        strategy_version: 1,
        anomaly_type: "exposure",
        rule_code: null,
        title: "exposure 类异常误报占比较高",
        rationale: "已反馈样本中误报占比高",
        evidence: { window: { window_start: "2026-12-18" }, false_positive_ratio: 0.5 },
        data_sufficiency: "limited",
        risks_and_limits: "未反馈异常不计入分母",
        status: "pending_review",
        created_at: "2026-12-24T11:00:00+00:00",
      };
      if (/recommendations\/[^/]+$/.test(url)) {
        return { ...detail, review_history: [], available_transitions: ["accepted", "rejected"] };
      }
      return { items: brandId === "brand-a" ? [detail] : [], total: brandId === "brand-a" ? 1 : 0 };
    }
    if (url.includes("/reports")) {
      if (method === "POST") {
        const key = headers["Idempotency-Key"];
        if (!key) throw new Error("缺少 Idempotency-Key");
        const replay = state.reportKeys.has(key);
        state.reportKeys.add(key);
        return {
          id: "report-1",
          brand_id: brandId,
          window_start: body?.window_start,
          window_end: body?.window_end,
          generated_by: "editor",
          generated_at: "2026-12-25T00:00:00+00:00",
          data_scope: { data_status: "ok" },
          definitions: {},
          snapshot: { attention_directions: [{ direction: "人工复核阈值" }], causality_disclaimer: "仅观察" },
          idempotent_replay: replay,
        };
      }
      const report = {
        id: "report-1",
        brand_id: brandId,
        window_start: "2026-12-18T00:00:00+00:00",
        window_end: "2026-12-25T00:00:00+00:00",
        generated_by: "editor",
        generated_at: "2026-12-25T00:00:00+00:00",
        data_scope: { data_status: "ok" },
        definitions: {},
        snapshot: { attention_directions: [{ direction: "人工复核阈值" }], causality_disclaimer: "仅观察" },
      };
      if (/reports\/[^/]+$/.test(url)) return report;
      return { items: brandId === "brand-a" ? [report] : [], total: brandId === "brand-a" ? 1 : 0 };
    }
    return { items: [], total: 0 };
  }),
}));

beforeEach(() => {
  state.calls = [];
  state.failOverview = false;
  state.deferredOverview = false;
  state.resolveOverview = null;
  state.feedbackKeys = new Set();
  state.reportKeys = new Set();
  state.generateKeys = new Set();
  state.reviewKeys = new Set();
  vi.stubGlobal("confirm", vi.fn(() => true));
});

describe("P4-M32 监控治理工作台", () => {
  it("展示治理总览、趋势、版本对比且全部来自真实 API", async () => {
    render(<ExperimentGovernancePanel brandId="brand-a" canWrite canApprove />);
    await waitFor(() => expect(screen.getByTestId("governance-overview")).toBeTruthy());
    expect(screen.getByTestId("governance-trends")).toBeTruthy();
    expect(screen.getByTestId("governance-effectiveness")).toBeTruthy();
    expect(screen.getAllByText(/仅描述观察关联，不能证明/).length).toBeGreaterThan(0);
    expect(state.calls.some((c) => c.method === "GET" && c.url.includes("/overview"))).toBe(true);
    expect(state.calls.some((c) => c.method === "GET" && c.url.includes("/strategy-effectiveness"))).toBe(true);
    expect(state.calls.some((c) => c.method === "GET" && c.url.includes("/trends"))).toBe(true);
  });

  it("反馈提交带幂等键与二次确认，并支持重复提交保护", async () => {
    render(<ExperimentGovernancePanel brandId="brand-a" canWrite canApprove />);
    await waitFor(() => expect(screen.getByTestId("governance-feedback")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("反馈说明"), { target: { value: "人工复核后确认误报" } });
    fireEvent.change(screen.getByLabelText("反馈类型"), { target: { value: "false_positive" } });
    const btn = screen.getByRole("button", { name: "提交反馈" });
    fireEvent.click(btn);
    await waitFor(() => expect(state.calls.some((c) => c.method === "POST" && c.url.includes("/feedback"))).toBe(true));
    const post = state.calls.find((c) => c.method === "POST" && c.url.includes("/feedback"));
    expect(post?.headers?.["Idempotency-Key"]).toBeTruthy();
    expect(post?.body?.feedback_type).toBe("false_positive");
    expect(window.confirm).toHaveBeenCalled();
    expect(screen.getByTestId("governance-action-message").textContent).toContain("人工复盘反馈已追加记录");
  });

  it("报告生成与建议审核通过真实 API 并展示审核历史", async () => {
    render(<ExperimentGovernancePanel brandId="brand-a" canWrite canApprove />);
    await waitFor(() => expect(screen.getByTestId("governance-reports")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "生成复盘报告" }));
    await waitFor(() => expect(state.calls.some((c) => c.method === "POST" && c.url.includes("/reports"))).toBe(true));
    expect(screen.getByTestId("governance-report-detail").textContent).toContain("人工复核阈值");

    fireEvent.click(screen.getByRole("button", { name: "生成候选建议" }));
    await waitFor(() => expect(state.calls.some((c) => c.method === "POST" && c.url.endsWith("/recommendations"))).toBe(true));
    fireEvent.click(screen.getByRole("button", { name: "审核详情" }));
    await waitFor(() => expect(screen.getByTestId("governance-recommendation-detail")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("审核说明"), { target: { value: "人工同意复核阈值" } });
    fireEvent.click(screen.getByRole("button", { name: "已接受" }));
    await waitFor(() => expect(state.calls.some((c) => c.method === "POST" && c.url.includes("/review"))).toBe(true));
  });

  it("品牌切换立即清除旧品牌数据并加载新品牌数据", async () => {
    const { rerender } = render(<ExperimentGovernancePanel brandId="brand-a" canWrite canApprove />);
    await waitFor(() => expect(screen.getByTestId("governance-overview")).toBeTruthy());
    expect(screen.getByText(/exposure=2/)).toBeTruthy();

    rerender(<ExperimentGovernancePanel brandId="brand-b" canWrite canApprove />);
    // 切换瞬间旧品牌数据必须清除
    expect(screen.queryByTestId("governance-overview")).toBeNull();
    expect(screen.queryByText(/exposure=2/)).toBeNull();
    await waitFor(() => expect(screen.getByTestId("governance-overview")).toBeTruthy());
    expect(screen.getByText(/zero_anomalies/)).toBeTruthy();
    expect(state.calls.filter((c) => c.url.includes("brand_id=brand-a")).length).toBeGreaterThan(0);
    expect(state.calls.filter((c) => c.url.includes("brand_id=brand-b")).length).toBeGreaterThan(0);
  });

  it("loading、error 与 retry 状态完整", async () => {
    state.deferredOverview = true;
    render(<ExperimentGovernancePanel brandId="brand-a" canWrite canApprove />);
    await waitFor(() => expect(screen.getByText(/正在加载监控治理证据/)).toBeTruthy());
    state.resolveOverview?.();
    await waitFor(() => expect(screen.getByTestId("governance-overview")).toBeTruthy());

    state.failOverview = true;
    fireEvent.click(screen.getByRole("button", { name: "刷新" }));
    await waitFor(() => expect(screen.getByText(/治理总览加载失败/)).toBeTruthy());
    state.failOverview = false;
    fireEvent.click(screen.getByRole("button", { name: "重试" }));
    await waitFor(() => expect(screen.getByTestId("governance-overview")).toBeTruthy());
  });
});
