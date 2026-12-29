<div align="center">
  <img src="https://capsule-render.vercel.app/api?type=waving&color=0:0F172A,35:1D4ED8,70:7C3AED,100:EC4899&height=230&section=header&text=Cross-Border%20AI%20ERP&fontSize=48&fontColor=ffffff&animation=twinkling&fontAlignY=38&desc=%E8%B7%A8%E5%A2%83%E7%94%B5%E5%95%86%E5%85%A8%E9%93%BE%E8%B7%AF%E5%A4%9A%E6%99%BA%E8%83%BD%E4%BD%93%20ERP%20%E5%B9%B3%E5%8F%B0%20%C2%B7%20Control%20Plane%20%2B%205%20DDD%20Agents&descAlignY=61&descSize=17" width="100%" alt="Cross-Border AI ERP Banner" />

  <a href="https://github.com/Melo-ops-7/Cross-border-e-commerce">
    <img src="https://readme-typing-svg.demolab.com?font=Fira+Code&weight=600&size=19&duration=3000&pause=1100&color=38BDF8&center=true&vCenter=true&width=860&lines=%E6%A8%A1%E5%9E%8B%E5%8F%AA%E8%A7%A3%E9%87%8A%E4%B8%8D%E6%BC%94%E7%AE%97+%C2%B7+%E6%9C%BA%E5%99%A8%E7%AE%A1%E6%B5%81%E7%A8%8B%E4%BA%BA%E6%8B%8D%E6%9D%BF+%C2%B7+%E9%81%87%E9%98%BB%E5%8D%B3%E5%81%9C%E7%BB%9D%E4%B8%8D%E8%B6%8A%E6%9D%83;%E4%BA%94%E5%A4%A7+DDD+%E4%B8%9A%E5%8A%A1+Agent+%C2%B7+%E7%BB%9F%E4%B8%80%E6%8E%A7%E5%88%B6%E9%9D%A2+Control+Plane+%C2%B7+RBAC+%E6%9D%83%E9%99%90%E9%9A%94%E7%A6%BB;79+%E4%B8%AA+FastAPI+%E4%B8%9A%E5%8A%A1%E6%8E%A5%E5%8F%A3+%C2%B7+%E9%A2%86%E6%98%9F%E5%BC%8F+ERP+26+%E6%8E%A5%E5%8F%A3%E9%80%82%E9%85%8D%E5%99%A8;13+%E5%A5%97%E6%B5%8B%E8%AF%95+%2F+75+%E4%B8%AA%E8%87%AA%E5%8A%A8%E5%8C%96%E7%94%A8%E4%BE%8B+%C2%B7+%E8%A6%86%E7%9B%96+ACC-001~ACC-046+%E9%AA%8C%E6%94%B6" alt="Typing SVG" />
  </a>

  <p>
    <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python" />
    <img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI" />
    <img src="https://img.shields.io/badge/Architecture-DDD%20%2B%20Control%20Plane-7C3AED?style=for-the-badge" alt="DDD" />
    <img src="https://img.shields.io/badge/Agents-5%20Domain%20Contexts-EC4899?style=for-the-badge" alt="5 Agents" />
    <img src="https://img.shields.io/badge/REST%20API-79%20Endpoints-0EA5E9?style=for-the-badge" alt="79 APIs" />
    <img src="https://img.shields.io/badge/LingXing%20ERP-26%20Live%20Adapters-F97316?style=for-the-badge" alt="26 ERP Endpoints" />
    <img src="https://img.shields.io/badge/Tests-13%20Suites%20%7C%2075%20Cases-10B981?style=for-the-badge&logo=pytest&logoColor=white" alt="75 Tests" />
    <img src="https://img.shields.io/badge/UI-Web%20Console%20%2B%20Streamlit%20%2B%20CLI-6366F1?style=for-the-badge" alt="Multi-UI" />
  </p>

  <p>
    <a href="#界面实拍预览">界面预览</a> ·
    <a href="#核心设计铁律">设计铁律</a> ·
    <a href="#全景架构与控制面治理">系统架构</a> ·
    <a href="#五大业务-agent-与开源重构谱系">五大智能体</a> ·
    <a href="#项目目录结构">目录结构</a> ·
    <a href="#快速启动">快速启动</a> ·
    <a href="#api-路由速查">API 速查</a>
  </p>
