import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { apiFetch } from "@/lib/api";
import CampaignPanel from "@/app/campaigns/CampaignPanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const state = vi.hoisted(() => ({
  mode: "normal" as "normal" | "empty" | "forbidden",
  urls: [] as string[],
  calls: [] as { url: string; init?: RequestInit }[],
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, init?: RequestInit) => {
    state.urls.push(url);
    state.calls.push({ url, init });
    const method = init?.method || "GET";

    if (url.startsWith("/api/v1/brands")) {
      return { items: [{ id: "brand-1", name: "测试品牌" }], total: 1 };
    }

    if (url.startsWith("/api/v1/campaigns?")) {
      if (state.mode === "forbidden") throw new Error("403 forbidden");
      if (state.mode === "empty") return { items: [], total: 0, page: 1, page_size: 20 };
      return {
        items: [{
          id: "campaign-1",
          brand_id: "brand-1",
          brand_name: "测试品牌",
          name: "春季品牌增长",
          description: "春促整体增长战役",
          campaign_type: "brand_awareness",
          objective: "提升品牌认知",
          target_audience: "新客",
          start_at: "2026-01-01T00:00:00Z",
          end_at: "2026-03-31T00:00:00Z",
          timezone: "Asia/Shanghai",
          status: "active",
          budget_amount: null,
          currency: null,
          planned_content_count: 8,
          platforms: ["官网博客", "小红书"],
          created_at: "2026-01-01T08:00:00Z",
          content_count: 4,
          completion_rate: 0.5,
        }],
        total: 40,
        page: 1,
        page_size: 20,
      };
    }

    if (url === "/api/v1/campaigns" && method === "POST") {
      const body = JSON.parse(String(init?.body)) as Record<string, string>;
      return { id: "campaign-2", name: body.name || "新建活动", status: "draft" };
    }

    if (url === "/api/v1/campaigns/campaign-1") {
      return {
        id: "campaign-1",
        brand_id: "brand-1",
        brand_name: "测试品牌",
        name: "春季品牌增长",
        description: "春促整体增长战役",
        campaign_type: "brand_awareness",
        objective: "提升品牌认知",
        target_audience: "新客",
        start_at: "2026-01-01T00:00:00Z",
        end_at: "2026-03-31T00:00:00Z",
        timezone: "Asia/Shanghai",
        status: "active",
        planned_content_count: 8,
        platforms: ["官网博客", "小红书"],
        created_at: "2026-01-01T08:00:00Z",
        content_count: 4,
        completion_rate: 0.5,
        activity: [{
          id: "audit-1",
          method: "POST",
          path: "/api/v1/campaigns/campaign-1/activate",
          status_code: 200,
          actor: "user-1",
          created_at: "2026-01-02T10:00:00Z",
        }],
      };
    }

    if (url === "/api/v1/campaigns/campaign-1/overview") {
      return {
        campaign_id: "campaign-1",
        plan: {
          objective: "提升品牌认知",
          target_audience: "新客",
          start_at: "2026-01-01T00:00:00Z",
          end_at: "2026-03-31T00:00:00Z",
          timezone: "Asia/Shanghai",
          planned_content_count: 8,
          platforms: ["官网博客", "小红书"],
          metric_targets: [{ metric_name: "内容产出数量", target_value: 10 }],
        },
        actual: {
          planned_content_count: 8,
          linked_content_count: 4,
          approved_content_count: 3,
          adapted_content_count: 2,
          scheduled_content_count: 2,
          published_content_count: 2,
          failed_content_count: 0,
          needs_manual_count: 1,
          completion_rate: 0.5,
          publish_success_rate: 1,
          role_distribution: { primary: 2, supporting: 2 },
          asset_status_distribution: { approved: 3 },
          platform_distribution: { "官网博客": 2 },
        },
        metrics: [],
        platform_distribution: [],
      };
    }

    if (url === "/api/v1/campaigns/campaign-1/contents") {
      if (method === "POST") return { id: "campaign-content-2", status: "planned" };
      return [{
        id: "campaign-content-1",
        content_asset_id: "content-1",
        asset_title: "春季新品介绍",
        content_version: 3,
        content_role: "primary",
        status: "planned",
        planned_publish_at: "2026-01-10T09:00:00Z",
        schedule: null,
      }];
    }

    if (url === "/api/v1/campaigns/campaign-1/metrics") {
      return [
        { id: "metric-1", metric_name: "内容产出数量", metric_type: "content_output", target_value: 10, actual_value: 8, source_kind: "system", data_source: "系统计算：CampaignContent" },
        { id: "metric-2", metric_name: "线索数量", metric_type: "leads", target_value: 100, actual_value: 60, source_kind: "manual", data_source: "CRM 周报" },
        { id: "metric-3", metric_name: "外部曝光", metric_type: "impressions", target_value: 10000, actual_value: 12000, source_kind: "external", data_source: "第三方监测" },
      ];
    }

    if (url === "/api/v1/campaigns/campaign-1/tracking-links") {
      if (method === "POST") {
        const body = JSON.parse(String(init?.body)) as Record<string, string>;
        const params = new URLSearchParams({
          utm_source: body.utm_source,
          utm_medium: body.utm_medium,
          utm_campaign: body.utm_campaign,
        });
        return {
          id: "tracking-2",
          generated_url: `${body.base_url}?${params.toString()}`,
          utm_source: body.utm_source,
          utm_medium: body.utm_medium,
          utm_campaign: body.utm_campaign,
        };
      }
      return [{
        id: "tracking-1",
        generated_url: "https://example.com/landing?utm_source=newsletter&utm_medium=email&utm_campaign=spring",
        utm_source: "newsletter",
        utm_medium: "email",
        utm_campaign: "spring",
        created_at: "2026-01-03T08:00:00Z",
      }];
    }

    if (url.startsWith("/api/v1/content/calendar?")) {
      return [{
        id: "schedule-1",
        content_asset_id: "content-1",
        content_version_id: "version-1",
        platform: "小红书",
        scheduled_at: "2026-01-10T09:00:00Z",
        schedule_status: "scheduled",
        publish_status: "pending",
        last_error_code: null,
      }];
    }

    if (url.startsWith("/api/v1/publishing/content/publishable")) {
      return [{ content_id: "content-1", title: "可发布内容", status: "approved", current_version: 3 }];
    }

    if (url === "/api/v1/content/assets/content-1/versions") {
      return [{ id: "version-1", version: 3, status: "approved", is_current: true }];
    }

    if (url.startsWith("/api/v1/content/assets")) return { items: [], total: 0 };
    if (url.startsWith("/api/v1/campaigns/campaign-1/") && method === "POST") {
      return { id: "campaign-1", status: "active" };
    }
    return {};
  }),
  apiFetchBlob: vi.fn(),
}));

