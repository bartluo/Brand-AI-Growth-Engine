// P4-M14-R1：真实执行 SDK 源码的行为测试（不是字符串检查）。
// 通过读取 backend/app/tracking/tracker.js 原文并在 DOM 环境中执行，
// 验证"撤回同意 / reset 后，尚未发送的事件不会继续发送"等隐私行为。
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Vitest 的 cwd 为 frontend 目录，SDK 源码位于同级 backend 目录
const SDK_PATH = resolve(process.cwd(), "..", "backend", "app", "tracking", "tracker.js");
const SDK_SOURCE = readFileSync(SDK_PATH, "utf8");
const KEY = "pk_test_tracking_key";
const ENDPOINT = "https://api.test";

type SentBatch = {
  url: string;
  events: Array<Record<string, unknown>>;
  signal?: AbortSignal;
};

type PendingTimer = { id: number; fn: () => void; cancelled: boolean };

let sent: SentBatch[] = [];
let timers: PendingTimer[] = [];
let timerSeq = 1;
let originalSetTimeout: typeof window.setTimeout;
let originalClearTimeout: typeof window.clearTimeout;
let fetchImpl: (call: SentBatch) => Promise<{ ok: boolean; status: number }>;

function installFetch() {
  sent = [];
  (window as unknown as { fetch: unknown }).fetch = vi.fn((url: string, options: {
    body?: string;
    signal?: AbortSignal;
  }) => {
    const parsed = JSON.parse(options.body || "{}");
    const call: SentBatch = { url, events: parsed.events || [], signal: options.signal };
    sent.push(call);
    return fetchImpl(call);
  });
}

function installTimers() {
  timers = [];
  timerSeq = 1;
  (window as unknown as { setTimeout: unknown }).setTimeout = ((fn: () => void) => {
    const id = timerSeq++;
    timers.push({ id, fn, cancelled: false });
    return id;
  }) as unknown as typeof window.setTimeout;
  (window as unknown as { clearTimeout: unknown }).clearTimeout = ((id: number) => {
    const target = timers.find((item) => item.id === id);
    if (target) target.cancelled = true;
  }) as unknown as typeof window.clearTimeout;
}

function runTimers() {
  const snapshot = timers.slice();
  snapshot.forEach((item) => {
    if (!item.cancelled) item.fn();
  });
  timers = timers.filter((item) => !item.cancelled);
}

type TrackerApi = {
  init: (options: Record<string, unknown>) => unknown;
  track: (name: string, props?: Record<string, unknown>) => boolean;
  conversion: (name: string, props?: Record<string, unknown>, value?: number) => boolean;
  pageView: () => void;
  consent: (state: string) => boolean;
  reset: () => boolean;
  flush: () => void;
  pendingCount: () => number;
  consentState: () => string;
  visitorId: () => string;
  sessionId: () => string;
};

function loadSdk(init: Record<string, unknown> = {}): TrackerApi {
  delete (window as unknown as { __BAGE_TRACKER__?: boolean }).__BAGE_TRACKER__;
  delete (window as unknown as { BageTracker?: unknown }).BageTracker;
  localStorage.clear();
  // eslint-disable-next-line no-new-func
  new Function(SDK_SOURCE)();
  const tracker = (window as unknown as { BageTracker: TrackerApi }).BageTracker;
  tracker.init({ trackingKey: KEY, endpoint: ENDPOINT, autoPageView: false, ...init });
  return tracker;
}

function allEvents(): Array<Record<string, unknown>> {
  return sent.flatMap((batch) => batch.events);
}

function eventNames(): string[] {
  return allEvents().map((event) => String(event.event_name));
}

beforeEach(() => {
  originalSetTimeout = window.setTimeout;
  originalClearTimeout = window.clearTimeout;
  fetchImpl = async () => ({ ok: true, status: 200 });
  installFetch();
  installTimers();
});