</div>

---

> [!IMPORTANT]
> **核心工程铁律：模型只解释、不演算；机器管流程、人拍板；遇阻即停、绝不越权。**
>
> 本平台基于《跨境电商 Agent 平台需求规格说明书 V1.2》完整构建，在深度评估并重构 4 个代表性开源项目（`trademind-ai`、`aiku`、`AmazonFBA`、`openlinker`）的基础上，采用 **全量 Python DDD 四层架构 + 统一控制面（Control Plane）+ RBAC 权限与审计账本 + 领星 ERP 26 接口实连适配器**，打造覆盖「选品 → 供应链 → 利润对账 → 广告经营 → 客服退货合规」的企业级跨境电商多智能体 ERP 平台。

---

## 界面实拍预览

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/01-overview.png" alt="经营总览控制塔" width="100%" /><br />
      <strong>01 · 经营总览控制塔 &amp; RBAC 角色态</strong>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/03-supply-chain.png" alt="供应链计划与补货测算" width="100%" /><br />
      <strong>02 · 供应链计划（确定性补货测算 &amp; 审批控制面）</strong>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/05-ads.png" alt="广告与经营下钻" width="100%" /><br />
      <strong>03 · 广告与经营（漏斗指标 · 下钻分析 · 商标风险预警）</strong>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/06-service.png" alt="客服与合规工作台" width="100%" /><br />
      <strong>04 · 客服与合规工作台（人工辅助 · RMA · 3C 安全升级）</strong>
    </td>
  </tr>
</table>

<details>
<summary><strong>点击查看更多业务工作台实拍（选品调研 · 利润与对账）</strong></summary>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/02-research.png" alt="选品调研工作台" width="100%" /><br />
      <strong>选品调研 Agent（9 步串行 Pipeline &amp; FBA 利润测算）</strong>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/04-profit.png" alt="利润与对账工作台" width="100%" /><br />
      <strong>利润与对账（定点数利润桥 · 结算应收 · 发票对账）</strong>
    </td>
  </tr>
</table>

</details>

---

## 核心设计铁律

| 铁律 | 工程落地方案 |
| :--- | :--- |
| **零浮点财务误差** | 全平台金额统一采用**分币整数（`int` cents）+ 定点数（`Decimal`）**演算，严禁浮点数直接记账；多 SKU 利润率与广告 ACOS 强制加权聚合，彻底规避行均值陷阱。 |
| **写操作强治理网关** | 所有高风险动作必须经 `ControlPlane.route(ActionIntent)` 分级裁决：按金额区间（`<1万` / `1万-50万` / `>50万`）与三级自治矩阵审批，**付款动作永远 `deny`**，审批状态机严格禁止跳步。 |
| **缺失即停·拒绝幻觉** | 缺失销量、历史汇率（`fx_source`/`fx_date`）、费率版本、归因窗口（7d/14d）、币种（USD/CNY）或规则生效状态时，系统一律停止/阻断/标注未知，绝不静默补 0 或编造因果。 |
| **离线金样 & 实时 ERP 双模** | 默认零密钥运行全套确定性金样模式（`TEE-RD-S @ 2026-03-31` 等可勾稽基准），配置 `ERP_LIVE_ENABLED=true` / `SEARCHAPI_API_KEY` 后无缝切入领星 26 接口与真实 Amazon/Google Trends 数据源。 |

---

## 全景架构与控制面治理

### 1. 五大业务上下文 × 统一控制面拓扑

