# 子 Skill：geo-content（GEO 内容生产）

## 适用场景
基于品牌知识库与选题生成可验证、AI 友好的原创内容，对应 GROWTH 模式。

## 输入
- brand_id、topic_id（生成）；asset_id（核验）

## 输出
Markdown 初稿、来源列表、事实核验报告、七维质量分、版本快照。

## 执行步骤
检索事实/产品/知识 → 受限提示词生成 → 事实核验（无来源数字/案例拦截）→ 七维评分 → 版本保存。

## 调用工具
`content_generate`、`content_validate`、`knowledge_search`。

## 异常处理
LLM 失败置 generation_meta.failed；无来源的客户案例/数据/报道/评价进入未核实项；缺资料标注"待品牌确认"。

## 验收标准
正文事实句带来源编号；未审核内容状态停留在 draft/reviewing，不能发布。
