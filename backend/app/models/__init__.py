"""ORM 模型汇总，Alembic 与应用统一从这里导入。"""
from app.models.ai_test import (
    AITestResult,
    AITestRun,
    AIPlatform,
    Citation,
    QueryQuestion,
)
from app.models.analytics import (
    AnalyticsConnection,
    AnalyticsPageMapping,
    AnalyticsSyncJob,
    SearchPerformanceDaily,
    WebAnalyticsDaily,
)
from app.models.audit import WebsiteAudit, WebsitePage
from app.models.brand import Brand
from app.models.content import ContentAsset, ContentTopic, ContentVersion
from app.models.content_schedule import ContentSchedule
from app.models.campaign import (
    CampaignContent,
    CampaignMetric,
    CampaignTrackingLink,
    GrowthCampaign,
)
from app.models.content_strategy import (
    ContentCluster,
    ContentGap,
    ContentPerformance,
    ContentPlatformVersion,
    ContentStrategy,
)
from app.models.platform_variant import (
    ContentPlatformVariant,
    ContentPlatformVariantVersion,
)
from app.models.authority import AuthoritySource, SourceCheck
from app.models.competitor import Competitor, CompetitorSnapshot
from app.models.growth import AgentRun, ApprovalRequest, GrowthTask, TaskLog
from app.models.growth_strategy import (
    GrowthDiagnosis,
    GrowthHealthScore,
    GrowthPlan,
    GrowthPlanItem,
    GrowthRetest,
    GrowthStrategy,
)
from app.models.billing import (
    AICallLog,
    AuditLog,
    BrandPlanQuota,
    CostBudget,
    Plan,
)
from app.models.fact import BrandFact
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.models.product import Product
from app.models.publishing import PublishingConnection, PublishingRecord
from app.models.rbac import (
    Organization,
    User,
    Team,
    Role,
    Permission,
    RolePermission,
    TeamMember,
    UserOrgMember,
    UserBrandPermission,
)
from app.models.api_key import ApiKey
from app.models.growth_performance import (
    CampaignSpend,
    CampaignSpendHistory,
    GrowthDecision,
    GrowthDecisionHistory,
)
from app.models.growth_execution import (
    GrowthExecutionPlan,
    GrowthExecutionPlanHistory,
    GrowthExecutionTask,
    GrowthExecutionTaskHistory,
)
from app.models.growth_automation import (
    GrowthAutomationDependency,
    GrowthAutomationEvent,
    GrowthAutomationPause,
    GrowthAutomationRun,
    GrowthAutomationRunHistory,
    GrowthAutomationRule,
    GrowthAutomationRuleVersion,
    GrowthAutomationActionReceipt,
    GrowthAutomationRuleRelease,
    GrowthAutomationSimulation,
    GrowthAutomationSimulationResult,
)
from app.models.seo_optimization import SEOOptimizationTask, SEOOptimizationTaskHistory
from app.models.tracking import (
    ConversionAttribution,
    ConversionDefinition,
    TrackingEvent,
    TrackingProperty,
    TrackingSession,
    TrackingVisitor,
)
from app.models.automation_conversion import AutomationConversionLink
from app.models.automation_diagnostics import (
    AutomationDiagnostic,
    AutomationDiagnosticRecommendation,
    AutomationDiagnosticRecommendationReview,
)
from app.models.automation_optimization import (
    AutomationOptimizationComparison,
    AutomationOptimizationImplementation,
    AutomationOptimizationReviewDecision,
)
from app.models.automation_governance import (
    AutomationGovernanceIssue,
    AutomationGovernanceIssueHistory,
    AutomationGovernanceScan,
)
from app.models.automation_governance_alerting import (
    AutomationGovernanceChange,
    AutomationGovernanceNotification,
    AutomationGovernanceSchedule,
    AutomationGovernanceScheduleRun,
    AutomationGovernanceSubscription,
)
from app.models.automation_operations import (
    AutomationJobRecord,
    AutomationRecoveryAction,
    AutomationTraceContext,
    WorkerHeartbeat,
)