```mermaid
flowchart TB
    subgraph UI["多端交互入口"]
        WEB["浅色调现代 Web 控制台<br/>frontend/ (总览/选品/供应链/利润/广告/客服/设置)"]
        ST["Streamlit 多 Tab 演示台<br/>streamlit_app.py"]
        CLI["双上下文 CLI<br/>选品调研 & 供应链闭环"]
    end

    subgraph API["FastAPI 统一网关 (src/ecom_agent/api/app.py · 79 Routes)"]
        AUTH["Auth & RBAC 守卫<br/>planner / buyer / viewer · 服务端 API Key 鉴权"]
    end

    subgraph CP["统一控制面 (control_plane/)"]
        RISK["Risk Engine<br/>金额分级 & 风险评估"]
        APPR["Approval State Machine<br/>三级自治矩阵 · 付款永 deny · 禁跳步"]
        POL["Policy Registry<br/>策略多版本注册 / 回滚 / 复算"]
        LEDGER["Action Ledger<br/>全量动作账本 & 审计看板"]
    end

    subgraph CTX["五大 DDD 限界上下文 (src/ecom_agent/contexts/)"]
        PR["选品调研 Agent<br/>product_research<br/>11 意图 · 9 步 Pipeline · 五维评分"]
        SC["供应链计划 Agent<br/>supply_chain<br/>8 金样停止条件 · 补货/采购/到货 · Checkpoint"]
        PF["利润与对账 Agent<br/>profit_reconciliation<br/>分币利润桥 · 汇率校验 · 差异归因"]
        AD["广告与经营 Agent<br/>ads_operations<br/>漏斗/下钻 · 库存联动 · 严格 L2 建议单"]
        SV["客服退货与合规 Agent<br/>service_compliance<br/>RMA 生命周期 · 混合检索 · 3C 安全升级"]
    end

    subgraph INFRA["共享内核与实时适配器 (shared/)"]
        ERP["领星式 ERP 客户端<br/>26 接口适配器 + 5 域 Live Adapters"]
        LLM["LLM Explainer<br/>DeepSeek / OpenAI / Anthropic（只解释不演算）"]
    end

    WEB --> API
    ST --> API
    CLI --> CTX
    API --> AUTH --> CP
    AUTH --> CTX
    SC <--> CP
    AD -.->|"L2 审批建议单"| CP
    CP --> LEDGER
    CTX --> ERP
    CTX --> LLM

    classDef ui fill:#0284c7,stroke:#38bdf8,color:#ffffff,stroke-width:2px
    classDef gw fill:#4f46e5,stroke:#818cf8,color:#ffffff,stroke-width:2px
    classDef cp fill:#be185d,stroke:#f472b6,color:#ffffff,stroke-width:2px
    classDef ctx fill:#0f766e,stroke:#2dd4bf,color:#ffffff,stroke-width:2px
    classDef inf fill:#b45309,stroke:#fbbf24,color:#ffffff,stroke-width:2px

    class WEB,ST,CLI ui
    class AUTH gw
    class RISK,APPR,POL,LEDGER cp
    class PR,SC,PF,AD,SV ctx
    class ERP,LLM inf
```

### 2. 控制面审批与风控治理流

```mermaid
flowchart LR
    ACT["业务动作意图<br/>ActionIntent"] --> GATE{"付款动作?"}
    GATE -->|"Yes"| DENY["强制 DENY<br/>严禁 Agent 自动付款"]
    GATE -->|"No"| TIER{"金额与风险分级"}
    TIER -->|"< 1 万 CNY"| L1["低风险通道<br/>按策略自治/快速放行"]
    TIER -->|"1 万 ~ 50 万 CNY"| L2["中风险审批<br/>状态机逐级审批（禁跳步）"]
    TIER -->|"> 50 万 CNY"| L3["高风险强复核<br/>多角色会签 + 检查点挂起"]
    L1 --> EXEC["ERP 权威校验 & 幂等执行"]
    L2 --> EXEC
    L3 --> EXEC
    EXEC --> AUDIT["写入不可变动作账本<br/>Audit Dashboard & 策略复算"]

    classDef start fill:#2563eb,stroke:#60a5fa,color:#ffffff,stroke-width:2px
    classDef danger fill:#dc2626,stroke:#f87171,color:#ffffff,stroke-width:2px
    classDef warn fill:#d97706,stroke:#fbbf24,color:#ffffff,stroke-width:2px
    classDef ok fill:#059669,stroke:#34d399,color:#ffffff,stroke-width:2px
    classDef audit fill:#7c3aed,stroke:#a78bfa,color:#ffffff,stroke-width:2px

    class ACT,GATE,TIER start
    class DENY danger
    class L2,L3 warn
    class L1,EXEC ok
    class AUDIT audit
```

---

## 五大业务 Agent 与开源重构谱系

