/** @type {import('next').NextConfig} */
const nextConfig = {
  env: {
    NEXT_PUBLIC_API_BASE: process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000",
  },
  // 允许的开发来源（消除 Next.js 15 跨域 dev 警告）
  allowedDevOrigins: ["http://localhost:3000", "http://127.0.0.1:3000"],
  // 生产构建安全响应头（Next 层，与后端 SecurityHeaders 互补）
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          // 防止点击劫持
          { key: "X-Frame-Options", value: "DENY" },
          // 防止 MIME 嗅探
          { key: "X-Content-Type-Options", value: "nosniff" },
          // 引用来源策略
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          // 权限策略：禁用不需要的浏览器能力
          {
            key: "Permissions-Policy",
            value: "camera=(), microphone=(), geolocation=(), interest-cohort=()",
          },
          // HSTS 仅在 HTTPS 生产环境生效（本地 http 会被浏览器忽略）
          ...(process.env.APP_ENV === "production"
            ? [
                {
                  key: "Strict-Transport-Security",
                  value: "max-age=63072000; includeSubDomains; preload",
                },
              ]
            : []),
        ],
      },
    ];
  },
};

export default nextConfig;
