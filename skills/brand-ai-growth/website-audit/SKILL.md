# 子 Skill：website-audit（官网技术诊断）

## 适用场景
检测官网对搜索引擎与 AI 爬虫的可访问性，对应 AUDIT 模式。

## 输入
- brand_id、target_url（必填）；可选 max_depth(0–3)、max_pages(1–50)

## 输出
审计 ID、五维评分、问题清单与建议。

## 执行步骤
SSRF 校验 → 受限 BFS 抓取 → robots/sitemap/llms 检测 → Playwright 渲染 → 评分 → 落库。

## 调用工具
`website_audit`（内部写，复用 M04 管道）。

## 异常处理
入口无 200 响应置 failed；越域/私网按 SSRF 规则拒绝；单页失败不阻断整轮。

## 验收标准
报告含五维分数且每个扣分项有原因+建议；历史可对比。
