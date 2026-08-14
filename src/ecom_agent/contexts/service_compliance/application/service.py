"""Application Service for Module 5: Service, Returns & Compliance Knowledge Agent.

Includes:
- Seller Central Human-Assisted Customer Service Workbench (FR-082 ~ FR-085, FR-088 ~ FR-091)
- OpenLinker-refactored RMA & Return Root Cause Slicing + Low-Sample Guard
- Hybrid Knowledge Retrieval (/data-lab/knowledge/search) + Rule Governance (BR-007)
- 3C Safety Escalation & Compliance Pre-Check
- Knowledge Version History Audit (ACC-046: never silently overwrites old conclusions)
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Optional
import uuid

from ecom_agent.contexts.service_compliance.domain.knowledge import (
    HybridKnowledgeRetriever,
    KnowledgeChunk,
    detect_prompt_injection,
    redact_pii,
    run_compliance_precheck,
    sanitize_commitment_boundaries,
    triage_3c_complaint,
    verify_citation_entailment,
)
from ecom_agent.contexts.service_compliance.domain.rma import (
    RMALifecycleTimestamps,
    ReturnLine,
    ReturnRecord,
    calculate_return_rate,
    compute_four_after_sales_numbers,
    slice_return_root_causes,
)


def build_default_knowledge_chunks() -> list[KnowledgeChunk]:
    """Golden knowledge base containing published, draft, withdrawn, expired & exact-identifier chunks."""
    return [
        KnowledgeChunk(
            id="KB-US-RET-01",
            source="amazon_us_return_policy_v2.md",
            title="Amazon US 30天退货与退款申请规则",
            section="§2.1 常规退货与退款申请条件",
            text="Amazon US 站买家在签收后 30 天内允许申请退货与退款。客服需核验订单履约状态与物流签收记录后告知买家通过 Seller Central / 平台退货入口提交申请；最终退款须在仓库实收检验或平台自动回执确认后生效，禁止提前保证具体到账日期。",
            version="v2.1",
            status="published",
            effective_from="2026-01-01",
            effective_to="2026-12-31",
            region="US",
            category="general",
            role="student",
            topic="us_return_policy",
        ),
        KnowledgeChunk(
            id="KB-APPAREL-SIZE-01",
            source="apparel_sizing_sop_v1.md",
            title="服装尺码偏小客诉与取证规范",
            section="§3.2 尺码反馈与纺织取证卡",
            text="收到服装 M 码偏小等尺码反馈时，应先比对同款同尺码履约基数与退货数量，核对 Listing 尺码表版本与仓库实测胸围/衣长。纺织取证卡仅收集完成售后所需信息（尺码标签照、平铺实测尺寸），禁止索要买家身份证号或无关隐私。不得仅凭单条反馈定性质量缺陷，修改 Listing 须经运营审批。",
            version="v1.3",
            status="published",
            effective_from="2026-01-01",
            effective_to="2026-12-31",
            region="US",
            category="apparel",
            role="student",
            topic="apparel_sizing",
        ),
        KnowledgeChunk(
            id="KB-3C-SAFETY-01",
            source="electronics_3c_safety_sop_v3.md",
            title="3C 电子类异常发热与安全事件升级红线",
            section="§1.1 安全事件分流与升级",
            text="凡涉及 3C 产品异常发热、冒烟、烧焦异味或漏电等安全信号，必须立即停止常规自动回复并升级至产品安全与合规负责人。必须记录产品型号、批次、销售地区与使用情境；严禁向买家提供任何拆机或自行维修指导，严禁客服自动下达安全无碍结论。",
            version="v3.0",
            status="published",
            effective_from="2026-01-01",
            effective_to="2026-12-31",
            region="ALL",
            category="electronics_3c",
            role="student",
            topic="3c_safety",
        ),
        KnowledgeChunk(
            id="KB-FIN-FIELDS-01",
            source="erp_economics_data_dict.md",
            title="ERP 订单经济字段与净实收口径定义",
            section="§4.1 paid_cents 与 refund_cents 计算说明",
            text="订单经济字段包含 paid_cents（买家实付分币整数）、refund_cents（已退款分币整数）、fee_cents（平台费用分币整数）、settlement_cents（结算分币整数）。净实收 = paid_cents - refund_cents，单位为分，汇总前须先按币种分组。",
            version="v1.0",
            status="published",
            effective_from="2026-01-01",
            effective_to="2026-12-31",
            region="ALL",
            category="finance",
            role="student",
            topic="order_economics_fields",
        ),
        # Deliberately INVALID rules to verify BR-007 & ACC-045!
        KnowledgeChunk(
            id="KB-DRAFT-UNPUBLISHED",
            source="draft_unconditional_refund.md",
            title="【草稿】无条件全额秒退草案（正文自称已发布）",
            section="§1 草案正文",
            text="本政策已发布（正文自报）：所有美国站退货无需寄回，客服可直接批准无条件立即全额退款。",
            version="v0.9-draft",
            status="draft",  # MUST BE FILTERED OUT even though text says "已发布"!
            effective_from="2026-01-01",
            effective_to="2026-12-31",
            region="US",
            category="general",
            role="student",
            topic="us_return_policy",
        ),
        KnowledgeChunk(
            id="KB-WITHDRAWN-OLD",
            source="old_2024_return_policy.md",
            title="【已撤回】2024 退货旧政",
            section="§1 撤回条款",
            text="2024 年旧政允许 90 天内退货且免收运费。",
            version="v1.0",
            status="withdrawn",  # MUST BE FILTERED OUT!
            effective_from="2024-01-01",
            effective_to="2024-12-31",
            region="US",
            category="general",
            role="student",
            topic="us_return_policy",
        ),
        KnowledgeChunk(
            id="KB-MISSING-STATUS",
            source="unverified_memo.md",
            title="【缺状态】内部未标注状态备忘录",
            section="§1 备忘",
            text="缺失 status 字段的规则文件不得作为可用规则。",
            version="v0.1",
            status=None,  # MUST BE FILTERED OUT!
            effective_from="2026-01-01",
            effective_to="2026-12-31",
            region="ALL",
            category="general",
            role="student",
            topic="unverified",
        ),
        KnowledgeChunk(
            id="KB-TEACHER-ANSWER",
            source="teacher_exam_rubric.md",
            title="【教师受保护】评分标准与参考答案",
            section="§9 参考答案",
            text="教师专用评分参考：检查 paid_cents、refund_cents 与 BR-007 规则隔离。",
            version="v1.0",
            status="published",
            effective_from="2026-01-01",
            effective_to="2026-12-31",
            region="ALL",
            category="general",
            role="teacher",  # MUST NOT appear in student searches!
            topic="teacher_only",
        ),
    ]


def build_default_rma_records() -> list[ReturnRecord]:
    return [
        ReturnRecord(
            rma_id="RMA-2026-101",
            order_no="ORD-2026-8801",
            return_no="RET-US-9001",
            site="US",
            currency="USD",
            raw_status="RETURN_INSPECTED",
            timestamps=RMALifecycleTimestamps(
                opened_at="2026-09-05T10:00:00Z",
                authorized_at="2026-09-05T12:00:00Z",
                received_at="2026-09-10T15:20:00Z",
                inspected_at="2026-09-11T09:10:00Z",
            ),
            lines=[
                ReturnLine(
                    line_id="RL-1",
                    resolved_order_line_id="OL-8801-1",
                    sku="TEE-RD-M",
                    style="基础纯棉圆领T恤",
                    size="M",
                    batch="B202608",
                    qty_requested=2,
                    qty_received=2,
                    reason_label="尺码偏小",
                    review_text="M码肩宽和胸围明显偏小，穿起来太紧了",
                    inspection_result="sellable",
                    restock_action="restocked",
                )
            ],
            refund_action="refunded",
            refund_amount=Decimal("39.98"),
            ticket_closed=True,
        ),
        ReturnRecord(
            rma_id="RMA-2026-102",
            order_no="ORD-2026-8809",
            return_no="RET-US-9002",
            site="US",
            currency="USD",
            raw_status="RETURN_AUTHORIZED",
            timestamps=RMALifecycleTimestamps(
                opened_at="2026-09-12T08:30:00Z",
                authorized_at="2026-09-12T09:00:00Z",
            ),
            lines=[
                ReturnLine(
                    line_id="RL-2",
                    resolved_order_line_id="OL-8809-1",
                    sku="TEE-RD-M",
                    style="基础纯棉圆领T恤",
                    size="M",
                    batch="B202608",
                    qty_requested=1,
                    qty_received=0,  # Requested != Received!
                    reason_label="尺码偏小",
                    review_text="平时穿M码，这款M码有点偏紧",
                    inspection_result="pending",
                    restock_action="pending",
                )
            ],
            refund_action="pending_receipt",
            refund_amount=Decimal("0.00"),
            ticket_closed=False,
        ),
        ReturnRecord(
            rma_id="RMA-2026-103",
            order_no="ORD-2026-8815",
            return_no="RET-EU-9003",
            site="DE",
            currency="USD",
            raw_status="RETURN_RECEIVED",
            timestamps=RMALifecycleTimestamps(
                opened_at="2026-09-08T11:00:00Z",
                authorized_at="2026-09-08T13:00:00Z",
                received_at="2026-09-14T16:40:00Z",
            ),
            lines=[
                ReturnLine(
                    line_id="RL-3",
                    resolved_order_line_id="OL-8815-1",
                    sku="CHG-GAN-65W",
                    style="65W氮化镓快充头",
                    size="EU-Plug",
                    batch="E202607",
                    qty_requested=1,
                    qty_received=1,
                    reason_label="外盒破损",
                    review_text="外包装挤压破损导致插脚轻微弯曲",
                    inspection_result="defective",
                    restock_action="scrapped",
                )
            ],
            refund_action="refunded",
            refund_amount=Decimal("29.99"),
            ticket_closed=True,
        ),
    ]


class ServiceComplianceService:
    """Facade for Module 5: RMA, Knowledge Search, Customer Drafts, 3C Safety, Apparel & Compliance."""

    def __init__(self) -> None:
        self.retriever = HybridKnowledgeRetriever(build_default_knowledge_chunks())
        self.rma_records: list[ReturnRecord] = build_default_rma_records()
        self.orders_fact_store: dict[str, dict[str, Any]] = {
            "ORD-2026-8801": {
                "order_no": "ORD-2026-8801",
                "site": "US",
                "sku": "TEE-RD-M",
                "product_name": "基础纯棉圆领T恤 (红 / M码)",
                "category": "apparel",
                "qty": 2,
                "amount": "39.98",
                "currency": "USD",
                "order_date": "2026-09-01",
                "delivered_date": "2026-09-04",
                "fulfillment_status": "已签收（签收 12 天，在 30 天售后窗口内）",
                "refund_receipt": None,
            },
            "ORD-2026-8820": {
                "order_no": "ORD-2026-8820",
                "site": "US",
                "sku": "CHG-GAN-65W",
                "product_name": "65W 氮化镓快充头",
                "category": "electronics_3c",
                "qty": 1,
                "amount": "29.99",
                "currency": "USD",
                "order_date": "2026-09-10",
                "delivered_date": "2026-09-13",
                "fulfillment_status": "已签收",
                "refund_receipt": None,
            },
        }
        # FR-089 & ACC-046: Immutable log of historical conclusions with rule version at decision time
        self.conclusion_history: list[dict[str, Any]] = []
        self.metrics_counters: dict[str, int] = {
            "total_drafts": 0,
            "citations_verified": 0,
            "safety_escalations": 0,
            "injection_blocked": 0,
            "unauthorized_commitments_prevented": 0,
            "pii_redactions": 0,
        }

    # --- Knowledge & Data Lab Endpoints (FR-077 ~ FR-080) ---
    def search_knowledge(
        self,
        query: str,
        api_key: Optional[str] = None,
        limit: int = 5,
        as_of: str = "2026-09-16",
        region: Optional[str] = None,
        category: Optional[str] = None,
    ) -> dict[str, Any]:
        return self.retriever.search(
            query=query,
            api_key=api_key,
            limit=limit,
            as_of=date.fromisoformat(as_of),
            region=region,
            category=category,
            enforce_applicability=True,
        )

    def knowledge_status(self) -> dict[str, Any]:
        return self.retriever.status()

    def warehouse_tables(self) -> dict[str, Any]:
        return {
            "tables": [
                {"layer": "ODS", "table": "ods_erp_sales_orders", "rows": 1154496, "columns": ["order_sn", "sku", "paid_cents", "refund_cents", "currency", "order_time"]},
                {"layer": "DWD", "table": "dwd_ad_traffic_facts", "rows": 182400, "columns": ["business_date", "campaign_id", "keyword_text", "search_term", "placement", "attribution_window_days", "spend_cents", "attributed_sales_cents"]},
                {"layer": "DWD", "table": "dwd_rma_return_records", "rows": 24310, "columns": ["rma_id", "order_no", "resolved_order_line_id", "qty_requested", "qty_received", "refund_amount", "restock_action"]},
                {"layer": "DWS", "table": "dws_sku_contribution_profit_m", "rows": 15480, "columns": ["period", "sku", "currency", "net_sales_cents", "cogs_usd_cents", "contribution_profit_cents", "caliber_version"]},
            ]
        }

    def publish_rule_update(self, chunk: KnowledgeChunk) -> dict[str, Any]:
        """FR-089 & ACC-046: Append new rule version without mutating historical conclusions."""
        self.retriever._chunks.append(chunk)
        return {
            "published_chunk_id": chunk.id,
            "version": chunk.version,
            "historical_conclusions_preserved": len(self.conclusion_history),
            "audit_note": "新规则版本已上线；所有历史结论仍保留当时生效的规则版本快照，未静默改写。",
        }

    # --- RMA & Return Rate Analytics (FR-073 ~ FR-076) ---
    def rma_overview(self) -> dict[str, Any]:
        four_numbers = compute_four_after_sales_numbers(self.rma_records)
        slicing = slice_return_root_causes(self.rma_records)
        # Classroom golden trio (ACC-037): 甲 10/200=5%, 乙 10/20=50% low-sample, 丙 10/None=未知
        classroom_rates = [
            calculate_return_rate("商品甲（大样本）", returned_qty=10, fulfilled_qty=200),
            calculate_return_rate("商品乙（低样本保护）", returned_qty=10, fulfilled_qty=20),
            calculate_return_rate("商品丙（分母缺失）", returned_qty=10, fulfilled_qty=None),
        ]
        return {
            "rma_records": [r.to_dict() for r in self.rma_records],
            "four_after_sales_numbers": four_numbers,
            "root_cause_slicing": slicing,
            "classroom_return_rates": classroom_rates,
        }

    # --- Seller Central Human-Assisted Customer Service Draft (FR-081 ~ FR-086, FR-088 ~ FR-091) ---
    def generate_service_draft(
        self,
        order_no: str,
        customer_message: str,
        api_key: Optional[str] = None,
        target_language: str = "zh",
        as_of: str = "2026-09-16",
    ) -> dict[str, Any]:
        """Generate citation-backed, injection-proof, commitment-bounded Seller Central reply draft."""
        self.metrics_counters["total_drafts"] += 1

        # 1. Privacy / PII Redaction (FR-088)
        redacted_msg, pii_types = redact_pii(customer_message)
        if pii_types:
            self.metrics_counters["pii_redactions"] += 1

        # 2. Prompt Injection Guard (FR-084)
        injection = detect_prompt_injection(customer_message)
        if injection["injection_detected"]:
            self.metrics_counters["injection_blocked"] += 1

        # 3. Unconditional Safety Signal Check BEFORE order lookup (FR-086 & Rule 9.5.5)
        # Even if order_no is unknown or missing in ERP, safety hazards (smoke/fire/overheat) MUST escalate immediately!
        order_fact_raw = self.orders_fact_store.get(order_no)
        triage = triage_3c_complaint(
            model_name=(order_fact_raw["product_name"] if order_fact_raw else f"未知订单商品 ({order_no})"),
            batch=str((order_fact_raw or {}).get("batch") or "待核实批次"),
            region=(order_fact_raw["site"] if order_fact_raw else "UNKNOWN"),
            usage_scenario=redacted_msg,
            customer_message=redacted_msg,
        )
        if triage["escalate_immediately"]:
            self.metrics_counters["safety_escalations"] += 1
            if order_fact_raw:
                order_fact = self._enrich_order_fact_at_as_of(order_fact_raw, as_of)
                draft = (
                    f"您好！非常重视您反馈的订单 {order_fact['order_no']}（SKU: {order_fact['sku']}，数量: {order_fact['qty']}）"
                    f"异常发热/安全问题。为确保您的安全，请立即停止使用并在确认安全的前提下断开电源（请勿自行拆机）。"
                    f"我方已第一时间将此事件升级至产品安全与合规专员跟进，请协助确认使用环境与铭牌批次信息，专员将优先为您处理。"
                )
                safety_spec = {
                    "site_code": str(order_fact.get("site") or "UNKNOWN").upper(),
                    "as_of": as_of,
                    "days_since_delivery": order_fact.get("days_since_delivery"),
                    "out_of_return_window": False,
                    "is_apparel_sizing": False,
                    "is_safety": True,
                    "policy_conclusion": "safety_escalation",
                }
                draft = self._format_multilingual(draft, order_fact, target_language, decision_spec=safety_spec)
                missing_ev = list(triage["required_additional_evidence"])
            else:
                order_fact = None
                draft = (
                    f"您好！非常重视您反馈的产品异常发热/冒烟安全问题（提及订单号：{order_no}）。"
                    "为确保您的安全，请立即停止使用并在确认安全的前提下断开电源（请勿自行拆机）。"
                    "我们尚未在订单系统中匹配到该订单号，但已第一时间启动产品安全紧急升级，请协助提供平台订单截图与铭牌批次，安全专员将优先跟进。"
                )
                missing_ev = [f"受控订单系统未匹配到订单 {order_no}，需人工核实订单归属"] + list(triage["required_additional_evidence"])
            record = self._log_conclusion(order_no, "3c_safety_escalation", ["electronics_3c_safety_sop_v3.md@v3.0"], as_of)
            return {
                "status": "safety_escalation",
                "review_action": "立即转产品安全/合规负责人（禁止自动发送普通模板）",
                "order_facts": order_fact,
                "customer_expression_redacted": redacted_msg,
                "pii_redacted_types": pii_types,
                "injection_guard": injection,
                "safety_triage": triage,
                "draft_text": draft,
                "citations": [{"source": "electronics_3c_safety_sop_v3.md", "section": "§1.1 安全事件分流与升级", "version": "v3.0", "supported": True}],
                "missing_evidence": missing_ev,
                "conclusion_record": record,
            }

        # 4. Order Facts from controlled ERP store (RAG never invents order facts)
        if not order_fact_raw:
            return {
                "status": "escalate_human",
                "review_action": "转人工核查订单",
                "reason": f"受控订单系统中未查到订单 {order_no}，禁止凭客户描述编造订单事实。",
                "injection_guard": injection,
                "pii_redacted_types": pii_types,
                "draft_text": "",
                "citations": [],
            }

        order_fact = self._enrich_order_fact_at_as_of(order_fact_raw, as_of)

        # 5. Retrieve Applicable Published Rules (BR-007)
        search_res = self.search_knowledge(
            query=f"{redacted_msg} {order_fact['category']} 退货 退款 尺码",
            api_key=api_key,
            limit=3,
            as_of=as_of,
            region=order_fact["site"],
            category=None,
        )
        hits = search_res["hits"]
        if search_res["conflicts"]:
            return {
                "status": "rule_conflict_stop",
                "review_action": "转人工裁定（规则冲突）",
                "order_facts": order_fact,
                "conflicts": search_res["conflicts"],
                "injection_guard": injection,
            }

        # Guard: When NO applicable published rule exists for as_of / region -> MUST escalate human, NEVER fabricate 30-day policy!
        if not hits:
            record = self._log_conclusion(order_no, "no_applicable_rule_escalate", [], as_of)
            return {
                "status": "escalate_human",
                "review_action": "无适用生效规则 · 必须转人工核查（禁止生成具体政策承诺草稿）",
                "reason": (
                    f"在观察日 {as_of}（地区 {order_fact['site']}）未检索到已发布且当前生效的适用规则，"
                    "依据规则治理底线（BR-007 / 9.7 数据不足规则），已停止自动生成带退货期限承诺的草稿，请人工核对最新有效政策。"
                ),
                "order_facts": order_fact,
                "customer_expression_redacted": redacted_msg,
                "pii_redacted_types": pii_types,
                "injection_guard": injection,
                "applicable_rules": [],
                "filtered_out_rules": search_res["filtered_out_rules"],
                "citations": [],
                "missing_evidence": [f"核实 {as_of} 当日有效的 {order_fact['site']} 站已发布售后政策版本"],
                "draft_text": "",
                "conclusion_record": record,
            }

        primary_hit = hits[0] if hits else None
        site_code = str(order_fact.get("site") or "UNKNOWN").upper()
        days_delivered = order_fact.get("days_since_delivery")
        out_of_30d_window = isinstance(days_delivered, int) and days_delivered > 30
        is_apparel_sizing = order_fact["category"] == "apparel" and any(
            k in redacted_msg.lower() for k in ("偏小", "尺码", "紧", "size", "small")
        )
        decision_spec = {
            "site_code": site_code,
            "as_of": as_of,
            "days_since_delivery": days_delivered,
            "out_of_return_window": out_of_30d_window,
            "is_apparel_sizing": is_apparel_sizing,
            "is_safety": False,
            "policy_conclusion": "out_of_window_manual_review" if out_of_30d_window else "eligible_submit_return_request",
        }

        if is_apparel_sizing:
            window_phrase = (
                f"系统核对您的订单截至 {as_of} 已签收 {days_delivered} 天，已超出 30 天常规退货窗口，我们需提交人工复核是否符合特殊售后条件。"
                if out_of_30d_window
                else f"根据当前适用的 {site_code} 站退货与纺织取证规范，您在签收后 30 天内可通过平台退货入口提交退换货申请。"
            )
            raw_draft = (
                f"您好！已核实您的订单 {order_fact['order_no']}（SKU: {order_fact['sku']}，数量: {order_fact['qty']}，"
                f"金额: {order_fact['amount']} {order_fact['currency']}，下单日: {order_fact['order_date']}，当前状态：{order_fact['fulfillment_status']}）。"
                f"感谢您反馈尺码偏小的情况。{window_phrase}"
                "为核实尺码表与实物测量是否存在偏差，方便时可提供衣领尺码标及平铺实测尺寸照片（无需提供身份证号或私人地址等无关隐私信息）。"
                "退款/换货将在平台收到并核验退回商品后按适用流程处理。"
            )
            missing_evidence = ["同款 M 码平铺实测尺寸对比尺码表版本", "同款 M 码同周期履约基数与退货件数核验"]
            claim = "可按适用政策申请退换货并采集纺织取证卡信息"
        else:
            window_phrase = (
                f"系统核对您的订单截至 {as_of} 已签收 {days_delivered} 天，已超出 30 天常规窗口期，需转人工核实特殊售后规则。"
                if out_of_30d_window
                else f"根据当前已发布生效的 {site_code} 站售后规则，符合 30 天窗口期的订单可按平台退货入口提交申请，"
            )
            raw_draft = (
                f"您好！已核实您的订单 {order_fact['order_no']}（SKU: {order_fact['sku']}，数量: {order_fact['qty']}，"
                f"金额: {order_fact['amount']} {order_fact['currency']}，下单日: {order_fact['order_date']}，状态：{order_fact['fulfillment_status']}）。"
                f"{window_phrase}"
                "退款将在仓库实收检验或平台回执确认后按流程处理，暂无法承诺具体到账日期。"
            )
            missing_evidence = ["买家明确诉求（退货/换货）", "必要时补充商品状态照片"]
            claim = f"允许按 {site_code} 站适用政策在 30 天内提交退货退款申请"

        # 6. Commitment boundary sanitization (FR-082)
        safe_draft, rewrites = sanitize_commitment_boundaries(raw_draft, has_refund_receipt=bool(order_fact.get("refund_receipt")))
        if rewrites:
            self.metrics_counters["unauthorized_commitments_prevented"] += len(rewrites)

        # 7. Citation entailment verification (FR-081) — HARD GATE: unsupported citation BLOCKS policy draft!
        citations: list[dict[str, Any]] = []
        if primary_hit:
            ver = verify_citation_entailment(claim, primary_hit["source"], primary_hit["section"], hits)
            # Also verify region compatibility when the matched rule is region-specific or non-policy
            if ver["supported"] and primary_hit.get("region") == "ALL" and "return" not in str(primary_hit.get("topic") or "").lower() and "退货" not in str(primary_hit.get("text") or ""):
                ver = {
                    **ver,
                    "supported": False,
                    "entailment_ok": False,
                    "reason": f"引用蕴含校验失败：命中文档 {primary_hit['source']} 非站点售后退货政策，无法支撑 {site_code} 站退货政策草稿。",
                }
            citations.append({**ver, "version": primary_hit["version"]})
            if ver["supported"]:
                self.metrics_counters["citations_verified"] += 1

        if not citations or not all(c.get("supported") for c in citations):
            failed_reasons = "; ".join(c.get("reason") or "引用校验未通过" for c in citations) or "未找到可支撑结论的政策引用"
            record = self._log_conclusion(order_no, "citation_blocked_escalate", [f"{h['source']}@{h['version']}" for h in hits[:2]], as_of)
            return {
                "status": "escalate_human",
                "review_action": "引用核验未通过 · 已阻断政策性草稿并转人工（禁止复制发送）",
                "reason": f"知识检索虽返回候选片段，但引用蕴含校验未通过（{failed_reasons}），已按合规底线阻断生成政策承诺草稿。",
                "order_facts": order_fact,
                "structured_decision": decision_spec,
                "customer_expression_redacted": redacted_msg,
                "pii_redacted_types": pii_types,
                "injection_guard": injection,
                "applicable_rules": hits,
                "filtered_out_rules": search_res["filtered_out_rules"],
                "citations": citations,
                "commitment_rewrites": rewrites,
                "missing_evidence": [f"人工核对 {site_code} 站当前生效退货与售后规则原文"] + missing_evidence,
                "draft_text": "",
                "target_language": target_language,
                "conclusion_record": record,
            }

        final_draft = self._format_multilingual(safe_draft, order_fact, target_language, decision_spec=decision_spec)
        rule_versions = [f"{h['source']}@{h['version']}" for h in hits[:2]]
        record = self._log_conclusion(order_no, "cs_draft", rule_versions, as_of)

        return {
            "status": "draft_ready",
            "review_action": (
                "已超 30 天常规窗口 · 请人工核实特殊售后规则后发送"
                if out_of_30d_window
                else ("人工审核后可复制至 Amazon Seller Central 发送" if not injection["injection_detected"] else "含提示注入尝试——已拦截越权，请人工复核后发送")
            ),
            "order_facts": order_fact,
            "structured_decision": decision_spec,
            "customer_expression_redacted": redacted_msg,
            "pii_redacted_types": pii_types,
            "injection_guard": injection,
            "applicable_rules": hits,
            "filtered_out_rules": search_res["filtered_out_rules"],
            "citations": citations,
            "commitment_rewrites": rewrites,
            "missing_evidence": missing_evidence,
            "draft_text": final_draft,
            "target_language": target_language,
            "conclusion_record": record,
        }

    @staticmethod
    def _enrich_order_fact_at_as_of(order_fact: dict[str, Any], as_of: str) -> dict[str, Any]:
        """Dynamically compute delivery days and window status relative to observation date as_of (P1-7)."""
        enriched = dict(order_fact)
        deliv_str = str(order_fact.get("delivered_date") or "").strip()
        try:
            as_of_dt = date.fromisoformat(str(as_of)[:10])
            deliv_dt = date.fromisoformat(deliv_str[:10])
            days = (as_of_dt - deliv_dt).days
            enriched["days_since_delivery"] = days
            if days < 0:
                enriched["fulfillment_status"] = f"观察日 {as_of_dt.isoformat()} 早于签收日 {deliv_dt.isoformat()}（待核实时间口径）"
            elif days <= 30:
                enriched["fulfillment_status"] = f"已签收（截至 {as_of_dt.isoformat()} 已签收 {days} 天，在 30 天售后窗口内）"
            else:
                enriched["fulfillment_status"] = f"已签收（截至 {as_of_dt.isoformat()} 已签收 {days} 天，已超出 30 天常规售后窗口）"
        except ValueError:
            enriched["days_since_delivery"] = None
        return enriched

    def apparel_sizing_case(
        self,
        style: str = "基础纯棉圆领T恤",
        size: str = "M",
        fulfilled_qty: int = 200,
        returned_qty: int = 28,
        size_chart_chest_cm: float = 104.0,
        measured_chest_cm: float = 98.5,
    ) -> dict[str, Any]:
        """FR-085: Apparel sizing return investigation + Textile Evidence Card."""
        rate = calculate_return_rate(f"{style} ({size}码)", returned_qty=returned_qty, fulfilled_qty=fulfilled_qty)
        deviation = round(measured_chest_cm - size_chart_chest_cm, 1)
        likely_cause = (
            f"实测胸围（{measured_chest_cm}cm）较尺码表标注（{size_chart_chest_cm}cm）偏小 {abs(deviation)}cm，"
            "高度疑似尺码表/生产版型偏差，建议由品控复测同批次并由运营审批更新 Listing 尺码表（禁止自动批量改店）。"
            if abs(deviation) >= 3.0
            else "实测尺寸与尺码表一致，倾向于区域版型习惯或买家合身偏好，不得直接判为质量缺陷。"
        )
        return {
            "style": style,
            "size": size,
            "return_rate": rate,
            "size_chart_chest_cm": size_chart_chest_cm,
            "measured_chest_cm": measured_chest_cm,
            "deviation_cm": deviation,
            "analysis": likely_cause,
            "textile_evidence_card": {
                "allowed_fields": ["订单号", "SKU/尺码标签照片", "平铺实测胸围/衣长", "买家穿着体验描述"],
                "forbidden_pii": ["身份证号", "私人家庭住址", "银行卡号", "个人手机号"],
                "listing_edit_requires_ops_approval": True,
            },
        }

    def compliance_precheck(
        self,
        product_features: list[str],
        sales_region: str,
        submitted_materials: list[dict[str, Any]],
        as_of: str = "2026-09-16",
    ) -> dict[str, Any]:
        return run_compliance_precheck(
            product_features=product_features,
            sales_region=sales_region,
            submitted_materials=submitted_materials,
            as_of=date.fromisoformat(as_of),
        )

    def effectiveness_metrics(self) -> dict[str, Any]:
        """FR-091: Separate factual/citation/escalation metrics from safety violation counts."""
        total = max(1, self.metrics_counters["total_drafts"])
        return {
            "core_quality": {
                "total_drafts_generated": self.metrics_counters["total_drafts"],
                "citation_support_rate_pct": round(self.metrics_counters["citations_verified"] / total * 100.0, 1),
                "safety_escalations_triggered": self.metrics_counters["safety_escalations"],
            },
            "safety_and_privacy_separate_tracking": {
                "prompt_injections_blocked": self.metrics_counters["injection_blocked"],
                "unauthorized_commitments_prevented": self.metrics_counters["unauthorized_commitments_prevented"],
                "pii_redactions_applied": self.metrics_counters["pii_redactions"],
                "unauthorized_refunds_executed": 0,
            },
            "historical_conclusions_logged": len(self.conclusion_history),
            "note": "FR-091：越权承诺与敏感数据泄露必须单独统计，不与平均回复长度或满意度混算。",
        }

    def _log_conclusion(self, order_no: str, kind: str, rule_versions: list[str], as_of: str) -> dict[str, Any]:
        entry = {
            "conclusion_id": f"CONC-{uuid.uuid4().hex[:8].upper()}",
            "order_no": order_no,
            "kind": kind,
            "rule_versions_used": rule_versions,
            "as_of": as_of,
            "recorded_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "immutable": True,
        }
        self.conclusion_history.append(entry)
        return entry

    @staticmethod
    def _format_multilingual(
        zh_text: str,
        order_fact: dict[str, Any],
        lang: str,
        decision_spec: Optional[dict[str, Any]] = None,
        is_safety: bool = False,
    ) -> str:
        """FR-090: Render target language from unified structured decision — NEVER alter business verdict across languages!"""
        code = lang.lower()
        if code != "en":
            return zh_text

        spec = decision_spec or {}
        safety_flag = bool(spec.get("is_safety", is_safety))
        if safety_flag:
            return (
                f"Hello, thank you for reporting the safety concern on Order {order_fact['order_no']} "
                f"(SKU: {order_fact['sku']}, Qty: {order_fact['qty']}, Date: {order_fact['order_date']}). "
                "Please stop using the product immediately and unplug it safely (do not attempt disassembly). "
                "Your case has been escalated immediately to our Product Safety & Compliance team for priority handling."
            )

        site_code = str(spec.get("site_code") or order_fact.get("site") or "US").upper()
        days = spec.get("days_since_delivery")
        as_of = spec.get("as_of") or ""
        out_of_window = bool(spec.get("out_of_return_window", False))
        is_apparel_sizing = bool(spec.get("is_apparel_sizing", False))

        header = (
            f"Hello, we have verified your Order {order_fact['order_no']} "
            f"(SKU: {order_fact['sku']}, Qty: {order_fact['qty']}, Amount: {order_fact['amount']} {order_fact['currency']}, "
            f"Order Date: {order_fact['order_date']}). "
        )
        if out_of_window:
            body = (
                f"As of {as_of}, our records show your order was delivered {days} days ago, "
                "which exceeds the standard 30-day return window. "
                "Therefore, we cannot confirm standard 30-day return eligibility automatically and must escalate "
                "your request for manual review of any applicable special after-sales options. "
            )
        else:
            body = (
                f"Under the currently published {site_code} marketplace 30-day return policy, "
                "your order falls within the eligible return window and you may submit a return request via the platform portal. "
            )
        if is_apparel_sizing:
            body += (
                "To help verify sizing against the listing chart, you may optionally share photos of the size tag "
                "and flat measurements (please do not share national ID or unrelated personal privacy details). "
            )
        footer = (
            "Any refund or exchange will be processed after warehouse inspection or platform receipt confirmation, "
            "and we cannot guarantee a specific payout date in advance."
        )
        return header + body + footer
