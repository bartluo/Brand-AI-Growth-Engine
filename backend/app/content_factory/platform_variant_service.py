"""P4-M09 多平台适配服务。

职责：
- 基于已批准的原始 ContentAsset 调用现有规则适配器生成平台版本；
- 平台版本历史不可变（每次生成/编辑新增快照）；
- 平台版本独立审核状态机（draft/reviewing/approved/rejected）；
- 导出 Markdown / 纯文本 / HTML。

安全边界：
- brand_id 与 source_version 一律从数据库读取，不接受客户端传值；
- 每次操作校验平台版本 brand_id 与调用者身份的品牌授权。
"""
from __future__ import annotations

import difflib
import html
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.content_factory.platform_adapter import PLATFORM_SPECS, _check_rules, adapt_to_platform
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.growth_automation.outbox import emit_business_event
from app.models.content import ContentAsset
from app.models.platform_variant import (
    ContentPlatformVariant,
    ContentPlatformVariantVersion,
)

VARIANT_STATUSES = ("draft", "reviewing", "approved", "rejected")

# 平台版本审核状态机（服务端唯一入口）
ALLOWED_VARIANT_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"reviewing"},
    "reviewing": {"approved", "rejected"},
    "rejected": {"reviewing"},
    "approved": set(),
}

# 可进入发布流程的平台版本状态（发布闸门复用）
PUBLISHABLE_VARIANT_STATUSES = {"approved"}


def now() -> datetime:
    return datetime.now(timezone.utc)


# —— 平台规则列表 ——

def list_platform_rules() -> list[dict]:
    """返回七个平台及其完整规则，供前端展示与选择。"""
    result = []
    for name, spec in PLATFORM_SPECS.items():
        result.append({
            "platform": name,
            "target_length": list(spec["target_length"]),
            "title_max_len": spec["title_max_len"],
            "format": spec["format"],
            "paragraph_max": spec.get("paragraph_max"),
            "needs_citations": spec.get("needs_citations", False),
            "needs_disclaimer": spec.get("needs_disclaimer", False),
            "call_to_action": spec.get("call_to_action", False),
            "meta": spec["meta"],
            # 真实发布连接器状态：本阶段仅 WordPress 已接通
            "publish_connector": "wordpress" if name == "官网博客" else None,
        })
    return result


# —— 读取原始内容 ——

def load_asset(db: Session, asset_id: uuid.UUID, brand_id: uuid.UUID | None) -> ContentAsset:
    """读取原始内容并校验真实品牌归属（brand_id 来自认证上下文）。"""
    asset = db.get(ContentAsset, asset_id)
    if asset is None:
        raise NotFoundError("内容资产", str(asset_id))
    if brand_id is not None and asset.brand_id != brand_id:
        # 不区分“不存在”和“无权访问”，避免泄露其他品牌资源
        raise NotFoundError("内容资产", str(asset_id))
    return asset


def _citations_from(asset: ContentAsset) -> list[str]:
    """从事实核验报告中提取真实来源，缺失时返回空列表（不虚构）。"""
    report = asset.fact_check_report or {}
    citations: list[str] = []
    for item in report.get("verified_items") or []:
        if isinstance(item, dict):
            src = item.get("source") or item.get("source_url")
            claim = item.get("claim") or item.get("sentence")
            if src and claim:
                citations.append(f"{claim}（{src}）")
    return citations


def _outline_from(asset: ContentAsset) -> list[str]:
    return [str(x) for x in (asset.outline or []) if str(x).strip()]


def _next_version(db: Session, variant_id: uuid.UUID) -> int:
    current = db.execute(
        select(ContentPlatformVariantVersion.version)
        .where(ContentPlatformVariantVersion.variant_id == variant_id)
        .order_by(ContentPlatformVariantVersion.version.desc())
        .limit(1)
    ).scalar_one_or_none()
    return (current or 0) + 1


def _append_version(
    db: Session,
    *,
    asset: ContentAsset,
    variant: ContentPlatformVariant,
    platform: str,
    adapted_title: str,
    adapted_body: str,
    adapted_summary: str,
    platform_meta: dict,
    rule_check: dict,
    origin: str,
    created_by: str,
    change_note: str | None,
) -> ContentPlatformVariantVersion:
    """追加一个平台版本快照，并把变体主记录指向该版本。"""
    version_no = _next_version(db, variant.id)
    snapshot = ContentPlatformVariantVersion(
        variant_id=variant.id,
        asset_id=asset.id,
        brand_id=asset.brand_id,  # 来自数据库，不接受客户端传值
        platform=platform,
        version=version_no,
        source_version=asset.current_version,  # 溯源：当前原始内容版本
        source_title=asset.title,
        adapted_title=adapted_title,
        adapted_body=adapted_body,
        adapted_summary=adapted_summary,
        platform_meta=platform_meta,
        rule_check=rule_check,
        review_status="draft",  # 新版本一律回到 draft
        origin=origin,
        created_by=created_by,
        change_note=change_note,
    )
    db.add(snapshot)
    variant.current_version = version_no
    variant.review_status = "draft"
    variant.updated_at = now()
    db.flush()
    return snapshot


