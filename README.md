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
    subgraph UI["React 18 + TypeScript 工作台"]
        FS["Form Studio 左右分栏设计器<br/>Schema 编排 + 实时渲染 + 校验快照"]
        WC["Workflow 审批与工单中心<br/>拓扑视图 + 会签操作台 + 审计轨迹"]
        WD["组织权限与协同知识卡片<br/>部门树 + RBAC 矩阵 + 全文检索"]
    end

    subgraph Engine["前端确定性核心引擎 (Zero-eval)"]
        AST["安全 AST 表达式求值器<br/>astEvaluator.ts"]
        FE["动态表单联动与校验引擎<br/>formEngine.ts"]
        WE["DAG 状态机与会签引擎<br/>workflowEngine.ts"]
    end

    subgraph Gateway["双模数据网关 (gateway.ts)"]
        LOCAL["LocalStorage 离线演示网关<br/>开箱即用 · 一键重置种子数据"]
        HTTP["FastAPI REST 网关<br/>自动探活 /api/health"]
    end

    subgraph Backend["FastAPI + SQLite 持久化后端"]
        API["FastAPI 路由层<br/>多租户鉴权 & RBAC 校验"]
        PYAST["Python ast 安全求值器<br/>expression_engine.py"]
        PYWF["服务端状态机 & 审计流水<br/>workflow_service.py"]
        DB[("SQLite<br/>Schema 版本历史 / 工单 / 不可篡改审计日志")]
    end

    FS --> FE --> AST
    WC --> WE --> AST
    UI --> Gateway
    Gateway --> LOCAL
    Gateway --> HTTP --> API
    API --> PYAST
    API --> PYWF
    API --> DB