from app.models.capacity_governance import (
    AutomationCapacityEvent,
    AutomationCapacityPolicy,
    AutomationCapacitySnapshot,
    AutomationSchedulingDecision,
)
from app.models.growth_experiment import (
    GrowthExperiment,
    GrowthExperimentAssignment,
    GrowthExperimentEvent,
    GrowthExperimentHistory,
    GrowthExperimentResultSnapshot,
    GrowthExperimentReview,
    GrowthExperimentVariant,
    GrowthExperimentVersion,
)
from app.models.growth_experiment_effect import (
    GrowthExecutionEffectReview,
    GrowthExecutionEvidence,
)
from app.models.growth_experiment_monitoring import (
    GrowthExperimentAnomaly,
    GrowthExperimentAnomalyHistory,
    GrowthExperimentHealthCheck,
    GrowthExperimentInspectionRun,
)
from app.models.growth_experiment_monitoring_policy import (
    GrowthExperimentMonitoringPolicy,
    GrowthExperimentMonitoringPolicyAudit,
    GrowthExperimentMonitoringPolicyVersion,
)
from app.models.growth_experiment_monitoring_governance import (
    GrowthExperimentMonitoringGovernanceFeedback,
    GrowthExperimentMonitoringGovernanceRecommendation,
    GrowthExperimentMonitoringGovernanceRecommendationReview,
    GrowthExperimentMonitoringGovernanceReport,
)
from app.models.growth_experiment_monitoring_implementation_verification import (
    GrowthExperimentMonitoringGovernanceImplementation,
    GrowthExperimentMonitoringGovernanceImplementationAudit,
    GrowthExperimentMonitoringGovernanceVerification,
    GrowthExperimentMonitoringGovernanceVerificationReview,
)

from app.models.growth_loop import (
    GrowthLoopSignal,
    GrowthLoopFlow,
    GrowthLoopFlowStep,
    GrowthLoopFlowAudit,
    GrowthLoopRetest,
    GrowthLoopN8nExecution,
)
from app.models.ops_security import (
    OpsAlertEvent,
    OpsBackupRecord,
    RevokedToken,
    SystemIdentity,
    SystemIdentityKey,
    SystemTaskExecution,
    WebhookNonce,
)