def _validate_platform(platform: str) -> None:
    if platform not in PLATFORM_SPECS:
        raise ValidationError(
            f"未知平台: {platform}。支持: {', '.join(PLATFORM_SPECS.keys())}"
        )


def _require_approved(asset: ContentAsset) -> None:
    """平台适配只允许基于已批准的原始内容生成。"""
    if asset.status != "approved":
        raise ConflictError(
            f"原始内容当前状态为 {asset.status}，只有已批准（approved）的内容才能生成平台版本"
        )
    if not (asset.body or "").strip():
        raise ValidationError("原始内容正文为空，无法生成平台版本")


# —— 生成平台版本 ——

def generate_variant(
    db: Session,
    *,
    asset: ContentAsset,
    platform: str,
    created_by: str,
    change_note: str | None = None,
) -> tuple[ContentPlatformVariant, ContentPlatformVariantVersion]:
    """为指定内容生成指定平台的适配版本（复用 adapt_to_platform）。"""
    _validate_platform(platform)
    _require_approved(asset)

    result = adapt_to_platform(
        title=asset.title,
        body=asset.body,
        platform=platform,
        keywords=list(asset.keywords or []),
        citations=_citations_from(asset),
        outline=_outline_from(asset),
    )

    variant = db.execute(
        select(ContentPlatformVariant).where(
            ContentPlatformVariant.asset_id == asset.id,
            ContentPlatformVariant.platform == platform,
        )
    ).scalar_one_or_none()
    if variant is None:
        variant = ContentPlatformVariant(
            asset_id=asset.id,
            brand_id=asset.brand_id,
            platform=platform,
            current_version=0,
            review_status="draft",
            created_by=created_by,
        )
        db.add(variant)
        db.flush()

    snapshot = _append_version(
        db,
        asset=asset,
        variant=variant,
        platform=platform,
        adapted_title=result["adapted_title"],
        adapted_body=result["adapted_body"],
        adapted_summary=result["adapted_summary"],
        platform_meta=result["platform_meta"],
        rule_check=result["rule_check"],
        origin="generated",
        created_by=created_by,
        change_note=change_note or "规则适配生成",
    )
    db.commit()
    db.refresh(variant)
    db.refresh(snapshot)
    return variant, snapshot


def generate_batch(
    db: Session,
    *,
    asset: ContentAsset,
    platforms: list[str],
    created_by: str,
) -> list[tuple[ContentPlatformVariant, ContentPlatformVariantVersion]]:
    """批量生成多个平台版本；任一平台非法则整体拒绝，避免半成品。"""
    if not platforms:
        raise ValidationError("请至少选择一个平台")
    for platform in platforms:
        _validate_platform(platform)
    _require_approved(asset)
    results = []
    for platform in dict.fromkeys(platforms):
        results.append(
            generate_variant(db, asset=asset, platform=platform, created_by=created_by)
        )
    return results


# —— 查询 ——

def load_variant(
    db: Session, variant_id: uuid.UUID, brand_id: uuid.UUID | None
) -> ContentPlatformVariant:
    variant = db.get(ContentPlatformVariant, variant_id)
    if variant is None or (brand_id is not None and variant.brand_id != brand_id):
        raise NotFoundError("平台版本", str(variant_id))
    return variant


def load_version(
    db: Session,
    variant: ContentPlatformVariant,
    version: int,
    brand_id: uuid.UUID | None,
) -> ContentPlatformVariantVersion:
    snapshot = db.execute(
        select(ContentPlatformVariantVersion).where(
            ContentPlatformVariantVersion.variant_id == variant.id,
            ContentPlatformVariantVersion.version == version,
        )
    ).scalar_one_or_none()
    if snapshot is None or (brand_id is not None and snapshot.brand_id != brand_id):
        raise NotFoundError("平台版本", f"{variant.id}#v{version}")
    return snapshot


