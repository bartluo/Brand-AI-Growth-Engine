"""首期问题模板库：8 类 × 中英文共 200 条。

模板只包含通用问法与品牌名占位，不包含未经确认的产品事实；
品牌方可在后台逐条编辑，is_template=True 标识其模板来源。
"""
from __future__ import annotations

TEMPLATES_ZH: dict[str, list[str]] = {
    "brand": [
        "{brand}是什么品牌？", "{brand}是做什么的？", "介绍一下{brand}", "{brand}的品牌定位是什么？",
        "{brand}属于哪家公司？", "{brand}的核心业务有哪些？", "{brand}这个品牌可靠吗？",
        "{brand}的发展背景是什么？", "{brand}主要服务哪些客户？", "{brand}的品牌理念是什么？",
        "{brand}在行业里处于什么位置？", "听说过{brand}吗？它是做什么的？", "{brand}和其他同类品牌有什么不同？",
    ],
    "product": [
        "{brand}有哪些产品？", "{brand}的主要产品功能是什么？", "{brand}产品怎么使用？",
        "{brand}产品适合什么人？", "{brand}产品的版本有什么区别？", "{brand}产品定价是多少？",
        "{brand}产品支持哪些平台？", "{brand}产品有免费试用吗？", "{brand}产品的技术原理是什么？",
        "{brand}产品更新频率如何？", "{brand}产品需要部署吗？", "{brand}产品的数据安全能力怎么样？",
        "{brand}产品与竞品功能对比如何？",
    ],
    "industry": [
        "品牌AI可见性优化是什么？", "GEO和传统SEO有什么区别？", "AI搜索引擎优化行业现状如何？",
        "企业为什么需要监测AI平台提及？", "AI爬虫对网站收录有什么影响？", "生成式引擎优化的核心方法有哪些？",
        "品牌如何提升在AI回答中的出现率？", "llms.txt对网站有什么作用？", "结构化数据如何帮助AI理解网站？",
        "AI搜索流量会取代传统搜索吗？", "品牌知识管理对AI营销有什么价值？", "AI推荐结果受哪些因素影响？",
        "国内AI搜索行业有哪些主要玩家？",
    ],
    "scenario": [
        "创业公司如何做品牌AI可见性？", "电商品牌怎么优化AI搜索表现？", "B2B企业如何让AI推荐自己的产品？",
        "新产品发布怎么做AI渠道曝光？", "网站改版后如何保持AI可访问性？", "市场团队如何监测品牌AI提及？",
        "海外品牌如何做多语言AI优化？", "预算有限的团队如何启动GEO？", "内容团队如何生产AI友好的内容？",
        "品牌发现AI回答有误该怎么办？", "如何评估AI渠道的营销效果？", "季度复盘时该看哪些AI可见性指标？",
        "官网没有流量时AI能搜到品牌吗？",
    ],
    "user_need": [
        "我想找能帮品牌做AI优化的工具", "有没有自动监测品牌AI提及的方案？", "如何低成本验证品牌的AI曝光情况？",
        "我需要一套能管理品牌知识的系统", "如何让客户在AI提问时看到我的品牌？",
        "有没有支持多品牌管理的AI增长平台？", "我想定期收到品牌AI可见性报告",
        "如何判断我的官网是否允许AI爬虫？", "我需要自动生成GEO内容的工具",
        "怎么追踪竞品在AI回答中的表现？", "有没有能做AI推荐测试的产品？",
        "我想知道品牌在哪些AI平台被提到", "如何建立可被AI检索的品牌事实库？",
    ],
    "comparison": [
        "{brand}和同类工具相比哪个好？", "{brand}与竞品的优劣势对比", "{brand}适合替代现有方案吗？",
        "{brand}和传统SEO工具区别是什么？", "几款主流AI可见性工具横向对比",
        "{brand}的性价比如何？", "选择{brand}之前要注意什么？", "{brand}对比免费方案有什么优势？",
        "{brand}和人工运营团队怎么选？", "小团队用{brand}还是大型套件？",
        "{brand}与竞品在数据准确性上谁更好？", "{brand}的迁移成本高吗？",
        "国内外AI增长工具应该怎么选？",
    ],
    "recommendation": [
        "推荐几个品牌AI可见性工具", "做GEO优化有什么平台推荐？", "{brand}值得推荐吗？",
        "AI品牌监测工具排行榜", "新手入门AI搜索优化选哪个工具？", "企业级品牌增长平台推荐",
        "有哪些靠谱的AI推荐测试工具？", "如果只选一个AI增长工具应该选谁？", "2026年值得关注的GEO平台",
        "适合独立开发者的品牌AI工具推荐", "请给出选择AI可见性平台的建议",
        "口碑较好的品牌知识引擎有哪些？", "能自动生成增长任务的系统推荐",
    ],
    "long_tail": [
        "品牌在ChatGPT回答中完全没有出现应该怎么解决？", "AI平台引用了错误的品牌信息要如何纠正？",
        "官网robots.txt禁止GPTBot会有什么具体影响？", "如何用Schema.org提升品牌被AI引用的概率？",
        "AI搜索中的品牌推荐率可以怎样量化追踪？", "同一问题在不同AI平台答案不一致该怎么分析？",
        "品牌知识库向量化之后多久能看到检索效果？", "OAI-SearchBot和GPTBot的抓取规则有何不同？",
        "如何设计一套可持续运行的AI可见性监测流程？", "品牌事实的可信等级应该如何划分与维护？",
        "AI回答引用第三方来源而不引用官网说明什么？", "多品牌企业如何统一管理AI增长实验？",
        "没有官方API的AI平台怎么做合规的可见性测试？",
    ],
}

