// P4-M31 实验监控策略治理前端专项测试。
// 覆盖策略创建/编辑、版本切换、配置校验、审批与发布、回滚、权限控制、品牌切换、请求失败重试与重复提交保护。
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ExperimentPolicyPanel from "../ExperimentPolicyPanel";

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: unknown; headers?: Record<string, string> }>,
  policies: [] as any[],
  versions: [] as any[],
  history: [] as any[],
  validation: { valid: true, errors: [], defaults_applied: [], config: {} } as {
    valid: boolean;
    errors: string[];
    defaults_applied: string[];
    config: Record<string, unknown>;
  },
  preview: null as unknown,
  diff: { changes: [], unchanged: true, compare_to_version: 1, compare_to_source: "active" } as {
    changes: Array<{ field: string; before: unknown; after: unknown }>;
    unchanged: boolean;
    compare_to_version: number | null;
    compare_to_source: string;
  },
  failNext: "",
  deferredAction: false,
  resolveAction: null as null | (() => void),
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string; headers?: Record<string, string> }) => {
    const method = options?.method || "GET";
    const body = options?.body ? JSON.parse(options.body) : undefined;
    const headers = options?.headers || {};
    state.calls.push({ url, method, body, headers });
    if (state.failNext) {
      const fail = state.failNext;
      state.failNext = "";
      throw new Error(fail);
    }
    if (state.deferredAction && method !== "GET") {
      await new Promise<void>((resolve) => { state.resolveAction = resolve; });
    }
    if (url.includes("/history")) return { items: state.history, total: state.history.length };
    if (url.includes("/validate")) return state.validation;
    if (url.includes("/preview")) return state.preview;
    if (url.includes("/diff")) return state.diff;
    if (method === "GET" && url.includes("/policies/")) {
      return {
        policy: state.policies[0] || null,
        versions: state.versions,
        active_version: state.versions.find((v: any) => v.status === "active") || null,
      };
    }
    if (method === "GET") {
      const list = url.includes("brand-2") ? [] : state.policies;
      return { items: list, total: list.length, active_version: null };
    }
    if (method === "POST" && url.endsWith("/policies")) {
      const version = { ...BASE_VERSION, id: "v1", version: 1, status: "draft" };
      const policy = { ...BASE_POLICY, active_version: null };
      state.policies = [policy];
      state.versions = [version];
      return { policy, version, idempotent_replay: false };
    }
    if (method === "POST" && url.endsWith("/versions")) {
      const next = state.versions.length + 1;
      const version = { ...BASE_VERSION, id: `v${next}`, version: next, status: "draft", config: body?.config || {}, change_reason: body?.change_reason || "" };
      state.versions = [version, ...state.versions];
      return { policy: state.policies[0], version, idempotent_replay: false };
    }
    if (method === "PATCH") {
      const target = state.versions.find((v: any) => url.endsWith(`/${v.id}`));
      if (target) {
        target.config = body?.config || target.config;
        target.change_reason = body?.change_reason || target.change_reason;
      }
      return { policy: state.policies[0], version: target, idempotent_replay: false };
    }
    if (method === "POST" && url.endsWith("/rollback")) {
      const next = state.versions.length + 1;
      const target = state.versions.find((v: any) => v.id === body?.target_version_id);
      const version = {
        ...BASE_VERSION, id: `v${next}`, version: next, status: "draft",
        config: target?.config || {}, change_reason: body?.reason || "",
        rollback_to_version_id: body?.target_version_id,
      };
      state.versions = [version, ...state.versions];
      state.history = [...state.history, { id: `h${state.history.length + 1}`, action: "rollback", actor: "user-1", note: body?.reason || "", created_at: "2026-12-24T10:00:00Z" }];
      return { policy: state.policies[0], version, idempotent_replay: false };
    }
    if (method === "POST") {
      const action = url.split("/").pop();
      const id = url.split("/")[url.split("/").length - 2];
      const target = state.versions.find((v: any) => v.id === id);
      if (target) {
        if (action === "submit") target.status = "pending_review";
        if (action === "approve") { target.review_decision = "approved"; target.reviewer_id = "user-2"; }
        if (action === "reject") { target.status = "draft"; target.review_decision = "rejected"; }
        if (action === "publish") {
          state.versions.forEach((v: any) => { if (v.status === "active") v.status = "archived"; });
          target.status = "active";
          target.effective_from = "2026-12-24T10:00:00Z";
        }
      }
      state.history = [...state.history, { id: `h${state.history.length + 1}`, action, actor: "user-2", note: body?.note || "", created_at: "2026-12-24T10:00:00Z" }];
      return { policy: state.policies[0], version: target, idempotent_replay: false };
    }
    return {};
  }),
}));