```

---

## 核心特性详解

### 1. 安全沙箱 AST 公式引擎（Zero `eval`）
- **完全禁用 `eval` / `new Function` / 原型链遍历**：前后端分别实现确定性词法分析器与递归下降 AST 求值器（TypeScript `astEvaluator.ts` & Python `expression_engine.py`），显式拦截 `__proto__`、`constructor`、`window`、`__class__` 等危险标识符。
- **明细子表聚合与链式计算**：支持行内公式（如 `ROUND(qty * unitPrice, 2)`）与跨行聚合函数（`SUM(items, 'subtotal')`、`AVG`、`MIN`、`MAX`、`COUNT`），并支持依赖图拓扑求值以实现级联公式（如 `明细净额 -> 含税总额 -> 大额 CFO 提示`）。
- **声明式联动与跨字段校验**：
  - `visibleWhen`：动态控制字段显隐（如 `procurementMode == 'sole_source'` 或 `grandTotal >= 50000`），隐藏字段自动跳过必填校验。
  - `crossFieldRules`：支持跨字段业务红线校验（如商务减免金额不得超过明细汇总的 50%）。

### 2. 可编排多级审批与会签工作流引擎（DAG / State Engine）
- **节点类型**：`start`、`serial_approval`（串行审批）、`parallel_countersign`（并行会签）、`condition_gateway`（条件分支网关）、`end`。
- **双模式并行会签**：
  - **全票通过（`unanimous`）**：所有会签人同意方可推进，任一驳回即刻终止流程。
  - **按比例通过（`ratio`）**：支持配置 `passRatio`（如 `0.66` 或 `0.5`），赞成票达到阈值即刻提前放行。
- **完整流转动作**：支持**同意、驳回、退回指定前置节点（`return_to_node`）、重新提交（`resubmit`）、撤销、加签、抄送、同空间转交（`delegate`）**，并内置 **SLA 超时标记检测**与全链路不可篡改审计轨迹。

### 3. DAG 设计、版本审计与离线规则编译
- 工作流保存前验证唯一入口、全节点可达、出口、环路、默认分支、审批人和比例配置。
- 离线 NL 编译器把采购制度文本编译成可验证的表单、表达式和会签 DAG，并生成八条边界工单。
- 本地与 API 网关提供版本历史、结构差异、版本回滚和 JSON/Markdown/CSV 审计快照。
- `backend/benchmarks/workflow_sim.py` 使用 50 个虚拟成员并发提交 500 张工单，输出隔离和审计报告。

### 4. 多组织空间隔离与协同知识卡片
- **严格多租户隔离**：内置「星云智造协同空间 (`ws_nebula`)」与「海港生科研究院 (`ws_harbor`)」，部门树、角色权限矩阵、表单 Schema、审批工单与知识卡片均按 `workspaceId` 强隔离，跨空间操作自动拦截。
- **RBAC 权限矩阵**：支持 `schema:view`、`schema:edit`、`workflow:manage`、`ticket:submit`、`ticket:approve`、`doc:view`、`doc:edit`、`org:admin` 细粒度校验。
- **协同知识卡片**：制度红线、AST 公式手册与 SLA 规范可与表单 Schema 及流程模板直接关联，支持关键词与分类实时检索。

### 5. Meeting Actions / 会议行动项
- Create a dated meeting, edit its notes, select a passage, and assign that passage with an owner and due date.
- Review open and completed actions on the meeting board or filter the board to the current member's assignments. Each action links back to its meeting and source passage.
- Meeting notes and action state persist in the FastAPI SQLite database. Export a meeting's notes and outstanding/completed follow-ups as Markdown.
- A seeded platform launch meeting is available in the Nebula workspace. Select **Meeting Actions** in the app and choose another demo member from the identity selector to complete an assigned action.

### 6. Meeting Finder across time zones
- Set each teammate's IANA timezone and weekly working hours in their **Team Directory** profile. Preferences persist in the browser for the workspace and teammate.
- Open **Meeting Finder**, select attendees, set a duration and date range, and review ranked suggestions with each attendee's local date and time. Suggestions reflect profile working hours and do not verify calendar availability. Exclusions apply only to the current search, and a no-overlap result is called out.
- Download the selected proposal as an `.ics` invitation or copy a message with everyone's local time. Neither action requires a connected calendar account.

---

## 3 分钟快速体验指南

### 方式一：GitHub Pages 离线体验
主分支 CI 自动构建并发布可交互的浏览器离线演示版本。

### 方式二：仅前端零配置启动（内置离线演示网关）

```bash
git clone https://github.com/zhyzx35607/orgflow-studio.git
cd orgflow-studio
npm install
npm run dev
```
打开浏览器访问 `http://localhost:5173`，即可在右上角切换**组织空间**与**成员身份**，体验 Form Studio 实时公式计算、动态显隐联动、并行会签与条件路由。

### 团队休假与可用情况

在 `ws_nebula` 选择「休假与团队日历」。演示身份复用同属平台研发中心的员工 **许星河 (`mem_xu`)** 和经理 **周牧野 (`mem_zhou`)**。员工可填写包含当天计算的日期范围和选填备注，在「我的申请」跟进待审批、已批准、已拒绝或已取消状态，并取消待处理或已批准的申请。经理需要现有 `ticket:approve` 权限才能批准或拒绝。已批准安排会显示在可翻阅的团队月历中，取消后会从共享日历和可用情况中移除。

「日期可用情况」按所选日期范围显示每天可用的团队成员和重叠的已批准安排，可导出带员工、部门、申请日期、重叠日期和当前状态的 CSV。CSV 与共享日历均不包含申请备注。员工身份和审批权限沿用工作空间成员与角色。

要通过浏览器验证持久化工作流，在仓库根目录运行：

```bash
mkdir -p .tmp
export TMPDIR="$PWD/.tmp"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt
python -m pip install -r examples/team_time_off/requirements.txt
npm ci
PLAYWRIGHT_BROWSERS_PATH="$PWD/.tmp/playwright-browsers" python -m playwright install chromium
python examples/team_time_off/smoke.py
```

Smoke 脚本启动使用临时 SQLite 数据库的 FastAPI 服务和 Vite，通过员工资料与经理关系导航后，以现有员工和经理身份提交上午及下午半天申请、查看重叠安排、完成批准与拒绝、取消已批准申请，并重新打开筛选后的团队日历。它会下载并检查只含已批准安排的 ICS 事件、确认 ICS 与 CSV 不包含申请备注，并在重启 FastAPI 后验证员工历史和审批说明仍然保留。退出时会清理临时数据库和服务进程。

