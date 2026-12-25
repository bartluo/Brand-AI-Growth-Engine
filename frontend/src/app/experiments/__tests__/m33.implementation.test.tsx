// P4-M33：实施追踪与效果复验前端测试。
// 覆盖真实 API Client 工作流、实施记录创建、策略版本关联展示、复验窗口与统计、
// 人工复核、品牌切换清空、loading/error/retry 与重复提交保护。
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ExperimentImplementationPanel from "../ExperimentImplementationPanel";

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: Record<string, unknown>; headers?: Record<string, string> }>,
  failList: false,
  deferredList: false,
  resolveList: null as null | (() => void),
  keys: new Set<string>(),
  slowWrite: false,
  resolveWrite: null as null | (() => void),
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string; headers?: Record<string, string> }) => {
    const method = options?.method || "GET";
    const body = options?.body ? (JSON.parse(options.body) as Record<string, unknown>) : undefined;
    const headers = options?.headers || {};
    state.calls.push({ url, method, body, headers });
    const brandId = new URLSearchParams(url.split("?")[1] || "").get("brand_id") || String(body?.brand_id || "brand-a");

    if (method === "POST") {
      const key = headers["Idempotency-Key"];
      if (!key) throw new Error("缺少 Idempotency-Key");
      if (state.slowWrite) {
        await new Promise<void>((resolve) => { state.resolveWrite = resolve; });
      }
      if (state.keys.has(key)) return { idempotent_replay: true };
      state.keys.add(key);
      if (url.endsWith("/implementations")) return { id: "impl-1", implementation_code: body?.implementation_code };
      if (url.endsWith("/policy-link")) return { id: "impl-1", status: "awaiting_policy_release" };
      if (url.endsWith("/status")) return { id: "impl-1", status: body?.status };
      if (url.endsWith("/verifications")) return { id: "ver-1", conclusion: "observed_improvement" };
      if (url.endsWith("/review")) return { id: "ver-1", human_review_status: body?.decision === "confirm" ? "confirmed" : "rejected" };
      return { id: "ok" };
    }

    if (url.includes("/governance/recommendations")) {
      return {
        items: brandId === "brand-a"
          ? [{ id: "rec-accepted", title: "exposure 误报复核建议", status: "accepted" }]
          : [],
        total: brandId === "brand-a" ? 1 : 0,
      };
    }
    if (url.includes("/implementation-verification/implementations/") && !url.includes("/history")) {
      if (brandId === "brand-b") return { items: [], total: 0 };
      return {
        id: "impl-1",
        brand_id: brandId,
        recommendation_id: "rec-accepted",
        implementation_code: "IMPL-2026-001",
        description: "按 M31 流程发布新版本以降低误报",
        owner_actor: "editor",
        created_by: "editor",
        created_at: "2026-12-25T00:00:00+00:00",
        policy_id: "policy-1",
        before_policy_version_id: "ver-before",
        before_version: 1,
        after_policy_version_id: "ver-after",
        after_version: 2,
        publish_audit_id: "audit-1",
        effective_from: "2026-12-20T00:00:00+00:00",
        status: "awaiting_verification",
        evidence_status: "complete",
        allowed_transitions: ["verified", "insufficient_evidence", "rejected", "cancelled"],
        evidence_check: {
          evidence_complete: true,
          evidence_status: "complete",
          checks: { after_version_published: true, publish_audit_exists: true },
          missing_evidence: [],
        },
        audit_history: [],
        verification_history: [
          {
            id: "ver-1",
            implementation_id: "impl-1",
            before_window: { window_start: "2026-12-13T00:00:00+00:00", window_end: "2026-12-19T23:59:00+00:00" },
            after_window: { window_start: "2026-12-20T00:01:00+00:00", window_end: "2026-12-25T00:00:00+00:00" },
            before_policy_version: { version: 1 },
            after_policy_version: { version: 2 },
            conclusion: "observed_improvement",
            data_sufficiency: "sufficient",
            comparison_status: "comparable_observational",
            metrics: { observed_deltas: { interpretation: "仅为观察性差异" } },
            sample_sizes: {
              before: { terminal_runs: 4, anomalies_created: 3, feedback_denominator: 2, excluded_unfed_anomalies: 1, recovery_samples: 1 },
              after: { terminal_runs: 4, anomalies_created: 1, feedback_denominator: 2, excluded_unfed_anomalies: 1, recovery_samples: 1 },
            },
            cohort_info: { jaccard_overlap: 1, overlap_count: 2, overlap_union_count: 2 },
            numerator_denominator: {
              false_positive_ratio: {
                before: { numerator: 1, denominator: 2, value: 0.5, status: "ok" },
                after: { numerator: 0, denominator: 2, value: 0, status: "ok" },
              },
              inspection_failure_rate: {
                before: { numerator: 1, denominator: 4, value: 0.25, status: "ok" },
                after: { numerator: 0, denominator: 4, value: 0, status: "ok" },
              },
            },
            missing_evidence: [],
            limitations: ["不得解释为因果关系"],
            definitions: { false_positive_ratio: "以已反馈异常为分母" },
            evidence_hash: "abcdef1234567890",
            executed_by: "editor",
            executed_at: "2026-12-25T00:00:00+00:00",
            human_review_status: "pending_review",
            reviewer: null,
            is_final_conclusion: false,
            final_conclusion: null,
          },
        ],
      };
    }
    if (url.includes("/implementation-verification/implementations")) {
      if (state.failList) throw new Error("实施记录加载失败");
      if (state.deferredList) {
        await new Promise<void>((resolve) => { state.resolveList = resolve; });
      }
      return {
        items: brandId === "brand-a"
          ? [{ id: "impl-1", implementation_code: "IMPL-2026-001", description: "按 M31 流程发布新版本", owner_actor: "editor", created_by: "editor", status: "awaiting_verification", evidence_status: "complete", effective_from: "2026-12-20T00:00:00+00:00", verification_count: 1 }]
          : [],
        total: brandId === "brand-a" ? 1 : 0,
      };
    }
    return { items: [], total: 0 };
  }),
}));