__all__ = [
    "Brand", "Product", "BrandFact",
    "KnowledgeDocument", "KnowledgeChunk",
    "WebsiteAudit", "WebsitePage",
    "AIPlatform", "QueryQuestion",
    "AITestRun", "AITestResult", "Citation",
    "ContentTopic", "ContentAsset", "ContentVersion",
    "ContentSchedule",
    # P4-M11 增长活动
    "GrowthCampaign", "CampaignContent", "CampaignMetric", "CampaignTrackingLink",
    "ContentStrategy", "ContentCluster", "ContentGap",
    "ContentPlatformVersion", "ContentPerformance",
    # P4-M09 多平台适配
    "ContentPlatformVariant", "ContentPlatformVariantVersion",
    "AuthoritySource", "SourceCheck",
    "Competitor", "CompetitorSnapshot",
    "AgentRun", "GrowthTask", "GrowthDiagnosis",
    "GrowthStrategy", "GrowthPlan", "GrowthPlanItem",
    "GrowthRetest", "GrowthHealthScore",
    # M14 商业化
    "AICallLog", "CostBudget", "AuditLog", "Plan", "BrandPlanQuota",
    "ApprovalRequest", "TaskLog",
    # P4-M07 发布连接
    "PublishingConnection", "PublishingRecord",
    # P4-M12 SEO/GEO 数据分析
    "AnalyticsConnection", "SearchPerformanceDaily", "WebAnalyticsDaily",
    "AnalyticsSyncJob", "AnalyticsPageMapping",
    # P4-M13 SEO/GEO 内容优化闭环
    "SEOOptimizationTask", "SEOOptimizationTaskHistory",
    # P4-M14 第一方行为追踪与转化归因
    "TrackingProperty", "TrackingVisitor", "TrackingSession", "TrackingEvent",
    "ConversionDefinition", "ConversionAttribution",
    # P4-M15 增长表现分析与资源投入决策
    "CampaignSpend", "CampaignSpendHistory",
    "GrowthDecision", "GrowthDecisionHistory",
    # P4-M16 增长执行编排与任务闭环
    "GrowthExecutionPlan", "GrowthExecutionPlanHistory",
    "GrowthExecutionTask", "GrowthExecutionTaskHistory",
    # P4-M17 增长执行自动化与触发编排
    "GrowthAutomationRule", "GrowthAutomationRuleVersion",
    "GrowthAutomationEvent", "GrowthAutomationRun", "GrowthAutomationRunHistory",
    "GrowthAutomationDependency", "GrowthAutomationActionReceipt",
    "GrowthAutomationPause",
    "GrowthAutomationSimulation", "GrowthAutomationSimulationResult",
    "GrowthAutomationRuleRelease",
    # P4-M20 自动化运行与业务转化显式关联
    "AutomationConversionLink",
    # P4-M21 自动化规则效果诊断与优化建议
    "AutomationDiagnostic",
    "AutomationDiagnosticRecommendation",
    "AutomationDiagnosticRecommendationReview",
    # P4-M22 建议实施验证与效果复盘
    "AutomationOptimizationImplementation",
    "AutomationOptimizationComparison",
    "AutomationOptimizationReviewDecision",
    # P4-M23 自动化规则全局治理与冲突预警
    "AutomationGovernanceScan", "AutomationGovernanceIssue",
    "AutomationGovernanceIssueHistory",
    # M15 RBAC
    "Organization", "User", "Team", "Role", "Permission",
    "RolePermission", "TeamMember", "UserOrgMember", "UserBrandPermission",
    # P4-M28 增长实验与 A/B 测试管理
    "GrowthExperiment", "GrowthExperimentVersion", "GrowthExperimentVariant",
    "GrowthExperimentAssignment", "GrowthExperimentEvent",
    "GrowthExperimentResultSnapshot", "GrowthExperimentReview",
    "GrowthExperimentHistory",
    # P4-M29 实验结果采纳与增长执行闭环
    "GrowthExecutionEvidence", "GrowthExecutionEffectReview",
    # P4-M30 增长实验运行监控与异常治理
    "GrowthExperimentInspectionRun", "GrowthExperimentHealthCheck",
    "GrowthExperimentAnomaly", "GrowthExperimentAnomalyHistory",
    # P4-M31 实验监控策略与版本治理
    "GrowthExperimentMonitoringPolicy", "GrowthExperimentMonitoringPolicyVersion",
    "GrowthExperimentMonitoringPolicyAudit",
    # P4-M32 实验监控治理成效分析与人工优化建议
    "GrowthExperimentMonitoringGovernanceFeedback",
    "GrowthExperimentMonitoringGovernanceReport",
    "GrowthExperimentMonitoringGovernanceRecommendation",
    "GrowthExperimentMonitoringGovernanceRecommendationReview",
    # P4-M33 实施追踪与效果复验
    "GrowthExperimentMonitoringGovernanceImplementation",
    "GrowthExperimentMonitoringGovernanceImplementationAudit",
    "GrowthExperimentMonitoringGovernanceVerification",
    "GrowthExperimentMonitoringGovernanceVerificationReview",
    # P4-M34 增长闭环端到端集成
    "GrowthLoopSignal", "GrowthLoopFlow", "GrowthLoopFlowStep",
    "GrowthLoopFlowAudit", "GrowthLoopRetest", "GrowthLoopN8nExecution",
    # P4-M35 系统身份、吊销与运行治理
    "SystemIdentity", "SystemIdentityKey", "SystemTaskExecution",
    "RevokedToken", "WebhookNonce", "OpsAlertEvent", "OpsBackupRecord",
]
