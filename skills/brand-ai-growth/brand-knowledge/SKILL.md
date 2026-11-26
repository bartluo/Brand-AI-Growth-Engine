# 子 Skill：brand-knowledge（品牌知识引擎）

## 适用场景
需要从品牌事实、产品资料、知识文档中检索可溯源上下文时。

## 输入
- brand_id、query（必填）；可选 product_id、top_k

## 输出
带来源编号与相似度的知识片段列表。

## 执行步骤
问题向量化 → pgvector 余弦检索 → 关联文档/事实/产品 → 返回带出处片段。

## 调用工具
`knowledge_search`（只读）。

## 异常处理
无就绪文档时返回空列表，不编造内容。

## 验收标准
每条结果含 document、chunk、similarity；不返回未 ready 文档内容。