def list_variants(
    db: Session, asset_id: uuid.UUID, brand_id: uuid.UUID | None
) -> list[tuple[ContentPlatformVariant, ContentPlatformVariantVersion]]:
    """列出某内容的所有平台版本（每个平台取当前版本）。"""
    stmt = select(ContentPlatformVariant).where(ContentPlatformVariant.asset_id == asset_id)
    if brand_id is not None:
        stmt = stmt.where(ContentPlatformVariant.brand_id == brand_id)
    variants = db.execute(stmt.order_by(ContentPlatformVariant.platform)).scalars().all()
    result = []
    for variant in variants:
        current = load_version(db, variant, variant.current_version, brand_id)
        result.append((variant, current))
    return result


def list_version_history(
    db: Session, variant: ContentPlatformVariant, brand_id: uuid.UUID | None
) -> list[ContentPlatformVariantVersion]:
    stmt = select(ContentPlatformVariantVersion).where(
        ContentPlatformVariantVersion.variant_id == variant.id
    )
    if brand_id is not None:
        stmt = stmt.where(ContentPlatformVariantVersion.brand_id == brand_id)
    return list(
        db.execute(stmt.order_by(ContentPlatformVariantVersion.version.desc())).scalars().all()
    )


# —— 编辑 ——

def edit_variant(
    db: Session,
    *,
    variant: ContentPlatformVariant,
    version: int,
    title: str | None,
    body: str | None,
    summary: str | None,
    change_note: str | None,
    created_by: str,
) -> ContentPlatformVariantVersion:
    """基于指定平台版本编辑并生成新版本；历史版本保持不变。"""
    base = load_version(db, variant, version, None)
    new_title = base.adapted_title if title is None else title
    new_body = base.adapted_body if body is None else body
    new_summary = base.adapted_summary if summary is None else summary

    if not new_title.strip():
        raise ValidationError("平台标题不能为空")
    if not new_body.strip():
        raise ValidationError("平台正文不能为空")

    if (new_title, new_body, new_summary) == (
        base.adapted_title, base.adapted_body, base.adapted_summary,
    ):
        raise ValidationError("没有实际修改内容，未生成新版本")

    # 编辑后重新执行规则检查，确保规则结果与正文一致
    spec = PLATFORM_SPECS[variant.platform]
    rule_check = _check_rules(new_title, new_body, spec, platform=variant.platform)
    asset = db.get(ContentAsset, variant.asset_id)
    if asset is None:
        raise NotFoundError("内容资产", str(variant.asset_id))

    snapshot = _append_version(
        db,
        asset=asset,
        variant=variant,
        platform=variant.platform,
        adapted_title=new_title,
        adapted_body=new_body,
        adapted_summary=new_summary,
        platform_meta=base.platform_meta,
        rule_check=rule_check,
        origin="edited",
        created_by=created_by,
        change_note=change_note or "人工编辑平台内容",
    )
    db.commit()
    db.refresh(snapshot)
    return snapshot


# —— 对比 ——

def compare_versions(
    db: Session,
    variant: ContentPlatformVariant,
    base_version: int,
    target_version: int,
    brand_id: uuid.UUID | None,
) -> dict:
    base = load_version(db, variant, base_version, brand_id)
    target = load_version(db, variant, target_version, brand_id)

    def field(name: str, a: str, b: str) -> dict:
        return {"field": name, "base": a, "target": b, "changed": a != b}

    fields = [
        field("title", base.adapted_title, target.adapted_title),
        field("summary", base.adapted_summary, target.adapted_summary),
    ]
    body_diff = []
    for line in difflib.unified_diff(
        (base.adapted_body or "").splitlines(),
        (target.adapted_body or "").splitlines(),
        lineterm="",
        n=0,
    ):
        if line.startswith("---") or line.startswith("+++"):
            continue
        if line.startswith("-"):
            body_diff.append({"kind": "removed", "text": line[1:]})
        elif line.startswith("+"):
            body_diff.append({"kind": "added", "text": line[1:]})
        else:
            body_diff.append({"kind": "context", "text": line[1:]})
    return {
        "variant_id": variant.id,
        "base_version": base_version,
        "target_version": target_version,
        "fields": fields,
        "body_diff": body_diff,
        "rule_check_changed": base.rule_check != target.rule_check,
        "review_status": {"base": base.review_status, "target": target.review_status},
    }


# —— 审核状态机 ——