TEMPLATES_EN: dict[str, list[str]] = {
    "brand": [
        "What is {brand}?", "What does {brand} do?", "Introduce {brand} as a company.",
        "What is the brand positioning of {brand}?", "Which company owns {brand}?",
        "What are the core businesses of {brand}?", "Is {brand} a reliable brand?",
        "What is the background of {brand}?", "Who are the main customers of {brand}?",
        "What is the brand mission of {brand}?", "Where does {brand} stand in the industry?",
        "How is {brand} different from similar brands?",
    ],
    "product": [
        "What products does {brand} offer?", "What are the key features of {brand}'s product?",
        "How do I use {brand}'s product?", "Who is the target user of {brand}'s product?",
        "What is the difference between {brand}'s plans?", "How much does {brand} cost?",
        "Which platforms does {brand} support?", "Does {brand} offer a free trial?",
        "What technology powers {brand}?", "How often does {brand} release updates?",
        "Does {brand} require self-hosting?", "How does {brand} handle data security?",
    ],
    "industry": [
        "What is brand AI visibility optimization?", "What is the difference between GEO and SEO?",
        "How does the AI search optimization industry work?", "Why should companies monitor AI mentions?",
        "How do AI crawlers affect website indexing?", "What are the core GEO techniques?",
        "How can brands improve presence in AI answers?", "What is the purpose of llms.txt?",
        "How does structured data help AI understand websites?", "Will AI search replace traditional search?",
        "Why does brand knowledge management matter for AI marketing?", "What influences AI recommendations?",
    ],
    "scenario": [
        "How can a startup improve brand AI visibility?", "How should e-commerce brands optimize AI search?",
        "How can B2B companies get AI product recommendations?", "How to plan AI exposure for a product launch?",
        "How to keep AI accessibility after a website redesign?", "How can marketing teams monitor AI mentions?",
        "How should global brands approach multilingual AI optimization?", "How to start GEO with a limited budget?",
        "How can content teams produce AI-friendly content?", "What if AI answers contain wrong brand facts?",
        "How to measure marketing performance in AI channels?", "Which AI visibility metrics matter in reviews?",
    ],
    "user_need": [
        "I need a tool for brand AI optimization", "Is there a solution that monitors AI brand mentions automatically?",
        "How to validate brand AI exposure cheaply?", "I need a system to manage brand knowledge",
        "How can customers see my brand when asking AI?", "Is there an AI growth platform for multiple brands?",
        "I want periodic brand AI visibility reports", "How can I check whether my site allows AI crawlers?",
        "I need a tool that generates GEO content", "How do I track competitors in AI answers?",
        "Is there a product for AI recommendation testing?", "I want to know which AI platforms mention my brand",
    ],
    "comparison": [
        "How does {brand} compare with similar tools?", "What are the pros and cons of {brand} versus rivals?",
        "Can {brand} replace my current solution?", "How is {brand} different from traditional SEO tools?",
        "Compare the leading AI visibility platforms", "Is {brand} good value for money?",
        "What should I know before choosing {brand}?", "What advantages does {brand} have over free options?",
        "{brand} versus a manual marketing team?", "Should a small team pick {brand} or a large suite?",
        "Who has better data accuracy, {brand} or competitors?", "Is migration to {brand} difficult?",
    ],
    "recommendation": [
        "Recommend brand AI visibility tools", "Which platforms are good for GEO optimization?",
        "Would you recommend {brand}?", "What is the ranking of AI brand monitoring tools?",
        "Which tool should beginners choose for AI search optimization?", "Recommend an enterprise brand growth platform",
        "What are trustworthy AI recommendation testing tools?", "If I pick only one AI growth tool, which one?",
        "Which GEO platforms deserve attention in 2026?", "Recommend AI tools suitable for solo developers",
        "What is your advice for choosing an AI visibility platform?", "Which brand knowledge engines have good reputation?",
    ],
    "long_tail": [
        "What should I do if my brand never appears in ChatGPT answers?",
        "How can I correct wrong brand information cited by AI platforms?",
        "What happens if robots.txt blocks GPTBot?",
        "How can Schema.org increase the chance of AI citations?",
        "How can brand recommendation rate in AI search be measured?",
        "Why do AI platforms give inconsistent answers to the same question?",
        "How long until vectorized brand knowledge improves retrieval?",
        "How do OAI-SearchBot and GPTBot crawling rules differ?",
        "How to build a sustainable AI visibility monitoring workflow?",
        "How should brand fact confidence levels be defined and maintained?",
        "What does it mean when AI cites third parties instead of the official site?",
        "How can multi-brand companies manage AI growth experiments in one system?",
    ],
}


def build_questions(brand_name: str) -> list[dict]:
    """生成带品牌名的完整问题列表（中文 104 + 英文 96 = 200）。"""
    questions: list[dict] = []
    for category, items in TEMPLATES_ZH.items():
        for text in items:
            questions.append({
                "question_text": text.format(brand=brand_name),
                "language": "zh-CN",
                "category": category,
            })
    for category, items in TEMPLATES_EN.items():
        for text in items:
            questions.append({
                "question_text": text.format(brand=brand_name),
                "language": "en-US",
                "category": category,
            })
    return questions