### 团队目录与组织架构

在 Orgflow Studio 中打开 **Team Directory**，搜索 `TypeScript` 可找到林知夏。员工资料展示职位、团队、地点、技能、联系偏好和经理关系。资料卡中的组织架构支持打开经理、同级成员和直接下属，团队链接可分享并还原团队筛选。

安装 Playwright 依赖与 Chromium 后，可在真实浏览器中运行搜索、打开资料、导航至经理和直接下属、打开团队分享链接的流程。

```bash
mkdir -p .tmp
export TMPDIR="$PWD/.tmp"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
PIP_CACHE_DIR="$TMPDIR/pip-cache" python -m pip install -r examples/team_time_off/requirements.txt
npm_config_cache="$TMPDIR/npm-cache" npm ci
PLAYWRIGHT_BROWSERS_PATH="$PWD/.tmp/playwright-browsers" python -m playwright install chromium
python -m orgflow_studio.team_directory.smoke
```

### 方式三：启动完整前后端（FastAPI + SQLite 持久化）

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
# 前端单元测试 (Vitest: AST 求值器、动态表单引擎、工作流状态机与 RBAC AST 安全与公式回归套件)
npm test

# 前端 TypeScript 类型检查与生产构建
npm run build

# 后端 API 集成测试 (Pytest: 多租户隔离、Schema 版本化、会签/路由/退回/转交/审计 版本、租户隔离与会签集成测试)
pytest backend/tests -v
ruff check backend --ignore B008,B023,TRY004,F841
ruff check orgflow_studio/team_time_off orgflow_studio/team_directory examples/team_time_off
python -m backend.benchmarks.workflow_sim

# Meeting Actions, using a temporary SQLite application database
python -m pytest -q tests/test_meeting_actions.py
```

Start the documented FastAPI service from `backend/` before running the route smoke check. `ORGFLOW_DB_PATH` can point the service at a temporary SQLite file when testing persistence without using the default `backend/data/orgflow.sqlite3` database.

```bash
# Terminal 1
cd backend
mkdir -p ../.tmp
ORGFLOW_DB_PATH=../.tmp/orgflow-meeting-actions.sqlite3 uvicorn app.main:app --reload --port 8000

# Terminal 2, from the repository root
export ORGFLOW_URL=http://127.0.0.1:8000
python -m orgflow_studio.meeting_actions.smoke --base-url "$ORGFLOW_URL"
```

After restarting the service, run the same smoke module with `--verify-last` to confirm the created meeting and export survived the restart.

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
│   ├── benchmarks/workflow_sim.py  # 并发多租户流程仿真
│   ├── app/
│   │   ├── expression_engine.py     # Python ast 白名单安全求值器
│   │   ├── workflow_service.py      # 服务端工作流状态机与 SLA 检测
│   │   ├── database.py              # SQLite Schema 与种子数据初始化
│   │   └── main.py                  # FastAPI 应用与 REST 接口
│   └── tests/test_orgflow_api.py    # 20 项 Pytest API 集成测试
├── orgflow_studio/meeting_actions/  # Meeting Actions route smoke command
├── orgflow_studio/meeting_finder/   # Meeting Finder browser verification fixtures
├── orgflow_studio/team_time_off/    # Shared time-off demo identities
├── examples/team_time_off/          # Browser smoke and Playwright dependency
├── examples/meeting_finder/         # Meeting Finder Playwright dependency
├── scripts/smoke-meeting-finder.py  # Three-timezone browser smoke and ICS export
├── tests/test_meeting_actions.py   # Meeting Actions persistence and export checks
└── .github/workflows/ci.yml         # GitHub Actions 前后端持续集成流水线
```

## License

[MIT](./LICENSE)

## Architecture / 架构图

