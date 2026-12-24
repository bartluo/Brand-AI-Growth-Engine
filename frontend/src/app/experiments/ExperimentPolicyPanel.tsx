"use client";

// P4-M31：实验监控策略管理工作台（品牌级策略配置、版本、审批、发布、回滚与审计）
// 所有状态与结论均来自真实后端 API；审批身份由服务端 AuthContext 校验，前端仅按角色隐藏管理入口。
import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

const POLICY_API = "/api/v1/growth-experiment-monitoring/policies";

type Policy = {
  id: string;
  brand_id: string;
  strategy_id: string;
  name: string;
  description: string;
  created_by: string;
  created_at: string;
  updated_at: string;
  version_count?: number;
  active_version?: PolicyVersion | null;
  latest_version?: PolicyVersion | null;
};

type PolicyVersion = {
  id: string;
  brand_id: string;
  policy_id: string;
  strategy_id: string;
  version: number;
  status: string;
  config: Record<string, unknown>;
  config_hash: string;
  change_reason: string;
  review_decision?: string | null;
  reviewer_id?: string | null;
  reviewed_at?: string | null;
  review_note?: string;
  submitted_by?: string | null;
  submitted_at?: string | null;
  published_by?: string | null;
  published_at?: string | null;
  effective_from?: string | null;
  archived_at?: string | null;
  rollback_from_version_id?: string | null;
  rollback_to_version_id?: string | null;
  created_by: string;
  created_at: string;
};

type AuditItem = {
  id: string;
  action: string;
  from_status?: string | null;
  to_status?: string | null;
  actor: string;
  note: string;
  payload: Record<string, unknown>;
  created_at: string;
};

type ValidationResult = {
  valid: boolean;
  errors: string[];
  defaults_applied: string[];
  config: Record<string, unknown>;
};

type PreviewResult = {
  simulated: boolean;
  warning: string;
  affected_experiments: number;
  added_anomalies: unknown[];
  removed_anomalies: unknown[];
  severity_changed_anomalies: unknown[];
  status_changes: unknown[];
  data_scope: Record<string, unknown>;
  baseline_source: string;
};

type DiffResult = {
  changes: { field: string; before: unknown; after: unknown }[];
  unchanged: boolean;
  compare_to_version: number | null;
  compare_to_source: string;
};

type ActionResult = {
  policy?: Policy | null;
  version?: PolicyVersion | null;
  idempotent_replay?: boolean;
};

type Props = {
  brandId: string | null;
  canWrite: boolean;
  canApprove: boolean;
};

const STATUS_LABEL: Record<string, string> = {
  draft: "草稿",
  pending_review: "待审批",
  active: "生效中",
  archived: "已归档",
};

const ACTION_LABEL: Record<string, string> = {
  create_policy: "创建策略",
  create_version: "创建新版本",
  update_draft: "更新草稿",
  submit_review: "提交审批",
  approve: "审批通过",
  reject: "审批拒绝",
  publish: "发布生效",
  rollback: "回滚",
  preview: "只读预览",
};

function emptyEditor(): { text: string; reason: string; rollbackTarget: string } {
  return { text: "{}", reason: "", rollbackTarget: "" };
}

