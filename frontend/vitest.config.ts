import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

// Stage 17 T4 P1 — Vitest 配置（仅服务 L1-L3 前端测试，不参与 next build / 生产打包）。
// 隔离原则：
//   - 显式排除 Wave 2.3 的 node:test 测试源文件，node:test 与 Vitest 各自独立运行；
//   - 排除 .test-build（node:test 的 tsc 编译产物）、.next、node_modules、coverage；
//   - 路径别名 @/* 与 tsconfig.json 的 paths 保持一致；
//   - 不加载任何真实 .env / .env.local，BASE 类环境变量仅在具体测试内用 vi.stubEnv 注入。
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  test: {
    environment: "happy-dom",
    globals: false,
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    exclude: [
      "**/node_modules/**",
      "**/.next/**",
      "**/.test-build/**",
      "**/coverage/**",
      // Wave 2.3 资产：node:test 用例只允许由 `node --test` 运行，Vitest 不得收集。
      "**/api.content-disposition.test.ts",
    ],
    coverage: {
      provider: "v8",
      include: ["src/lib/**/*.{ts,tsx}"],
      exclude: ["src/**/__tests__/**", "src/test/**"],
    },
  },
});
