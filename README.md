# OrgFlow Studio

> 面向组织协同与低代码业务编排的开源工作台，提供多空间数据隔离、动态表单、安全公式计算、审批工作流和团队协作功能。

[![持续集成](https://github.com/zhyzx35607/orgflow-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzx35607/orgflow-studio/actions/workflows/ci.yml)
[![MIT 许可证](https://img.shields.io/badge/许可证-MIT-blue.svg)](./LICENSE)

OrgFlow Studio 使用 React、TypeScript、FastAPI 和 SQLite。前端可连接持久化后端，也可切换到浏览器 LocalStorage 演示模式。工作台包含组织空间、成员身份、表单与审批工作流等协同功能。

## 功能

- **动态表单与安全公式**：使用 JSON Schema 定义表单，支持联动显隐、跨字段校验、明细行聚合和确定性 AST 公式计算。前后端均不使用动态代码执行。
- **审批工作流**：通过 DAG 配置串行审批、并行会签、条件路由、退回、转交、撤销和审计轨迹，并可检查 SLA 超时。
- **组织空间与知识卡片**：内置星云智造协同空间和海港生科研究院。角色权限和业务数据按空间隔离，知识卡片可关联表单和流程。
- **会议行动项**：记录会议、整理会议纪要、将选中文本分派为有负责人和截止日期的行动项，并导出会议摘要。
- **会议时间建议**：依据成员资料中的时区与每周工作时间，查找多人可参加的时间，并导出日历邀请或本地时间说明。
- **休假与团队日历**：成员可提交休假申请，具备现有审批权限的经理可审批。可查看团队日历和日期可用情况，并下载 ICS 与 CSV。
- **团队目录**：搜索成员、查看汇报关系与团队资料，并通过链接打开相应团队筛选。
- **项目工时与周报**：会议作为项目、会议行动项作为任务。成员在任务详情中开始或停止计时，也可补录历史记录，并修改或删除本人记录。计时状态会保存，刷新后仍可继续。负责人可从项目导航按自然周和成员查看项目、成员及任务汇总，下载 CSV，并从汇总行打开原任务。沿用项目所在空间的可见范围，工时只记录实际投入，不用于推断绩效，也不涉及考勤或薪资。
- **项目任务日历**：按周或月查看有截止日期的项目任务，展示标题、负责人和截止日期，并醒目标记已逾期或三天内到期的未完成任务。可按项目和负责人筛选，在日历中调整排期，或打开任务侧栏修改截止日期并跳转到原任务详情。
- **项目成员任务负载**：从顶栏按项目和成员查看未完成任务数，以及已逾期和未来 14 天内到期的任务；可筛选成员并从任务链接打开现有详情，调整负责人或状态后查看更新后的负载。
- **成员周负载**：按周一至周日查看项目成员的任务负载、本周截止任务和逾期数量，并单独列出所选项目范围内全部未分配的未完成任务；可打开任务详情调整负责人或截止日期，保存后立即查看最新统计。
- **个人今日清单**：从顶栏集中查看当前成员在多个项目中的逾期、今日和未来 14 天内到期任务，可直接完成任务、调整截止日期，或打开所属项目任务。
- **项目任务清单模板**：从现有项目勾选任务保存模板，保留说明、检查项与顺序，不复制完成状态或讨论记录；新建项目时或已有项目的任务页均可预览并套用模板，调整任务名称、负责人映射和相对截止日期后一次生成普通项目任务。
- **单项任务模板**可从真实任务保存可复用字段，在其他项目的任务创建流程中预览、编辑并套用。模板按组织空间管理，生成任务的项目状态独立维护。
- **项目任务前置关系**：在任务详情中指定一个或多个前置任务；项目任务列表展示依赖与可开始状态，并可切换到按依赖顺序排列的视图。

## 快速运行

### 一键启动完整应用

安装 Docker Compose 后，在仓库根目录运行：

```bash
docker compose up --build
```

构建完成后访问 `http://localhost:8000`。应用使用 FastAPI 和 SQLite，数据库保存在 Compose 卷中；按 `Ctrl+C` 停止服务，运行 `docker compose down` 可停止并移除容器。

### 浏览器离线演示

```bash
git clone https://github.com/zhyzx35607/orgflow-studio.git
cd orgflow-studio
npm ci && npm run dev
```

在浏览器打开 `http://localhost:5173`。页面右上角可切换组织空间和成员身份。离线演示数据保存在浏览器 LocalStorage 中。

### 前后端完整运行

在仓库根目录创建 Python 环境并安装依赖。虚拟环境、浏览器缓存和临时数据均位于 Git 忽略的 `.tmp` 目录：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt
npm ci
```

在一个终端启动后端：

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

在另一个终端从仓库根目录启动前端：

```bash
npm run dev
```

在页面右上角切换到 FastAPI 后端模式。SQLite 默认数据库位于 `backend/data/orgflow.sqlite3`。测试或临时运行时，可通过 `ORGFLOW_DB_PATH` 指定数据库文件，例如 `ORGFLOW_DB_PATH="$TMPDIR/orgflow.sqlite3"`。

## 项目工时与周报

在任一任务详情中可开始计时；完成后停止计时并填写工作说明。需要补记时，可输入工作日期、分钟数和说明。正在计时的任务会在刷新后保留，停止后会保存实际时长。成员可修改或删除自己的已完成记录。

从项目导航打开「项目工时与周报」，切换自然周并按成员筛选，查看当前项目范围内各项目、成员和任务所花时间。下载 CSV 会使用当前日期与成员筛选结果，并包含相应汇总；点击汇总行可打开原任务。项目及任务继承所在组织空间的可见范围。

星云空间的「平台上线准备会」项目及「确认上线清单」任务包含两名成员的原创演示记录。林知夏在 2026-12-07 记录核对试点上线清单 55 分钟，周牧野在 2026-12-08 记录复查发布检查项 40 分钟。后端 SQLite 和离线 LocalStorage 演示模式均提供这两条记录，可直接查看成员、任务和周报汇总。

要在真实应用中验证开始与停止计时、刷新恢复、历史补录、本人修改和删除，以及周次与成员筛选、CSV 下载，可安装浏览器冒烟依赖并运行：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt
python -m pip install -r examples/team_time_off/requirements.txt
npm ci
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m playwright install chromium
python -m orgflow_studio.time_entries.smoke
```

冒烟脚本会启动临时 SQLite 后端和前端，通过真实浏览器执行完整工时流程，并核对页面操作对应的 API 响应、数据库记录、筛选结果和 CSV 明细及合计。脚本结束时会确认手工记录已修改并删除，计时记录仍保留有效时长；无权访问其他组织空间的成员不应看到该空间的工时。

## 项目任务日历

从项目导航打开「项目日历」，选择项目后可在周视图和月视图间切换，也可按负责人筛选。日历展示任务标题、负责人和截止日期；未完成且已逾期或三天内到期的任务会醒目标记。任务有开始和结束日期时，日历同时显示排期范围；尚未安排的任务会列在侧栏。

点击日历任务会打开任务侧栏，可修改截止日期、开始日期和结束日期。保存后日历会立即显示更新后的日期。拥有现有 `schema:edit` 权限（或 `org:admin`）的成员可拖动任务调整排期；结束日期不能早于开始日期，需要取消排期时可在侧栏清除开始和结束日期。选择「打开原任务」会进入项目任务列表中的现有任务详情，任务列表和日历共用同一保存流程。任务日期属于排期信息，与项目工时记录的实际投入相互独立。

要在真实 Chromium 浏览器中创建三条项目任务、拖动改期、刷新核对日期，并检查只读成员权限，可安装浏览器依赖后运行：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt
npm ci
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m playwright install chromium
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m orgflow_studio.project_timeline.smoke
```

冒烟流程通过会议纪要页面新建项目任务，再进入项目日历检查周/月视图、负责人筛选、临近截止标记、截止日期修改后的即时更新、原任务详情跳转、未排期列表、跨日拖动、刷新持久化和只读账号。它使用临时 SQLite 数据库，不会改动演示数据。

## 项目成员任务负载

打开顶栏的「成员任务负载」，可查看当前工作区各项目成员的未完成任务数量和近期到期任务，成员按未完成任务数从高到低排列。未完成数量统计所有未完成任务；近期任务列表只显示有截止日期、已逾期或未来 14 天内到期的未完成任务，因此没有截止日期的任务仍计入数量。可按项目和成员筛选，也可选择「全部项目」或「全部成员」对比分配情况。

点击任务标题会打开现有任务详情。可在详情中调整负责人或任务状态并保存；返回成员任务负载后会按最新任务数据立即重新统计，改派的任务计入新负责人成员，已完成的任务从未完成统计和近期到期列表中移除。

真实浏览器冒烟会启动临时后端和前端，创建示例项目与任务，按成员检查未完成数量和近期任务，通过任务链接修改负责人及状态，再验证筛选和视图更新：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt
npm ci
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m playwright install chromium
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m orgflow_studio.assignee_workload.smoke
```

该冒烟使用真实 FastAPI、Vite 和 Chromium，不依赖假 Mock；服务启动最多等待 90 秒，API 请求超时为 15 秒，浏览器操作和页面导航超时均为 60 秒，切换 FastAPI 网关等待工作区快照最多 60 秒。任一超时都会令冒烟失败，并在退出时停止临时服务、清理临时数据库和日志；服务启动失败时，错误信息会附带对应服务日志。

## 成员周负载

从顶栏打开「成员周负载」，可按项目或成员筛选，并用「上一周」「下一周」切换自然周（周一至周日）。成员卡片显示本周相关的未完成任务数、本周截止任务数、全部未完成任务数和当前周内的逾期数量，同时列出相关任务的项目及截止日期。截止日在所选周内，或项目时间线排期与所选周相交的未完成任务会计入本周负载；逾期数量仅在查看当前周时显示。

「未分配任务」列表汇总所选项目范围内没有有效负责人的未完成任务，不受周次筛选限制，也包含没有截止日期的任务。点击成员卡片或未分配列表中的任务会打开原有任务详情，可修改负责人或截止日期。保存后点击「返回成员周负载查看最新统计」，视图会保留项目、成员和周次筛选，并重新读取任务数据；改派会同步调整相关成员的待办数，改期会将任务计入新日期对应的周。

真实浏览器冒烟会使用临时后端、前端和数据库创建多成员项目及跨日期任务，再验证周次查看、未分配任务、任务改派和统计刷新。按仓库前述说明准备 Python、npm 与 Playwright/Chromium 环境后运行：

```bash
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m orgflow_studio.weekly_workload.smoke
```

## 个人今日清单

在顶栏打开「个人今日清单」，即可按当前工作区选中的成员汇总其负责的未完成任务。清单将任务分为逾期、今天到期和未来 14 天内到期，卡片显示任务及所属项目。完成任务或修改截止日期后，清单会更新；点击所属项目名称可打开该项目中的对应任务。切换顶栏的工作区或成员身份后，清单会对应显示该成员在当前工作区各项目中的任务。

真实浏览器冒烟会启动临时 FastAPI 和前端，创建两个项目及不同截止日期的任务，检查分类，并从清单完成和改期后核对项目任务同步：

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.tmp/playwright-browsers" python -m orgflow_studio.personal_agenda.smoke
```

## 项目任务清单模板

项目任务清单模板可保存重复使用的任务标题、说明、检查项和顺序。模板保存在当前组织空间，可重命名、复制和删除，也可在模板管理界面直接修改任务内容与顺序。新建项目时可预览模板任务、逐项移除、调整负责人和相对截止日期，再一次生成普通项目任务。生成的任务与模板及来源项目相互独立，不复制评论、完成状态或历史活动。系统提供「活动筹备」和「版本发布」两份中文示例模板。

真实浏览器操作可按以下步骤从四项来源任务保存模板并创建新项目。先在「会议纪要行动项」中打开「平台上线准备会」，确认它包含「确认上线清单」「演练回退方案」「检查监控告警」「准备发布通知」四项任务。任务列表可从现有项目筛选和选择任务，保存模板时只会保存勾选项。

1. 打开「项目任务列表」，筛选「平台上线准备会」，点「保存所选任务为模板」，填写名称并勾选四项任务，点「保存模板」。模板会保留各任务的说明、检查项和顺序。
2. 返回「会议纪要」，点「新建项目」，填写名称和开始日 `2030-04-01`，打开「套用模板」并选择刚保存的模板。
3. 在模板预览中点第二项「演练回退方案」旁的「移除任务」，确认只剩三项。将第一项标题改为「新项目套用后的上线检查」，负责人设为当前工作区成员，并把「截止日期偏移」设为 `4`；确认显示 `2030-04-05`。将后两项的偏移分别设为 `6` 和 `8`，确认显示 `2030-04-07` 和 `2030-04-09`。
4. 点「创建项目」，在「项目任务列表」筛选新项目。确认生成三项任务，标题顺序为「新项目套用后的上线检查」「检查监控告警」「准备发布通知」，截止日期依次为 `2030-04-05`、`2030-04-07`、`2030-04-09`，且检查项与对应来源任务一致。
5. 在任务列表进入模板预览并点「管理模板」，修改模板名称、任务说明和顺序后保存。确认刚创建项目中的三项任务内容、顺序和日期不变。可使用「复制模板」和「删除模板」验证副本管理。

真实 Chromium 冒烟会在隔离的临时 SQLite 数据库中准备四项来源任务，再通过浏览器保存模板、取消第二项并创建三项任务。它还会检查生成任务可独立编辑和完成、模板修改不改变已创建项目与来源项目、模板复制和删除，以及服务重启后的模板持久化。运行命令：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt
npm ci
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m playwright install chromium
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python scripts/smoke_project_checklist_templates.py
```

脚本从演示项目保存四项任务的模板，在新项目预览中移除第二项并核验生成的三项任务及相对日期分别为 `2030-04-05`、`2030-04-07`、`2030-04-09`。随后它通过浏览器修改模板并核对既有项目不受影响，重启 FastAPI 后检查模板名称、任务内容、顺序和项目任务快照。脚本使用临时 SQLite 数据库和本地 Chromium，不修改演示数据库。

清单模板可独立使用，无需启用项目日历或工时模块。

## 单项任务模板

单项任务模板适用于跨项目重复使用同一类任务。在「会议纪要行动项」的「项目任务列表」中找到任务，选择「保存为模板」并填写模板名称。具备 `schema:edit` 权限的成员可保存模板。模板按当前组织空间保存，可在该空间的其他项目中复用。保存内容包括标题、任务说明、检查项、默认负责人，以及相对项目开始日的截止日期偏移；完成状态、实际用时、排期和前置关系不会带入模板。

在另一项目的任务创建入口选择已有任务模板，预览并调整标题、说明、检查项、负责人和截止日期后创建任务。模板管理入口可用于编辑、复制和删除已有模板。生成后的任务与模板相互独立，之后可以像普通任务一样继续编辑。

可使用真实浏览器验证从现有任务保存模板，再切换到另一个项目预览、编辑并创建任务：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt
npm ci
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m playwright install chromium
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python scripts/smoke_task_templates.py
```

该流程使用临时 SQLite 数据库，通过 FastAPI、Vite 和 Chromium 操作真实应用。

## 项目任务前置关系

在「项目任务列表」打开任务详情并编辑「前置任务」，选择同一项目中必须先完成的任务，再按原有任务保存流程保存。可以添加多个前置任务；任务不能依赖自身，关系也不能形成循环。任务详情会列出前置任务，点击名称可打开对应任务处理。项目列表会展示前置任务和当前状态：只要仍有前置任务未完成，就标记为「等待前置任务」；所有前置任务完成后会更新为「可开始」。没有前置任务的任务可直接开始。

「项目日历」使用同一批已保存的依赖关系。打开排期任务详情可查看并编辑前置任务，也可点击前置任务名称跳转处理；日历中的任务卡片会标出未解除的阻塞状态。完成上游任务后，任务列表和项目日历都会反映最新状态。

例如，先创建「需求评审」「接口设计」「交互稿」「联调」「验收」五项任务，再设置：接口设计和交互稿依赖「需求评审」；「联调」依赖「接口设计」；「验收」同时依赖「联调」和「交互稿」。完成「需求评审」后，接口设计和交互稿即可开始；「验收」会继续等待其余前置任务。重新打开项目时，已保存的关系仍会保留。

按上文安装 Playwright 和 Chromium 后，可运行以下真实浏览器验证。脚本会启动临时前后端，创建并修改多层前置关系，重新打开项目检查阻塞状态，并在完成上游任务后核对后续任务更新为可开始。

```bash
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m orgflow_studio.task_dependencies.smoke
```

## 其他演示与验证

休假演示使用星云空间中的许星河和周牧野。成员可提交休假申请并跟进状态，具有审批权限的经理可批准或拒绝。休假日期日历和可用情况可查看及导出。工作区目录搜索和组织关系导航可通过下列真实浏览器流程检查：

```bash
python -m orgflow_studio.team_directory.smoke
```

会议行动项 API 的持久化与导出检查需先启动 FastAPI。使用临时数据库和默认地址可运行：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR"
ORGFLOW_DB_PATH="$TMPDIR/orgflow-meetings.sqlite3" uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

另开终端执行：

```bash
ORGFLOW_URL=http://127.0.0.1:8000 python -m orgflow_studio.meeting_actions.smoke
```

重启 API 后，可加 `--verify-last` 检查保存的会议与 Markdown 导出仍然存在。

## 自动化验证

GitHub Actions 会运行前端测试、类型检查、生产构建、后端测试、代码风格检查，以及项目日历、清单模板、单项任务模板、任务前置关系、成员任务负载、成员周负载和个人今日清单等 Chromium 冒烟。主要检查命令如下：

```bash
npm ci
npm test
npx tsc --noEmit -p tsconfig.app.json
npm run build

python -m pip install -r backend/requirements.txt
python -m pip install -r examples/team_time_off/requirements.txt -r examples/meeting_finder/requirements.txt
python -m pip install ruff
ruff check backend --ignore B008,B023,TRY004,F841
ruff check orgflow_studio/time_entries orgflow_studio/task_timeline orgflow_studio/project_timeline orgflow_studio/task_dependencies orgflow_studio/assignee_workload orgflow_studio/project_checklist_templates orgflow_studio/task_templates orgflow_studio/team_time_off orgflow_studio/team_directory orgflow_studio/meeting_finder orgflow_studio/personal_agenda examples/team_time_off examples/meeting_finder scripts/smoke-meeting-finder.py scripts/smoke_project_checklist_templates.py scripts/smoke_task_templates.py
pytest backend/tests -v
python -m pytest -q tests/test_meeting_actions.py
python -m backend.benchmarks.workflow_sim
python examples/team_time_off/smoke.py
python -m orgflow_studio.team_directory.smoke
python scripts/smoke-meeting-finder.py
python -m orgflow_studio.time_entries.smoke
python -m orgflow_studio.project_timeline.smoke
python scripts/smoke_task_templates.py
python -m orgflow_studio.task_dependencies.smoke
python -m orgflow_studio.assignee_workload.smoke
python -m orgflow_studio.weekly_workload.smoke
python scripts/smoke_project_checklist_templates.py
python -m orgflow_studio.personal_agenda.smoke
```

浏览器冒烟需安装 Playwright 和 Chromium；CI 使用 `python -m playwright install --with-deps chromium`。本地 Python 虚拟环境可放在 `$TMPDIR/venv`，浏览器缓存可放在 `$TMPDIR/playwright-browsers`；若机器已有 Playwright 浏览器缓存，可将 `PLAYWRIGHT_BROWSERS_PATH` 指向该目录以复用并避免下载。会议行动项的 CI 冒烟会重启 FastAPI 后再次验证持久化；浏览器流程使用临时数据库和本地前端服务。

## 项目结构

```text
src/
  components/       React 工作台视图
  data/             离线演示数据
  engine/           动态表单、公式、工作流及组织逻辑
  services/         LocalStorage 与 FastAPI 数据网关
  types/            领域模型与接口类型
backend/app/        FastAPI 路由、SQLite 持久化和工作流服务
backend/tests/      后端 API 与流程测试
orgflow_studio/     浏览器与 API 冒烟流程
examples/           冒烟测试依赖与功能示例
scripts/            浏览器冒烟脚本
tests/              会议行动项持久化与导出测试
.github/workflows/  GitHub Actions 持续集成
```

## 许可证

本项目使用 [MIT 许可证](./LICENSE)。