| 限界上下文 | 重构参考源 | 核心确定性内核 & 业务闭环 |
| :--- | :---: | :--- |
| **`product_research`**<br/>选品调研 Agent | `trademind-ai` | 11 种自然语言意图路由（内置 11 道一键模拟问句）、9 步串行调研 Pipeline（趋势下行或毛利率 `<25%` 自动早停）、FBA 利润测算、五维加权评分（`30/15/25/20/10`，A/B/C/D 等级）、6 小时缓存、整合 Amazon 爬虫 & Google Trends（SearchApi / SerpApi）。 |
| **`supply_chain` + `control_plane`**<br/>供应链计划 & 控制面 | `aiku` | 确定性补货内核（8 类金样停止条件 + `TEE-RD-S @ 2026-03-31` 全链路勾稽）、供应商合规硬过滤与四维评分（`40/30/20/10`，质量异常 `100→60`）、检查点断点恢复（Checkpoint Resume）、ERP 幂等建单与到货追踪、只解释不演算的 LLM Explainer。 |
| **`profit_reconciliation`**<br/>利润与对账 Agent | `aiku` | 四类财务口径与扣费范围表、定点数利润桥（`1000-50-100=850`，贡献率 `35.29%`）、历史汇率强校验（`7→6.5` 敏感度测算）、多 SKU 加权利润率（`82.73%`，拒绝算术行均值 `50%`）、防行膨胀结算对账、退款成本回转、月末回刷与无证据因果词清洗。 |
| **`ads_operations`**<br/>广告与经营 Agent | `AmazonFBA` | 全流量漏斗（CTR/CPC/CVR/ACOS/ROAS，零分母严格返回 `null`）、加权聚合 vs 行均值陷阱对照（`14.71%` vs `31.25%`）、7d/14d 归因与 USD/CNY 强隔离、关键词/搜索词/广告位保条件保留下钻、库存-广告联合决策卡、铺货/精品/品牌策略与单变量实验单；**严格 L2 边界**，拒绝自动改价/改预算。 |
| **`service_compliance`**<br/>客服、退货与合规 Agent | `openlinker` | OpenLinker 风格 `ReturnRecord`/`ReturnLine`（独立时间戳、退款与回库解耦）、低样本退货率保护（`RET-001/002/003`）、双路混合检索（精确标识符 `paid_cents` + 语义召回）、`BR-007` 规则发布与冲突检测、Seller Central 人工辅助工作台（引用蕴含核验、承诺改写、Prompt Injection 防护、3C 发热冒烟安全升级禁拆机、隐私脱敏与多语言保真）。 |

---

## 项目目录结构

```text
Cross-border-e-commerce/
├── src/ecom_agent/
│   ├── api/app.py                       # FastAPI 统一入口（79 路由 + Auth/RBAC + 前端静态托管）
│   ├── control_plane/                   # 统一控制面：risk / approval / policy / ledger / service
│   ├── contexts/                        # 五大 DDD 四层限界上下文
│   │   ├── product_research/            #   选品调研（domain + application + crawlers/tools + cli）
│   │   ├── supply_chain/                #   供应链补货采购（replenishment / procurement / orchestrator / cli）
│   │   ├── profit_reconciliation/       #   定点数利润桥 & 结算对账
│   │   ├── ads_operations/              #   广告漏斗、下钻、实验单与 L2 守卫
│   │   └── service_compliance/          #   RMA 领域模型、混合知识库与客服合规工作台
│   └── shared/                          # 共享内核：auth / config / llm / money / erp_client / live_adapters(5 域)
├── frontend/                            # 浅色调现代多视图企业级 Web 控制台（含供应链 6 子工作台 + Chart 可视化）
├── tests/                               # 13 套测试文件 / 75 个自动化用例（含 5 轮 Review 回归与 ACC-001~046）
├── docs/                                # 架构与接口说明 + 4 个开源项目适用性评估报告
├── run_web.py / start_web.ps1 / .bat    # 主平台一键启动入口
├── streamlit_app.py                     # 兼容 Streamlit 多 Tab 演示台
└── pyproject.toml / requirements.txt    # 依赖清单与 pytest 配置
```

---

## 快速启动

### 1. 安装依赖与配置环境

```bash
git clone https://github.com/Melo-ops-7/Cross-border-e-commerce.git
cd Cross-border-e-commerce

python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# 可选：复制环境变量模板（不配置密钥即可直接运行全量确定性金样模式）
cp .env.example .env
```

### 2. 三种运行方式任选