afterEach(() => {
  (window as unknown as { setTimeout: unknown }).setTimeout = originalSetTimeout;
  (window as unknown as { clearTimeout: unknown }).clearTimeout = originalClearTimeout;
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("P4-M14-R1 撤回同意后的队列清理", () => {
  it("已有事件入队后撤回同意，队列立即清空", () => {
    const tracker = loadSdk({ autoPageView: true });
    tracker.track("cta_click");
    expect(tracker.pendingCount()).toBeGreaterThan(0);

    tracker.consent("denied");

    expect(tracker.pendingCount()).toBe(0);
    expect(tracker.consentState()).toBe("denied");
    runTimers();
    expect(sent).toHaveLength(0);
  });

  it("撤回同意后手动 flush 不发送任何旧事件", () => {
    const tracker = loadSdk({ autoPageView: true });
    tracker.track("old_event");
    tracker.consent("denied");

    tracker.flush();

    expect(sent).toHaveLength(0);
    expect(tracker.pendingCount()).toBe(0);
  });

  it("撤回同意后 pagehide 不发送旧事件", () => {
    const tracker = loadSdk({ autoPageView: true });
    tracker.track("old_event");
    tracker.consent("denied");

    window.dispatchEvent(new Event("pagehide"));

    expect(sent).toHaveLength(0);
  });

  it("撤回同意后 visibilitychange 不发送旧事件", () => {
    const tracker = loadSdk({ autoPageView: true });
    tracker.track("old_event");
    tracker.consent("denied");

    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));

    expect(sent).toHaveLength(0);
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
  });

  it("撤回同意后 track 不产生可发送事件", () => {
    const tracker = loadSdk({ autoPageView: true });
    tracker.consent("denied");

    expect(tracker.track("after_denied")).toBe(true);
    expect(tracker.pendingCount()).toBe(0);

    runTimers();
    tracker.flush();
    expect(sent).toHaveLength(0);
  });

  it("撤回同意后 conversion 不产生可发送事件", () => {
    const tracker = loadSdk({ autoPageView: true });
    tracker.consent("denied");

    expect(tracker.conversion("signup", { plan: "pro" }, 199)).toBe(true);
    expect(tracker.pendingCount()).toBe(0);

    runTimers();
    tracker.flush();
    expect(sent).toHaveLength(0);
  });

  it("再次 granted 后可以正常产生新的 page_view", () => {
    const tracker = loadSdk({ autoPageView: true });
    tracker.track("before_denied");
    tracker.consent("denied");
    expect(tracker.pendingCount()).toBe(0);

    tracker.consent("granted");
    expect(tracker.consentState()).toBe("granted");
    // 重新授权从当前页面产生新的 page_view
    expect(tracker.pendingCount()).toBe(1);
    runTimers();

    expect(eventNames()).toEqual(["page_view"]);
    expect(allEvents().every((event) => event.consent === "granted")).toBe(true);
  });

  it("再次 granted 后不会恢复撤回前的旧队列", () => {
    const tracker = loadSdk({ autoPageView: true });
    tracker.track("before_denied");
    tracker.consent("denied");
    tracker.consent("granted");
    runTimers();

    expect(eventNames()).not.toContain("before_denied");

    tracker.track("after_grant");
    runTimers();
    expect(eventNames()).toContain("after_grant");
    expect(eventNames()).not.toContain("before_denied");
  });
});

describe("P4-M14-R1 reset 身份隔离", () => {
  it("reset 后旧 visitor 的待发送事件不再发送", () => {
    const tracker = loadSdk({ autoPageView: true });
    const oldVisitor = tracker.visitorId();
    tracker.track("old_visitor_event");
    expect(tracker.pendingCount()).toBeGreaterThan(0);

    tracker.reset();

    expect(tracker.pendingCount()).toBe(0);
    runTimers();
    tracker.flush();
    expect(sent).toHaveLength(0);
    expect(tracker.visitorId()).not.toBe(oldVisitor);
  });

  it("reset 后新访客可以正常产生事件，且不会带上旧 visitor_id", () => {
    const tracker = loadSdk({ autoPageView: true });
    const oldVisitor = tracker.visitorId();
    tracker.track("old_visitor_event");
    tracker.reset();
    runTimers();
    expect(sent).toHaveLength(0);

    tracker.track("new_visitor_event");
    runTimers();

    expect(eventNames()).toEqual(["new_visitor_event"]);
    const event = allEvents()[0];
    expect(event.visitor_id).not.toBe(oldVisitor);
    expect(event.visitor_id).toBe(tracker.visitorId());
  });
});

describe("P4-M14-R1 已发送请求与待发送队列的区别", () => {
  it("撤回同意会中止尚未完成的请求，但不会声称撤回服务端已接收的数据", async () => {
    type HttpResponse = { ok: boolean; status: number };
    const resolver: { fn: ((value: HttpResponse) => void) | null } = { fn: null };
    fetchImpl = () => new Promise<HttpResponse>((resolve) => { resolver.fn = resolve; });
    const tracker = loadSdk({ autoPageView: true });
    tracker.track("inflight_event");
    tracker.flush();

    expect(sent).toHaveLength(1);
    const signal = sent[0].signal;
    expect(signal).toBeTruthy();
    expect(signal?.aborted).toBe(false);

    tracker.consent("denied");
    expect(signal?.aborted).toBe(true);
    // 请求已发出且不会被重试：不产生新的网络请求
    expect(sent).toHaveLength(1);
    expect(tracker.pendingCount()).toBe(0);

    resolver.fn?.({ ok: false, status: 500 });
    await Promise.resolve();
    await Promise.resolve();
    expect(sent).toHaveLength(1);
  });

  it("requireConsent=true 时未授权不发送任何事件，授权后从当前页面开始采集", () => {
    const tracker = loadSdk({ autoPageView: true, requireConsent: true });
    expect(tracker.consentState()).toBe("unknown");
    expect(tracker.pendingCount()).toBe(0);

    tracker.track("blocked_event");
    runTimers();
    expect(sent).toHaveLength(0);

    tracker.consent("granted");
    runTimers();
    expect(sent).toHaveLength(1);
    expect(eventNames()).toEqual(["page_view"]);
    expect(eventNames()).not.toContain("blocked_event");
  });
});
