// P4-M08 前端：内容工作台测试。
// 覆盖：列表展示、状态筛选、分页、编辑保存、版本历史与对比、审核操作、质量与发布联动、错误与空状态。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

type Call = { url: string; method: string; body: Record<string, unknown> | undefined };

const state = vi.hoisted(() => ({
  calls: [] as Call[],
  fail: false,
  empty: false,
  canEdit: true,
  canReview: true,
  assetStatus: "reviewing",
}));

vi.mock("@/components/protected-route", () => ({
  default: ({ path, children }: { path: string; children: React.ReactNode }) => (
    <div data-path={path}>{children}</div>
  ),
}));

vi.mock("@/lib/auth", () => ({
  payloadCanAction: (code: string) => {
    if (code === "generate_content") return state.canEdit;
    if (code === "audit_content") return state.canReview;
    return true;
  },
}));

function asset(overrides: Record<string, unknown> = {}) {
  return {
    id: "asset-1",
    brand_id: "brand-1",
    topic_id: "topic-1",
    title: "GEO 入门指南",
    content_type: "guide",
    target_audience: "企业内容运营",
    target_question: "如何做 GEO 内容",
    keywords: ["GEO", "AI"],
    outline: ["背景", "方法"],
    body: "第一段事实内容。\n第二段说明。",
    status: state.assetStatus,
    current_version: 3,
    generation_meta: { status: "completed", model: "test-model" },
    fact_check_report: {
      passed: false,
      unverifiable_items: [{ sentence: "市场份额 80%", reason: "缺少来源", severity: "high" }],
      warnings: [],
    },
    quality_scores: {
      overall: 72,
      categories: {
        completeness: { score: 60, rule: "大纲覆盖度", evidence: { outline_covered: 1, outline_total: 2, chars: 20 } },
        structure_clarity: { score: 70, rule: "结构评分", evidence: { reasons: ["缺少小标题层级"] } },
      },
      threshold: { review_ready: 70 },
    },
    reviewer_note: null,
    published_at: null,
    canonical_url: null,
    primary_platform: null,
    created_at: "2026-12-13T08:00:00Z",
    updated_at: "2026-12-13T09:00:00Z",
    last_publish: null,
    ...overrides,
  };
}

const VERSIONS = [
  { id: "v3", version: 3, title: "GEO 入门指南", status: "reviewing", change_note: "提交人工审核",
    created_by: "manual", created_at: "2026-12-13T09:00:00Z", quality_overall: 72,
    unverifiable_count: 1, is_current: true },
  { id: "v1", version: 1, title: "GEO 入门指南（旧）", status: "draft", change_note: "AI 生成",
    created_by: "system", created_at: "2026-12-12T09:00:00Z", quality_overall: 66,
    unverifiable_count: 0, is_current: false },
];

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, init?: RequestInit) => {
    const method = (init?.method || "GET").toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    state.calls.push({ url, method, body });
    if (state.fail) throw new Error("后端不可用");
    if (url.startsWith("/api/v1/brands")) {
      return { items: [{ id: "brand-1", name: "测试品牌" }], total: 1, page: 1, page_size: 100 };
    }
    if (url.startsWith("/api/v1/content/topics")) {
      return { items: [], total: 0, page: 1, page_size: 100 };
    }
    if (url.startsWith("/api/v1/content/assets/status-counts")) {
      return { draft: 2, reviewing: 1, approved: 0, rejected: 1, published: 1 };
    }
    if (url.includes("/versions/1/compare")) {
      return {
        asset_id: "asset-1", base_version: 3, target_version: 1,
        fields: [{ field: "title", base: "GEO 入门指南", target: "GEO 入门指南（旧）", changed: true }],
        body_diff: [
          { kind: "removed", base_line: null, target_line: 1, text: "第一段事实内容。" },
          { kind: "added", base_line: 1, target_line: null, text: "第一段事实内容。" },
        ],
      };
    }
    if (url.includes("/versions/1")) {
      return { ...VERSIONS[1], asset_id: "asset-1", body: "历史正文内容", outline: ["旧大纲"] };
    }
    if (url.endsWith("/versions")) return VERSIONS;
    if (url.endsWith("/reviews")) {
      return {
        asset_id: "asset-1", asset_status: state.assetStatus, current_version: 3,
        reviewer_note: "曾驳回：来源不足", publish_blockers: ["仍有 1 个未核实项"],
        entries: [{ version_id: "v3", version: 3, status: "reviewing", action: "提交审核",
          created_by: "manual", created_at: "2026-12-13T09:00:00Z", note: "提交人工审核",
          quality_overall: 72, unverifiable_count: 1 }],
      };
    }
    if (url.startsWith("/api/v1/content/assets?")) {
      if (state.empty) return { items: [], total: 0, page: 1, page_size: 10 };
      if (url.includes("status=approved")) return { items: [], total: 0, page: 1, page_size: 10 };
      return {
            items: [
              asset(),
              asset({ id: "asset-2", title: "已发布文章", status: "published", current_version: 5,
                last_publish: {
                  record_id: "rec-1", connection_id: "conn-1", connection_name: "品牌官网",
                  site_url: "https://example.com", publish_mode: "publish", publish_status: "unknown",
                  external_url: null, published_at: null, last_error_code: "WP_RESULT_UNKNOWN",
                  last_error_message: "响应超时", attempts: 1, retry_allowed: false,
                  needs_manual_review: true, created_at: "2026-12-13T10:00:00Z",
                } }),
              asset({ id: "asset-3", title: "生成失败内容", status: "draft",
                generation_meta: { status: "failed", error: "LLM 调用超时" } }),
            ],
            total: 3, page: 1, page_size: 10,
          };
    }
    if (url.startsWith("/api/v1/content/assets/")) {
      return asset({ reviewer_note: "曾驳回：来源不足" });
    }
    return { items: [], total: 0 };
  }),
}));