const BASE_POLICY = {
  id: "policy-1", brand_id: "brand-1", strategy_id: "m31-strategy-1",
  name: "默认监控策略", description: "", created_by: "user-1",
  created_at: "2026-12-24T09:00:00Z", updated_at: "2026-12-24T09:00:00Z",
};

const BASE_VERSION = {
  id: "v1", brand_id: "brand-1", policy_id: "policy-1", strategy_id: "m31-strategy-1",
  version: 1, status: "draft", config: { srm_min_assignments: 200, srm_alpha: 0.001 },
  config_hash: "hash1", change_reason: "创建默认策略", review_note: "",
  created_by: "user-1", created_at: "2026-12-24T09:00:00Z", updated_at: "2026-12-24T09:00:00Z",
};

function reset() {
  state.calls = [];
  state.policies = [];
  state.versions = [];
  state.history = [];
  state.validation = { valid: true, errors: [], defaults_applied: [], config: {} };
  state.preview = null;
  state.diff = { changes: [], unchanged: true, compare_to_version: 1, compare_to_source: "active" };
  state.failNext = "";
  state.deferredAction = false;
  state.resolveAction = null;
}

beforeEach(reset);

describe("P4-M31 实验监控策略管理工作台", () => {
  it("创建默认策略并编辑草稿、校验配置", async () => {
    render(<ExperimentPolicyPanel brandId="brand-1" canWrite canApprove />);
    expect(await screen.findByTestId("policy-empty")).toBeTruthy();
    fireEvent.click(screen.getByTestId("policy-create-default"));
    expect(await screen.findByTestId("policy-editor")).toBeTruthy();
    const textarea = screen.getByTestId("policy-config-textarea") as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: JSON.stringify({ srm_min_assignments: 250 }) } });
    fireEvent.click(screen.getByTestId("policy-validate"));
    await waitFor(() => expect(screen.getByTestId("policy-validation").textContent).toContain("通过"));
    fireEvent.change(screen.getByTestId("policy-reason-input"), { target: { value: "提高最小样本" } });
    fireEvent.click(screen.getByTestId("policy-save-draft"));
    await waitFor(() => expect(state.calls.some((c) => c.method === "PATCH" && (c.body as any)?.config?.srm_min_assignments === 250)).toBe(true));
    const patch = state.calls.find((c) => c.method === "PATCH");
    expect(patch?.headers?.["Idempotency-Key"]).toBeTruthy();
  });

  it("配置校验失败提示服务端错误", async () => {
    state.policies = [BASE_POLICY];
    state.versions = [{ ...BASE_VERSION, status: "active" }];
    state.validation = { valid: false, errors: ["srm_alpha 超出允许范围"], defaults_applied: [], config: {} };
    render(<ExperimentPolicyPanel brandId="brand-1" canWrite canApprove />);
    expect(await screen.findByTestId("policy-editor")).toBeTruthy();
    fireEvent.click(screen.getByTestId("policy-validate"));
    await waitFor(() => expect(screen.getByTestId("policy-validation").textContent).toContain("srm_alpha 超出允许范围"));
  });

  it("版本切换、差异对比与只读预览", async () => {
    state.policies = [BASE_POLICY];
    state.versions = [
      { ...BASE_VERSION, id: "v2", version: 2, status: "draft", config: { srm_min_assignments: 300 } },
      { ...BASE_VERSION, id: "v1", version: 1, status: "active" },
    ];
    state.preview = {
      simulated: true, warning: "模拟结果，仅供审批参考，不是真实巡检结论",
      affected_experiments: 2, added_anomalies: [1], removed_anomalies: [], severity_changed_anomalies: [1],
      status_changes: [], data_scope: { window_minutes: 60 }, baseline_source: "active",
    };
    state.diff = { changes: [{ field: "srm_min_assignments", before: 200, after: 300 }], unchanged: false, compare_to_version: 1, compare_to_source: "active" };
    render(<ExperimentPolicyPanel brandId="brand-1" canWrite canApprove />);
    expect(await screen.findByTestId("policy-active-strategy")).toBeTruthy();
    expect(screen.getByTestId("policy-active-strategy").textContent).toContain("v1");
    fireEvent.click(screen.getByTestId("policy-version-2"));
    expect((screen.getByTestId("policy-config-textarea") as HTMLTextAreaElement).value).toContain("300");
    fireEvent.click(screen.getByTestId("policy-diff"));
    await waitFor(() => expect(screen.getByTestId("policy-diff-result").textContent).toContain("srm_min_assignments"));
    fireEvent.click(screen.getByTestId("policy-preview"));
    await waitFor(() => expect(screen.getByTestId("policy-preview-result").textContent).toContain("影响实验数量：2"));
    expect(screen.getByTestId("policy-preview-result").textContent).toContain("模拟");
  });

  it("审批与发布流程及记录展示", async () => {
    state.policies = [BASE_POLICY];
    state.versions = [{ ...BASE_VERSION, status: "pending_review" }];
    render(<ExperimentPolicyPanel brandId="brand-1" canWrite canApprove />);
    expect(await screen.findByTestId("policy-approve")).toBeTruthy();
    fireEvent.click(screen.getByTestId("policy-approve"));
    expect(await screen.findByTestId("policy-publish")).toBeTruthy();
    fireEvent.click(screen.getByTestId("policy-publish"));
    await waitFor(() => expect(screen.getByTestId("policy-active-strategy").textContent).toContain("v1"));
    expect(screen.getByTestId("policy-approval-records").textContent).toContain("审批通过");
    expect(screen.getByTestId("policy-publish-records").textContent).toContain("发布生效");
  });

  it("回滚创建新版本并展示审计", async () => {
    state.policies = [BASE_POLICY];
    state.versions = [{ ...BASE_VERSION, id: "v1", version: 1, status: "active" }];
    render(<ExperimentPolicyPanel brandId="brand-1" canWrite canApprove />);
    expect(await screen.findByTestId("policy-rollback-target")).toBeTruthy();
    fireEvent.change(screen.getByTestId("policy-rollback-target"), { target: { value: "v1" } });
    fireEvent.change(screen.getByTestId("policy-reason-input"), { target: { value: "误报增多" } });
    fireEvent.click(screen.getByTestId("policy-rollback-submit"));
    await waitFor(() => expect(screen.getByTestId("policy-audit-records").textContent).toContain("回滚"));
    expect(state.calls.some((c) => c.url.endsWith("/rollback") && (c.body as any)?.target_version_id === "v1")).toBe(true);
  });

  it("无权限用户不能执行管理或审批操作", async () => {
    state.policies = [BASE_POLICY];
    state.versions = [{ ...BASE_VERSION, status: "pending_review" }];
    render(<ExperimentPolicyPanel brandId="brand-1" canWrite={false} canApprove={false} />);
    expect(await screen.findByTestId("policy-editor")).toBeTruthy();
    expect(screen.queryByTestId("policy-approve")).toBeNull();
    expect(screen.queryByTestId("policy-publish")).toBeNull();
    expect(screen.queryByTestId("policy-submit")).toBeNull();
    expect(screen.queryByTestId("policy-rollback")).toBeNull();
  });

  it("品牌切换清理旧品牌状态", async () => {
    state.policies = [BASE_POLICY];
    state.versions = [{ ...BASE_VERSION, status: "active" }];
    const { rerender } = render(<ExperimentPolicyPanel brandId="brand-1" canWrite canApprove />);
    expect(await screen.findByTestId("policy-editor")).toBeTruthy();
    rerender(<ExperimentPolicyPanel brandId="brand-2" canWrite canApprove />);
    await waitFor(() => expect(screen.queryByTestId("policy-editor")).toBeNull());
    expect(await screen.findByTestId("policy-empty")).toBeTruthy();
    const listCalls = state.calls.filter((c) => c.method === "GET" && c.url.includes("brand_id="));
    expect(listCalls.at(-1)?.url).toContain("brand-2");
  });

  it("请求失败展示错误并支持重试", async () => {
    state.failNext = "网络异常";
    render(<ExperimentPolicyPanel brandId="brand-1" canWrite canApprove />);
    await waitFor(() => expect(screen.getByText("网络异常")).toBeTruthy());
    fireEvent.click(screen.getByText("重试"));
    expect(await screen.findByTestId("policy-empty")).toBeTruthy();
  });

  it("重复提交保护：并发点击只发送一次请求", async () => {
    state.deferredAction = true;
    render(<ExperimentPolicyPanel brandId="brand-1" canWrite canApprove />);
    expect(await screen.findByTestId("policy-create-default")).toBeTruthy();
    fireEvent.click(screen.getByTestId("policy-create-default"));
    fireEvent.click(screen.getByTestId("policy-create-default"));
    await waitFor(() => expect(state.calls.filter((c) => c.method === "POST" && c.url.endsWith("/policies")).length).toBe(1));
    state.resolveAction?.();
  });
});