vi.mock("@/lib/auth", () => ({
  payloadCanAction: vi.fn(() => true),
}));

function bodyOf(url: string, method = "POST"): Record<string, unknown> | undefined {
  const call = state.calls.find((item) => item.url === url && item.init?.method === method);
  return call ? JSON.parse(String(call.init?.body)) as Record<string, unknown> : undefined;
}

describe("P4-M11 增长活动真实交互", () => {
  beforeEach(() => {
    state.mode = "normal";
    state.urls = [];
    state.calls = [];
    vi.mocked(apiFetch).mockClear();
  });

  afterEach(() => cleanup());

  it("展示列表字段，并通过品牌/状态/类型和分页触发真实查询参数", async () => {
    render(<CampaignPanel />);

    expect(await screen.findByText("春季品牌增长")).toBeTruthy();
    expect(state.urls[0]).toBe("/api/v1/brands?page_size=100");
    expect(screen.getByRole("columnheader", { name: "活动名称" })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "起止时间" })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "内容数" })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "进度" })).toBeTruthy();

    const row = screen.getByTestId("campaign-row-campaign-1");
    expect(row.textContent).toContain("测试品牌");
    expect(row.textContent).toContain("品牌曝光");
    expect(row.textContent).toContain("进行中");
    expect(row.textContent).toContain("4");
    expect(row.textContent).toContain("50%");
    expect(row.textContent).toContain("2026");

    fireEvent.change(screen.getByLabelText("品牌筛选"), { target: { value: "brand-1" } });
    fireEvent.change(screen.getByLabelText("状态筛选"), { target: { value: "active" } });
    fireEvent.change(screen.getByLabelText("类型筛选"), { target: { value: "brand_awareness" } });

    await waitFor(() => {
      const urls = state.urls.filter((url) => url.startsWith("/api/v1/campaigns?"));
      const latest = urls[urls.length - 1] || "";
      expect(latest).toContain("brand_id=brand-1");
      expect(latest).toContain("status=active");
      expect(latest).toContain("campaign_type=brand_awareness");
      expect(latest).toContain("page=1");
    });

    fireEvent.click(screen.getByRole("button", { name: "下一页" }));
    await waitFor(() => {
      const urls = state.urls.filter((url) => url.startsWith("/api/v1/campaigns?"));
      expect(urls[urls.length - 1]).toContain("page=2");
    });
  });

  it("新建活动提交显式品牌和合法字段", async () => {
    render(<CampaignPanel />);
    await screen.findByText("春季品牌增长");

    fireEvent.click(screen.getByRole("button", { name: "新建活动" }));
    fireEvent.change(screen.getByLabelText("活动名称"), { target: { value: "夏季增长活动" } });
    fireEvent.change(screen.getByLabelText("活动目标"), { target: { value: "提升线索" } });
    fireEvent.click(screen.getByRole("button", { name: "保存活动" }));

    await waitFor(() => {
      const body = bodyOf("/api/v1/campaigns");
      expect(body).toBeDefined();
      expect(body?.brand_id).toBe("brand-1");
      expect(body?.name).toBe("夏季增长活动");
      expect(body?.campaign_type).toBe("custom");
      expect(body?.status).toBe("draft");
      expect(body).not.toHaveProperty("content_count");
      expect(body).not.toHaveProperty("completion_rate");
    });
    expect(await screen.findByText(/活动「夏季增长活动」已创建/)).toBeTruthy();
  });

  it("详情展示基本信息、目标、计划/实际、内容、KPI 来源、UTM 链接和审计记录", async () => {
    render(<CampaignPanel />);
    fireEvent.click(await screen.findByRole("button", { name: "查看活动 春季品牌增长" }));

    expect(await screen.findByTestId("campaign-detail")).toBeTruthy();
    expect(screen.getByTestId("detail-basic").textContent).toContain("品牌：测试品牌");
    expect(screen.getByTestId("detail-goals").textContent).toContain("目标：提升品牌认知");
    expect(screen.getByTestId("detail-plan-stats").textContent).toContain("计划内容数");
    expect(screen.getByTestId("detail-actual-stats").textContent).toContain("已关联内容");
    expect(screen.getByTestId("detail-contents").textContent).toContain("春季新品介绍");

    const metrics = screen.getByTestId("detail-metrics");
    expect(metrics.textContent).toContain("系统");
    expect(metrics.textContent).toContain("人工");
    expect(metrics.textContent).toContain("外部");

    const links = screen.getByTestId("detail-links");
    expect(links.textContent).toContain("utm_source=newsletter");
    expect(screen.getByRole("link", { name: /utm_source=newsletter/ })).toBeTruthy();

    expect(screen.getByTestId("detail-activity").textContent).toContain("/api/v1/campaigns/campaign-1/activate");

    for (const suffix of ["overview", "contents", "metrics", "tracking-links"]) {
      expect(state.urls).toContain(`/api/v1/campaigns/campaign-1/${suffix}`);
    }
  });

  it("内容关联提交内容版本 UUID，绝不夹带 brand_id", async () => {
    render(<CampaignPanel />);
    fireEvent.click(await screen.findByRole("button", { name: "查看活动 春季品牌增长" }));
    await screen.findByTestId("detail-contents");

    await waitFor(() => {
      expect((screen.getByLabelText("选择内容版本") as HTMLSelectElement).options.length).toBeGreaterThan(1);
    });
    fireEvent.click(screen.getByRole("button", { name: "添加内容到计划" }));

    await waitFor(() => {
      const body = bodyOf("/api/v1/campaigns/campaign-1/contents");
      expect(body).toBeDefined();
      expect(body?.content_asset_id).toBe("content-1");
      expect(body?.content_version_id).toBe("version-1");
      expect(body).not.toHaveProperty("brand_id");
      expect(body).not.toHaveProperty("content_version");
    });
    expect(await screen.findByText("内容已加入活动计划")).toBeTruthy();
  });

  it("内容关联可绑定真实排期并保留内容版本溯源", async () => {
    render(<CampaignPanel />);
    fireEvent.click(await screen.findByRole("button", { name: "查看活动 春季品牌增长" }));
    await screen.findByTestId("detail-contents");

    await waitFor(() => {
      expect((screen.getByLabelText("关联已有排期") as HTMLSelectElement).options.length).toBeGreaterThan(1);
    });
    fireEvent.change(screen.getByLabelText("关联已有排期"), { target: { value: "schedule-1" } });
    fireEvent.click(screen.getByRole("button", { name: "添加内容到计划" }));

    await waitFor(() => {
      const body = bodyOf("/api/v1/campaigns/campaign-1/contents");
      expect(body).toBeDefined();
      expect(body?.content_asset_id).toBe("content-1");
      expect(body?.content_version_id).toBe("version-1");
      expect(body?.content_schedule_id).toBe("schedule-1");
      expect(body).not.toHaveProperty("brand_id");
    });
    expect(await screen.findByText("内容已加入活动计划")).toBeTruthy();
  });

  it("UTM 链接基于合法 URL 生成参数，并支持复制", async () => {
    render(<CampaignPanel />);
    fireEvent.click(await screen.findByRole("button", { name: "查看活动 春季品牌增长" }));
    await screen.findByTestId("detail-links");

    fireEvent.change(screen.getByLabelText("落地页地址"), { target: { value: "https://example.com/landing" } });
    fireEvent.change(screen.getByLabelText("UTM 来源"), { target: { value: "newsletter" } });
    fireEvent.change(screen.getByLabelText("UTM 媒介"), { target: { value: "email" } });
    fireEvent.change(screen.getByLabelText("UTM 活动"), { target: { value: "spring" } });

    await waitFor(() => {
      const preview = screen.getByTestId("utm-preview").textContent || "";
      const parsed = new URL(preview.replace(/^预览：/, "").trim());
      expect(parsed.protocol).toBe("https:");
      expect(parsed.searchParams.get("utm_source")).toBe("newsletter");
      expect(parsed.searchParams.get("utm_medium")).toBe("email");
      expect(parsed.searchParams.get("utm_campaign")).toBe("spring");
    });

    fireEvent.click(screen.getByRole("button", { name: "生成链接" }));
    await waitFor(() => {
      const body = bodyOf("/api/v1/campaigns/campaign-1/tracking-links");
      expect(body).toBeDefined();
      expect(body?.base_url).toBe("https://example.com/landing");
      expect(body?.utm_source).toBe("newsletter");
      expect(body?.utm_medium).toBe("email");
      expect(body?.utm_campaign).toBe("spring");
      expect(body).not.toHaveProperty("brand_id");
    });

    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    fireEvent.click(within(screen.getByTestId("detail-links")).getByRole("button", { name: "复制链接" }));
    await waitFor(() => expect(writeText).toHaveBeenCalled());
  });

  it("无权限返回 403 状态，空列表返回空状态", async () => {
    state.mode = "forbidden";
    const { unmount } = render(<CampaignPanel />);
    expect(await screen.findByTestId("campaign-forbidden")).toBeTruthy();
    expect(screen.getByText("当前账号无权访问增长活动或所选品牌，请联系组织管理员。")).toBeTruthy();
    unmount();
    cleanup();

    state.mode = "empty";
    render(<CampaignPanel />);
    expect(await screen.findByText("暂无增长活动")).toBeTruthy();
    expect(screen.queryByTestId("campaign-forbidden")).toBeNull();
  });
});
