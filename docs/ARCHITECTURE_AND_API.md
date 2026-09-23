# 系统架构与接口说明

## 1. DDD 四层架构（五模块统一规范）

每个业务限界上下文均遵循依赖倒置原则：

- **`domain/`（领域层）**：纯 Python 确定性业务模型、计算公式、校验规则与状态机（零外部框架依赖，100% 可复算、可单元测试）；
- **`application/`（应用层）**：编排用例、工作流（检查点/恢复）、控制面路由与 LLM 只读解释；
- **`infrastructure/`（基础设施层）**：金样内存仓储、领星 ERP HTTP 适配器、爬虫、缓存、知识检索索引；
- **`interface/`（接口层）**：FastAPI REST API、浅色调 Web 前端、CLI 与 Streamlit 演示入口。

## 2. 核心设计铁律

> **模型只解释、不演算；机器管流程、人拍板；遇阻即停、绝不越权。**

1. 金额统一使用分币整数（`int` cents）与定点数（`Decimal`），严禁浮点直接记账；
2. 所有写操作经过 `ControlPlane.route(ActionIntent)`，付款动作永远 `deny`；
3. 缺失关键数据（销量、历史汇率、费率版本、归因窗口、币种、规则发布状态）一律停止/阻断/标注未知，绝不补 0 或编造结论。

## 3. REST API 路由总览

- `GET /api/health`：健康检查与模块状态
- `GET /api/overview`：控制塔跨模块概览与 4 个开源项目重构映射
- `POST /api/control-plane/route` / `approvals` / `policy-versions` / `audit-dashboard`：统一控制面接口
- `POST /api/research/chat` / `pipeline` / `profit` / `cache`：选品调研 Agent
- `POST /api/supply-chain/replenishment` / `golden-suite` / `procurement` / `execute-po` / `workflow/run` / `workflow/resume`：供应链计划 Agent
- `POST /api/profit/bridge` / `multi-sku` / `reconcile` / `sensitivity` / `restatement` / `guard-explanation`：利润与对账 Agent
- `POST /api/ads/funnel` / `drilldown` / `joint-decision` / `experiment` / `action-guard`：广告与经营 Agent
- `POST /api/service/draft` / `rma/return-rate` / `3c-triage` / `apparel-case` / `compliance-precheck` + `POST /data-lab/knowledge/search` + `GET /data-lab/knowledge/status` + `GET /data-lab/warehouse/tables`：客服、退货与合规知识 Agent
- `GET /api/erp/endpoints` / `POST /api/erp/probe`：领星模拟 ERP 26 接口检查器
