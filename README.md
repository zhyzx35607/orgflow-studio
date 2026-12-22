# OrgFlow Studio

> 面向组织协同与低代码业务编排的开源工作台，支持组织空间、动态表单、审批流程、项目协作和团队日历。

[![持续集成](https://github.com/zhyzx35607/orgflow-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzx35607/orgflow-studio/actions/workflows/ci.yml)
[![MIT 许可证](https://img.shields.io/badge/许可证-MIT-blue.svg)](./LICENSE)

## 项目简介

OrgFlow Studio 将 React 前端、FastAPI 后端和 SQLite 持久化组合成一个可直接运行的组织协同工作台。应用按工作区隔离成员、部门、业务数据和权限，既可以连接真实后端，也可以使用浏览器 `LocalStorage` 进行离线演示。

项目内置「星云智造协同空间」等演示数据，适合体验组织目录、审批工作流、会议行动项、项目任务、工时记录以及休假审批等场景。

## 功能亮点

- **组织空间与成员身份**：按工作区管理成员、部门、汇报关系和角色权限，支持在演示环境中切换当前成员。
- **动态表单与审批工作流**：用 JSON Schema 定义表单，支持安全公式计算、条件路由、串行审批、会签、退回、转交和审计记录。
- **项目与会议协作**：维护项目任务、检查清单、前置关系、评论、附件、会议纪要、议程和行动项，并提供任务日历与工时周报。
- **休假与团队日历**：员工可提交全天、上午半天或下午半天休假申请；经理可在收件箱中审批并留下说明，团队日历只展示已批准休假。
- **数据导出**：团队休假可导出 iCalendar，日期可用情况可导出 CSV，便于同步日历和离线整理。
- **双运行模式**：FastAPI + SQLite 模式适合持久化验证；离线 `LocalStorage` 模式无需启动后端即可体验界面。

## 技术栈

| 层次 | 技术 |
| --- | --- |
| 前端 | React 18、TypeScript、Vite、Lucide React |
| 后端 | FastAPI、Pydantic、Uvicorn |
| 数据 | SQLite；离线演示使用浏览器 `LocalStorage` |
| 测试 | Vitest、Testing Library、pytest、Playwright |
| 部署 | Docker、Docker Compose |

## 安装

### 环境要求

- Node.js 20 及 npm
- Python 3.10 及以上；本地开发建议 Python 3.12
- 如使用容器，需要 Docker Engine 和 Docker Compose v2

### 克隆并安装依赖

```bash
git clone https://github.com/zhyzx35607/orgflow-studio.git
cd orgflow-studio

python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r backend/requirements.txt

npm ci
```

Windows PowerShell 可将环境激活命令替换为 `.venv\Scripts\Activate.ps1`。如果已有可用的 Python 虚拟环境，也可以跳过创建步骤。

## 快速运行

### Docker 一键运行

在仓库根目录执行：

```bash
docker compose up --build
```

构建完成后访问 `http://localhost:8000`。页面右上角选择「FastAPI 后端网关 (在线)」即可使用后端模式。Compose 使用名为 `orgflow-data` 的卷保存 SQLite 数据：

```bash
# 停止容器，保留数据库卷
docker compose down

# 如需连同持久化数据一起删除
docker compose down -v
```

### 本地前后端开发

先在第一个终端启动 FastAPI：

```bash
source .venv/bin/activate
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

再在第二个终端启动 Vite：

```bash
ORGFLOW_API_TARGET=http://127.0.0.1:8000 npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

打开 `http://127.0.0.1:5173`，并在页面右上角选择「FastAPI 后端网关 (在线)」。如需更换后端端口，同时修改 `ORGFLOW_API_TARGET`。

### 离线界面演示

只体验前端时可以直接运行：

```bash
npm run dev
```

打开终端输出的地址，在右上角选择「离线 LocalStorage 网关」。该模式的数据保存在当前浏览器中，不会写入后端 SQLite。

## 经理待审批请假功能

请假入口位于顶栏的「休假与团队日历」。以下流程使用内置的「星云智造协同空间」演示数据：

| 演示成员 | ID | 角色 |
| --- | --- | --- |
| 许星河 | `mem_xu` | 员工，提交请假申请 |
| 周牧野 | `mem_zhou` | 经理，处理待审批申请 |

### 员工提交申请

1. 按「快速运行」启动应用，并在右上角选择「FastAPI 后端网关 (在线)」。
2. 选择工作区「星云智造协同空间」，再选择成员「许星河」。
3. 打开「休假与团队日历」→「新建申请」。填写日期，选择「全天」「上午半天」或「下午半天」，可选填备注，然后点击「提交申请」。
4. 打开「我的申请」，确认新记录状态为「待审批」。全天申请的开始日期和结束日期均计入申请；半天申请只占用所选日期的上午或下午。

### 经理处理申请

1. 将右上角当前成员切换为「周牧野」，重新打开「休假与团队日历」。经理权限下会出现「经理收件箱」。
2. 打开「经理收件箱」，查看员工、日期、时段和申请备注；可按「员工」「团队」及「从／至」日期范围筛选待处理申请，日期范围会匹配与所选区间重叠的申请，点击「清除筛选」可恢复全部结果。如果同团队存在已批准的重叠休假，也会显示在申请卡片中。
3. 在「给员工的决定说明」中填写必填说明，然后点击「批准」或「拒绝」。
4. 切回「许星河」，刷新页面并打开「我的申请」，确认状态变为「已批准」或「已拒绝」，且显示经理说明。

当前成员选择器用于模拟员工和经理身份，不是登录认证边界。后端模式会校验工作区、成员角色和审批权限；只有具备相应经理权限的成员可以处理申请。

### 团队日历与可用情况

- 「团队日历」按月查看已批准休假和待审批申请；待审批申请不会计入团队可用人数，也不会导出到 iCalendar。
- 「日期可用情况」可按日期范围查看已批准休假重叠、全天可用人数和半天休假，并导出 CSV。
- 页面顶部的「导出 iCalendar」导出当前月份的已批准团队休假，可导入支持 iCalendar 的日历应用。
- 员工可以撤回待审批申请，也可以取消已批准休假；取消后不再计入团队日历和可用情况。

## 验证命令

### 前端单元测试、类型检查与构建

```bash
npm test
npm run typecheck
npm run build
```

### 后端请假接口测试

确保已激活 Python 虚拟环境并安装后端依赖，然后运行：

```bash
python -m pytest backend/tests/test_leave_requests.py -q
```

该测试覆盖全天和半天申请、日期边界、经理批准与拒绝、权限校验、取消、工作区隔离以及 CSV/iCalendar 相关接口。

### 完整真实浏览器流程

请假流程的 Playwright 烟测会启动隔离的临时 SQLite、FastAPI、Vite 和 Chromium，覆盖员工提交、经理审批、刷新后的持久化、拒绝、取消、团队日历和导出验证：

```bash
python -m pip install -r examples/team_time_off/requirements.txt
npm ci
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
python -m playwright install chromium
python scripts/smoke_timeoff_ci_recovery.py
```

已有 Playwright Chromium 缓存时，可将 `PLAYWRIGHT_BROWSERS_PATH` 指向该目录并跳过安装。也可以直接运行兼容入口：

```bash
python examples/team_time_off/smoke.py
```

## 项目结构

```text
src/                    React 页面、组件与前端数据网关
backend/app/            FastAPI 路由、SQLite 持久化和业务服务
backend/tests/          后端接口测试
examples/team_time_off/ 请假浏览器烟测
scripts/                其他浏览器烟测脚本
docker-compose.yml      Docker Compose 配置
Dockerfile              前后端多阶段构建配置
```

## 许可证

本项目使用 [MIT 许可证](./LICENSE)。