beforeEach(() => {
  state.calls = [];
  state.failList = false;
  state.deferredList = false;
  state.resolveList = null;
  state.keys = new Set();
  state.slowWrite = false;
  state.resolveWrite = null;
  vi.stubGlobal("confirm", vi.fn(() => true));
});

describe("P4-M33 实施追踪与效果复验工作台", () => {
  it("展示真实 API 的实施记录、M31 只读关联、复验窗口和统计口径", async () => {
    render(<ExperimentImplementationPanel brandId="brand-a" canWrite canApprove />);
    await waitFor(() => expect(screen.getByTestId("m33-implementation-list")).toBeTruthy());
    expect(screen.getByTestId("observational-disclaimer").textContent).toContain("观察性结论");
    expect(state.calls.some((c) => c.url.includes("/implementation-verification/implementations?brand_id=brand-a"))).toBe(true);

    fireEvent.click(screen.getByText("IMPL-2026-001"));
    await waitFor(() => expect(screen.getByTestId("m33-implementation-detail")).toBeTruthy());
    expect(screen.getByTestId("m33-policy-link-info").textContent).toContain("policy-1");
    expect(screen.getByTestId("m33-policy-link-info").textContent).toContain("audit-1");
    expect(screen.getByTestId("m33-evidence-check").textContent).toContain("after_version_published: 通过");
    expect(screen.getByTestId("m33-verification-form")).toBeTruthy();

    fireEvent.click(screen.getByText(/按生效时间/));
    expect((screen.getByLabelText("实施前窗口结束") as HTMLInputElement).value).toBeTruthy();

    expect(screen.getByTestId("m33-verification-history").textContent).toContain("终态巡检：4");
    expect(screen.getByTestId("m33-verification-history").textContent).toContain("误报分母：2（排除未反馈 1）");
    expect(screen.getByTestId("m33-verification-history").textContent).toContain("1 / 2");
    expect(screen.getByTestId("m33-verification-history").textContent).toContain("待人工复核（非正式结论）");
    expect(screen.getByTestId("m33-review-actions")).toBeTruthy();
    expect(screen.queryByText(/发布策略/)).toBeNull();
  });

  it("支持创建实施记录与人工复核，并携带幂等键", async () => {
    render(<ExperimentImplementationPanel brandId="brand-a" canWrite canApprove />);
    await waitFor(() => expect(screen.getByTestId("m33-implementation-list")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("关联已接受建议"), { target: { value: "rec-accepted" } });
    fireEvent.change(screen.getByLabelText("实施记录编号"), { target: { value: "IMPL-002" } });
    fireEvent.change(screen.getByLabelText("实施说明"), { target: { value: "按 M31 流程实施优化" } });
    fireEvent.click(screen.getByTestId("m33-create-submit"));
    await waitFor(() => expect(state.calls.some((c) => c.method === "POST" && c.url.endsWith("/implementations") && Boolean(c.headers?.["Idempotency-Key"]))).toBe(true));

    fireEvent.click(screen.getByText("IMPL-2026-001"));
    await waitFor(() => expect(screen.getByTestId("m33-review-confirm")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("复核意见"), { target: { value: "已人工确认观察性结论" } });
    fireEvent.click(screen.getByTestId("m33-review-confirm"));
    await waitFor(() => expect(state.calls.some((c) => c.method === "POST" && c.url.endsWith("/review") && c.body?.decision === "confirm")).toBe(true));
  });

  it("品牌切换清空旧品牌数据并跳过旧响应", async () => {
    const { rerender } = render(<ExperimentImplementationPanel brandId="brand-a" canWrite canApprove />);
    await waitFor(() => expect(screen.getByText("IMPL-2026-001")).toBeTruthy());
    rerender(<ExperimentImplementationPanel brandId="brand-b" canWrite canApprove />);
    await waitFor(() => expect(screen.queryByText("IMPL-2026-001")).toBeNull());
    expect(screen.getByText(/暂无治理建议实施记录/)).toBeTruthy();
    expect(state.calls.some((c) => c.url.includes("brand_id=brand-b"))).toBe(true);
  });

  it("提供 loading、error 与 retry 状态", async () => {
    state.deferredList = true;
    render(<ExperimentImplementationPanel brandId="brand-a" canWrite canApprove />);
    expect(screen.getByText(/正在加载实施追踪数据/)).toBeTruthy();
    state.resolveList?.();
    await waitFor(() => expect(screen.getByTestId("m33-implementation-list")).toBeTruthy());

    state.failList = true;
    render(<ExperimentImplementationPanel brandId="brand-a" canWrite canApprove />);
    await waitFor(() => expect(screen.getByText(/实施记录加载失败|实施追踪加载失败/)).toBeTruthy());
    state.failList = false;
    fireEvent.click(screen.getByRole("button", { name: /重试/ }));
    await waitFor(() => expect(screen.getByTestId("m33-implementation-list")).toBeTruthy());
  });

  it("防止重复提交", async () => {
    state.slowWrite = true;
    render(<ExperimentImplementationPanel brandId="brand-a" canWrite canApprove />);
    await waitFor(() => expect(screen.getByTestId("m33-implementation-list")).toBeTruthy());
    fireEvent.click(screen.getByText("IMPL-2026-001"));
    await waitFor(() => expect(screen.getByTestId("m33-review-confirm")).toBeTruthy());
    fireEvent.click(screen.getByTestId("m33-review-confirm"));
    fireEvent.click(screen.getByTestId("m33-review-confirm"));
    await waitFor(() => expect(state.calls.filter((c) => c.method === "POST" && c.url.endsWith("/review")).length).toBe(1));
    state.resolveWrite?.();
  });
});
