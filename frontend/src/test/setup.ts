// Stage 17 T4 P1 — Vitest 全局测试环境 setup。
// 仅注册 jest-dom DOM 匹配器与测试后清理，不植入任何生产逻辑、不读取真实 .env 凭据。
import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

// 每个用例后卸载渲染的组件，避免 DOM 状态跨用例污染（本阶段以 API Client 测试为主，为后续 L2 组件测试预置）。
afterEach(() => {
  cleanup();
});
