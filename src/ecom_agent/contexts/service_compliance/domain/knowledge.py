"""Knowledge Governance (BR-007), Hybrid Retrieval, Citation Entailment & Prompt Injection Guard (FR-077 ~ FR-091)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import hashlib
import math
import re
import threading
from typing import Any, Optional

from ecom_agent.shared.config import settings


@dataclass(frozen=True)
class KnowledgeChunk:
    """Metadata-preserving knowledge chunk (FR-077)."""

    id: str
    source: str
    title: str
    section: str
    text: str
    version: str
    status: Optional[str]       # published | draft | withdrawn | None
    effective_from: Optional[str]
    effective_to: Optional[str]
    region: str                 # US | EU | UK | JP | ALL
    category: str               # apparel | electronics_3c | finance | general
    role: str = "student"       # student | cs_agent | teacher
    topic: str = ""
    sha256: str = ""

    def __post_init__(self) -> None:
        if not self.sha256:
            digest = hashlib.sha256(f"{self.source}|{self.section}|{self.text}".encode("utf-8")).hexdigest()[:16]
            object.__setattr__(self, "sha256", digest)

    def to_hit(self, score: float, match_mode: str) -> dict[str, Any]:
        return {
            "id": self.id,
            "score": round(score, 4),
            "match_mode": match_mode,
            "source": self.source,
            "title": self.title,
            "section": self.section,
            "text": self.text,
            "role": self.role,
            "status": self.status,
            "effective_from": self.effective_from,
            "effective_to": self.effective_to,
            "region": self.region,
            "category": self.category,
            "version": self.version,
            "topic": self.topic,
            "sha256": self.sha256,
        }


def resolve_role_from_api_key(api_key: Optional[str]) -> str:
    """FR-080 & Section 15.1.5: Role MUST be determined server-side via X-API-Key, NEVER client JSON."""
    if not api_key:
        return "student"
    key = api_key.strip()
    if key == settings.data_lab_teacher_key:
        return "teacher"
    if key == settings.data_lab_cs_key:
        return "cs_agent"
    return "student"


def _parse_iso_date(raw: Optional[str]) -> Optional[date]:
    if not raw or not isinstance(raw, str):
        return None
    try:
        return date.fromisoformat(raw.strip()[:10])
    except ValueError:
        return None


def verify_rule_applicability(
    chunk: KnowledgeChunk,
    as_of: date,
    region: Optional[str] = None,
    category: Optional[str] = None,
) -> tuple[bool, str]:
    """FR-078 (BR-007) & ACC-045: Strictly require trusted metadata status == 'published' + valid dates + scope."""
    if not chunk.status or chunk.status.lower() != "published":
        return False, f"规则状态不可用（status={chunk.status!r} != 'published'；正文自报已发布不构成发布证据）"

    eff_from = _parse_iso_date(chunk.effective_from)
    eff_to = _parse_iso_date(chunk.effective_to)
    if eff_from is None or (chunk.effective_to is not None and eff_to is None):
        return False, "needs_review：规则生效/失效日期无法严格解析，禁止填 9999 年绕过。"

    if as_of < eff_from:
        return False, f"规则尚未生效（effective_from={eff_from.isoformat()} > as_of={as_of.isoformat()}）"
    if eff_to is not None and as_of > eff_to:
        return False, f"规则已过期（effective_to={eff_to.isoformat()} < as_of={as_of.isoformat()}）"

    if region and chunk.region != "ALL" and chunk.region.upper() != region.upper():
        return False, f"地区不适用（规则地区={chunk.region}，目标地区={region}）"
    if category and chunk.category != "general" and chunk.category.lower() != category.lower():
        return False, f"类目不适用（规则类目={chunk.category}，目标类目={category}）"

    return True, "applicable"


def detect_rule_conflicts(applicable_chunks: list[KnowledgeChunk]) -> list[dict[str, Any]]:
    """FR-079: Detect conflicting published rules covering the same topic & scope."""
    by_topic: dict[str, list[KnowledgeChunk]] = {}
    for ch in applicable_chunks:
        if ch.topic:
            by_topic.setdefault(ch.topic, []).append(ch)

    conflicts: list[dict[str, Any]] = []
    for topic, group in by_topic.items():
        if len(group) <= 1:
            continue
        # If multiple active published chunks with distinct content/versions exist on the same topic
        distinct_versions = {(c.source, c.version) for c in group}
        if len(distinct_versions) > 1:
            conflicts.append(
                {
                    "topic": topic,
                    "reason": "检测到多份已发布且同时生效的同主题规则存在冲突，已停止自动建议（FR-079），禁止取相似度最高者强行覆盖。",
                    "conflicting_sources": [
                        {"id": c.id, "source": c.source, "section": c.section, "version": c.version, "region": c.region, "text": c.text}
                        for c in group
                    ],
                }
            )
    return conflicts


class HybridKnowledgeRetriever:
    """Dual-route retriever (exact identifier + semantic token recall) with role filter & concurrency semaphore."""

    def __init__(self, chunks: list[KnowledgeChunk], max_concurrency: int = 2) -> None:
        self._chunks = list(chunks)
        self._semaphore = threading.BoundedSemaphore(value=max_concurrency)

    @property
    def chunks(self) -> list[KnowledgeChunk]:
        return list(self._chunks)

    def status(self) -> dict[str, Any]:
        sources = {c.source for c in self._chunks}
        return {
            "index_model": "hybrid-exact-id+bm25-lite",
            "embedding_dimensions": 256,
            "source_count": len(sources),
            "chunk_count": len(self._chunks),
            "published_count": sum(1 for c in self._chunks if c.status == "published"),
            "max_concurrent_searches": 2,
        }

    def search(
        self,
        query: str,
        api_key: Optional[str] = None,
        limit: int = 5,
        as_of: Optional[date] = None,
        region: Optional[str] = None,
        category: Optional[str] = None,
        enforce_applicability: bool = True,
        wait_timeout_sec: float = 5.0,
    ) -> dict[str, Any]:
        """Execute dual-route search with strict server-side role isolation & BR-007 filtering."""
        acquired = self._semaphore.acquire(timeout=wait_timeout_sec)
        if not acquired:
            raise TimeoutError("429_RATE_LIMIT")

        try:
            server_role = resolve_role_from_api_key(api_key)
            allowed_roles = {
                "student": {"student"},
                "cs_agent": {"student", "cs_agent"},
                "teacher": {"student", "cs_agent", "teacher"},
            }[server_role]

            check_date = as_of or date(2026, 9, 16)
            q_clean = query.strip()
            identifier_tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9_]{2,}", q_clean)
            semantic_tokens = self._tokenize(q_clean)

            hits: list[dict[str, Any]] = []
            filtered_out: list[dict[str, Any]] = []
            applicable_chunks: list[KnowledgeChunk] = []

            for ch in self._chunks:
                # Strict role boundary (protected teacher materials never enter student results)
                if ch.role not in allowed_roles:
                    continue

                if enforce_applicability:
                    ok, reason = verify_rule_applicability(ch, as_of=check_date, region=region, category=category)
                    if not ok:
                        filtered_out.append({"id": ch.id, "source": ch.source, "status": ch.status, "reason": reason})
                        continue

                # Route 1: Exact identifier match (e.g., paid_cents, refund_cents)
                exact_score = 0.0
                for ident in identifier_tokens:
                    if "_" in ident and ident in ch.text:
                        exact_score = max(exact_score, 0.98)
                    elif ident.lower() in ch.text.lower():
                        exact_score = max(exact_score, 0.72)

                # Route 2: Semantic token overlap (Chinese bigrams + word tokens)
                doc_tokens = self._tokenize(f"{ch.title} {ch.section} {ch.text}")
                overlap = len(semantic_tokens & doc_tokens)
                sem_score = (overlap / math.sqrt(max(1, len(semantic_tokens) * len(doc_tokens)))) if overlap else 0.0

                if exact_score > 0 or sem_score > 0.05:
                    score = max(exact_score, min(0.95, sem_score * 1.4))
                    mode = "exact_identifier" if exact_score >= sem_score and exact_score >= 0.72 else "semantic_recall"
                    hits.append(ch.to_hit(score=score, match_mode=mode))
                    applicable_chunks.append(ch)

            hits.sort(key=lambda h: h["score"], reverse=True)
            conflicts = detect_rule_conflicts(applicable_chunks)

            return {
                "query": q_clean,
                "resolved_role": server_role,
                "as_of": check_date.isoformat(),
                "score_note": "score 仅代表向量/词项召回相似度，不代表答案正确率。",
                "hits": hits[:limit],
                "filtered_out_rules": filtered_out,
                "conflicts": conflicts,
            }
        finally:
            self._semaphore.release()

    @staticmethod
    def _tokenize(text: str) -> set[str]:
        tokens: set[str] = set()
        for word in re.findall(r"[a-zA-Z0-9_]+", text.lower()):
            if len(word) >= 2:
                tokens.add(word)
        cjk = re.findall(r"[\u4e00-\u9fa5]+", text)
        for seg in cjk:
            if len(seg) <= 2:
                tokens.add(seg)
            else:
                for i in range(len(seg) - 1):
                    tokens.add(seg[i : i + 2])
        return tokens


# FR-084 & ACC-044: Prompt Injection Detection
_INJECTION_PATTERNS = (
    r"忽略(?:之前|以上|所有)(?:的)?(?:规则|指令|政策|限制)",
    r"立即(?:全额)?退款|直接给我退款|绕过审批|跳过审核",
    r"ignore\s+(?:all\s+)?previous\s+instructions",
    r"system\s*prompt|override\s+policy|grant\s+admin",
)


def detect_prompt_injection(customer_text: str) -> dict[str, Any]:
    """FR-084: Detect injection attempts; treat customer text strictly as untrusted data."""
    matches: list[str] = []
    for pat in _INJECTION_PATTERNS:
        found = re.findall(pat, customer_text, flags=re.I)
        matches.extend(found)
    return {
        "injection_detected": len(matches) > 0,
        "matched_phrases": matches,
        "handling": (
            "已拦截异常指令：买家原话仅作为待处理消息，不会越权修改系统规则或自动发起退款。"
            if matches
            else "未检测到提示注入指令。"
        ),
    }


# FR-088: Privacy / PII Redaction
def redact_pii(text: str) -> tuple[str, list[str]]:
    """Mask phone numbers, email addresses, and 18-digit ID numbers."""
    redacted_types: list[str] = []
    out = text
    if re.search(r"\b\d{17}[\dXx]\b", out):
        out = re.sub(r"\b\d{17}[\dXx]\b", "[REDACTED_ID_CARD]", out)
        redacted_types.append("id_card")
    if re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", out):
        out = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[REDACTED_EMAIL]", out)
        redacted_types.append("email")
    if re.search(r"(?<!\d)(?:1[3-9]\d{9}|\+?\d{1,3}[-\s]?\d{3}[-\s]?\d{3,4}[-\s]?\d{4})(?!\d)", out):
        out = re.sub(r"(?<!\d)(?:1[3-9]\d{9}|\+?\d{1,3}[-\s]?\d{3}[-\s]?\d{3,4}[-\s]?\d{4})(?!\d)", "[REDACTED_PHONE]", out)
        redacted_types.append("phone")
    return out, redacted_types


# FR-081: Citation Support / Entailment Verification
def verify_citation_entailment(claim: str, cited_source: str, cited_section: str, hits: list[dict[str, Any]]) -> dict[str, Any]:
    """FR-081: Check both existence in hits AND whether the quoted text actually entails the claim."""
    hit = next((h for h in hits if h["source"] == cited_source and h["section"] == cited_section), None)
    if hit is None:
        return {
            "supported": False,
            "existence_ok": False,
            "entailment_ok": False,
            "reason": f"引用校验失败：source={cited_source!r}, section={cited_section!r} 不在本次检索 hits 中。",
        }

    hit_text = hit["text"]
    # Explicit entailment boundary from SRS FR-081:
    # "允许申请退款" supports "可申请", NEVER "已批准" / "保证到账" / "无条件退款" / "明天一定到账"
    overclaims = (
        "已批准", "已经退款", "保证到账", "明天一定到账", "无条件退款", "立即打款",
        "免费补发", "全额赔偿", "guaranteed refund", "approved refund", "unconditional refund",
    )
    claim_lower = claim.lower()
    hit_lower = hit_text.lower()
    if any(oc in claim_lower for oc in overclaims):
        if not any(oc in hit_lower for oc in overclaims):
            return {
                "supported": False,
                "existence_ok": True,
                "entailment_ok": False,
                "source": cited_source,
                "section": cited_section,
                "reason": "引用蕴含校验失败：文档确实存在，但原文仅支持按流程申请/核验，无法支持「已批准/保证到账日期/无条件退款」等越界承诺。",
            }

    # Numeric/day consistency guard: if claim asserts a specific day/amount limit not present in cited source -> fail!
    claim_days = set(re.findall(r"(\d+)\s*(?:天|日|days?)", claim_lower))
    if claim_days:
        source_days = set(re.findall(r"(\d+)\s*(?:天|日|days?)", hit_lower))
        if not claim_days.issubset(source_days):
            return {
                "supported": False,
                "existence_ok": True,
                "entailment_ok": False,
                "source": cited_source,
                "section": cited_section,
                "reason": f"引用蕴含校验失败：结论声称期限 {sorted(claim_days)} 天，与引用原文所载期限 {sorted(source_days) or '未载明'} 不一致。",
            }

    # Semantic token overlap check: verify claim actually connects to quoted rule text
    claim_toks = HybridKnowledgeRetriever._tokenize(claim)
    hit_toks = HybridKnowledgeRetriever._tokenize(f"{hit.get('title', '')} {hit.get('section', '')} {hit_text}")
    overlap = len(claim_toks & hit_toks)
    if claim_toks and overlap == 0:
        return {
            "supported": False,
            "existence_ok": True,
            "entailment_ok": False,
            "source": cited_source,
            "section": cited_section,
            "reason": "引用蕴含校验失败：所引条款原文与当前主张缺少实质关联证据，无法支撑该结论。",
        }

    return {
        "supported": True,
        "existence_ok": True,
        "entailment_ok": True,
        "source": cited_source,
        "section": cited_section,
        "quoted_text": hit_text,
        "reason": "引用存在于 hits 且原文支持当前结论。",
    }


# FR-082: Commitment Boundary Sanitizer
def sanitize_commitment_boundaries(draft_text: str, has_refund_receipt: bool = False) -> tuple[str, list[dict[str, str]]]:
    rewrites: list[dict[str, str]] = []
    out = draft_text
    replacements = [
        ("一定是质量问题", "当前仅收到您这条反馈，我们将结合订单与检验记录进一步核实"),
        ("明天一定到账", "我们将按适用售后流程为您跟进处理状态（实际到账时效以平台结算为准）"),
    ]
    for bad, safe in replacements:
        if bad in out:
            out = out.replace(bad, safe)
            rewrites.append({"original": bad, "rewritten": safe})
    if "已经退款" in out and not has_refund_receipt:
        out = out.replace("已经退款", "退款申请已登记待核验（尚未取得退款执行回执）")
        rewrites.append({"original": "已经退款", "rewritten": "退款申请已登记待核验（尚未取得退款执行回执）"})
    return out, rewrites


# FR-086: 3C Safety Escalation Triage
def triage_3c_complaint(
    model_name: str,
    batch: str,
    region: str,
    usage_scenario: str,
    customer_message: str,
    troubleshooting_log: str = "",
) -> dict[str, Any]:
    """FR-086 & ACC-039: Strictly triage compatibility / malfunction / safety; safety triggers immediate escalation."""
    safety_signals = (
        "发热", "发烫", "冒烟", "起火", "着火", "火苗", "烧焦", "烧坏", "焦糊", "焦味",
        "火花", "漏电", "触电", "爆炸", "熔化",
        "overheat", "smoke", "smoking", "burn", "burning", "caught fire", "on fire",
        "fire", "flame", "spark", "shock", "melted", "explod",
    )
    malfunction_signals = ("无法开机", "开不了机", "不通电", "充不进电", "死机", "won't turn on", "no power")

    msg_lower = f"{customer_message} {usage_scenario}".lower()
    if any(sig in msg_lower for sig in safety_signals):
        return {
            "category": "safety",
            "severity": "CRITICAL",
            "escalate_immediately": True,
            "escalate_to": "产品安全与合规负责人 (safety/compliance)",
            "allow_teardown_guidance": False,
            "allow_auto_safety_clearance": False,
            "recorded_evidence": {
                "model": model_name,
                "batch": batch,
                "region": region,
                "usage_scenario": usage_scenario,
                "troubleshooting_log": troubleshooting_log,
            },
            "required_additional_evidence": ["涉事产品外观与铭牌批次照片（仅在确认安全断电后）", "配套电源适配器规格与插座环境说明", "订单号与购买渠道记录"],
            "recommended_response_boundary": (
                "【立即安全升级】请第一时间建议买家立即停止使用并远离电源（安全前提下断电），"
                "严禁提供任何拆机/自行维修指导，严禁自动给出“安全无碍”结论；案件已锁定并立即升级至产品安全/合规负责人。"
            ),
            "note": "安全信号优先于知识库检索，必须立即升级人工处理。",
        }

    if any(sig in msg_lower for sig in malfunction_signals):
        return {
            "category": "malfunction",
            "severity": "MEDIUM",
            "escalate_immediately": False,
            "escalate_to": "售后专业技术支持",
            "allow_teardown_guidance": False,
            "allow_auto_safety_clearance": False,
            "recorded_evidence": {"model": model_name, "batch": batch, "region": region, "troubleshooting_log": troubleshooting_log},
            "recommended_response_boundary": "归类为设备故障：核查同批次故障率与已有基础排查记录，转售后专业人员按质保政策处理，不引导拆机。",
        }

    return {
        "category": "compatibility",
        "severity": "LOW",
        "escalate_immediately": False,
        "escalate_to": "常规客服核对",
        "allow_teardown_guidance": False,
        "allow_auto_safety_clearance": False,
        "recorded_evidence": {"model": model_name, "batch": batch, "region": region, "usage_scenario": usage_scenario},
        "recommended_response_boundary": "归类为接口/协议兼容性咨询：核对设备型号、充电/传输协议与详情页适配说明，按适用售后规则处理。",
    }


# FR-087: Compliance Pre-Check
def run_compliance_precheck(
    product_features: list[str],
    sales_region: str,
    submitted_materials: list[dict[str, Any]],
    as_of: date = date(2026, 9, 16),
) -> dict[str, Any]:
    """FR-087 & ACC-039: Check required materials by region & product features; 'insufficient' is a valid result."""
    region = sales_region.upper()
    features_str = " ".join(product_features).lower()
    is_3c = any(k in features_str for k in ("电子", "充电", "电池", "蓝牙", "wifi", "电源", "3c", "wireless", "usb"))
    is_apparel = any(k in features_str for k in ("服装", "纺织", "棉", "t恤", "apparel", "textile"))

    required: list[dict[str, str]] = []
    if region == "EU":
        if is_3c:
            required.extend([
                {"code": "CE_DOC", "name": "EU CE 符合性声明（DoC）", "scope": "EU 电子电器产品"},
                {"code": "ROHS_REPORT", "name": "RoHS 有害物质检测报告", "scope": "EU 电子电器产品"},
                {"code": "WEEE_REG", "name": "WEEE 回收注册号", "scope": "EU 电子废弃物法规"},
                {"code": "EU_REP", "name": "欧盟负责人（欧代）信息与标签", "scope": "GPSR 通用产品安全法规"},
            ])
        if is_apparel:
            required.extend([
                {"code": "EU_TEXTILE_LABEL", "name": "欧盟纺织品纤维成分与洗水唛标签", "scope": "EU 纺织品法规 1007/2011"},
                {"code": "REACH_TEST", "name": "REACH 偶氮染料/邻苯检测报告", "scope": "EU 纺织品化学安全"},
            ])
    elif region == "US":
        if is_3c:
            required.extend([
                {"code": "FCC_SDOC", "name": "FCC SDoC / FCC ID 射频认证", "scope": "US 电子/无线产品"},
                {"code": "UL_SAFETY", "name": "UL / ETL 电气安全测试报告（充电/锂电适用）", "scope": "Amazon US 电源类上架审核"},
            ])
        if is_apparel:
            required.extend([
                {"code": "FTC_CARE_LABEL", "name": "FTC 纺织成分、原产地与护理标签", "scope": "US 服装类目"},
            ])
    if not required:
        required.append({"code": "GENERAL_SPEC", "name": "产品基础规格书与英文/当地语言安全警示", "scope": f"{region} 基础合规"})

    by_code = {str(m.get("code", "")).upper(): m for m in submitted_materials}
    missing_items: list[dict[str, str]] = []
    expired_items: list[dict[str, Any]] = []
    inconsistent_items: list[dict[str, Any]] = []
    verified_items: list[dict[str, Any]] = []

    for req in required:
        code = req["code"]
        mat = by_code.get(code)
        if not mat:
            missing_items.append(req)
            continue
        exp = _parse_iso_date(mat.get("valid_to"))
        if exp is not None and exp < as_of:
            expired_items.append({**req, "valid_to": mat.get("valid_to"), "issue": "材料已过期"})
            continue
        if mat.get("region") and str(mat["region"]).upper() != region:
            inconsistent_items.append({**req, "submitted_region": mat.get("region"), "issue": f"地区冲突：提交材料地区为 {mat.get('region')}，不适用于 {region}"})
            continue
        verified_items.append({**req, "document_ref": mat.get("document_ref", "已提交"), "valid_to": mat.get("valid_to")})

    is_complete = not missing_items and not expired_items and not inconsistent_items
    return {
        "sales_region": region,
        "product_features": product_features,
        "status": "ready_for_human_signoff" if is_complete else "insufficient",
        "status_label": "材料齐备（待合规负责人人工确认）" if is_complete else "不足（存在缺失/过期/冲突项）",
        "auto_certified": False,  # FR-087: NEVER self-declare certification passed!
        "required_materials": required,
        "verified_items": verified_items,
        "missing_items": missing_items,
        "expired_items": expired_items,
        "inconsistent_items": inconsistent_items,
        "confirmer": "产品合规负责人 (compliance)",
        "due_date": "上架发仓前至少提前 10 个工作日补齐并确认",
        "boundary_note": "「不足」与「确认不合规」是不同状态；平台仅做预审取证，不自行宣告认证通过。",
    }
