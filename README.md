# OrgFlow Studio

> 面向组织协同与低代码业务编排的开源工作台，提供多空间数据隔离、动态表单、安全公式计算、审批工作流和团队协作功能。

[![持续集成](https://github.com/zhyzx35607/orgflow-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzx35607/orgflow-studio/actions/workflows/ci.yml)
[![MIT 许可证](https://img.shields.io/badge/许可证-MIT-blue.svg)](./LICENSE)

## 项目简介

OrgFlow Studio 使用 React、TypeScript、FastAPI 和 SQLite。前端可连接持久化后端，也可切换到浏览器 LocalStorage 演示模式。工作台包含组织空间、成员身份、表单与审批工作流等协同功能。

项目任务清单模板适合版本发布、活动筹备和其他重复交付场景。用户可以从真实项目保留任务分组、描述、检查清单和前置依赖，再在新建项目时预览并一次创建整套任务。模板、来源项目和新项目分别保存，便于继续编辑和重复使用。

## 功能亮点

- **动态表单与安全公式**：使用 JSON Schema 定义表单，支持联动显隐、跨字段校验、明细行聚合和确定性 AST 公式计算。前后端均不使用动态代码执行。
- **审批工作流**：通过 DAG 配置串行审批、并行会签、条件路由、退回、转交、撤销和审计轨迹，并可检查 SLA 超时。
- **组织空间与知识卡片**：内置星云智造协同空间和海港生科研究院。角色权限和业务数据按空间隔离，知识卡片可关联表单和流程。
- **会议纪要、议程与行动项**：记录会议、整理会议纪要、维护按顺序排列且注明负责人和预计时长的议题，并将选中文本分派为有负责人和截止日期的行动项。会议纪要、议程、会议邀请和行动项日历可分别导出；行动项日历仅包含设有截止日期的事项。会后摘要支持勾选行动项、调整分享草稿中的负责人和截止日期，并按负责人分组生成可复制的 Markdown 跟进清单。
- **会议时间建议**：依据成员资料中的时区与每周工作时间，查找多人可参加的时间，并导出日历邀请或本地时间说明。
- **休假与团队日历**：成员可提交全天或半天休假申请，具备现有审批权限的经理可审批。月历按团队展示已批准休假和待审批申请；日期可用情况按所选区间统计已批准休假、全天可用人数和半天休假，并可导出 iCalendar 与 CSV。
- **团队目录**：搜索成员、查看汇报关系与团队资料，并通过链接打开相应团队筛选；可将当前筛选结果的组织图导出为独立 SVG，用于文档与汇报分享。
- **项目工时与周报**：会议作为项目、会议行动项作为任务。成员在任务详情中开始或停止计时，也可补录历史记录，并修改或删除本人记录。计时状态会保存，刷新后仍可继续。负责人可从项目导航按自然周和成员查看项目、成员及任务汇总，下载 CSV，并从汇总行打开原任务。沿用项目所在空间的可见范围，工时只记录实际投入，不用于推断绩效，也不涉及考勤或薪资。
- **任务评论与附件**：在任务详情中按时间查看讨论、补充说明和决策，评论显示作者与时间，只有作者可以编辑或删除自己的评论；可上传常见文档和图片，查看附件数量并下载，只有上传者可以删除自己上传的附件。刷新后评论和附件仍保留；项目任务列表显示评论数、最近评论更新时间和未读数，点击讨论入口可直接打开对应任务。
- **项目任务日历**：按周或月查看有截止日期的项目任务，展示标题、负责人和截止日期，并醒目标记已逾期或三天内到期的未完成任务。可按项目和负责人筛选，在日历中调整排期，或打开任务侧栏修改截止日期；若新日期超出当前视图，日历会自动切换到对应日期，并可跳转到原任务详情。
- **工作区任务日历**：从导航打开「任务日历」，按周或月查看工作区内各项目中有截止日期的任务，并以醒目状态区分逾期、即将到期和已完成任务。点击任务可在日历内查看详情、调整开始和结束日期，保存时结束日期会同步为截止日期；也可继续打开原任务。没有截止日期的任务不会显示，可将当前日历范围导出为 ICS 并导入日历应用。
- **项目成员任务负载**：从顶栏按项目和成员查看未完成任务数，以及已逾期和未来 14 天内到期的任务；可从任务链接打开现有详情，调整负责人或状态后刷新负载。任务数量不代表工时或成员实际容量。
- **成员周负载**：按周一至周日查看项目成员的本周未完成任务数、本周截止任务和逾期数量，可按项目、成员和分配状态筛选，并单独列出所选项目范围内全部未分配的未完成任务；可打开任务详情调整负责人或截止日期，保存后刷新统计。任务数量不代表工时或成员实际容量。
- **个人今日清单**：从顶栏集中查看当前成员在多个项目中的逾期、今日和未来 14 天内到期任务，可直接完成任务、调整截止日期，或打开所属项目任务。
- **项目任务清单模板**：在真实项目详情中勾选任务即可另存为模板，模板保留任务分组、描述、检查清单、顺序和前置依赖。新建项目时可选择模板并预览将生成的任务，确认后一次创建整套可编辑任务。新任务从初始状态开始，默认不分配人员、不复制日期，也不会带入评论、工时或运行记录；来源项目、模板和新项目彼此独立。模板支持改名、复制和删除。
- **单项任务模板**可从真实任务保存可复用字段，在其他项目的任务创建流程中预览、编辑并套用。模板按组织空间管理，生成任务的项目状态独立维护。
- **项目任务前置关系**：在任务详情中选择同项目的一个或多个前置任务；任务详情可显示未完成前置数量并提供跳转入口，项目任务列表可筛选等待前置或可以开始的任务。项目日历也会显示未解除的阻塞状态。全部前置任务完成后，任务会进入可开始状态。

## 复制工作流

1. 打开「多级会签与工单流转」，找到要复用的工作流，在其流程拓扑区域点击「复制为新流程」。
2. 副本会作为独立草稿在 DAG 流程设计器中打开，可继续编辑；未保存的修改不会改动原工作流。
3. 完成编辑后点击「保存为新流程」，即可将副本作为独立工作流保存到当前组织空间。

## 快速运行

### 一键启动完整应用

先安装并启动 Docker 引擎，确保 Docker Compose v2 可用；然后在仓库根目录运行：

```bash
docker compose up --build
```

首次构建完成后访问 `http://localhost:8000`。应用使用 FastAPI 和 SQLite，数据库保存在 Compose 命名卷中；按 `Ctrl+C` 停止服务，运行 `docker compose down` 可停止并移除容器，但会保留数据库卷。

### 浏览器离线演示

```bash
git clone https://github.com/zhyzx35607/orgflow-studio.git
cd orgflow-studio
npm ci && npm run dev
```

需要预先安装 Git、Node.js 和 npm。

在浏览器打开 `http://localhost:5173`。页面右上角可切换组织空间和成员身份。离线演示数据保存在浏览器 LocalStorage 中。

### 前后端完整运行

以下示例使用 Python 3.12、Node.js 20 和 npm。从仓库根目录运行以下命令，创建 Python 虚拟环境并安装依赖。`TMPDIR` 未设置时，虚拟环境和临时数据使用仓库的 `.tmp` 目录。

```bash
export TMPDIR="${TMPDIR:-$PWD/.tmp}"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt
npm ci
```

安装后端依赖时会一并安装仓库内的 `orgflow_studio` 包。

在已激活虚拟环境的终端中，从仓库根目录启动后端。

```bash
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

SQLite 默认数据库位于 `backend/data/orgflow.sqlite3`。试用时可以在后端启动命令前加 `ORGFLOW_DB_PATH="$TMPDIR/orgflow.sqlite3"`，使用独立的数据库文件。

另开一个终端，从仓库根目录启动前端。

```bash
ORGFLOW_API_TARGET=http://127.0.0.1:8000 npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

打开 `http://127.0.0.1:5173`，在页面右上角选择「FastAPI 后端网关 (在线)」。如果需要更换后端端口，同时修改前端命令中的 `ORGFLOW_API_TARGET`。

### 日历改期快速体验

以下步骤适用于刚初始化的 FastAPI 示例数据。若已修改示例任务，请按其实际截止日期定位，或使用独立数据库重新体验。

1. 按上文启动前后端，选择「FastAPI 后端网关 (在线)」、组织空间「星云智造协同空间」和成员「林知夏」。
2. 打开顶栏「任务日历」（不是「项目日历」），选择「月视图」，用「上个月」「下个月」定位到 **2026 年 12 月**。点击 **12 月 11 日**的「确认上线清单」，在日历内查看该任务详情；它属于「平台上线准备会」。
3. 点击「调整任务日期」，将「开始日期」设为 `2026-12-23`、「结束日期」设为 `2026-12-25`，再点击「保存排期」。开始和结束日期需同时填写，结束日期不能早于开始日期，也可以为同一天。
4. 保存后，该任务的开始日期为 `2026-12-23`，结束日期和截止日期均为 `2026-12-25`；日历任务随截止日期移到 **12 月 25 日**。跨周或跨月改期时，日历会自动切换到新截止日期所属的周或月。
5. 再次点击「调整任务日期」，输入其他日期后点击「取消」：未保存的输入会丢弃，已保存日期和任务所在日期不变。取消编辑不会删除任务，也不会清除已保存的日期。
6. 刷新浏览器，重新进入「任务日历」并定位到 12 月 25 日，确认日期仍保留；点击「打开原任务」核对同一任务。开始和结束日期复用现有任务字段，不会另外创建任务或引入独立的排期系统。

可在另一个终端读取同一任务的 API 数据，核对页面保存结果。若更换后端端口，请同步修改以下地址：

```bash
curl -fsS 'http://127.0.0.1:8000/api/workspaces/ws_nebula/tasks?actorId=mem_lin' \
  | python -c 'import json, sys; tasks = json.load(sys.stdin); task = next(item for item in tasks if item["id"] == "project_task_seed_nebula"); print(json.dumps({key: task.get(key) for key in ("id", "title", "startDate", "endDate", "dueDate")}, ensure_ascii=False, indent=2))'
```

只有具备任务编辑权限（`schema:edit`）的成员可调整日期；只读成员仍可查看详情和打开原任务，但不能保存改期。离线演示使用浏览器 LocalStorage 保存数据，不使用上述 API。

### 审批工作流下一步负责人冒烟验证

要在真实 FastAPI HTTP 服务中验证审批工单的实际下一步负责人、权限限制、会签流转和重启持久化，可先准备 Python 3 及后端依赖：

```bash
export TMPDIR="${TMPDIR:-$PWD/.tmp}"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt
```

在仓库根目录运行：

```bash
python scripts/smoke_flow_next_action.py --clean
```

脚本会自动选择随机本地端口，启动隔离的 FastAPI 后端和临时 SQLite 数据库，通过真实 HTTP API 创建并提交低金额采购工单，读取接口返回的实际下一步负责人，验证非负责人被拒、负责人初审、实际会签人依次审批、审计记录以及后端重启后的持久化。权限验证使用后端成员和角色授权校验，不涉及登录或 Bearer 令牌。`--clean` 会在结束时删除临时数据库和日志；不带该参数且运行成功时，会保留 `.tmp/flow-next-action-*` 现场。失败时可查看现场目录中的 `backend-first-run.log` 和 `backend-after-restart.log`。

## 时区配置与会议查找

在仓库根目录运行 `docker compose up --build`，构建完成后打开 `http://localhost:8000`，即可使用会议查找。本地依赖安装、离线演示及前后端启动步骤见[快速运行](#快速运行)。

### 配置成员时区与工作时间

1. 在页面右上角选择组织空间，打开团队目录（`Team Directory`），点击需要配置的成员。
2. 在成员详情的排期偏好（`Scheduling preferences`）中填写时区（`Timezone`），使用有效的 IANA 时区标识，例如 `Asia/Shanghai`、`Europe/London` 或 `America/New_York`。
3. 在每周工作时间（`Weekly working hours`）中勾选工作日，并为每天设置当地时间的开始与结束时刻。取消勾选表示当天休息。
4. 点击保存排期偏好（`Save scheduling preferences`），再为其他参会成员完成配置。

默认时区为 `Asia/Shanghai`，默认工作时间为周一至周五 `09:00–17:00`。配置按组织空间和成员分别保存在当前浏览器的 LocalStorage 中，刷新后可继续使用。

### 查找跨时区会议时间

1. 从顶栏打开会议查找（`Meeting Finder`），在参会人（`Attendees`）中勾选当前空间的参会成员。
2. 在会议时长（`Meeting duration`）中选择时长，支持 30、45、60、90 或 120 分钟。
3. 设置开始日期（`Start date`）和结束日期（`End date`），结束日期应晚于或等于开始日期。日期范围按当前浏览器的时区解释，页面会显示所用时区。
4. 在自动更新的建议时间（`Suggested times`）中查看并选择候选时间。每个候选项会显示各位参会人的当地日期、起止时间和时区偏移，换算会根据会议日期处理夏令时。

工作时间匹配（`Working-hour match`）表示会议完整落在参与工作时间匹配的成员各自的工作时段内。没有共同工作时段时，页面会提示并列出非工作时间折中方案（`Off-hours compromise`）。候选时间依据成员资料中的工作时间计算，实际日历空闲情况需由参会人确认。

如需放宽某位成员的工作时间约束，可勾选其姓名下的忽略工作时间限制（`Exclude working hours`）。搜索会使用其余成员的工作时间，该成员仍会显示当地时间并保留在邀请名单中。

### 导出与分享邀请

选择候选时间后，可使用页面下方的两个按钮。

- 下载 ICS 邀请（`Download ICS invitation`）可获取 `.ics` 日历邀请，并导入支持 iCalendar 的日历应用。文件以当前成员身份作为组织者，包含全部已选参会人、UTC 起止时间和暂定状态（`TENTATIVE`）。
- 复制邀请文本（`Copy invitation message`）可复制纯文本邀请，其中包含会议时长、每位参会人的当地日期与时间、时区信息，以及工作时间匹配排除标记，可粘贴到邮件或聊天中请参会人确认。

### 浏览器冒烟验证

在已激活的 Python 虚拟环境中，从仓库根目录安装依赖并运行验证。虚拟环境的创建步骤见[前后端完整运行](#前后端完整运行)。

```bash
npm ci
python -m pip install -r backend/requirements.txt -r examples/meeting_finder/requirements.txt
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.tmp/playwright-browsers"
python -m playwright install chromium
python scripts/smoke-meeting-finder.py
```

脚本会自动启动 Vite 和真实 Chromium，验证三个时区的成员配置、刷新持久化、夏令时切换前后的时间匹配、工作时间排除，以及 ICS 下载和邀请文本复制。

## 会议议程

从顶栏打开「会议纪要行动项」，在会议列表中选择一份会议纪要即可查看和维护议程。议题可填写标题、负责人和预计分钟数，也可编辑内容并调整顺序；会议详情会按议程顺序显示议题。

点击「导出议程 Markdown」可将议程下载为单独的 Markdown 文件。有议题时，文件会按顺序列出议题、负责人和预计分钟数；没有议题时，页面显示空议程提示，导出的文件会包含「暂无议题」。议程文件与原有会议纪要 Markdown 导出和会议邀请 `.ics` 相互独立。

### 浏览器冒烟验证

确保已安装 Node.js、npm 和 Python 3，并在仓库根目录运行以下命令。

```bash
python -m pip install -r backend/requirements.txt -r examples/meeting_finder/requirements.txt
npm ci
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
python scripts/smoke_meeting_agenda.py
```

脚本会启动隔离的临时 SQLite 后端、Vite 和 Chromium，检查议题的创建与编辑、排序后的刷新持久化、议程页面内容和 Markdown 导出，并验证空议程提示及其导出内容。运行前请确认该缓存已包含 Playwright 所需版本的 Chromium；如 Chromium 位于其他缓存目录，请将 `PLAYWRIGHT_BROWSERS_PATH` 指向该目录。

## 会议会后摘要分享

会议组织者和参会成员可将已保存的会议内容整理为跟进清单，复制到聊天或邮件中确认分工。

1. 从顶栏打开「会议纪要行动项」，在会议列表中选择已有会议，在「会后摘要」区域点击「预览分享摘要」。
2. 在「选择要分享的行动项」中勾选需要跟进的事项。初次打开时默认全选，也可使用「全选行动项」或「清空选择」批量调整。
3. 为各项选择负责人、填写截止日期。这些调整保存在本次分享草稿中，「按负责人分组预览」会即时更新。
4. 检查「可复制的摘要文本」，确认后点击「复制摘要」，再粘贴到聊天或邮件中。

摘要包含已保存的会议标题、日期、纪要和 Markdown 跟进清单。清单按负责人分组，以勾选框列出所选行动项及负责人、截止日期，并附上对应纪要原句、会议编号和行动项编号，便于回查来源。缺少负责人时显示「未分配（待确认）」，缺少截止日期时显示「待确认」。没有行动项的会议也可复制标题、日期和纪要，跟进清单会显示中文空状态。

如果浏览器阻止剪贴板写入，页面会选中只读摘要文本，并提示手动复制。

### 会后跟进清单浏览器冒烟

在仓库根目录运行下面一条命令。需要 Node.js、npm、Python 3.10 及以上版本、已启用的 Python 虚拟环境，以及与 Playwright 版本匹配的已有 Chromium 缓存。`PLAYWRIGHT_BROWSERS_PATH` 指向已有浏览器缓存，默认使用 `$HOME/.cache/ms-playwright`。也可设置 `PLAYWRIGHT_EXECUTABLE_PATH` 指定已有 Chromium 可执行文件。虚拟环境的准备步骤见[前后端完整运行](#前后端完整运行)。

```bash
python -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt && npm ci && PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}" ORGFLOW_FOLLOWUP_SMOKE_OUTPUT_DIR="${TMPDIR:-/tmp}/meeting-followup-checklist" python scripts/smoke_meeting_followup_checklist.py
```

脚本会启动临时 SQLite、FastAPI、Vite 和真实 Chromium，验证行动项勾选、负责人及期限调整、分组清单、摘要复制、剪贴板受限时的手动复制和空状态。截图、`checklist.md`、`review.json` 与服务日志保存在 `${TMPDIR:-/tmp}/meeting-followup-checklist`。可通过 `ORGFLOW_FOLLOWUP_SMOKE_OUTPUT_DIR` 或 `--output-dir` 指定输出目录，完整参数见 `python scripts/smoke_meeting_followup_checklist.py --help`。CI 会上传同一流程的截图与验证输出，实际验收断言与本地浏览器证据见[会议会后跟进清单浏览器验收说明](docs/meeting-followup-checklist-verification.md)。

### 真实浏览器精简冒烟

在仓库根目录、已启用的 Python 环境中安装依赖，并准备 npm 包。保留已设置的 `PLAYWRIGHT_BROWSERS_PATH`；若 Chromium 缓存在其他目录，请将变量指向该已有缓存，无需安装或下载浏览器。

```bash
python -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt
npm ci
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
python scripts/smoke_meeting_share_summary.py
```

## 导出会议行动项日历

先在页面右上角切换到 FastAPI 后端模式，再从顶栏打开「会议纪要行动项」，并在左侧会议列表中选择一份已有会议。在会议详情的行动项区域点击「导出 ICS」，即可下载该会议的 `.ics` 日历文件。文件仅包含已设置截止日期的行动事项，并按各自截止日期生成全天日历事项；没有截止日期的事项会跳过。下载后可将文件导入支持 iCalendar 的日历应用。该文件与会议邀请 ICS 不同，只列出行动事项；如果所选会议没有任何带截止日期的行动事项，页面会显示中文提示且不会下载空日历文件。

## 组织图 SVG 导出

打开团队目录（`Team Directory`）页面，点击标题区的「导出 SVG」，即可下载当前筛选范围的组织图，无需先选中成员或进入独立页面。筛选结果为空时，导出按钮不可用。

导出范围仅包含当前工作区中符合搜索词（`query`）、团队（`team`）、地点（`location`）和技能（`skill`）筛选的成员，不会自动补入已被筛选排除的经理。图中保留成员姓名、岗位，以及导出成员之间原有的直接汇报关系；经理不在导出范围内时，不会跨级补连。SVG 不包含邮箱、电话等联系方式，可直接在浏览器中独立打开，也可用于文档和汇报分享。

### 精简验证

在仓库根目录、已启用的 Python 环境中安装依赖，并复用本机已有的 Playwright Chromium。保留已设置的 `PLAYWRIGHT_BROWSERS_PATH`；若浏览器保存在其他目录，请将其指向已有缓存，无需重复下载。

```bash
npm ci
python -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
python scripts/smoke_org_chart_export.py
```

脚本会启动真实 Vite 服务和 Chromium，在临时三层组织中下载 SVG，核对姓名、岗位和汇报连线，并在浏览器中打开导出文件验证其可独立查看。

需要保留已验证的虚构组织样例时，可运行 `python scripts/smoke_org_chart_export.py --artifacts-dir .tmp/org-chart-samples`，或设置 `ORGFLOW_SMOKE_ARTIFACTS_DIR` 后运行原命令。仅复制三份 SVG，不保留临时数据库、浏览器存储或联系方式。提交 `003dddf` 的完整差异、逐项检查审计、实际 CI 输出和生成样例见 `docs/reviews/org-chart-export/README.md`。

## 项目工时与周报

在任一任务详情中可开始计时；完成后停止计时并填写工作说明。需要补记时，可输入工作日期、分钟数和说明。正在计时的任务会在刷新后保留，停止后会保存实际时长。成员可修改或删除自己的已完成记录。

从项目导航打开「项目工时与周报」，切换自然周并按成员筛选，查看当前项目范围内各项目、成员和任务所花时间。下载 CSV 会使用当前日期与成员筛选结果，并包含相应汇总；点击汇总行可打开原任务。项目及任务继承所在组织空间的可见范围。

星云空间的「平台上线准备会」项目及「确认上线清单」任务包含两名成员的原创演示记录。林知夏在 2026-12-07 记录核对试点上线清单 55 分钟，周牧野在 2026-12-08 记录复查发布检查项 40 分钟。后端 SQLite 和离线 LocalStorage 演示模式均提供这两条记录，可直接查看成员、任务和周报汇总。

要在真实应用中验证开始与停止计时、刷新恢复、历史补录、本人修改和删除，以及周次与成员筛选、CSV 下载，可安装浏览器冒烟依赖并运行：

```bash
export TMPDIR="${TMPDIR:-$PWD/.tmp}"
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

从项目导航打开「项目日历」，选择项目后可在周视图和月视图间切换，也可按负责人筛选。日历同时展示项目任务和项目里程碑，任务卡片包含标题、负责人和截止日期，里程碑卡片包含名称和目标日期；未完成且已逾期或三天内到期的任务会醒目标记。任务有开始和结束日期时，日历同时显示排期范围；尚未安排的任务会列在侧栏。

点击任务会打开日历内的任务详情，点击里程碑会进入对应项目详情。任务侧栏可修改截止日期、开始日期和结束日期；拖动任务可调整其截止日期或排期范围，并立即同步到现有任务记录。结束日期不能早于开始日期，需要取消任务排期时可在侧栏清除开始和结束日期。选择「打开原任务」或「打开项目」会进入对应的现有详情，任务列表和日历读取同一任务记录。任务日期属于排期信息，与项目工时记录的实际投入相互独立。

要在真实 Chromium 浏览器中创建三条项目任务、拖动改期、刷新核对日期，并检查只读成员权限，可安装浏览器依赖后运行：

```bash
export TMPDIR="${TMPDIR:-$PWD/.tmp}"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt
npm ci
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m playwright install chromium
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m orgflow_studio.project_calendar.smoke
```

冒烟流程通过会议纪要页面新建项目任务并创建项目里程碑，再进入项目日历检查周/月视图、负责人筛选、临近截止标记、项目详情跳转、未排期列表、任务截止日期和排期拖动、刷新持久化及只读账号下的展示。它使用临时 SQLite 数据库，不会改动演示数据。

## 工作区任务日历

从导航打开「任务日历」，可在周视图和月视图间切换，查看工作区所有项目中有截止日期的任务。周视图采用周一至周日的自然周，使用「上一周」「本周」「下一周」导航；月视图使用「上个月」「本月」「下个月」导航。任务仅显示在截止日期所属的日期单元格中，逾期、3 天内到期和已完成任务有不同状态标记；没有截止日期的任务不会列入日历。

点击任务卡片会在日历内打开详情，无需先跳到其他页面。有编辑权限的成员可点击「调整任务日期」，修改开始日期和结束日期，然后「保存排期」或「取消」。保存使用现有任务更新操作，一次写入开始日期、结束日期及与结束日期相同的截止日期；周/月视图和 ICS 仍按截止日期展示，不会变为独立的排班或资源调度系统。跨周或跨月保存后会自动切换到新截止日期；同时清空开始和结束日期仅取消排期，保留原截止日期。取消只丢弃未保存的修改；保存失败时保留输入并显示未保存提示，可继续修改或重试。通过「打开原任务」仍可进入原有任务详情，修改后的记录与日历一致。完整示例见[日历改期快速体验](#日历改期快速体验)。

### 导出任务日历 ICS

按[前后端完整运行](#前后端完整运行)启动 FastAPI 和 Vite 后，在页面右上角选择「FastAPI 后端网关 (在线)」，再从顶栏打开「任务日历」。使用周/月视图及日期导航选择要分享的范围，点击「导出 ICS」下载 `.ics` 文件。

导出范围为当前周/月网格，包括月视图显示的相邻月份日期；仅导出范围内有截止日期的任务。每项以截止日期为全天事项的开始日期，结束日期设为次日且不包含该日；描述包含任务 ID、所属会议、负责人和来源，便于回查原任务。范围内没有可导出的任务时，页面会显示提示并下载不含事件的空日历文件。

将文件导入支持 iCalendar 的日历应用即可在桌面或手机查看：桌面端可在日历应用中选择导入 `.ics` 文件；手机端可将文件保存或发送到设备后，从文件预览中使用系统提供的日历导入/添加选项。各应用的导入入口有所不同；若手机日历不支持直接导入，可先在对应日历服务的桌面网页端导入，再同步到手机。下载文件是导出时的任务快照，不是日历订阅；后续任务变更不会自动更新已导入的事项。

在完成[安装与临时目录](#安装与临时目录)中的依赖安装并准备好可复用的 Playwright Chromium 后，可从仓库根目录运行任务日历 ICS 浏览器冒烟：

```bash
python scripts/smoke_orgflow_calendar_ics_export.py
```

该冒烟会启动临时 FastAPI、Vite 和 Chromium，验证日历范围、ICS 下载内容以及空范围时下载合法的空日历文件；不会改动演示数据库。

### 安装与临时目录

使用 Python 3.12、Node.js 20、npm 和已有的 Chromium。在仓库根目录运行以下命令，导出可写的 `TMPDIR` 并安装后端和冒烟依赖。虚拟环境、构建缓存和临时数据保存在 `$TMPDIR`。将 `PLAYWRIGHT_BROWSERS_PATH` 指向已有的 Chromium 缓存，默认使用 `$HOME/.cache/ms-playwright`。

```bash
export TMPDIR="${TMPDIR:-/tmp/orgflow-task-calendar-recovery}"
export PIP_CACHE_DIR="$TMPDIR/pip-cache"
export npm_config_cache="$TMPDIR/npm-cache"
export NODE_COMPILE_CACHE="$TMPDIR/node-cache"
export PYTHONPYCACHEPREFIX="$TMPDIR/pycache"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
export PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
mkdir -p "$TMPDIR/fixtures" "$TMPDIR/evidence"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python3 -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt
npm ci
```

### 真实服务与页面操作

从仓库根目录启动 FastAPI 后端和 Vite 前端。两个终端中的 `$TMPDIR` 应与安装时一致。

在第一个终端启动后端。

```bash
export TMPDIR="${TMPDIR:-/tmp/orgflow-task-calendar-recovery}"
export PYTHONPYCACHEPREFIX="$TMPDIR/pycache"
mkdir -p "$TMPDIR/fixtures"
ORGFLOW_DB_PATH="$TMPDIR/fixtures/task-calendar.sqlite3" \
  "$TMPDIR/venv/bin/python3" -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

在第二个终端启动前端。

```bash
export TMPDIR="${TMPDIR:-/tmp/orgflow-task-calendar-recovery}"
export npm_config_cache="$TMPDIR/npm-cache"
export NODE_COMPILE_CACHE="$TMPDIR/node-cache"
ORGFLOW_API_TARGET=http://127.0.0.1:8000 \
  npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

打开 `http://127.0.0.1:5173`，在右上角选择「FastAPI 后端网关 (在线)」，再点击顶栏「任务日历」。按截止日期切换到任务所属周或月，查看任务状态并点击任务卡片打开详情。如果后端端口已被占用，请修改后端命令的 `--port`，并同步修改前端的 `ORGFLOW_API_TARGET`。

### 日历改期验证

完成[安装与临时目录](#安装与临时目录)中的依赖安装并准备好已有 Chromium 后，可在仓库根目录运行定向组件、网关测试和类型检查，再运行真实浏览器改期冒烟：

```bash
npm test -- src/components/TaskDueCalendarView.test.tsx src/services/gateway.projectTaskSchedule.test.ts
npx tsc --noEmit -p tsconfig.app.json
python scripts/smoke_orgflow_calendar_reschedule.py
```

新冒烟会使用隔离 SQLite 数据库和随机本地端口启动 FastAPI、Vite 与真实 Chromium，不需要提前手工启动服务，也不会修改演示数据库。脚本检查跨周、跨月的单日及多日改期，一次 PATCH 同步开始、结束和截止日期，新旧日期位置与周/月视图，取消后零写入，网络失败保留草稿，以及刷新、重新进入日历和原任务详情后的页面、API、SQLite 一致性；预期断网单独计数，其他浏览器错误、页面异常或 HTTP 5xx 会使检查失败。

运行时必须已设置可写的 `TMPDIR`。证据默认保存在 `$TMPDIR/orgflow-calendar-reschedule-<UTC 时间戳>`；也可用 shell 变量 `ORGFLOW_CALENDAR_RESCHEDULE_OUTPUT_DIR` 配合 `--output-dir` 显式指定目录：

```bash
export ORGFLOW_CALENDAR_RESCHEDULE_OUTPUT_DIR="$(mktemp -d "$TMPDIR/orgflow-calendar-reschedule.XXXXXX")"
python scripts/smoke_orgflow_calendar_reschedule.py \
  --output-dir "$ORGFLOW_CALENDAR_RESCHEDULE_OUTPUT_DIR"
```

输出目录必须是当前 `$TMPDIR` 下的独立子目录，已有目录须为空；可用 `--browser-executable` 复用已有 Chromium 可执行文件，脚本不会下载浏览器或安装依赖。运行结果以退出码和 `report.json` 的 `status` 为准，目录还会保留 `smoke.log`、后端和 Vite 日志、截图、`trace.zip`、浏览器及请求记录、阶段快照和临时数据库。`public-report.json` 是供分享的脱敏摘要；原始日志、trace 和数据库应保留在本地。完整参数可运行 `python scripts/smoke_orgflow_calendar_reschedule.py --help` 查看。原任务日历、ICS 和 CI 恢复验证入口保持不变。

### 浏览器冒烟与当前 CI 恢复

完成依赖安装后，在已激活虚拟环境的终端中从仓库根目录运行恢复验证。脚本会启动 FastAPI、Vite 和已有的 Chromium，并在 `$TMPDIR` 下创建临时数据库。

```bash
python3 scripts/smoke_orgflow_task_calendar_recovery.py
```

恢复脚本会先运行原任务日历冒烟，再通过任务详情修改标题和截止日期并完成任务。它返回日历检查结果，对照页面、API 和 SQLite 验证其他任务的数据及周、月、年边界。

脚本会打印证据目录，默认为 `$TMPDIR/orgflow-calendar-recovery-<UTC 时间戳>`，其中包含 `report.json`、`smoke.log`、后端和 Vite 日志、截图、阶段快照及临时 SQLite 数据库。使用 `--output-dir` 可指定 `$TMPDIR` 下的独立目录，已有目录须为空。使用 `--browser-executable` 可指定已有的 Chromium 可执行文件。

也可单独运行原冒烟。它同样支持 `--browser-executable`，退出时会停止服务并清理临时数据库和服务日志。

```bash
set -o pipefail
python3 scripts/smoke_task_calendar.py 2>&1 | tee "$TMPDIR/evidence/task-calendar-smoke.log"
```

任务日历按周一至周日正确划分自然周。原冒烟固定在本周查找任务，即使任务的截止日期落在相邻周。修复后的冒烟按截止日期导航到所属周或月，再核对任务数量、日期单元格、状态、无截止日期任务的过滤和详情跳转。历史失败日志和复现步骤见 [任务日历恢复诊断](docs/task-calendar-recovery-evidence/diagnosis.md)。

提交 `8e0775b61b2047fcae019ac54d9262734aead42a` 对应的远端 CI 已通过，运行记录见 [CI #215](https://github.com/zhyzx35607/orgflow-studio/actions/runs/50734035694)。

### 完整工作流复跑与只读审计

团队目录和项目日历冒烟要求 `PLAYWRIGHT_BROWSERS_PATH` 解析后的缓存根目录位于工作区内。下例使用已有的 `$PWD/.tmp/playwright-browsers`，其中各版本目录可以通过符号链接复用已有的 Chromium。

在已激活虚拟环境的终端中从仓库根目录运行以下命令。执行器逐字运行 `.github/workflows/ci.yml` 中适用的验证命令，包括浏览器冒烟和 Pages 构建。浏览器准备阶段复用缓存与主机已有的系统依赖，在 `result.json` 中记为 `preparation=existing-browser-reused`。结果还记录工作流声明的 `workflowEnv` 和本地实际使用的 `effectiveEnv`。仿真步骤会重新生成 `docs/workflow-stress-report.md`，可在独立检出目录复跑以保留当前文件。GitHub 托管动作和实际 Pages 部署见远端运行记录。

```bash
set -o pipefail
python3 -m pip install PyYAML
mkdir -p "$TMPDIR/evidence"
WORKFLOW_OUTPUT_DIR="$(mktemp -d "$TMPDIR/evidence/workflow.XXXXXX")"
PLAYWRIGHT_BROWSERS_PATH="$PWD/.tmp/playwright-browsers" \
  python3 docs/task-calendar-recovery-evidence/tools/run_workflow.py \
  --repo "$PWD" --output-dir "$WORKFLOW_OUTPUT_DIR" \
  2>&1 | tee "$TMPDIR/evidence/workflow.log"
```

本次验证主机上的长路径 `TMPDIR` 导致 Chromium 1260 无法创建 `SingletonSocket`。上述执行器沿用调用者的 `TMPDIR`。交付审计中的复跑使用了外部启动适配，将 Chromium 进程的 `TMPDIR` 和 `XDG_RUNTIME_DIR` 设为 `/proc/<父进程 PID>/fd/<文件描述符>` 短路径，对应目录位于原 `TMPDIR` 内。

共享主机的 `8000` 端口被占用时，可给执行器追加 `--isolate-fixed-port`。该选项需要 Linux 的 `unshare`、`ip` 和网络命名空间权限，供固定端口的重启冒烟使用。

在仓库根目录运行只读审计，可导出基线文件清单和原冒烟脚本的完整差异。

```bash
AUDIT_OUTPUT_DIR="$(mktemp -d "$TMPDIR/evidence/preservation.XXXXXX")"
python3 docs/task-calendar-recovery-evidence/tools/audit_preservation.py \
  --output-dir "$AUDIT_OUTPUT_DIR"
```

完整日志、截图、逐项断言和文件审计见 [任务日历恢复交付审计](docs/task-calendar-recovery-evidence/audit.md)。

## 项目成员任务负载

打开顶栏的「成员任务负载」，可查看当前工作区各项目成员的未完成任务数量和近期到期任务，成员按未完成任务数从高到低排列。未完成数量统计所有未完成任务；近期任务列表只显示有截止日期、已逾期或未来 14 天内到期的未完成任务，因此没有截止日期的任务仍计入数量。可按项目和成员筛选，也可选择「全部项目」或「全部成员」对比分配情况。这里的任务数量不代表工时或成员实际容量。

点击任务标题会打开现有任务详情。可在详情中调整负责人或任务状态并保存；返回成员任务负载后会重新读取任务数据，也可点击「刷新」主动更新，改派的任务计入新负责人成员，已完成的任务从未完成统计和近期到期列表中移除。

真实浏览器冒烟会启动临时后端和前端，创建示例项目与任务，按成员检查未完成数量和近期任务，通过任务链接修改负责人及状态，再验证筛选和视图更新：

```bash
export TMPDIR="${TMPDIR:-$PWD/.tmp}"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt
npm ci
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m playwright install chromium
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers" python -m orgflow_studio.assignee_workload.smoke
```

该冒烟使用真实 FastAPI、Vite 和 Chromium，不依赖模拟服务；服务启动最多等待 90 秒，API 请求超时为 15 秒，浏览器操作和页面导航超时均为 60 秒，切换 FastAPI 网关等待工作区快照最多 60 秒。任一超时都会令冒烟失败，并在退出时停止临时服务、清理临时数据库和日志；服务启动失败时，错误信息会附带对应服务日志。

## 成员周负载

从顶栏打开「成员周负载」，可按项目、成员或分配状态筛选，并用「上一周」「下一周」切换自然周（周一至周日）。成员卡片显示本周未完成任务数、本周截止任务数和全部未完成任务数，同时列出相关任务的项目及截止日期。截止日在所选周内，或项目时间线排期与所选周相交的未完成任务会计入本周负载；查看当前周时还会显示全部已逾期未完成任务的数量，不限于本周截止的任务。负载以任务数量统计，不代表工时或成员实际容量。

分配状态可选「全部」「已分配」「未分配」：「全部」同时展示成员汇总和未分配任务，「已分配」仅展示成员汇总，「未分配」仅展示未分配列表并停用成员筛选。成员筛选只作用于成员卡片，不影响未分配列表。「未分配任务」列表汇总所选项目范围内没有有效负责人的未完成任务，不受周次筛选限制，也包含没有截止日期的任务。

点击成员汇总或未分配列表中的任务会打开原有任务详情，可修改负责人、截止日期或任务状态。保存后点击「返回成员周负载查看最新统计」，视图会保留项目、成员、分配状态和周次筛选并重新读取任务数据，也可点击「刷新」主动更新；改派会同步调整相关成员的待办数，已完成的任务不再计入负载，改期后按更新的截止日期和时间线排期重新计算各周负载。

真实浏览器冒烟会使用临时后端、前端和数据库创建多成员项目及跨日期任务，再验证成员与分配状态筛选、周次查看、未分配任务、任务改派与改期后的刷新和持久化。按仓库前述说明准备 Python、npm 与 Playwright/Chromium 环境后运行：

```bash
PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}" python scripts/smoke_team_capacity.py
```

## 个人今日清单

在顶栏打开「个人今日清单」，即可汇总当前工作区和当前成员负责的未完成任务。清单按浏览器本地日期分为「逾期」「今天」和「即将到期」（未来 14 天内），并显示任务所属项目与截止日期；没有截止日期的任务不会列入清单。点击任务前的圆形按钮可直接完成任务，选择新的日期后点「改期」可更新截止日期。点击项目名称会打开所属项目并定位到该任务。切换顶栏中的工作区或成员身份后，清单会显示对应成员在该工作区各项目中的任务；完成或改期后，项目任务列表中的状态和日期也会同步更新。

真实浏览器冒烟会启动临时 FastAPI、前端和隔离数据库，在两个项目中创建当前成员的逾期、今日和近期任务，并加入远期任务及其他成员任务作为排除项。Chromium 会检查分组和项目名称，直接完成今日任务、将逾期任务改期到未来，再点击项目名称跳转并核对项目任务中的完成状态和新截止日期。无需准备或替换模拟数据。先按前文安装 Python 依赖、npm 包及 Chromium，然后运行：

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.tmp/playwright-browsers" python -m orgflow_studio.personal_agenda.smoke
```

## 项目任务清单模板

项目任务清单模板用于把经常重复的项目结构保存下来。模板记录任务分组、标题、描述、检查清单、原有顺序和前置依赖。保存时只复制结构，不复制完成状态、评论、工时、运行记录或其他项目活动。模板按组织空间保存，支持改名、复制和删除。

在项目详情的「项目任务列表」中点「保存所选任务为模板」，填写名称并勾选要保留的任务即可。保存后可在模板管理入口编辑任务内容和顺序。模板属于独立数据，修改模板不会改变来源项目，也不会改变已经套用模板创建的项目。

新建项目时打开「套用模板」，选择模板即可查看创建预览。预览会列出任务分组、描述、检查清单和依赖关系，并明确提示人员默认不分配、日期默认不复制，新任务会从初始状态开始。确认后调用现有项目和任务创建流程生成普通任务。用户可以在确认前移除任务、调整名称和分组、补充负责人或日期，创建后仍可像普通任务一样编辑。

### 重复交付示例

下面示例把一次版本发布项目保存为模板，再创建下一次版本发布项目。它是示例配置，不是初始演示数据：演示项目「平台上线准备会」默认只有「确认上线清单」一项任务及两条检查项。要按此示例操作，请先在该项目中创建「确认发布范围」「执行发布前验证」「检查监控告警」三项任务，设置相应检查清单，将前两项归入「发布准备」、最后一项归入「上线后跟踪」，并设置「检查监控告警」依赖「执行发布前验证」。

1. 打开项目「平台上线准备会」的「项目任务列表」，仅勾选「发布准备」分组中的「确认发布范围」「执行发布前验证」和「上线后跟踪」分组中的「检查监控告警」，不要勾选默认种子任务「确认上线清单」。选择「保存所选任务为模板」，填写「版本发布清单」并保存。
2. 在新建项目页面填写项目名称「2027 年 1 月版本发布」，打开「套用模板」并选择「版本发布清单」。预览会显示三项任务、原有分组、每项检查清单以及「检查监控告警」依赖「执行发布前验证」的关系，同时提示人员和日期为空、任务状态为未开始。
3. 确认预览后创建项目。打开新项目逐项检查任务标题、描述、分组、检查清单和依赖关系，确认任务均为初始状态，且没有来源项目的评论或运行记录。
4. 在新项目中完成「确认发布范围」，再修改新项目中的任务标题或检查项。回到来源项目核对原任务仍保持原样，说明两个项目相互独立。
5. 在模板管理中将「版本发布清单」改名或删除，重启应用后重新打开新建项目，确认已创建项目不受影响，仍可使用其他模板创建项目。

真实 Chromium 冒烟会在隔离的临时 SQLite 数据库中运行独立流程：添加三项来源任务，与种子任务一同保存为四项模板；检查来源模板快照和预览中的分组与前置依赖；移除一项并创建三项任务后，检查生成任务的分组与依赖；再验证检查项、负责人、截止日期、任务编辑与完成、模板改名和排序、复制与删除、后端重启后的模板结构持久化，以及来源项目和已创建项目不受模板编辑影响。准备 Python 依赖、npm 包及 Chromium 后运行：

```bash
export TMPDIR="${TMPDIR:-$HOME/.cache/orgflow-studio-tmp}"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
. "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt
npm ci
PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}" python3 scripts/smoke_project_checklist_templates.py
```

清单模板可独立使用，无需启用项目日历或工时模块。

## 单项任务模板

单项任务模板适用于跨项目重复使用同一类任务。在「会议纪要行动项」的「项目任务列表」中找到任务，选择「保存为模板」并填写模板名称。具备 `schema:edit` 权限的成员可保存模板。模板按当前组织空间保存，可在该空间的其他项目中复用。保存内容包括标题、任务说明、检查项、默认负责人，以及相对项目开始日的截止日期偏移；完成状态、实际用时、排期和前置关系不会带入模板。

在另一项目的任务创建入口选择已有任务模板，预览并调整标题、说明、检查项、负责人和截止日期后创建任务。模板管理入口可用于编辑、复制和删除已有模板。生成后的任务与模板相互独立，之后可以像普通任务一样继续编辑。

## 项目任务前置关系

从项目导航打开「项目任务列表」，筛选项目并展开任务详情，在「前置任务」多选框中选择同一项目里必须先完成的任务，再保存。可以添加多个前置任务；取消选择并保存即可移除关系。详情会显示未完成前置数量，列出前置任务及其当前完成状态，点击名称即可打开对应任务处理。任务不能依赖自身，关系也不能形成循环；所有前置任务都完成后，后续任务才会解除阻塞。

项目任务列表会展示前置任务和开始状态。仍有未完成前置任务时标记为「阻塞中，等待前置任务」，全部完成后更新为「可开始」；没有前置任务的任务可直接开始。可使用「等待前置」和「可以开始」筛选聚焦当前可处理的任务，也可使用「依赖顺序」查看前置任务在先、后续任务在后的执行顺序；任务行中的前置任务名称可直接打开对应任务。

前置关系用于提示任务的开始条件，不会自动修改任务进度。解除阻塞后，任务只会显示为可开始，仍由用户按实际工作情况将任务状态改为进行中或已完成。完成前置任务会实时更新后续任务的阻塞提示和列表筛选结果。

「项目日历」使用同一批已保存的依赖关系。打开排期任务详情可查看并编辑前置任务，也可点击前置任务名称跳转处理；日历中的排期卡片会标出未解除的阻塞状态，并提供前置任务入口。任务列表、任务详情和日历读取相同的前置关系，完成上游任务后都会反映最新状态。

例如，先创建「需求评审」「接口设计」「交互稿」「联调」「验收」五项任务，再设置：接口设计和交互稿依赖「需求评审」；「联调」依赖「接口设计」；「验收」同时依赖「联调」和「交互稿」。完成「需求评审」后，接口设计和交互稿即可开始；「验收」会继续等待其余前置任务。重新打开项目时，已保存的关系仍会保留。

按上文安装 Playwright 和 Chromium 后，可运行以下真实浏览器验证。脚本会启动临时前后端，创建并修改设计、开发、验收三项任务的前置关系，检查初始可开始状态、完成设计后的筛选与进度，再刷新页面并重启 FastAPI 验证 SQLite 中的关系和状态恢复。

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.tmp/playwright-browsers" python -m orgflow_studio.task_dependencies.smoke
```

## 任务评论与附件

从项目导航打开「项目任务列表」，选择任务查看详情，即可连续记录讨论、补充说明和决策。评论按时间先后排列，并显示作者和发布时间；打开详情会更新当前成员的未读状态，只有评论作者可以编辑或删除自己的评论。任务列表中的讨论入口显示评论数、最近评论更新时间和未读数，点击即可直达对应任务讨论。上传常见文档或图片后，附件会列在任务详情中，可查看附件数量、上传者、上传时间和文件大小并下载；只有上传者可以删除自己上传的附件。项目日历也可进入相应任务详情，继续查看该任务的评论与附件。

评论和附件按所选运行模式保存在项目任务中：FastAPI 模式写入 SQLite，LocalStorage 演示模式保存在当前浏览器，不会自动同步到后端。发表评论或上传文件后刷新页面，仍可查看评论并下载附件。按快速运行段落安装后端依赖、npm 包和 Playwright/Chromium 后，可查看简体中文命令帮助：

```bash
python -m orgflow_studio.task_comments_attachments.smoke --help
```

真实浏览器烟测命令为：

```bash
export TMPDIR="${TMPDIR:-$PWD/.tmp}"
mkdir -p "$TMPDIR"
PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}" python -m orgflow_studio.task_comments_attachments.smoke
```

## 其他演示与验证

### 员工请假与主管审批

请假演示使用「星云智造协同空间」中的虚构成员许星河和周牧野。先按“前后端完整运行”创建并启用独立 Python 环境，安装后端依赖和 npm 包。在仓库根目录启动后端，为演示指定临时数据库：

```bash
export TMPDIR="${TMPDIR:-$PWD/.tmp}"
mkdir -p "$TMPDIR"
ORGFLOW_DB_PATH="$TMPDIR/time-off-demo.sqlite3" uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

另开终端，从仓库根目录运行 `npm run dev -- --host 127.0.0.1 --port 5173 --strictPort`，然后在浏览器打开 `http://127.0.0.1:5173`：

1. 在页面右上角选择「FastAPI 后端网关 (在线)」，选择「星云智造协同空间」和员工许星河。
2. 打开「休假与团队日历」，点击「新建申请」，填写日期、时段和说明后提交。在自动打开的「我的申请」中确认状态为「待审批」。
3. 切换为主管周牧野，在「经理收件箱」查看申请，填写必填的「给员工的决定说明」，再点击「批准」。
4. 切回许星河，刷新浏览器，重新打开「休假与团队日历」→「我的申请」，确认状态为「已批准」，且「经理说明」与主管填写的内容一致。

### 团队日历与日期可用情况

在「团队日历」中使用左右箭头切换月份，并通过「团队」筛选所有团队或单个团队。在「日期范围（可选）」中填写「从」和「至」，只显示所选日期范围内的休假条目，开始和结束日期均包含在内；也可仅填写一侧作为起止边界。选择跨月范围后，可继续使用左右箭头逐月查看，日期范围与团队筛选会保留。点击「清除」移除日期范围限制；如果结束日期早于开始日期，页面会提示错误且暂不显示休假条目。

日历会分别标记已批准休假和待审批申请；待审批申请不会计入可用人数。点击任一休假条目，可打开对应的「休假记录」，查看申请编号、所属团队、完整休假日期、全天或半天时段、审批状态，以及已有的申请备注和审批说明；点击关闭按钮返回日历。页面顶部的「导出 iCalendar」会导出当前月份和所选团队的已批准休假，可导入日历应用；待审批申请不会导出。

打开「日期可用情况」，选择开始和结束日期，可逐日查看工作区成员中全天可用人数、半天休假人数，以及所选期间内与已批准休假重叠的成员和日期。待审批申请不计入此视图。点击「导出可用情况 CSV」可下载所选日期范围内的已批准休假明细。两种导出均不包含申请说明或经理决定说明。

在已启用的 Python 环境中安装浏览器依赖后，可从仓库根目录运行完整真实浏览器冒烟。脚本会启动隔离的临时 SQLite 数据库、FastAPI 和 Vite，并在 Chromium 中实际操作员工与主管页面。Chromium 可复用 `PLAYWRIGHT_BROWSERS_PATH` 指定的已有缓存，无需复制；若未设置，默认使用仓库内的 `.tmp/playwright-browsers`。全新环境可将浏览器安装在 `$TMPDIR` 下：

```bash
export TMPDIR="${TMPDIR:-$PWD/.tmp}"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
source "$TMPDIR/venv/bin/activate"
python -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt
npm ci
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$TMPDIR/playwright-browsers}"
python -m playwright install chromium
python3 scripts/smoke_time_off_ci_recovery.py
```

若机器已有 Chromium 缓存（例如 `$HOME/.cache/ms-playwright`），直接将 `PLAYWRIGHT_BROWSERS_PATH` 设为该目录并跳过浏览器安装命令。若 Python Playwright 版本与缓存中的 Chromium 版本不匹配，可额外设置 `PLAYWRIGHT_EXECUTABLE_PATH`，指向缓存中已有的 `chrome` 可执行文件。烟测覆盖员工提交、主管审批、员工刷新确认结果，然后停止并重启 FastAPI 与 Vite，由全新 Chromium 会话重新打开申请并确认决定说明，最后再验证拒绝、取消、日历、导出和重启后的 SQLite 持久化。截图、浏览器诊断、逐阶段回放断言 JSON 及服务日志保存在 `$TMPDIR/time-off-browser-recovery/`，可用 `TIME_OFF_SMOKE_ARTIFACT_DIR` 指定其他证据目录。浏览器控制台错误、页面异常或 HTTP 5xx 均会使检查失败；任一流程失败都会以非零状态退出。CI 使用同一恢复入口；原有 `python examples/team_time_off/smoke.py` 命令仍可直接运行。故障运行及根因分类见[请假浏览器流程故障记录](docs/reviews/time-off-browser-recovery.md)。

CI 继续使用 `python scripts/smoke_timeoff_ci_recovery.py` 兼容入口，两条命令调用同一完整流程。安装上述依赖和 Chromium 后，可从仓库根目录单独验证团队日历的日期范围筛选、跨月浏览、清除筛选，以及点击条目打开对应休假记录：

```bash
python scripts/smoke_team_absence_calendar.py
```

工作区目录搜索和组织关系导航可通过下列真实浏览器流程检查：

```bash
python -m orgflow_studio.team_directory.smoke
```

会议行动项 API 的持久化与导出检查需先启动 FastAPI。使用临时数据库和默认地址可运行：

```bash
export TMPDIR="${TMPDIR:-$PWD/.tmp}"
mkdir -p "$TMPDIR"
ORGFLOW_DB_PATH="$TMPDIR/orgflow-meetings.sqlite3" uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

另开终端执行：

```bash
ORGFLOW_URL=http://127.0.0.1:8000 python -m orgflow_studio.meeting_actions.smoke
```

重启 API 后，可加 `--verify-last` 检查保存的会议与 Markdown 导出仍然存在。

## 自动化验证

GitHub Actions 会运行前端测试、类型检查、生产构建、后端测试、代码风格检查，以及会议跟进清单、项目日历、任务日历 ICS 导出、清单模板、任务前置关系、任务评论与附件、成员任务负载、成员周负载和个人今日清单等 Chromium 冒烟。主要检查命令如下：

```bash
npm ci
npm test
npx tsc --noEmit -p tsconfig.app.json
npm run build

python -m pip install -r backend/requirements.txt
python -m pip install -r examples/team_time_off/requirements.txt -r examples/meeting_finder/requirements.txt
python -m pip install ruff
ruff check backend --ignore B008,B023,TRY004,F841
ruff check orgflow_studio/time_entries orgflow_studio/task_timeline orgflow_studio/project_timeline orgflow_studio/project_calendar orgflow_studio/task_dependencies orgflow_studio/task_comments_attachments orgflow_studio/assignee_workload orgflow_studio/weekly_workload orgflow_studio/project_checklist_templates orgflow_studio/task_templates orgflow_studio/team_time_off orgflow_studio/team_directory orgflow_studio/meeting_finder orgflow_studio/personal_agenda examples/team_time_off examples/meeting_finder scripts/smoke-meeting-finder.py scripts/smoke_timezone_invitation_export.py scripts/smoke_project_checklist_templates.py scripts/smoke_org_chart_export.py scripts/smoke_timeoff_ci_recovery.py scripts/smoke_team_absence_calendar.py scripts/smoke_team_capacity.py scripts/smoke_task_calendar.py scripts/smoke_workflow_copy.py scripts/smoke_orgflow_calendar_ics_export.py
pytest backend/tests -v
python -m pytest -q tests/test_meeting_actions.py
python -m backend.benchmarks.workflow_sim
python scripts/smoke_orgflow_calendar_ics_export.py
python scripts/smoke_meeting_followup_checklist.py
python scripts/smoke_timeoff_ci_recovery.py
python -m orgflow_studio.team_directory.smoke
python scripts/smoke-meeting-finder.py
python -m orgflow_studio.time_entries.smoke
python -m orgflow_studio.project_calendar.smoke
python -m orgflow_studio.task_dependencies.smoke
python -m orgflow_studio.task_comments_attachments.smoke
python -m orgflow_studio.assignee_workload.smoke
python scripts/smoke_team_capacity.py
python scripts/smoke_project_checklist_templates.py
python -m orgflow_studio.personal_agenda.smoke
```

本次后端 Ruff 失败来自官方运行 #170（run ID `50101775837`，job ID `154475014933`，提交 `02162fba665a6014e1319cb71db72e5fc27683e7`）中 `Backend FastAPI Pytest` job 的 `ruff check backend --ignore B008,B023,TRY004,F841` 步骤，退出码为 1。失败提交的 `backend/tests/test_meeting_agenda.py` 将 `fastapi.testclient` 放在本地 `app.main` 导入之前，触发 Ruff `I001`（导入块未排序）。当前 HEAD 已按 Ruff 要求排序；以下命令可对失败提交的原文件重现 `I001`：

```bash
git show 02162fba665a6014e1319cb71db72e5fc27683e7:backend/tests/test_meeting_agenda.py \
  | ruff check --stdin-filename backend/tests/test_meeting_agenda.py --ignore B008,B023,TRY004,F841 -
```

官方运行详情可见 Ruff 步骤失败及退出码；逐行日志不可用时，可用上述命令核对失败提交的诊断。修复后的工作区验证命令如下：

```bash
ruff check backend --ignore B008,B023,TRY004,F841
ruff check scripts/smoke_current_head_ci_recovery.py
pytest backend/tests -v
python -m pytest -q tests/test_meeting_actions.py
python scripts/smoke_current_head_ci_recovery.py
```

最后一条命令会复用会议议题入口的真实浏览器回放：在 `$TMPDIR` 下使用隔离 SQLite 数据库，启动本地 FastAPI 与前端服务，再验证会议创建、议题编辑排序及刷新后的状态。

浏览器冒烟需安装 Playwright 和 Chromium；CI 使用 `python -m playwright install --with-deps chromium`。本地 Python 虚拟环境和新安装的浏览器缓存可放在 `$TMPDIR`，也可通过 `PLAYWRIGHT_BROWSERS_PATH` 复用已有 Chromium 缓存。请假浏览器冒烟使用临时数据库和本地前后端服务，并在重启后验证申请状态与 SQLite 持久化。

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