```mermaid
flowchart LR
  Browser[React + TypeScript<br/>Offline LocalStorage] --> Engine[Zero-eval Formula AST<br/>Form + Workflow + NL Compiler]
  Browser -->|optional REST| API[FastAPI<br/>Tenant and RBAC checks]
  API --> PyAST[Python Safe AST]
  API --> State[Workflow State Machine]
  API --> DB[(SQLite<br/>Schemas, Tickets, Audit)]
  Engine -. shared formula contract .-> PyAST
  CI[GitHub Actions] --> Browser
  CI --> Tests[Vitest + pytest + Ruff]
  CI --> Pages[GitHub Pages Offline Demo]
```

## Offline demo / 离线演示

The GitHub Pages build uses browser LocalStorage and runs without a backend. Select **制度一键编译** to compile a policy locally, review the eight simulated boundary submissions, and publish the resulting schema and workflow to the local workspace. Use **Form Studio 设计器** to edit a form, inspect token/AST/evaluation-step output, save a new schema version, and compare or roll back versions in the version panel. The workflow canvas supports node selection, attribute editing, DAG connections, automatic layout, and live verification. **多级会签与工单流转** provides ticket actions and audit exports. The **50-role simulation replay** is available from that workspace view.

GitHub Pages must be enabled for this repository with GitHub Actions as its deployment source. The public demo is at https://zhyzx35607.github.io/orgflow-studio/.

## Acceptance checks / 验收索引

| Area / 模块 | Implementation / 源码 | Check / 验证 |
| --- | --- | --- |
| Formula parity, sandbox rejection, and dependency cycles / 双端公式、沙盒与依赖环 | [TypeScript evaluator](src/engine/astEvaluator.ts), [Python evaluator](backend/app/expression_engine.py), [shared function cases](fixtures/formula-contract.json) | [Vitest formula contract](src/engine/__tests__/formulaContract.test.ts), [shared rejection corpus and cycle check](src/engine/__tests__/v2Features.test.ts), [pytest formula contract](backend/tests/test_formula_contract.py) |
| Publish-time DAG checks, ticket actions, version rollback, and audit exports / 发布验证、工单流转、回滚与审计导出 | [Verifier](backend/app/workflow_verifier.py), [workflow service](backend/app/workflow_service.py), [API](backend/app/main.py) | [Verifier cases](backend/tests/test_workflow_verifier.py), [API publication, action, rollback, and export cases](backend/tests/test_orgflow_api.py) |
| Policy compilation and eight executed boundary cases / 制度编译与八条边界工单 | [Server compiler](backend/app/nl_compiler.py), [offline compiler](src/engine/nlCompiler.ts) | [`test_all_eight_policy_sandbox_results`](backend/tests/test_v2_features.py) exercises both the deterministic and mocked LLM paths. The [browser compiler contract](src/engine/__tests__/formulaContract.test.ts) checks the offline path. |
| Concurrent submissions, countersign, return, resubmission, transfer, and tenant isolation / 并发提交、会签、退回重提、转交与租户隔离 | [Simulation](backend/benchmarks/workflow_sim.py) | [Recorded simulation results](docs/workflow-stress-report.md) cover 500 submissions, 50 virtual members, ten templates, and three tenants. |
| Offline designer, formula debugger, version history, policy wizard, and replay / 离线设计、调试、版本、编译与回放 | [App](src/App.tsx), [DAG designer](src/components/WorkflowDesigner.tsx), [replay](src/components/SimulationReplay.tsx), [LocalStorage gateway](src/services/gateway.ts) | [Offline interaction test](src/App.offline.test.tsx) exercises the features with API requests blocked. |
| Container and deployment / 容器与部署 | [Dockerfile](Dockerfile), [Compose](docker-compose.yml), [CI](.github/workflows/ci.yml) | The Compose health check requests `/api/health`. The CI Pages step checks GitHub repository Pages settings, and its deployment job publishes the built `dist` artifact. |

Start the packaged FastAPI and frontend service with `docker compose up --build --wait`, then open http://localhost:8000/. 使用同一命令构建并启动容器，浏览器访问该地址即可使用前端和 API。
