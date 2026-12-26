// P4-M34 前端真实 API 流程测试：覆盖真实 API 路径、人工关口、品牌切换丢弃过期请求、
// loading/empty/error/retry 与重复提交保护。API Client 在网络边界模拟真实后端响应。
import { useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import GrowthLoopWorkbench from "../page";

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: Record<string, unknown>; headers?: Record<string, string> }>,
  brandId: "brand-a",
  failList: false,
  slowOnce: false,
  resolveSlow: null as null | (() => void),
  keys: new Set<string>(),
}));

vi.mock("@/components/use-brands", () => ({
  useBrands: () => {
    const [brandId, setBrandId] = useState("brand-a");
    return {
      brands: [{ id: "brand-a", name: "品牌 A" }, { id: "brand-b", name: "品牌 B" }],
      brandId,
      setBrandId,
      loading: false,
      error: "",
      reload: vi.fn(),
    };
  },
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string; headers?: Record<string, string> }) => {
    const method = options?.method || "GET";
    const body = options?.body ? (JSON.parse(options.body) as Record<string, unknown>) : undefined;
    const headers = options?.headers || {};
    state.calls.push({ url, method, body, headers });
    const bid = new URLSearchParams(url.split("?")[1] || "").get("brand_id") || String(body?.brand_id || state.brandId);

    if (method === "POST") {
      const key = headers["Idempotency-Key"];
      if (!key) throw new Error("缺少 Idempotency-Key");
      if (state.keys.has(key)) throw new Error("重复提交被拒绝");
      state.keys.add(key);
      return { id: "flow-1", status: "running" };
    }
    if (state.failList) throw new Error("后端 503");
    if (state.slowOnce && bid === "brand-b") {
      state.slowOnce = false;
      await new Promise<void>((resolve) => { state.resolveSlow = resolve; });
    }
    if (url.includes("/signals?")) {
      return { items: bid === "brand-a" ? [{ id: "sig-1", source_type: "seo_geo", source_ref: "gsc", title: "品牌A下降信号", summary: "", observed_at: "2026-12-25T00:00:00Z", data_state: "available", evidence_refs: [] }] : [] };
    }
    if (url.includes("/flows?brand_id=")) {
      return {
        items: bid === "brand-a" ? [{
          id: "flow-1", flow_code: "GL-001", trace_id: "m34-trace", status: "awaiting_human",
          current_step_key: "human_decision", decision_id: "dec-1", plan_id: null, task_id: null,
          content_asset_id: null, content_version: null, publishing_record_id: null,
          created_by: "user:1", created_at: "2026-12-25T00:00:00Z",
          error_code: null, error_message: null, payload: {},
          steps: [
            { id: "s1", step_key: "human_decision", step_order: 3, step_name: "人工增长决策", executor_kind: "human", status: "awaiting_human", correlation_id: "corr-3", attempt: 0, fencing_token: 0, output_ref: {}, error_code: null, error_message: null },
            { id: "s2", step_key: "retest", step_order: 8, step_name: "效果复测与口径计算", executor_kind: "service", status: "dead_letter", correlation_id: "corr-8", attempt: 3, fencing_token: 3, output_ref: {}, error_code: "WORKER_CRASH_EXHAUSTED", error_message: "Worker 中断" },
          ],
          retest: null,
        }] : [],
      };
    }
    if (url.includes("/flows/flow-1")) {
      return {
        id: "flow-1", flow_code: "GL-001", trace_id: "m34-trace", status: "awaiting_human",
        current_step_key: "human_decision", decision_id: "dec-1", plan_id: null, task_id: null,
        content_asset_id: "asset-1", content_version: 3, publishing_record_id: "pub-1",
        created_by: "user:1", created_at: "2026-12-25T00:00:00Z",
        error_code: null, error_message: null, payload: {},
        steps: [
          { id: "s1", step_key: "human_decision", step_order: 3, step_name: "人工增长决策", executor_kind: "human", status: "awaiting_human", correlation_id: "corr-3", attempt: 0, fencing_token: 0, output_ref: {}, error_code: null, error_message: null },
          { id: "s2", step_key: "publish", step_order: 7, step_name: "发布执行与结果回写", executor_kind: "service", status: "failed", correlation_id: "corr-7", attempt: 1, fencing_token: 1, output_ref: { publish_status: "failed" }, error_code: "HTTP_500", error_message: "远端不可用" },
          { id: "s3", step_key: "retest", step_order: 8, step_name: "效果复测与口径计算", executor_kind: "service", status: "dead_letter", correlation_id: "corr-8", attempt: 3, fencing_token: 3, output_ref: {}, error_code: "WORKER_CRASH_EXHAUSTED", error_message: "Worker 中断" },
        ],
        retest: {
          id: "retest-1", outcome: "insufficient_data", data_sufficiency: "insufficient",
          missing_data: ["search_performance_daily"], before_metrics: { gsc_clicks: null },
          after_metrics: { gsc_clicks: null }, sample_sizes: {},
          conclusion: "数据不足", causality_boundary: "仅为相关性观测", human_review_status: "pending_review",
        },
        audits: [{ id: "a1", action: "flow.created", actor: "user:1", from_status: "draft", to_status: "running", note: "", created_at: "2026-12-25T00:00:00Z" }],
      };
    }
    return { items: [] };
  }),
}));

