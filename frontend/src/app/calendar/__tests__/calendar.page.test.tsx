import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { apiFetch } from "@/lib/api";
import CalendarPanel from "@/app/calendar/CalendarPanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const state = vi.hoisted(() => ({
  scheduledAt: "",
  urls: [] as string[],
  calls: [] as { url: string; init?: RequestInit }[],
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, init?: RequestInit) => {
    state.urls.push(url);
    state.calls.push({ url, init });
    if (url.startsWith("/api/v1/brands")) {
      return { items: [{ id: "brand-1", name: "测试品牌" }], total: 1 };
    }
    if (url.startsWith("/api/v1/content/platform-adaptation/platforms")) {
      return [
        { platform: "官网博客", publish_connector: "wordpress" },
        { platform: "小红书", publish_connector: null },
      ];
    }
    if (url.startsWith("/api/v1/publishing/content/publishable")) {
      return [{ content_id: "content-1", title: "测试内容", status: "approved", current_version: 3 }];
    }
    if (url.startsWith("/api/v1/publishing/connections")) {
      return {
        items: [{ id: "conn-1", name: "官网站点", site_url: "https://example.test", status: "active" }],
        total: 1,
      };
    }
    if (url.includes("/platform-adaptation/assets/") && url.endsWith("/variants")) return [];
    if (url.startsWith("/api/v1/content/calendar/")) {
      return {
        id: "schedule-1",
        asset_id: "content-1",
        title: "测试内容",
        platform: "小红书",
        scheduled_at: state.scheduledAt,
        timezone: "UTC",
        review_status: "approved",
        schedule_status: "scheduled",
        publish_status: "pending",
        publish_mode: "manual",
        content_version: 3,
        publishing_connection_id: null,
        needs_manual_publish: true,
        publishing_record_id: null,
        external_url: null,
        last_error_code: null,
        last_error_message: null,
        can_retry: false,
        auto_publish_supported: false,
        execution_attempt: 0,
      };
    }
    if (url.startsWith("/api/v1/content/calendar?")) {
      return {
        events: [{
          id: "schedule-1",
          asset_id: "content-1",
          title: "测试内容",
          platform: "小红书",
          scheduled_at: state.scheduledAt,
          timezone: "UTC",
          review_status: "approved",
          schedule_status: "scheduled",
          publish_status: "pending",
          publish_mode: "manual",
          needs_manual_publish: true,
          publishing_record_id: null,
          external_url: null,
          last_error_code: null,
          last_error_message: null,
        }],
        summary: {},
      };
    }
    if (url === "/api/v1/content/calendar" && init?.method === "POST") return { id: "schedule-2" };
    if (url === "/api/v1/content/calendar/batch" && init?.method === "POST") return { results: [] };
    return {};
  }),
  apiFetchBlob: vi.fn(),
}));

vi.mock("@/lib/auth", () => ({
  payloadCanAction: vi.fn(() => true),
}));

describe("P4-M10 内容日历真实交互", () => {
  beforeEach(() => {
    state.urls = [];
    state.calls = [];
    state.scheduledAt = new Date(Date.now() + 3600_000).toISOString();
    vi.mocked(apiFetch).mockClear();
  });

  afterEach(() => cleanup());

  it("展示真实排期并支持视图和筛选触发的日历查询", async () => {
    render(<CalendarPanel />);

    expect(await screen.findByText("测试内容")).toBeTruthy();
    expect(screen.getByText("小红书")).toBeTruthy();
    expect(screen.getByText("审核通过 · 已排期/等待执行")).toBeTruthy();
    expect(screen.getByText("内容准备/待人工发布")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "周视图" }));
    await waitFor(() => expect(state.urls.filter((u) => u.startsWith("/api/v1/content/calendar?")).length).toBeGreaterThan(1));

    fireEvent.change(screen.getByLabelText("平台筛选"), { target: { value: "小红书" } });
    fireEvent.change(screen.getByLabelText("排期状态筛选"), { target: { value: "scheduled" } });
    await waitFor(() => {
      const query = state.urls.filter((u) => u.startsWith("/api/v1/content/calendar?")).map(decodeURI).join(" ");
      expect(query).toContain("platform=小红书");
      expect(query).toContain("status=scheduled");
    });
  });

  it("新建排期时提交数据库内容版本、用户时区和 UTC 时间", async () => {
    render(<CalendarPanel />);

    fireEvent.click(await screen.findByRole("button", { name: "新建排期" }));
    await screen.findByDisplayValue("测试内容（v3）");
    fireEvent.click(screen.getByRole("button", { name: "保存排期" }));

    await waitFor(() => {
      const post = state.calls.find((c) => c.url === "/api/v1/content/calendar" && c.init?.method === "POST");
      expect(post).toBeDefined();
      const body = JSON.parse(String(post?.init?.body));
      expect(body.content_asset_id).toBe("content-1");
      expect(body.content_version).toBe(3);
      expect(body.platform).toBe("官网博客");
      expect(body.publishing_connection_id).toBe("conn-1");
      expect(body.timezone).toBeTruthy();
      expect(body.scheduled_at).toMatch(/^\d{4}-\d{2}-\d{2}T.*Z$/);
    });
    expect(await screen.findByText("排期已创建，Worker 将在到期后自动扫描执行。")).toBeTruthy();
  });
});