async function policyCall<T>(path: string, method: string, body?: unknown, key?: string): Promise<T> {
  return apiFetch<T>(path, {
    method,
    headers: key ? { "Idempotency-Key": key } : undefined,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export default function ExperimentPolicyPanel({ brandId, canWrite, canApprove }: Props) {
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [versions, setVersions] = useState<PolicyVersion[]>([]);
  const [activeVersion, setActiveVersion] = useState<PolicyVersion | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [editor, setEditor] = useState(emptyEditor);
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const [preview, setPreview] = useState<PreviewResult | null>(null);
  const [diff, setDiff] = useState<DiffResult | null>(null);
  const [history, setHistory] = useState<AuditItem[]>([]);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<string | null>(null);
  const submittingRef = useRef(false);

  const selected = versions.find((v) => v.id === selectedId) || null;

  const resetBrandState = useCallback(() => {
    setPolicy(null);
    setVersions([]);
    setActiveVersion(null);
    setSelectedId(null);
    setEditor(emptyEditor());
    setValidation(null);
    setPreview(null);
    setDiff(null);
    setHistory([]);
    setLoadError(null);
    setActionError(null);
    setActionMessage(null);
    setSubmitting(null);
    submittingRef.current = false;
  }, []);

  const loadPolicyDetail = useCallback(async (policyId: string, preferredVersionId?: string | null) => {
    const detail = await policyCall<{
      policy: Policy;
      versions: PolicyVersion[];
      active_version: PolicyVersion | null;
    }>(`${POLICY_API}/${policyId}`, "GET");
    setPolicy(detail.policy);
    setVersions(detail.versions);
    setActiveVersion(detail.active_version);
    const targetId = preferredVersionId || detail.active_version?.id || detail.versions[0]?.id || null;
    setSelectedId(targetId);
    const target = detail.versions.find((v) => v.id === targetId) || null;
    setEditor({
      text: JSON.stringify(target?.config || {}, null, 2),
      reason: "",
      rollbackTarget: "",
    });
    const hist = await policyCall<{ items: AuditItem[] }>(`${POLICY_API}/${policyId}/history`, "GET");
    setHistory(hist.items || []);
  }, []);

  const reload = useCallback(async () => {
    if (!brandId) {
      resetBrandState();
      return;
    }
    setLoading(true);
    setLoadError(null);
    try {
      const list = await policyCall<{ items: Policy[] }>(
        `${POLICY_API}?brand_id=${encodeURIComponent(brandId)}`, "GET"
      );
      const first = list.items?.[0] || null;
      if (!first) {
        resetBrandState();
      } else {
        await loadPolicyDetail(first.id, selectedId);
      }
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "加载策略失败");
    } finally {
      setLoading(false);
    }
  }, [brandId, loadPolicyDetail, resetBrandState, selectedId]);

  useEffect(() => {
    resetBrandState();
    if (brandId) void reload();
    // 品牌切换必须清理旧品牌状态，仅以 brandId 为触发源
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [brandId, resetBrandState]);

  const selectVersion = (version: PolicyVersion) => {
    setSelectedId(version.id);
    setEditor({ text: JSON.stringify(version.config || {}, null, 2), reason: "", rollbackTarget: "" });
    setValidation(null);
    setPreview(null);
    setDiff(null);
  };

  const runAction = async (
    name: string,
    fn: () => Promise<void>,
  ) => {
    if (submittingRef.current) return;
    submittingRef.current = true;
    setSubmitting(name);
    setActionError(null);
    setActionMessage(null);
    try {
      await fn();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "操作失败，请重试");
    } finally {
      submittingRef.current = false;
      setSubmitting(null);
    }
  };

  const parseEditorConfig = (): Record<string, unknown> => {
    const parsed = JSON.parse(editor.text || "{}");
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("配置必须是 JSON 对象");
    }
    return parsed as Record<string, unknown>;
  };

  const handleValidate = () => runAction("validate", async () => {
    const config = parseEditorConfig();
    const result = await policyCall<ValidationResult>(`${POLICY_API}/validate`, "POST", { config });
    setValidation(result);
    setActionMessage(result.valid ? "配置校验通过" : "配置校验失败");
  });

  const handleCreateDefault = () => runAction("create_policy", async () => {
    if (!brandId) return;
    const result = await policyCall<ActionResult>(
      POLICY_API, "POST",
      { brand_id: brandId, name: "实验运行监控默认策略", config: {}, change_reason: "创建品牌默认策略" },
      crypto.randomUUID(),
    );
    if (result.policy) await loadPolicyDetail(result.policy.id, result.version?.id);
    setActionMessage("策略已创建（草稿 v1）");
  });

  const handleSaveDraft = () => runAction("update_draft", async () => {
    if (!policy || !selected) return;
    const config = parseEditorConfig();
    const result = await policyCall<ActionResult>(
      `${POLICY_API}/${policy.id}/versions/${selected.id}`, "PATCH",
      { config, change_reason: editor.reason || undefined },
      crypto.randomUUID(),
    );
    if (result.version) await loadPolicyDetail(policy.id, result.version.id);
    setActionMessage("草稿已保存");
  });

  const handleCreateVersion = () => runAction("create_version", async () => {
    if (!policy) return;
    const config = parseEditorConfig();
    if (!editor.reason.trim()) throw new Error("请填写版本变更原因");
    const result = await policyCall<ActionResult>(
      `${POLICY_API}/${policy.id}/versions`, "POST",
      { config, change_reason: editor.reason.trim(), base_version_id: selectedId },
      crypto.randomUUID(),
    );
    if (result.version) await loadPolicyDetail(policy.id, result.version.id);
    setActionMessage("已创建新草稿版本");
  });

  const handleSubmit = () => runAction("submit_review", async () => {
    if (!policy || !selected) return;
    const result = await policyCall<ActionResult>(
      `${POLICY_API}/${policy.id}/versions/${selected.id}/submit`, "POST",
      { note: editor.reason || "提交人工审批" },
      crypto.randomUUID(),
    );
    if (result.version) await loadPolicyDetail(policy.id, result.version.id);
    setActionMessage("已提交审批");
  });

  const handleApprove = () => runAction("approve", async () => {
    if (!policy || !selected) return;
    const result = await policyCall<ActionResult>(
      `${POLICY_API}/${policy.id}/versions/${selected.id}/approve`, "POST",
      { note: editor.reason || "审批通过" },
      crypto.randomUUID(),
    );
    if (result.version) await loadPolicyDetail(policy.id, result.version.id);
    setActionMessage("审批通过，可发布生效");
  });

  const handleReject = () => runAction("reject", async () => {
    if (!policy || !selected) return;
    if (!editor.reason.trim()) throw new Error("拒绝审批必须填写意见");
    const result = await policyCall<ActionResult>(
      `${POLICY_API}/${policy.id}/versions/${selected.id}/reject`, "POST",
      { note: editor.reason.trim() },
      crypto.randomUUID(),
    );
    if (result.version) await loadPolicyDetail(policy.id, result.version.id);
    setActionMessage("已拒绝该版本，退回草稿");
  });

  const handlePublish = () => runAction("publish", async () => {
    if (!policy || !selected) return;
    const result = await policyCall<ActionResult>(
      `${POLICY_API}/${policy.id}/versions/${selected.id}/publish`, "POST",
      { note: editor.reason || "发布策略版本" },
      crypto.randomUUID(),
    );
    if (result.version) await loadPolicyDetail(policy.id, result.version.id);
    setActionMessage("策略已发布生效");
  });

  const handleRollback = () => runAction("rollback", async () => {
    if (!policy || !editor.rollbackTarget) throw new Error("请选择要回滚到的历史版本");
    if (!editor.reason.trim()) throw new Error("请填写回滚原因");
    const result = await policyCall<ActionResult>(
      `${POLICY_API}/${policy.id}/rollback`, "POST",
      { target_version_id: editor.rollbackTarget, reason: editor.reason.trim() },
      crypto.randomUUID(),
    );
    if (result.version) await loadPolicyDetail(policy.id, result.version.id);
    setActionMessage("已创建回滚草稿版本，仍需人工审批与发布");
  });

  const handlePreview = () => runAction("preview", async () => {
    if (!policy || !selected) return;
    const result = await policyCall<PreviewResult>(
      `${POLICY_API}/${policy.id}/versions/${selected.id}/preview`, "POST", {},
    );
    setPreview(result);
    setActionMessage(result.warning);
  });

  const handleDiff = () => runAction("diff", async () => {
    if (!policy || !selected) return;
    const result = await policyCall<DiffResult>(
      `${POLICY_API}/${policy.id}/versions/${selected.id}/diff`, "GET",
    );
    setDiff(result);
  });

  const busy = submitting !== null;
  const reviewHistory = history.filter((h) => ["approve", "reject", "submit_review"].includes(h.action));
  const publishHistory = history.filter((h) => ["publish", "rollback"].includes(h.action));

  return (
    <section className="bg-white border rounded p-4 space-y-3" data-testid="policy-panel">
      <div className="flex items-center justify-between">
        <h3 className="font-semibold">实验监控策略治理</h3>
        <div className="text-xs text-gray-600" data-testid="policy-active-strategy">
          当前巡检使用策略版本：
          {activeVersion ? (
            <strong>{activeVersion.strategy_id} · v{activeVersion.version}（{STATUS_LABEL[activeVersion.status] || activeVersion.status}）</strong>
          ) : (
            <strong>M30 默认规则（fallback_default）</strong>
          )}
        </div>
      </div>

      {!brandId ? (
        <EmptyState label="请先选择品牌" hint="品牌级监控策略按品牌隔离。" />
      ) : loading ? (
        <LoadingState label="加载监控策略…" />
      ) : loadError ? (
        <ErrorState message={loadError} onRetry={() => void reload()} />
      ) : !policy ? (
        <div className="space-y-2" data-testid="policy-empty">
          <EmptyState label="该品牌暂无监控策略" hint="未发布策略时巡检使用 M30 默认规则并标记 fallback_default。" />
          {canWrite && (
            <button className="btn-primary" data-testid="policy-create-default" disabled={busy} onClick={() => void handleCreateDefault()}>
              创建品牌默认策略
            </button>
          )}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-2 text-xs" data-testid="policy-summary">
            <div className="border rounded p-2">策略：{policy.name}</div>
            <div className="border rounded p-2">strategy_id：{policy.strategy_id}</div>
            <div className="border rounded p-2">版本数量：{versions.length}</div>
          </div>

          <div className="border rounded p-3" data-testid="policy-versions">
            <h4 className="font-semibold text-sm mb-2">历史版本列表</h4>
            <div className="flex flex-wrap gap-2">
              {versions.map((v) => (
                <button
                  key={v.id}
                  className={`border rounded px-2 py-1 text-xs ${v.id === selectedId ? "border-brand font-semibold" : ""}`}
                  data-testid={`policy-version-${v.version}`}
                  onClick={() => selectVersion(v)}
                >
                  v{v.version} · {STATUS_LABEL[v.status] || v.status}
                  {v.review_decision ? ` · ${v.review_decision}` : ""}
                </button>
              ))}
            </div>
            {selected ? (
              <div className="text-xs text-gray-600 mt-2" data-testid="policy-selected-meta">
                选中 v{selected.version} · 状态 {STATUS_LABEL[selected.status] || selected.status}
                {selected.reviewer_id ? ` · 审批人 ${selected.reviewer_id}` : ""}
                {selected.effective_from ? ` · 生效于 ${selected.effective_from}` : ""}
                {selected.rollback_to_version_id ? " · 回滚版本" : ""}
              </div>
            ) : null}
          </div>

          <div className="border rounded p-3 space-y-2" data-testid="policy-editor">
            <h4 className="font-semibold text-sm">策略编辑器（v{selected?.version ?? "—"}）</h4>
            <textarea
              className="w-full border rounded p-2 font-mono text-xs"
              rows={8}
              aria-label="策略配置 JSON"
              data-testid="policy-config-textarea"
              value={editor.text}
              onChange={(e) => setEditor({ ...editor, text: e.target.value })}
            />
            <input
              className="w-full border rounded p-2 text-xs"
              placeholder="版本变更原因 / 审批意见 / 回滚原因"
              aria-label="变更原因或审批意见"
              data-testid="policy-reason-input"
              value={editor.reason}
              onChange={(e) => setEditor({ ...editor, reason: e.target.value })}
            />
            <div className="flex flex-wrap gap-2">
              <button className="btn-ghost" data-testid="policy-validate" disabled={busy} onClick={() => void handleValidate()}>校验配置</button>
              <button className="btn-ghost" data-testid="policy-preview" disabled={busy || !selected} onClick={() => void handlePreview()}>只读预览</button>
              <button className="btn-ghost" data-testid="policy-diff" disabled={busy || !selected} onClick={() => void handleDiff()}>版本差异</button>
              {canWrite && selected?.status === "draft" && (
                <button className="btn-primary" data-testid="policy-save-draft" disabled={busy} onClick={() => void handleSaveDraft()}>保存草稿</button>
              )}
              {canWrite && (
                <button className="btn-primary" data-testid="policy-create-version" disabled={busy} onClick={() => void handleCreateVersion()}>创建新版本</button>
              )}
              {canWrite && selected?.status === "draft" && (
                <button className="btn-primary" data-testid="policy-submit" disabled={busy} onClick={() => void handleSubmit()}>提交审批</button>
              )}
              {canApprove && selected?.status === "pending_review" && (
                <>
                  <button className="btn-primary" data-testid="policy-approve" disabled={busy} onClick={() => void handleApprove()}>审批通过</button>
                  <button className="btn-ghost" data-testid="policy-reject" disabled={busy} onClick={() => void handleReject()}>审批拒绝</button>
                </>
              )}
              {canApprove && selected?.status === "pending_review" && selected.review_decision === "approved" && (
                <button className="btn-primary" data-testid="policy-publish" disabled={busy} onClick={() => void handlePublish()}>发布生效</button>
              )}
            </div>
            {validation ? (
              <div className={`text-xs border rounded p-2 ${validation.valid ? "border-green-300" : "border-red-300"}`} data-testid="policy-validation">
                校验结果：{validation.valid ? "通过" : validation.errors.join("；")}
              </div>
            ) : null}
            {preview ? (
              <div className="text-xs border rounded p-2" data-testid="policy-preview-result">
                <div className="font-semibold">{preview.warning}（模拟）</div>
                <div>影响实验数量：{preview.affected_experiments}</div>
                <div>新增异常：{preview.added_anomalies.length} · 消失异常：{preview.removed_anomalies.length} · 严重程度变化：{preview.severity_changed_anomalies.length}</div>
                <div>基线来源：{preview.baseline_source} · 窗口：{String(preview.data_scope.window_minutes ?? "")} 分钟</div>
              </div>
            ) : null}
            {diff ? (
              <div className="text-xs border rounded p-2" data-testid="policy-diff-result">
                与 {diff.compare_to_source === "active" ? `生效版本 v${diff.compare_to_version}` : diff.compare_to_source} 对比：
                {diff.unchanged ? "无差异" : (
                  <ul className="list-disc ml-5">
                    {diff.changes.map((c) => <li key={c.field}>{c.field}: {JSON.stringify(c.before)} → {JSON.stringify(c.after)}</li>)}
                  </ul>
                )}
              </div>
            ) : null}
          </div>

          {canWrite && versions.length > 0 && (
            <div className="border rounded p-3 space-y-2" data-testid="policy-rollback">
              <h4 className="font-semibold text-sm">回滚到历史版本（创建新版本并仍需人工审批）</h4>
              <div className="flex flex-wrap gap-2">
                <select
                  className="border rounded p-2 text-xs"
                  aria-label="回滚目标版本"
                  data-testid="policy-rollback-target"
                  value={editor.rollbackTarget}
                  onChange={(e) => setEditor({ ...editor, rollbackTarget: e.target.value })}
                >
                  <option value="">选择历史版本</option>
                  {versions.map((v) => <option key={v.id} value={v.id}>v{v.version} · {STATUS_LABEL[v.status] || v.status}</option>)}
                </select>
                <button className="btn-ghost" data-testid="policy-rollback-submit" disabled={busy} onClick={() => void handleRollback()}>创建回滚</button>
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div className="border rounded p-3" data-testid="policy-approval-records">
              <h4 className="font-semibold text-sm">审批记录</h4>
              {reviewHistory.length === 0 ? <p className="text-xs text-gray-500">暂无审批记录</p> : (
                <ul className="text-xs space-y-1 mt-1">
                  {reviewHistory.map((h) => <li key={h.id}>{ACTION_LABEL[h.action] || h.action} · {h.actor} · {h.note}</li>)}
                </ul>
              )}
            </div>
            <div className="border rounded p-3" data-testid="policy-publish-records">
              <h4 className="font-semibold text-sm">发布记录</h4>
              {publishHistory.length === 0 ? <p className="text-xs text-gray-500">暂无发布记录</p> : (
                <ul className="text-xs space-y-1 mt-1">
                  {publishHistory.map((h) => <li key={h.id}>{ACTION_LABEL[h.action] || h.action} · {h.actor} · {h.note}</li>)}
                </ul>
              )}
            </div>
            <div className="border rounded p-3" data-testid="policy-audit-records">
              <h4 className="font-semibold text-sm">操作审计记录</h4>
              {history.length === 0 ? <p className="text-xs text-gray-500">暂无审计记录</p> : (
                <ul className="text-xs space-y-1 mt-1">
                  {history.map((h) => <li key={h.id}>{ACTION_LABEL[h.action] || h.action} · {h.actor} · {h.created_at}</li>)}
                </ul>
              )}
            </div>
          </div>

          {actionError ? <ErrorState message={actionError} onRetry={() => void reload()} /> : null}
          {actionMessage ? <div className="text-xs text-blue-700" data-testid="policy-action-message">{actionMessage}</div> : null}
        </>
      )}
    </section>
  );
}
