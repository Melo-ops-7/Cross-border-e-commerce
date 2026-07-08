# 开源项目适用性评估与 Python 重构方案

本文档对需求资料中列出的 4 个开源项目逐一进行技术栈、业务匹配度与架构价值评估，明确说明**哪些适合直接参考、哪些不适合直接套用**，以及本项目如何**吸收各项目优点并统一重构为 Python DDD 多智能体 ERP 平台**。

---

## 1. 评估总览表

| 序号 | 开源项目 | 对应平台模块 | 原语言与技术栈 | 是否适合直接套用 | 决策与 Python 重构方式 |
|---|---|---|---|---|---|
| 1 | [lien0219/trademind-ai](https://github.com/lien0219/trademind-ai) | 模块一：选品调研 Agent | **Go** + React/TS + PostgreSQL + Redis | **不适合直接套用** | 后端为 Go，偏重商品采集/刊登草稿而非「11意图路由+9步串行选品+五维加权评分」。**吸收其 Provider 解耦、并发/缓存降级与严格模块边界规范**，用 Python 重构，并无缝整合用户提供的 `AmazonSearchCrawler` 与 `GoogleTrendsProvider`。 |
| 2 | [Inikoo-Ltd/aiku](https://github.com/Inikoo-Ltd/aiku) | 模块二：供应链计划 Agent<br>模块三：利润与对账 Agent | **PHP (Laravel/Octane)** + Inertia.js + Typesense | **不适合直接套用** | 为 PHP 单体 ERP，缺少企业级 Agent 控制面（三级自治矩阵/审批状态机/检查点恢复）、确定性 FBA 补货公式与财务利润桥防线。**吸收其 Action/Service 网关模式、库存历史快照分离与严格多币种隔离思想**，用 Python DDD 四层架构重构。 |
| 3 | [Joao-M-Silva/AmazonFBA/dashboard](https://github.com/Joao-M-Silva/AmazonFBA/tree/main/dashboard) | 模块四：广告与经营 Agent | **Python** + Pandas + Streamlit | **部分适合（可取核心分析层强化改写）** | **本身已是 Python**，具备清晰的 PPC Optimizer / Performance Analysis (ACOS/TACOS) / Keywords Repository / Accounting 四层 Pandas 分析架构；但缺少 SRS 要求的归因窗口隔离、加权 vs 行均值纠偏、零分母 `null`、库存-广告联合决策卡、单变量实验与 L2 审批阻断。**保留其分层分析范式并以 Python 确定性引擎重构升级**。 |
| 4 | [openlinker-project/openlinker](https://github.com/openlinker-project/openlinker) | 模块五：客服、退货与合规知识 Agent | **TypeScript (NestJS)** + Next.js + PostgreSQL + Redis | **不适合直接套用（RMA 领域模型极佳）** | 为 TS/NestJS 多渠道 OMS，无 RAG 知识治理、引用支持性核验、提示注入防护与 3C 安全升级能力。**但其 `ReturnRecord`/`ReturnLine` 模型、`resolved_order_line_id` 行级归因、独立生命周期时间戳与退款/回库分离设计非常出色**，已完整用 Python 重构，并叠加企业级合规与客服工作台。 |

---

## 2. 逐项深度拆解与重构落地映射

### 2.1 `lien0219/trademind-ai` → 模块一：选品调研 Agent (`contexts/product_research`)

- **为什么不能直接套用**：
  1. 技术栈异构：主后端为 Go 语言且强依赖 PostgreSQL + Redis；
  2. 业务重心不同：`trademind-ai` 强项是「多平台商品采集 → AI 文案/图片草稿 → 刊登前校验 → 订单库存同步」，而本平台 SRS（FR-001~FR-018）要求「11 种自然语言意图识别 → 9 步串行调研 Pipeline → 趋势下行/利润率<25% 自动提前终止 → 五维加权评分 → 带来源/证据/置信度/时间戳的 Markdown 调研报告」。
- **吸收的架构优点及 Python 落地位置**：
  - **统一 Provider / Tool 抽象**：落地在 `contexts/product_research/domain/base.py`（`BaseResearchTool`）与 `infrastructure/providers.py`；
  - **结构化降级与缓存防护**：落地在 `infrastructure/cache.py`（6 小时 TTL 内存缓存 + 命中计数）与 `infrastructure/crawlers.py`（完整封装用户提供的 `AmazonSearchCrawler` 和 `GoogleTrendsProvider`，外部不可用或遇到 403/429/验证码时绝不绕过，优雅降级并标注 `Low` 置信度）；
  - **严格模块边界与写操作门禁理念**：上升为全平台统一的 DDD 限界上下文与 `control_plane`。

### 2.2 `Inikoo-Ltd/aiku` → 模块二（供应链计划）& 模块三（利润与对账）

- **为什么不能直接套用**：
  1. 语言为 PHP/Laravel + Octane，与统一 Python 多智能体栈冲突；
  2. 缺少 SRS 明确要求的确定性补货内核（含 8 类金样停止条件）、供应商合规硬过滤与 40/30/20/10 评分、Control Plane（`RiskAssessor` / 三级自治矩阵 / `ApprovalStateMachine` / `ActionLedger` / 策略多版本复算）、以及利润桥 + 历史汇率强校验 + 对账行膨胀检测。
- **吸收的架构优点及 Python 落地位置**：
  - **Action / Service Gateway 分层**：对应 `contexts/supply_chain/application/` 与 `contexts/profit_reconciliation/application/`，业务逻辑完全与 HTTP/UI 解耦；
  - **库存实时快照与历史账本分离**（源自 Aiku 的 `org_stock_histories` 与月末快照思路）：落地在 `contexts/supply_chain/domain/models.py`（区分 `on_hand`、`fba`、`reserved`、`unavailable`）与 `contexts/profit_reconciliation/domain/restatement.py`（月末回刷保留 `business_date`、`as_of_date` 与 `caliber_version`，不静默覆盖历史结论）；
  - **严格多币种隔离与三单对账思想**：落地在 `shared/money.py`（分币整数 + `Decimal` 定点数）与 `contexts/profit_reconciliation/domain/reconciliation.py`（以 `订单号 + 交易类型 + 币种 + 周期` 匹配并检测行膨胀）。

### 2.3 `Joao-M-Silva/AmazonFBA/dashboard` → 模块四：广告与经营 Agent (`contexts/ads_operations`)

- **为什么「部分适合 + 强化改写」**：
  - 它是 4 个项目中**唯一原生使用 Python + Pandas + Streamlit** 的项目，其将「Search Term 报告 / Campaign 报告 / 关键词追踪 / 利润核算」抽象为 DataFrame 管道的四层设计非常契合跨境亚马逊广告业务；
  - 但原项目属于面向单卖家的个人分析脚本，未覆盖企业级 SRS（FR-057~FR-072）的防误导底线（例如 7 天/14 天归因隔离、USD/CNY 币种隔离、加权 ACOS 14.71% vs 错误行均值 31.25%、零分母返回 `null`、库存-广告联合决策卡、铺货/精品/品牌差异化框架、单变量实验单、L2 审批阻断）。
- **吸收的架构优点及 Python 落地位置**：
  - 保留其「投放维度事实（keywords / search-terms / placement）→ 漏斗聚合 → 经营利润约束（Breakeven/TACOS）→ 优化建议」四层数据流，用纯 Python 确定性领域服务实现于 `contexts/ads_operations/domain/`，同时支持直接消费领星 ERP `/api/v1/ad-traffic` 与 `/api/v1/ad-report` 格式。

### 2.4 `openlinker-project/openlinker` → 模块五：客服、退货与合规知识 Agent (`contexts/service_compliance`)

- **为什么不能直接套用，但 RMA 模型极具借鉴价值**：
  - 原项目为 TypeScript/NestJS Monorepo，定位是自托管多店铺 OMS；不包含企业知识库 RAG 检索、`BR-007` 规则发布/有效期治理、引用蕴含核验、提示注入防御、服装尺码取证或 3C 安全升级分流；
  - **但其 Wave 1c RMA 模块设计堪称工业级范本**：
    1. `ReturnRecord` + `ReturnLine`（含 `resolved_order_line_id` 精确关联原订单明细行）；
    2. **保留平台原始状态 `raw_status` / `raw_payload`**，避免过早丢失渠道语义；
    3. **用独立时间戳而非僵硬单轨状态记录 RMA 关键节点**，并将**仓库收货/检验/处置（可售回库 vs 报废）**与**财务退款动作**彻底解耦！
- **Python 重构落地位置**：
  - `contexts/service_compliance/domain/rma.py`：完整实现 Python 版 `ReturnRecord`、`ReturnLine`、`RMALifecycleTimestamps`、售后四数字分离与 `RET-001/002/003` 退货率及低样本保护；
  - `contexts/service_compliance/domain/knowledge.py` & `service.py`：叠加双路混合检索（精确字段标识符 + 语义召回）、`BR-007` 适用性校验、引用蕴含核验、提示注入防线、3C 安全升级与合规预审。

---

## 3. 统一重构后的工程优势

1. **单一 Python 技术栈**：彻底消除 Go / PHP / TypeScript / Python 四语言混杂带来的运维与联调壁垒；
2. **统一企业级 Control Plane（控制面）**：所有 5 个 Agent 的写操作（PO 写入 ERP、广告 L2 调参、批量退款/改 Listing 等）统一收口到 `control_plane`，践行**「模型只解释、不演算；机器管流程、人拍板；遇阻即停、绝不越权」**；
3. **双数据源双模运行**：开箱即用支持**全部 SRS 金样回归数据**，同时内置领星模拟 ERP（`https://47.107.76.124/lingxing-erp`）26 个接口的只读适配器；
4. **现代浅色调全栈前端**：FastAPI + 轻量无外链浅色调 SPA 控制塔，支持实时可视化交互与一键运行所有验收场景。
