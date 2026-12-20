# OrgFlow Studio

> 面向组织协作和低代码业务编排的开源工作台，支持多空间隔离、动态表单、安全公式、审批工作流、项目任务和团队协作。

[![持续集成](https://github.com/zhyzx35607/orgflow-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzx35607/orgflow-studio/actions/workflows/ci.yml)
[![MIT 许可证](https://img.shields.io/badge/许可证-MIT-blue.svg)](./LICENSE)

## 项目简介

OrgFlow Studio 由 React、TypeScript、FastAPI 和 SQLite 构成。前端可以使用浏览器 LocalStorage 进行离线演示，也可以连接 FastAPI 后端，使用 SQLite 保存可重启复用的业务数据。

工作台围绕组织、成员、表单、流程、项目和会议展开。仓库内置两个演示组织空间及示例数据，启动后即可浏览成员目录、创建表单和审批工单、安排会议、管理任务和查看团队日历。

## 功能亮点

- **组织空间与团队目录**：按空间隔离成员、角色和业务数据，支持搜索成员、查看汇报关系、筛选团队资料并导出当前筛选结果的组织图 SVG。
- **组织仓库清单**：从 GitHub 加载组织的公开仓库，支持按名称、描述、主要语言和归档状态筛选，并将当前结果导出为 UTF-8 CSV。
- **动态表单与安全公式**：使用 JSON Schema 定义表单，支持联动显隐、跨字段校验、明细行聚合和基于 AST 的确定性公式计算，前后端都不执行动态代码。
- **审批工作流**：使用 DAG 配置串行审批、并行会签和条件路由，支持退回、转交、撤销、下一步负责人计算、SLA 检查和审计记录。
- **项目与任务协作**：提供项目任务、任务前置关系、评论、附件、检查清单、单项任务模板和整套项目任务清单模板。任务可以在项目日历和工作区任务日历中排期。
- **工时与工作负载**：支持任务计时、历史工时补录、周报汇总、项目成员任务负载、成员周负载和个人今日清单，并可导出汇总数据。
- **会议协作**：管理会议纪要、议程和行动项，按时区与工作时间查找会议时间，生成会后跟进摘要，并导出 Markdown、ICS 邀请和行动项日历。
- **休假与团队日历**：提交和审批全天或半天休假，查看团队月历和日期可用情况，并导出 iCalendar 与 CSV。
- **双运行模式与持久化**：离线模式适合快速体验，FastAPI 模式提供持久化 API。后端默认使用 `backend/data/orgflow.sqlite3`，也可以通过 `ORGFLOW_DB_PATH` 指定数据库文件。

## 技术栈与环境要求

- Node.js 20 及 npm。仓库的持续集成使用 Node.js 20。
- Python 3.10 或更高版本。后端依赖定义在 [`backend/requirements.txt`](backend/requirements.txt) 中。
- Docker Engine 与 Docker Compose v2。使用一键启动时需要。
- 浏览器冒烟测试还需要 Python Playwright 和 Chromium，详见[自动化验证](#自动化验证)。

## 安装与一键运行

### 一键启动完整应用（推荐）

安装并启动 Docker Engine 后，在仓库根目录执行：

```bash
git clone https://github.com/zhyzx35607/orgflow-studio.git
cd orgflow-studio
docker compose up --build
```

构建完成后访问 <http://localhost:8000>。该镜像会构建 Vite 前端并启动 FastAPI，SQLite 数据保存在 Compose 命名卷 `orgflow-data` 中。按 `Ctrl+C` 停止前台服务，运行下面的命令移除容器：

```bash
docker compose down
```

`docker compose down` 会保留数据库卷。需要同时删除数据库时才使用 `docker compose down -v`。

### 仅运行浏览器离线演示

不需要 Python 或 Docker，只需安装 Node.js 和 npm：

```bash
git clone https://github.com/zhyzx35607/orgflow-studio.git
cd orgflow-studio
npm ci
npm run dev
```

访问 <http://localhost:5173>。页面右上角选择“离线 LocalStorage 网关”即可使用内置演示数据。离线数据保存在当前浏览器的 LocalStorage 中，清除浏览器站点数据会清除这些修改。

### 本地运行前端和 FastAPI 后端

在仓库根目录创建 Python 虚拟环境并安装依赖：

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r backend/requirements.txt
npm ci
```

在第一个终端启动后端：

```bash
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

在第二个终端从仓库根目录启动前端：

```bash
npm run dev
```

访问 <http://localhost:5173>，然后在页面右上角切换到“FastAPI 后端网关”。可以用健康检查确认后端已启动：

```bash
curl http://127.0.0.1:8000/api/health
```

后端默认将数据库写入 `backend/data/orgflow.sqlite3`。运行测试或临时实例时，可以在启动后端前设置其他路径：

```bash
ORGFLOW_DB_PATH="$PWD/.tmp/orgflow.sqlite3" uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

## 常用开发命令

前端命令在仓库根目录执行：

```bash
npm ci                 # 安装锁定版本的依赖
npm run dev            # 启动 Vite 开发服务器
npm test               # 运行 Vitest 测试
npm run typecheck      # TypeScript 类型检查
npm run build          # 生成生产构建到 dist/
npm run preview        # 预览生产构建
```

后端依赖安装完成后，可以运行 API 测试和工作流模拟：

```bash
pytest backend/tests -v
python -m backend.benchmarks.workflow_sim
```

## 自动化验证

持续集成会执行前端测试、类型检查、生产构建、后端测试、Ruff 检查和浏览器冒烟流程。要在本地复现核心检查，可运行：

```bash
npm ci
npm test
npx tsc --noEmit -p tsconfig.app.json
npm run build

python -m pip install -r backend/requirements.txt
pytest backend/tests -v
python -m pytest -q tests/test_meeting_actions.py
```

运行会议查找的真实浏览器冒烟时，先安装 Playwright 依赖和 Chromium：

```bash
python -m pip install -r backend/requirements.txt -r examples/meeting_finder/requirements.txt
python -m playwright install chromium
python scripts/smoke-meeting-finder.py
```

仓库中的其他浏览器流程位于 `scripts/`，例如 `smoke_workflow_copy.py`、`smoke_task_calendar.py`、`smoke_team_absence_calendar.py`、`smoke_org_chart_export.py` 和 `smoke_org_repo_inventory_export.py`。完成 Node、后端和 Playwright 依赖安装后，组织仓库清单 CSV 冒烟可复用上面已安装的 Chromium：

```bash
python scripts/smoke_org_repo_inventory_export.py
```

该流程会启动临时 FastAPI、Vite 和 SQLite 实例，并用本地确定性 fixture 响应 GitHub API 请求，不需要 GitHub token 或真实 GitHub API 访问。fixture、数据库、CSV 下载、服务日志和 Node 编译缓存位于 `$TMPDIR` 下的独立临时目录，运行结束后会连同服务一起清理；页面截图则会保留。截图目录依次取 `--output-dir`、`ORGFLOW_SMOKE_SCREENSHOT_DIR`、`$RUNNER_TEMP/org-repo-inventory-smoke` 或 `$TMPDIR/org-repo-inventory-smoke`（未设置 `$TMPDIR` 时使用系统临时目录）。

若需独立的 Python 虚拟环境，并将 pip/npm 缓存、截图和运行日志放在 `$TMPDIR` 下，可在仓库根目录执行以下 Bash 命令（需已安装 Node.js 20 和 Chromium）：

```bash
export TMPDIR="${TMPDIR:-/tmp}"
mkdir -p "$TMPDIR"
smoke_env="$(mktemp -d "$TMPDIR/org-repo-inventory-env.XXXXXX")"
python3 -m venv "$smoke_env/venv"
. "$smoke_env/venv/bin/activate"
export PIP_CACHE_DIR="$smoke_env/pip-cache"
export npm_config_cache="$smoke_env/npm-cache"
python -m pip install -r backend/requirements.txt -r examples/meeting_finder/requirements.txt
npm ci
set -o pipefail
python scripts/smoke_org_repo_inventory_export.py --output-dir "$smoke_env/screenshots" 2>&1 | tee "$smoke_env/smoke.log"
```

无需重复安装 Chromium；使用自定义浏览器缓存时，沿用安装时的 `PLAYWRIGHT_BROWSERS_PATH`，也可用 `--browser-executable` 指向已安装的 Chromium 可执行文件。清单和任务日历冒烟优先复用缓存中的无头 Chromium，避免完整 Chromium 的单实例套接字在长 `$TMPDIR` 路径下无法启动。上述 `$smoke_env` 目录保留供检查截图和日志，不再需要时可在退出虚拟环境后自行删除。

CI 按顺序运行工作流复制、组织仓库清单及任务日历等既有浏览器检查，不减少原有断言。清单检查会读取浏览器下载的完整及筛选 CSV，逐行核对 15 列、UTF-8 BOM 和筛选范围，并验证空结果时禁用导出。`repositories-loaded.png`、`repositories-filtered.png`、`repositories-no-match.png` 和运行日志 `smoke.log` 会上传为 `org-repo-inventory-browser-smoke` 构建产物。任务日历使用固定的周三时钟及对应临时任务，保证昨天、今天和明天均位于同一周、同一月，避免周日、周一及跨月时夹具越界。其他脚本的具体依赖以脚本说明和 `examples/*/requirements.txt` 为准。

## 项目结构

```text
src/                 React 页面、组件、领域模型和前端网关
backend/app/         FastAPI 路由、SQLite 持久化和工作流服务
backend/tests/       后端 API 与领域逻辑测试
orgflow_studio/      可复用领域模块和浏览器/API 冒烟入口
examples/            Playwright 依赖与功能示例
scripts/             浏览器冒烟和集成验证脚本
tests/               会议行动项等跨层测试
.github/workflows/   GitHub Actions 持续集成配置
```

## 许可证

本项目使用 [MIT 许可证](./LICENSE)。
