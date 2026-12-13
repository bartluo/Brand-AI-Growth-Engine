// P4-M07-WP1 前端：WordPress 发布管理页测试。
// 通过 mock apiFetch 验证：站点列表/新增/连接测试、发布确认、发布记录状态与外部链接、错误态。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const state = vi.hoisted(() => ({
  calls: [] as { url: string; method: string; body: unknown }[],
  fail: false,
  testOk: true,
}));

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

vi.mock("@/components/protected-route", () => ({
  default: ({ path, children }: { path: string; children: React.ReactNode }) => (
    <div data-path={path}>{children}</div>
  ),
}));

vi.mock("@/lib/auth", () => ({
  payloadCanAction: () => true,
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, init?: RequestInit) => {
    const method = (init?.method || "GET").toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    state.calls.push({ url, method, body });
    if (state.fail) throw new Error("后端不可用");
    if (url.startsWith("/api/v1/brands")) {
      return { items: [{ id: "brand-1", name: "测试品牌" }], total: 1 };
    }
    if (url.startsWith("/api/v1/publishing/content/publishable")) {
      return [{
        content_id: "asset-1", title: "GEO 入门指南", status: "approved",
        current_version: 3, updated_at: "2026-12-13T09:00:00Z",
        last_publish_status: null, last_external_url: null,
      }];
    }
    if (url.startsWith("/api/v1/publishing/connections") && method === "GET") {
      return {
        items: [{
          id: "conn-1", brand_id: "brand-1", platform: "wordpress", name: "品牌官网",
          site_url: "https://example.com", username: "editor", status: "active",
          last_test_status: "ok", last_test_at: null, last_test_error: null,
          default_publish_mode: "draft", credential_configured: true,
          credential_fingerprint: "abcd1234", created_at: "2026-12-13T10:00:00Z",
        }],
        total: 1,
      };
    }
    if (url.startsWith("/api/v1/publishing/records")) {
      return {
        items: [{
          id: "rec-1", content_asset_id: "asset-1", content_title: "GEO 入门指南",
          publishing_connection_id: "conn-1", connection_name: "品牌官网",
          connection_site_url: "https://example.com", platform: "wordpress",
          publish_mode: "publish", external_post_id: "42",
          external_url: "https://example.com/geo-guide", publish_status: "published",
          published_at: "2026-12-13T10:05:00Z", last_error_code: null,
          last_error_message: null, attempts: 1, created_at: "2026-12-13T10:00:00Z",
        }],
        total: 1,
      };
    }
    if (url.includes("/test")) {
      return { ok: state.testOk, status: "ok", message: state.testOk ? "" : "401 认证失败", site_user: "editor" };
    }
    return { items: [], total: 0 };
  }),
}));

import PublishingPage from "../page";

function findCall(fragment: string) {
  return state.calls.find((c) => c.url.includes(fragment));
}

describe("PublishingPage", () => {
  beforeEach(() => {
    state.calls.length = 0;
    state.fail = false;
    state.testOk = true;
    window.localStorage.clear();
  });
  afterEach(() => cleanup());

  it("站点管理：展示已配置站点与凭证状态，且不回显密码", async () => {
    render(<PublishingPage />);
    expect(await screen.findByText("品牌官网")).toBeTruthy();
    expect(screen.getByText("凭证：已配置")).toBeTruthy();
    expect(screen.getByText("连接测试：成功")).toBeTruthy();
    expect(document.body.textContent || "").not.toContain("abcd1234");
  });

  it("新增站点：提交表单时凭证明文只进入请求体，不写入浏览器存储", async () => {
    render(<PublishingPage />);
    await screen.findByText("品牌官网");

    fireEvent.change(screen.getByPlaceholderText("站点名称（如：品牌官网）"), {
      target: { value: "测试站" },
    });
    fireEvent.change(screen.getByPlaceholderText("站点地址 https://example.com"), {
      target: { value: "https://wp.example.com" },
    });
    fireEvent.change(screen.getByPlaceholderText("WordPress 用户名"), {
      target: { value: "admin" },
    });
    fireEvent.change(screen.getByPlaceholderText("WordPress 应用密码"), {
      target: { value: "abcd efgh ijkl" },
    });
    fireEvent.click(screen.getByText("添加站点"));

    await waitFor(() => {
      const call = state.calls.find((c) => c.method === "POST" && c.url === "/api/v1/publishing/connections");
      expect(call).toBeTruthy();
      expect((call?.body as Record<string, unknown>).application_password).toBe("abcd efgh ijkl");
      expect((call?.body as Record<string, unknown>).brand_id).toBe("brand-1");
    });
    expect(JSON.stringify(window.localStorage)).not.toContain("abcd efgh ijkl");
  });

  it("连接测试：成功后展示站点用户，失败展示错误原因", async () => {
    render(<PublishingPage />);
    await screen.findByText("品牌官网");

    fireEvent.click(screen.getByText("测试连接"));
    expect(await screen.findByText(/连接成功/)).toBeTruthy();
    expect(findCall("/connections/conn-1/test")?.method).toBe("POST");

    state.testOk = false;
    fireEvent.click(screen.getByText("测试连接"));
    expect(await screen.findByText(/连接失败：401 认证失败/)).toBeTruthy();
  });

  it("正式发布：未勾选风险确认时不提交，勾选后提交 publish 模式", async () => {
    render(<PublishingPage />);
    await screen.findByText("品牌官网");

    fireEvent.click(screen.getByText(/内容发布/));
    await screen.findByText("GEO 入门指南");

    fireEvent.change(screen.getByDisplayValue("先创建 WordPress 草稿"), {
      target: { value: "publish" },
    });
    expect(screen.getByText("正式发布风险提示")).toBeTruthy();

    fireEvent.click(screen.getByText("发起发布"));
    await waitFor(() => expect(screen.getByText(/勾选风险确认/)).toBeTruthy());
    expect(state.calls.some((c) => c.url === "/api/v1/publishing/content/asset-1")).toBe(false);

    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByText("发起发布"));
    await waitFor(() => {
      const call = state.calls.find((c) => c.url === "/api/v1/publishing/content/asset-1");
      expect(call?.method).toBe("POST");
      expect((call?.body as Record<string, unknown>).publish_mode).toBe("publish");
      expect((call?.body as Record<string, unknown>).publishing_connection_id).toBe("conn-1");
    });
  });

  it("发布记录：展示状态、失败原因与真实文章外链", async () => {
    render(<PublishingPage />);
    await screen.findByText("品牌官网");

    fireEvent.click(screen.getByText(/发布记录/));
    expect(await screen.findByText("GEO 入门指南")).toBeTruthy();
    expect(screen.getByText("已发布")).toBeTruthy();
    const link = screen.getByText("https://example.com/geo-guide") as HTMLAnchorElement;
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(screen.getByText(/站点：品牌官网/)).toBeTruthy();
  });

  it("接口失败：展示错误态与重试入口", async () => {
    state.fail = true;
    render(<PublishingPage />);
    expect(await screen.findByText("加载失败")).toBeTruthy();
    expect(screen.getByText("重试")).toBeTruthy();
  });
});
