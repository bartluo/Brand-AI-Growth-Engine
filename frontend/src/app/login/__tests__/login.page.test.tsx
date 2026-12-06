// Stage 17 RISK-1 — 登录页 next 参数开放重定向修复的组件级测试。
// 真实渲染 LoginPage；apiFetch 与 next/navigation 受控 mock；storeAuth 使用真实 auth 模块，
// 通过 localStorage 副作用断言凭据写入。不访问真实网络、不使用真实凭据。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import LoginPage from "../page";

// vi.mock 会被提升到文件顶部，mock 状态必须经 vi.hoisted 声明才能在工厂内引用。
const mocks = vi.hoisted(() => ({
  push: vi.fn(),
  next: null as string | null,
  apiFetch: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: mocks.push,
    replace: vi.fn(),
    refresh: vi.fn(),
    back: vi.fn(),
    forward: vi.fn(),
    prefetch: vi.fn(),
  }),
  useSearchParams: () => ({
    get: (key: string) => (key === "next" ? mocks.next : null),
  }),
}));

// 登录页含 next/link，脱离 Next App Router 上下文会抛错，用最小替身隔离。
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children?: React.ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

vi.mock("@/lib/api", () => ({
  apiFetch: (...args: unknown[]) => mocks.apiFetch(...args),
}));

const LS_ACCESS = "bage.access_token";
const LS_REFRESH = "bage.refresh_token";
const OK_BODY = { access_token: "test-access-token", refresh_token: "test-refresh-token" };

function renderLogin() {
  const utils = render(<LoginPage />);
  const inputs = utils.container.querySelectorAll("input");
  return {
    ...utils,
    usernameInput: inputs[0] as HTMLInputElement,
    passwordInput: inputs[1] as HTMLInputElement,
    submitButton: utils.getByRole("button", { name: "登录" }) as HTMLButtonElement,
  };
}

async function loginAs(options?: { username?: string; password?: string }) {
  const user = userEvent.setup();
  const view = renderLogin();
  await user.type(view.usernameInput, options?.username ?? "tester");
  await user.type(view.passwordInput, options?.password ?? "secret123");
  await user.click(view.submitButton);
  return { user, view };
}

describe("LoginPage：合法站内 next 路径", () => {
  beforeEach(() => {
    localStorage.clear();
    mocks.push.mockReset();
    mocks.apiFetch.mockReset();
    mocks.apiFetch.mockResolvedValue(OK_BODY);
    mocks.next = null;
  });
  afterEach(() => cleanup());

  it.each([
    ["缺失 next 参数", null, "/"],
    ["普通站内路径", "/reports", "/reports"],
    ["多级站内路径", "/settings/profile", "/settings/profile"],
    ["保留查询参数", "/reports?page=2", "/reports?page=2"],
    ["保留 hash", "/reports#history", "/reports#history"],
  ])("%s：router.push 收到 %s", async (_label, rawNext, expected) => {
    mocks.next = rawNext;

    await loginAs();

    await waitFor(() => expect(mocks.push).toHaveBeenCalledTimes(1));
    expect(mocks.push).toHaveBeenCalledWith(expected);
  });
});

describe("LoginPage：非法外部 next 路径一律回退 /", () => {
  beforeEach(() => {
    localStorage.clear();
    mocks.push.mockReset();
    mocks.apiFetch.mockReset();
    mocks.apiFetch.mockResolvedValue(OK_BODY);
  });
  afterEach(() => cleanup());

  it.each([
    ["https 绝对外链", "https://evil.example"],
    ["http 绝对外链", "http://evil.example"],
    ["协议相对 URL（//）", "//evil.example"],
    ["协议相对 URL（///）", "///evil.example"],
    ["javascript 协议", "javascript:alert(1)"],
    ["data 协议", "data:text/html,<script>alert(1)</script>"],
    ["反斜杠混淆", "/\\evil.example"],
    ["含 TAB 控制字符", "/reports\t?page=2"],
    ["含 NULL 控制字符", "/rep\x00orts"],
  ])("%s：恶意值 %s 不会到达 router.push", async (_label, malicious) => {
    mocks.next = malicious;

    await loginAs();

    await waitFor(() => expect(mocks.push).toHaveBeenCalledTimes(1));
    // 唯一一次导航的真实参数必须是安全回退值，恶意输入不得原样出现
    expect(mocks.push).toHaveBeenCalledWith("/");
    expect(mocks.push).not.toHaveBeenCalledWith(malicious);
  });
});

describe("LoginPage：登录流程回归", () => {
  beforeEach(() => {
    localStorage.clear();
    mocks.push.mockReset();
    mocks.apiFetch.mockReset();
    mocks.next = null;
  });
  afterEach(() => cleanup());

  it("登录成功：先写入真实凭据，再执行站内导航，且请求参数正确", async () => {
    mocks.apiFetch.mockResolvedValue(OK_BODY);
    // 在导航发生的瞬间断言凭据已落盘，固化“先保存 Token 再跳转”的顺序
    mocks.push.mockImplementation(() => {
      expect(localStorage.getItem(LS_ACCESS)).toBe(OK_BODY.access_token);
      expect(localStorage.getItem(LS_REFRESH)).toBe(OK_BODY.refresh_token);
    });

    await loginAs({ username: "alice", password: "passw0rd" });

    expect(mocks.apiFetch).toHaveBeenCalledWith(
      "/api/v1/auth/login",
      expect.objectContaining({ method: "POST" }),
    );
    const callInit = mocks.apiFetch.mock.calls[0][1] as RequestInit;
    expect(JSON.parse(callInit.body as string)).toEqual({ username: "alice", password: "passw0rd" });
    expect(mocks.push).toHaveBeenCalledWith("/");
  });

  it("登录失败：展示错误、不写凭据、不导航", async () => {
    mocks.apiFetch.mockRejectedValue(new Error("用户名或密码错误"));

    const { view } = await loginAs();

    expect(view.getByText("用户名或密码错误")).toBeInTheDocument();
    expect(localStorage.getItem(LS_ACCESS)).toBeNull();
    expect(localStorage.getItem(LS_REFRESH)).toBeNull();
    expect(mocks.push).not.toHaveBeenCalled();
  });

  it("登录中重复提交：disabled 防重提保证 apiFetch 仅一次、导航仅一次", async () => {
    mocks.apiFetch.mockResolvedValue(OK_BODY);
    const user = userEvent.setup();
    const view = renderLogin();
    await user.type(view.usernameInput, "bob");
    await user.type(view.passwordInput, "secret");
    // 首次 click 的 act 结束后按钮已进入 disabled，第二次 click 不应触发 submit
    await fireEvent.click(view.submitButton);
    await fireEvent.click(view.submitButton);

    await waitFor(() => expect(mocks.push).toHaveBeenCalledTimes(1));
    expect(mocks.apiFetch).toHaveBeenCalledTimes(1);
  });

  it("非法 next 不影响登录成功：凭据正常写入，导航安全回退到 /", async () => {
    mocks.next = "//evil.example";
    mocks.apiFetch.mockResolvedValue(OK_BODY);

    await loginAs();

    await waitFor(() => expect(mocks.push).toHaveBeenCalledTimes(1));
    expect(mocks.push).toHaveBeenCalledWith("/");
    expect(localStorage.getItem(LS_ACCESS)).toBe(OK_BODY.access_token);
    expect(localStorage.getItem(LS_REFRESH)).toBe(OK_BODY.refresh_token);
  });
});