```powershell
# ① 启动主平台：FastAPI 后端 + 现代多视图 Web 前端（推荐）
python run_web.py          # 或双击 start_web.bat / 运行 .\start_web.ps1
# 访问控制台：http://127.0.0.1:8000  |  Swagger 文档：http://127.0.0.1:8000/docs

# ② 启动 Streamlit 多 Tab 交互演示台
streamlit run streamlit_app.py

# ③ 运行命令行交互模式（选品调研 / 供应链 8 金样闭环）
$env:PYTHONPATH = "$PWD\src"
python -X utf8 -m ecom_agent.contexts.product_research.interface.cli
python -X utf8 -m ecom_agent.contexts.supply_chain.interface.cli
```

### 3. 全量自动化验收测试

```bash
# 运行 13 套测试 / 75 个自动化用例（覆盖 ACC-001 ~ ACC-046 与 5 轮审查回归）
pytest -v
```

---

## API 路由速查

<details>
<summary><strong>点击展开核心 REST API 路由矩阵（共 79 个端点，详见 Swagger <code>/docs</code>）</strong></summary>

| 域 | 核心路由前缀 / 端点 | 说明 |
| :--- | :--- | :--- |
| **总览与系统** | `GET /api/health` · `GET /api/overview` | 健康检查、跨模块控制塔概览、4 开源项目重构映射 |
| **统一控制面** | `POST /api/control-plane/route` · `approvals` · `policy-versions` · `audit-dashboard` | 风险分级路由、状态机审批、策略版本管理/回滚、审计账本 |
| **选品调研** | `POST /api/research/chat` · `pipeline` · `profit` · `cache` | 11 意图对话、9 步串行调研、FBA 利润测算与缓存管理 |
| **供应链计划** | `POST /api/supply-chain/replenishment` · `golden-suite` · `procurement` · `execute-po` · `workflow/run` · `workflow/resume` | 确定性补货、8 金样验证、供应商评分、幂等建单与检查点恢复 |
| **利润与对账** | `POST /api/profit/bridge` · `multi-sku` · `reconcile` · `sensitivity` · `restatement` · `guard-explanation` | 定点数利润桥、加权汇总、防膨胀对账、汇率敏感度与因果清洗 |
| **广告与经营** | `POST /api/ads/funnel` · `drilldown` · `joint-decision` · `experiment` · `action-guard` | 流量漏斗、多维下钻、库存-广告联合决策、实验单与 L2 防越权 |
| **客服与合规** | `POST /api/service/draft` · `rma/return-rate` · `3c-triage` · `apparel-case` · `compliance-precheck` · `/data-lab/knowledge/*` | 客服草稿核验、RMA 根因退货率、3C/服装专线、混合检索与权限隔离 |
| **领星 ERP 实连** | `GET /api/erp/endpoints` · `POST /api/erp/probe` | 领星模拟 ERP 26 接口清单与在线连通探测 |

</details>

---

## 环境变量与模式切换

完整模板见 [`.env.example`](.env.example)：

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `LLM_PROVIDER` / `OPENAI_API_KEY` | `openai_compatible` | LLM 只读解释引擎（支持 DeepSeek / 硅基流动 / OpenAI 兼容 / Anthropic） |
| `LIVE_CRAWL_ENABLED` | `false` | 开启后通过 `SEARCHAPI_API_KEY`（首选）或 `SERPAPI_API_KEY` 拉取实时 Amazon 与 Google Trends |
| `ERP_LIVE_ENABLED` | `false` | 默认离线金样模式；开启后按 `ERP_BASE_URL` 执行安全只读 ERP 26 接口同步 |
| `DATA_LAB_*_KEY` | 内置演示 Key | 服务端角色鉴权凭证（`STUDENT` / `CS` / `TEACHER`），严禁客户端 JSON 提权 |

---

## 延伸文档

- [系统架构与领星式 ERP 26 接口说明](docs/ARCHITECTURE_AND_API.md)
- [4 个开源项目适用性评估与 Python DDD 重构方案](docs/OPEN_SOURCE_EVALUATION.md)

<div align="center">
  <img src="https://capsule-render.vercel.app/api?type=waving&color=0:EC4899,35:7C3AED,70:1D4ED8,100:0F172A&height=110&section=footer" width="100%" alt="Footer Wave" />
</div>