def transition_variant(
    db: Session,
    *,
    variant: ContentPlatformVariant,
    action: str,
    note: str | None,
    actor: str,
) -> ContentPlatformVariantVersion:
    """平台版本审核状态机；仅允许推进当前版本，且修改后回到 draft。

    已 approved 的平台版本不可再次流转（无“撤销批准”入口），需编辑生成新版本。
    """
    current = load_version(db, variant, variant.current_version, None)
    if action == "submit":
        target_status = "reviewing"
    elif action == "approve":
        target_status = "approved"
    elif action == "reject":
        target_status = "rejected"
    else:
        raise ValidationError(f"未知审核动作: {action}")

    allowed = ALLOWED_VARIANT_TRANSITIONS.get(current.review_status, set())
    if target_status not in allowed:
        raise ConflictError(
            f"平台版本当前状态 {current.review_status} 不允许执行 {action}"
        )
    if action in {"reject", "approve"} and not (note or "").strip():
        raise ValidationError("驳回或批准必须填写说明")
    if action == "approve" and not current.rule_check.get("all_passed", False):
        # 规则未通过不得静默批准；允许带说明的强制批准需明确记录
        if "force" not in (note or "").lower() and "例外" not in (note or ""):
            raise ConflictError(
                "平台规则检查未通过，批准前需在说明中写明例外原因（含 force 或 例外）"
            )

    from_status = current.review_status
    current.review_status = target_status
    current.review_note = note
    current.reviewed_by = actor
    current.reviewed_at = now()
    variant.review_status = target_status
    variant.updated_at = now()
    # P4-M17-R1: 平台版本审核状态变更事件（仅 approve/reject 审核动作）。
    # 只放 id/状态/版本/actor，禁止 review_note 自由文本进入 payload。
    if action in ("approve", "reject"):
        emit_business_event(
            db,
            event_type="content.review_status_changed",
            brand_id=variant.brand_id,
            object_type="content_platform_variant",
            object_id=variant.id,
            dedup_key=f"m08:variant-review:{variant.id}:v{current.version}:{target_status}",
            payload={
                "variant_id": variant.id,
                "from_status": from_status,
                "to_status": target_status,
                "action": action,
                "version": current.version,
                "actor": actor,
            },
        )
    db.commit()
    db.refresh(current)
    db.refresh(variant)
    return current


# —— 导出 ——

def export_variant(
    db: Session,
    variant: ContentPlatformVariant,
    version: int,
    fmt: str,
    brand_id: uuid.UUID | None,
) -> tuple[str, str, str]:
    """导出平台版本，返回 (content, media_type, filename)。

    filename 仅使用 ASCII（HTTP 头必须 latin-1），平台名不进入文件名；
    平台名保留在响应体内容中。
    """
    snapshot = load_version(db, variant, version, brand_id)
    fmt = (fmt or "markdown").lower()
    base_name = f"platform-variant-{variant.id.hex[:8]}-v{snapshot.version}"

    if fmt == "markdown":
        content = f"# {snapshot.adapted_title}\n\n{snapshot.adapted_body}\n"
        if snapshot.adapted_summary:
            content += f"\n> {snapshot.adapted_summary}\n"
        return content, "text/markdown; charset=utf-8", f"{base_name}.md"

    if fmt in {"txt", "text", "plain"}:
        plain = re.sub(r"[#*>`\-]{1,3}\s?", "", snapshot.adapted_body)
        content = f"{snapshot.adapted_title}\n\n{plain}\n"
        return content, "text/plain; charset=utf-8", f"{base_name}.txt"

    if fmt == "html":
        if PLATFORM_SPECS[variant.platform]["format"] == "markdown":
            paras = [p for p in snapshot.adapted_body.split("\n\n") if p.strip()]
            parts = []
            for p in paras:
                if p.startswith("### "):
                    parts.append(f"<h3>{html.escape(p[4:])}</h3>")
                elif p.startswith("## "):
                    parts.append(f"<h2>{html.escape(p[3:])}</h2>")
                elif p.startswith("# "):
                    parts.append(f"<h1>{html.escape(p[2:])}</h1>")
                else:
                    parts.append(f"<p>{html.escape(p)}</p>")
            body_html = "\n".join(parts)
        else:
            body_html = "\n".join(
                f"<p>{html.escape(p)}</p>"
                for p in snapshot.adapted_body.split("\n\n") if p.strip()
            )
        content = (
            "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(snapshot.adapted_title)}</title></head><body>\n"
            f"<h1>{html.escape(snapshot.adapted_title)}</h1>\n{body_html}\n</body></html>\n"
        )
        return content, "text/html; charset=utf-8", f"{base_name}.html"

    raise ValidationError(f"不支持的导出格式: {fmt}，可选 markdown/txt/html")
