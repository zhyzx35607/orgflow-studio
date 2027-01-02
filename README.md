# OrgFlow Studio

> **元数据驱动的组织协同与动态表单应用底座** · Metadata-Driven Organizational Collaboration & Dynamic Form Workflow Engine

[![CI](https://github.com/zhyzx35607/orgflow-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzx35607/orgflow-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![React 18](https://img.shields.io/badge/React-18.3-61dafb.svg)](https://react.dev/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg)](https://fastapi.tiangolo.com/)

**OrgFlow Studio** 是一个面向组织协同与低代码业务编排的开源工作台，融合了**多租户空间隔离**、**JSON Schema 动态表单与安全 AST 公式引擎**、**可编排多级审批/会签状态机**以及**关联流程的协同知识卡片库**。

前端支持**双模网关无缝切换**：既可直连本地 `FastAPI + SQLite` 后端服务实现持久化与版本审计，也可在**零后端配置**下通过内置浏览器 `LocalStorage` 离线演示网关完整体验全部核心能力。

---

## 系统架构设计

```mermaid
flowchart TB
    subgraph UI["React 18 + TypeScript 工作台 (src/components)"]
        FS["Form Studio 左右分栏设计器 (Schema 编排 + 实时渲染 + 校验快照)"]
        WC["Workflow 审批与工单中心 (拓扑视图 + 会签操作台 + 审计轨迹)"]
        WD["组织权限与协同知识卡片 (部门树 + RBAC 矩阵 + 全文检索)"]
    end

    subgraph Engine["前端确定性核心引擎 (Zero-eval · src/engine)"]
        AST["安全 AST 表达式求值器 (astEvaluator.ts)"]
        FE["动态表单联动与校验引擎 (formEngine.ts)"]
        WE["DAG 状态机与会签引擎 (workflowEngine.ts)"]
        WS["组织树与 RBAC 鉴权引擎 (workspaceEngine.ts)"]
    end

    subgraph Gateway["双模数据网关 (src/services/gateway.ts)"]
        LOCAL["LocalStorage 离线演示网关 (开箱即用 · 一键重置种子数据)"]
        HTTP["FastAPI REST 在线网关 (自动探活 /api/health)"]
    end

    subgraph Backend["FastAPI + SQLite 持久化后端 (backend/app)"]
        API["FastAPI 路由层 (main.py · 多租户鉴权与 RBAC 校验)"]
        PYAST["Python ast 白名单求值器 (expression_engine.py)"]
        PYWF["服务端工作流状态机与审计流水 (workflow_service.py)"]
        DB[("SQLite 数据库 (database.py · Schema 版本历史 / 工单 / 不可篡改审计日志)")]
    end

    FS --> FE --> AST
    WC --> WE --> AST
    WD --> WS
    UI --> Gateway
    Gateway --> LOCAL
    Gateway --> HTTP --> API
    API --> PYAST
    API --> PYWF
    API --> DB
```

### 各分层与核心模块职责

- **前端协同工作台层（`src/components/`）**：提供 Form Studio 动态表单可视化设计器、Workflow Center 流程拓扑与会签审批工作台，以及多租户组织架构树、RBAC 权限矩阵与关联知识卡片视图。
- **前端确定性引擎层（`src/engine/`）**：完全不依赖 `eval` 或 `new Function`，由 `astEvaluator.ts` 提供手写词法/递归下降 AST 求值，支撑 `formEngine.ts` 的明细子表聚合、动态显隐联动（`visibleWhen`）和跨字段红线校验（`crossFieldRules`），以及 `workflowEngine.ts` 的条件分支路由与全票/比例并行会签。
- **双模数据网关层（`src/services/gateway.ts`）**：抽象统一的持久化契约，支持在浏览器 `LocalStorage` 离线演示网关（基于 `seedData.ts` 双租户种子数据）与在线 FastAPI REST 网关之间实时无缝切换。
- **FastAPI + SQLite 后端层（`backend/app/`）**：在服务端镜像校验多租户 `workspaceId` 边界与 RBAC 权限，通过 Python `ast` 白名单节点解析器（`expression_engine.py`）和服务端工作流服务（`workflow_service.py`）复核计算结果、推进会签/退回/转交状态机、检测 SLA 超时并落库不可篡改审计记录。

## 基础技术栈与环境依赖

| 层级 | 核心组件与版本约束 | 用途说明 |
| :--- | :--- | :--- |
| **前端框架与语言** | React `^18.3.1`、React DOM `^18.3.1`、TypeScript `~5.6.2` | 元数据驱动工作台 UI 与强类型领域建模（`domain.ts`） |
| **前端构建与图标** | Vite `^6.0.5`、`@vitejs/plugin-react ^4.3.4`、`lucide-react ^0.468.0` | 本地热更新开发服务器、`/api` 反向代理与生产构建 |
| **后端语言与框架** | Python `3.11+`、FastAPI `>=0.115.0`、Uvicorn `>=0.32.0`、Pydantic `>=2.9.0` | 多租户 REST 接口、Schema 版本化管理与请求校验 |
| **持久化存储** | SQLite 3（服务端 `backend/data/orgflow.sqlite3`） / 浏览器 `LocalStorage` | 在线关系型审计持久化与零后端离线沙盒存储 |
| **测试工具链** | Vitest `^2.1.8`、`@testing-library/react ^16.1.0`、`jsdom ^25.0.1`、Pytest `>=8.3.0`、HTTPX `>=0.27.2` | 前端 25 项核心引擎单测与后端 20 项多租户/会签 API 集成测试 |

---

## 核心特性详解

### 1. 安全沙箱 AST 公式引擎（Zero `eval`）
- **完全禁用 `eval` / `new Function` / 原型链遍历**：前后端分别实现确定性词法分析器与递归下降 AST 求值器（TypeScript `astEvaluator.ts` & Python `expression_engine.py`），显式拦截 `__proto__`、`constructor`、`window`、`__class__` 等危险标识符。
- **明细子表聚合与链式计算**：支持行内公式（如 `ROUND(qty * unitPrice, 2)`）与跨行聚合函数（`SUM(items, 'subtotal')`、`AVG`、`MIN`、`MAX`、`COUNT`），并支持多轮拓扑求值以实现级联公式（如 `明细净额 -> 含税总额 -> 大额 CFO 提示`）。
- **声明式联动与跨字段校验**：
  - `visibleWhen`：动态控制字段显隐（如 `procurementMode == 'sole_source'` 或 `grandTotal >= 50000`），隐藏字段自动跳过必填校验。
  - `crossFieldRules`：支持跨字段业务红线校验（如商务减免金额不得超过明细汇总的 50%）。

### 2. 可编排多级审批与会签工作流引擎（DAG / State Engine）
- **节点类型**：`start`、`serial_approval`（串行审批）、`parallel_countersign`（并行会签）、`condition_gateway`（条件分支网关）、`end`。
- **双模式并行会签**：
  - **全票通过（`unanimous`）**：所有会签人同意方可推进，任一驳回即刻终止流程。
  - **按比例通过（`ratio`）**：支持配置 `passRatio`（如 `0.66` 或 `0.5`），赞成票达到阈值即刻提前放行。
- **完整流转动作**：支持**同意、驳回、退回指定前置节点（`return_to_node`）、重新提交（`resubmit`）、同空间转交（`delegate`）**，并内置 **SLA 超时标记检测**与全链路不可篡改审计轨迹。

### 3. 多组织空间隔离与协同知识卡片
- **严格多租户隔离**：内置「星云智造协同空间 (`ws_nebula`)」与「海港生科研究院 (`ws_harbor`)」，部门树、角色权限矩阵、表单 Schema、审批工单与知识卡片均按 `workspaceId` 强隔离，跨空间操作自动拦截。
- **RBAC 权限矩阵**：支持 `schema:view`、`schema:edit`、`workflow:manage`、`ticket:submit`、`ticket:approve`、`doc:view`、`doc:edit`、`org:admin` 细粒度校验。
- **协同知识卡片**：制度红线、AST 公式手册与 SLA 规范可与表单 Schema 及流程模板直接关联，支持关键词与分类实时检索。

---

## 3 分钟快速体验指南

### 方式一：仅前端零配置启动（内置离线演示网关）

```bash
git clone https://github.com/zhyzx35607/orgflow-studio.git
cd orgflow-studio
npm install
npm run dev
```
打开浏览器访问 `http://localhost:5173`，即可在右上角切换**组织空间**与**成员身份**，体验 Form Studio 实时公式计算、动态显隐联动、并行会签与条件路由。

### 方式二：启动完整前后端（FastAPI + SQLite 持久化）

```bash
# 1. 启动后端服务 (port 8000)
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# 2. 另开终端启动前端 (Vite 已配置 /api 代理至 127.0.0.1:8000)
cd ..
npm run dev
```
在前端右上角网关下拉框切换为 **「FastAPI 后端网关 (在线)」**，所有 Schema 版本保存、工单流转与审计日志将持久化至 `backend/data/orgflow.sqlite3`。

---

## 自动化测试与构建验证

```bash
# 前端单元测试 (Vitest: AST 求值器、动态表单引擎、工作流状态机与 RBAC 共 25 项)
npm test

# 前端 TypeScript 类型检查与生产构建
npm run build

# 后端 API 集成测试 (Pytest: 多租户隔离、Schema 版本化、会签/路由/退回/转交/审计 共 20 项)
pytest backend/tests -v
```

---

## 目录结构

```text
orgflow-studio/
├── src/
│   ├── types/domain.ts              # 全量领域模型与元数据协议定义
│   ├── engine/
│   │   ├── astEvaluator.ts          # 安全确定性 AST 表达式解析与求值器
│   │   ├── formEngine.ts            # 动态表单联动、子表聚合与跨字段校验引擎
│   │   ├── workflowEngine.ts        # DAG 条件路由、全票/比例会签与审计状态机
│   │   ├── workspaceEngine.ts       # 部门树构建、RBAC 鉴权与知识卡片检索
│   │   └── __tests__/               # 25 项 Vitest 单元测试
│   ├── services/gateway.ts          # LocalStorage 离线网关 / FastAPI REST 网关
│   ├── data/seedData.ts             # 多租户演示种子数据
│   └── components/                  # Form Studio / Workflow Center / Workspace Docs 视图
├── backend/
│   ├── app/
│   │   ├── expression_engine.py     # Python ast 白名单安全求值器
│   │   ├── workflow_service.py      # 服务端工作流状态机与 SLA 检测
│   │   ├── database.py              # SQLite Schema 与种子数据初始化
│   │   └── main.py                  # FastAPI 应用与 REST 接口
│   └── tests/test_orgflow_api.py    # 20 项 Pytest API 集成测试
└── .github/workflows/ci.yml         # GitHub Actions 前后端持续集成流水线
```

## License

[MIT](./LICENSE)