beforeEach(() => {
  state.calls = [];
  state.failList = false;
  state.slowOnce = false;
  state.resolveSlow = null;
  state.keys.clear();
});

describe("P4-M34 统一增长闭环工作台", () => {
  it("加载真实 API 数据并展示人工决策、失败恢复与数据不足复测", async () => {
    render(<GrowthLoopWorkbench />);
    expect(screen.getByText("数据加载中…")).toBeTruthy();
    await waitFor(() => expect(screen.getByText("品牌A下降信号")).toBeTruthy());
    expect(state.calls.some((c) => c.url === "/api/v1/growth-loop/signals?brand_id=brand-a")).toBe(true);
    expect(state.calls.some((c) => c.url === "/api/v1/growth-loop/flows?brand_id=brand-a")).toBe(true);
    expect(screen.getByText("待人工增长决策（决策 dec-1）")).toBeTruthy();
    expect(screen.getAllByText(/数据不足/).length).toBeGreaterThan(0);
    expect(screen.getByText(/仅为相关性观测/)).toBeTruthy();
    expect(screen.getByText("恢复 效果复测与口径计算")).toBeTruthy();
    expect(screen.getByText(/追加式审计/)).toBeTruthy();
  });

  it("人工决策提交携带 Idempotency-Key 且刷新状态", async () => {
    render(<GrowthLoopWorkbench />);
    await waitFor(() => expect(screen.getByText("批准并形成执行计划")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("决策意见"), { target: { value: "依据证据批准" } });
    fireEvent.click(screen.getByText("批准并形成执行计划"));
    await waitFor(() => expect(state.calls.some((c) =>
      c.url === "/api/v1/growth-loop/flows/flow-1/human-decision" &&
      c.method === "POST" &&
      (c.body?.note === "依据证据批准") &&
      Boolean(c.headers?.["Idempotency-Key"]),
    )).toBe(true));
  });

  it("brand 切换清空旧品牌数据并丢弃过期响应", async () => {
    state.slowOnce = true;
    render(<GrowthLoopWorkbench />);
    await waitFor(() => expect(screen.getByText("品牌A下降信号")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("品牌切换"), { target: { value: "brand-b" } });
    await waitFor(() => expect(state.calls.some((c) =>
      c.url === "/api/v1/growth-loop/signals?brand_id=brand-b")).toBe(true));
    expect(screen.queryByText("品牌A下降信号")).toBeNull();
    state.resolveSlow?.();
    await waitFor(() => expect(screen.getByText("暂无增长信号")).toBeTruthy());
    expect(screen.getByText("暂无闭环流程")).toBeTruthy();
  });

  it("error 状态提供 retry 入口", async () => {
    state.failList = true;
    render(<GrowthLoopWorkbench />);
    await waitFor(() => expect(screen.getByText("后端 503")).toBeTruthy());
    state.failList = false;
    fireEvent.click(screen.getByText("重试"));
    await waitFor(() => expect(screen.getByText("品牌A下降信号")).toBeTruthy());
  });

  it("接入信号表单防重复提交", async () => {
    render(<GrowthLoopWorkbench />);
    await waitFor(() => expect(screen.getByText("接入增长信号并创建闭环")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("信号标题"), { target: { value: "GSC 点击下降" } });
    const btn = screen.getByText("接入增长信号并创建闭环");
    fireEvent.click(btn);
    fireEvent.click(btn);
    await waitFor(() => expect(state.calls.filter((c) =>
      c.url === "/api/v1/growth-loop/signals" && c.method === "POST")).toHaveLength(1));
  });
});
