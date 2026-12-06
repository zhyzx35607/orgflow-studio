# OrgFlow Studio

> 面向团队协作的开源工作台，提供动态表单、审批流程、组织目录、团队日历，以及从会议纪要整理并确认项目任务的工作流。

[![持续集成](https://github.com/zhyzx35607/orgflow-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzx35607/orgflow-studio/actions/workflows/ci.yml)
[![许可证：MIT](https://img.shields.io/badge/许可证-MIT-blue.svg)](./LICENSE)

OrgFlow Studio 使用 React、TypeScript、FastAPI 和 SQLite。前端既可单独以浏览器本地存储运行，也可连接后端保存共享数据。

## 功能亮点

- **会议纪要转项目任务**：保存会议标题和正文；已有模型配置时可提取候选行动项，未配置时可手工选择纪要原句。逐项编辑标题、选择负责人和截止日期，只有勾选并确认的项目才会创建为真实项目任务。任务保留纪要来源和原文，可从任务列表回看。
- **动态表单与审批流程**：设计 JSON Schema 表单，使用安全表达式处理公式、字段显隐和校验；以有向无环图配置串行审批、并行会签和条件分支。
- **组织目录与知识卡片**：按空间维护成员和部门，搜索成员资料，浏览汇报关系，并检索协作指南和制度卡片。
- **休假与团队日历**：提交、审批和跟踪休假申请，查看团队日历及日期可用情况。
- **跨时区会议查找**：根据成员的工作时间推荐会议时段，并导出日历邀请或复制参会时间。
- **双模式数据网关**：无后端时使用浏览器本地存储演示；连接 FastAPI 后由 SQLite 持久化工作空间数据。

## 快速运行

需要 Node.js 20 或更新版本。

```bash
git clone https://github.com/zhyzx35607/orgflow-studio.git
cd orgflow-studio
mkdir -p .tmp
npm_config_cache="$PWD/.tmp/npm-cache" npm install && npm run dev
```

打开终端显示的本地地址（通常为 `http://localhost:5173`）。在页面右上方切换工作空间和当前成员，使用「会议行动项」整理纪要。离线模式使用浏览器本地存储；需要共享和持久化数据时，请按下一节启动后端并在页面切换至 FastAPI。

## 启动持久化后端

另开终端，在仓库根目录运行：

```bash
mkdir -p .tmp
export TMPDIR="$PWD/.tmp"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
PIP_CACHE_DIR="$TMPDIR/pip-cache" python -m pip install -r backend/requirements.txt
cd backend
uvicorn app.main:app --reload --port 8000
```

再回到浏览器，在右上角数据网关中选择「FastAPI 后端网关」。Vite 开发服务器会将 `/api` 请求转发至本机 `8000` 端口。默认 SQLite 数据库位于 `backend/data/orgflow.sqlite3`；可用 `ORGFLOW_DB_PATH` 指定其他路径。

## 会议行动项

打开「会议行动项」，新建会议并粘贴标题和纪要正文。配置模型时，服务端会使用兼容 OpenAI 的对话接口提取行动项；未配置模型时，页面明确提示手工整理方式，可在纪要中选择原句作为候选。负责人或日期未从纪要中识别出来时会留空，创建前由用户确认。未勾选的行动项不会写入项目任务。

模型通过后端环境变量配置：

```bash
export ORGFLOW_LLM_BASE_URL="https://你的模型服务/v1"
export ORGFLOW_LLM_API_KEY="你的密钥"
export ORGFLOW_LLM_MODEL="你的模型名称"
```

配置后重启 FastAPI。没有这些变量时可以继续使用无密钥手工整理路径。模型输出只用于生成待确认候选，项目任务仍须由用户勾选并确认后创建。

仓库内的原创会议纪要位于 [`orgflow_studio/meeting_actions/sample_notes.md`](orgflow_studio/meeting_actions/sample_notes.md)。要启动前后端并用真实浏览器运行完整的手工路径验证，先安装浏览器 smoke 所需依赖和 Chromium：

```bash
mkdir -p .tmp
export TMPDIR="$PWD/.tmp"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
PIP_CACHE_DIR="$TMPDIR/pip-cache" python -m pip install -r backend/requirements.txt -r examples/meeting_finder/requirements.txt
npm_config_cache="$TMPDIR/npm-cache" npm ci
PLAYWRIGHT_BROWSERS_PATH="$PWD/.tmp/playwright-browsers" python -m playwright install chromium
python scripts/smoke_meeting_actions.py
```

脚本会启动临时 FastAPI、Vite 和 Chromium，创建一份纪要，只确认两条行动项，核对未勾选项没有建任务，并刷新页面检查原文关联后打开项目任务列表。退出时会关闭服务并清理临时数据库。

## 开发检查

```bash
npm test
npm run build
python -m pytest backend/tests -q
python -m pytest tests/test_meeting_actions.py -q
ruff check backend --ignore B008,B023,TRY004,F841
```

会议行动项的真实浏览器流程由 `python scripts/smoke_meeting_actions.py` 验证。持续集成还会运行休假、组织目录、会议时间查找的浏览器冒烟验证和工作流模拟。

## 项目结构

```text
src/                         React 工作台、数据网关和领域模型
backend/app/                 FastAPI、SQLite、流程与模型适配
backend/tests/               后端 API 和领域功能测试
orgflow_studio/meeting_actions/  会议纪要示例
scripts/smoke_meeting_actions.py  会议行动项真实浏览器验证
examples/                    休假、目录及会议查找演示与验证脚本
.github/workflows/ci.yml      持续集成工作流
```

## 许可证

本项目采用 [MIT 许可证](LICENSE)。