import ContentPage from "../page";

function findCall(fragment: string, method?: string) {
  return state.calls.find((c) => c.url.includes(fragment) && (!method || c.method === method));
}

describe("ContentPage (P4-M08 内容工作台)", () => {
  beforeEach(() => {
    state.calls.length = 0;
    state.fail = false;
    state.empty = false;
    state.canEdit = true;
    state.canReview = true;
    state.assetStatus = "reviewing";
  });
  afterEach(() => cleanup());

  it("列表：展示标题/类型/版本/质量/生成状态与发布联动，失败原因可见", async () => {
    render(<ContentPage />);
    expect(await screen.findByText("GEO 入门指南")).toBeTruthy();
    expect(screen.getByText("已发布文章")).toBeTruthy();
    expect(screen.getAllByText(/质量 72/).length).toBeGreaterThan(0);
    expect(screen.getByText(/生成失败：LLM 调用超时/)).toBeTruthy();
    expect(screen.getByText("发布：结果不确定")).toBeTruthy();
    expect(screen.getByText("需人工核对站点")).toBeTruthy();
    // 数据全部来自真实后端接口
    expect(findCall("/api/v1/content/assets?")).toBeTruthy();
  });

  it("状态筛选与分页：点击筛选重新请求带 status 参数", async () => {
    render(<ContentPage />);
    await screen.findByText("GEO 入门指南");
    fireEvent.click(screen.getByText("已批准（0）"));
    await waitFor(() => {
      expect(state.calls.some((c) => c.url.includes("status=approved"))).toBe(true);
    });
    expect(screen.getByText("暂无「已批准」状态的内容")).toBeTruthy();
  });

  it("空状态与错误状态：加载失败显示重试入口", async () => {
    state.empty = true;
    render(<ContentPage />);
    expect(await screen.findByText("暂无内容资产")).toBeTruthy();
    cleanup();

    state.empty = false;
    state.fail = true;
    render(<ContentPage />);
    expect(await screen.findByText("后端不可用")).toBeTruthy();
  });

  it("编辑器：展示目标受众与问题，保存提交差异字段并产生新版本", async () => {
    render(<ContentPage />);
    fireEvent.click(await screen.findByText("GEO 入门指南"));
    expect(await screen.findByText("企业内容运营")).toBeTruthy();
    expect(screen.getByText("如何做 GEO 内容")).toBeTruthy();
    expect(screen.getByText("当前版本 v3")).toBeTruthy();

    const titleInput = screen.getByDisplayValue("GEO 入门指南") as HTMLInputElement;
    fireEvent.change(titleInput, { target: { value: "GEO 入门指南（修订）" } });
    fireEvent.change(screen.getByPlaceholderText("例如：补充来源标注"), {
      target: { value: "补充来源标注" },
    });
    fireEvent.click(screen.getByText("保存（生成新版本）"));

    await waitFor(() => expect(findCall("/api/v1/content/assets/asset-1", "PATCH")).toBeTruthy());
    const patch = findCall("/api/v1/content/assets/asset-1", "PATCH")!;
    expect(patch.body?.title).toBe("GEO 入门指南（修订）");
    expect(patch.body?.change_note).toBe("补充来源标注");
    // 不允许前端自带状态字段
    expect(patch.body?.status).toBeUndefined();
    await waitFor(() => expect(findCall("/versions")).toBeTruthy());
  });

  it("版本历史：查看只读正文、与当前版本对比，历史版本不可编辑", async () => {
    render(<ContentPage />);
    fireEvent.click(await screen.findByText("GEO 入门指南"));
    await screen.findByText("当前版本 v3");
    fireEvent.click(screen.getByText("版本历史（2）"));
    expect(await screen.findByText("v1")).toBeTruthy();
    expect(screen.getByText("变更说明：AI 生成 · 质量 66 · 待核实 0")).toBeTruthy();

    const viewButtons = screen.getAllByText("查看");
    fireEvent.click(viewButtons[viewButtons.length - 1]);
    await waitFor(() => expect(findCall("/versions/1")).toBeTruthy());
    expect(await screen.findByText("v1 只读正文")).toBeTruthy();
    expect(screen.getByText(/历史正文内容/)).toBeTruthy();
    // 只读：没有历史版本保存入口
    expect(screen.queryByText("保存历史版本")).toBeNull();

    fireEvent.click(screen.getByText("与当前对比"));
    expect(await screen.findByText("v3（当前） vs v1（历史）")).toBeTruthy();
    expect(findCall("/versions/1/compare")).toBeTruthy();
  });

  it("审核：驳回必须填原因；存在待核实事实时批准需人工说明", async () => {
    render(<ContentPage />);
    fireEvent.click(await screen.findByText("GEO 入门指南"));
    await screen.findByText("当前版本 v3");
    fireEvent.click(screen.getByText("审核记录"));
    await screen.findByPlaceholderText(/驳回必须填写原因/);

    fireEvent.click(screen.getAllByText("驳回")[0]);
    expect(await screen.findByText("驳回必须填写原因")).toBeTruthy();
    expect(findCall("/reject")).toBeUndefined();

    fireEvent.click(screen.getAllByText("批准")[0]);
    expect(await screen.findByText("存在无法核验的事实，审核通过前必须填写人工处理说明")).toBeTruthy();
    expect(findCall("/approve")).toBeUndefined();

    const noteBox = screen.getByPlaceholderText(/驳回必须填写原因/);
    fireEvent.change(noteBox, {
      target: { value: "已人工核实来源" },
    });
    fireEvent.click(screen.getAllByText("批准")[0]);
    await waitFor(() => expect(findCall("/approve", "POST")).toBeTruthy());
    expect(findCall("/approve", "POST")!.body?.note).toBe("已人工核实来源");
  });

  it("审核权限不足：按钮禁用且不发起请求", async () => {
    state.canReview = false;
    render(<ContentPage />);
    fireEvent.click(await screen.findByText("GEO 入门指南"));
    await screen.findByText("当前版本 v3");
    const approve = screen.getAllByText("批准")[0] as HTMLButtonElement;
    expect(approve.disabled).toBe(true);
    fireEvent.click(approve);
    expect(findCall("/approve")).toBeUndefined();
  });

  it("质量评估：展示评分、待核实事实、结构问题与优化建议，不把缺失显示为通过", async () => {
    render(<ContentPage />);
    fireEvent.click(await screen.findByText("GEO 入门指南"));
    await screen.findByText("当前版本 v3");
    fireEvent.click(screen.getByText("质量评估"));
    expect(await screen.findByText("总体质量评分")).toBeTruthy();
    expect(screen.getByText("1 个无法核验的事实")).toBeTruthy();
    expect(screen.getByText(/缺少来源：市场份额 80%/)).toBeTruthy();
    expect(screen.getByText("结构问题：缺少小标题层级")).toBeTruthy();
    expect(screen.getByText(/大纲未完全覆盖（1\/2）/)).toBeTruthy();
  });

  it("已发布内容：编辑区禁用并提示不可直接覆盖", async () => {
    state.assetStatus = "published";
    render(<ContentPage />);
    fireEvent.click(await screen.findByText("GEO 入门指南"));
    expect(await screen.findByText(/已发布内容不可直接覆盖/)).toBeTruthy();
    const save = screen.getByText("保存（生成新版本）") as HTMLButtonElement;
    expect(save.disabled).toBe(true);
  });

  it("审核记录与发布状态：展示审核轨迹与发布阻塞项", async () => {
    render(<ContentPage />);
    fireEvent.click(await screen.findByText("GEO 入门指南"));
    await screen.findByText("当前版本 v3");
    fireEvent.click(screen.getByText("审核记录"));
    expect(await screen.findByText(/v3 · 提交审核/)).toBeTruthy();
    expect(screen.getByText(/发布闸门未通过/)).toBeTruthy();
    expect(screen.getByText(/最近审核说明：曾驳回：来源不足/)).toBeTruthy();
  });
});
