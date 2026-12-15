# 团队组织图导出：第二轮审查证据

## 完整原始差异

- 审查对象：`003dddf42d3cc5472e6385bb31e8adab48a512e7`（`feat: 新增按筛选范围导出团队组织图`）。
- [003dddf.diff](003dddf.diff) 是 `git show --format=fuller --no-ext-diff --binary 003dddf` 的完整原样输出，不是节选；包含全部 19 个文件、982 行新增和 51 行删除。
- 该文件 SHA-256：`80fe033f054744244a11ac76a264f098d9218dc367341729f392702cc90cdd4d`。
- 可复核：`git show --format=fuller --no-ext-diff --binary 003dddf | cmp - docs/reviews/org-chart-export/003dddf.diff`。

## CI 是否被削弱

`.github/workflows/ci.yml` 的原始差异只有两项新增：将 `scripts/smoke_org_chart_export.py` 加入既有 Ruff 检查路径，以及新增 `python scripts/smoke_org_chart_export.py` 的真实浏览器冒烟步骤。没有删除任务、命令、测试路径或浏览器冒烟，也没有添加忽略项。`ruff check backend --ignore B008,B023,TRY004,F841` 是父提交已有配置，不是本功能新增。本轮不修改工作流。

但原提交确实不必要地删除了六处浏览器目录防护，并将一次上级导航验证降为“按钮存在”。这些变更不是导出功能所必需，不能以适配本机缓存为理由保留；本轮已恢复，详见下表。

## 全部既有冒烟审计

以下八个既有脚本在 `003dddf` 中发生过变化。对照基线均为 `003dddf^`，不是只对照已削弱的 `003dddf`。

| 脚本 | 原提交改动及必要性 | 本轮处理 |
| --- | --- | --- |
| `examples/team_time_off/smoke.py` | 删除工作区内浏览器目录检查；改用外部 `TMPDIR` 并保存、恢复环境变量。只是执行环境适配，与导出无关。 | 整个文件恢复为父提交原文。 |
| `orgflow_studio/project_calendar/smoke.py` | 删除相同目录检查，改诊断和临时目录；排期日期由周起点 +1/+2 改为 +2/+3；三次拖拽指定落点。前几项与导出无关。 | 恢复防护、诊断、临时目录及原日期；仅保留三次真实 `drag_to` 的 `target_position={"x": 5, "y": 5}`，让指针落在放置区空白而非覆盖的任务/截止日标记上。没有改用 DOM 注入或直接调用 API 代替拖拽；日期、持续时间、截止日期草稿、刷新及审计断言全部保留。 |
| `orgflow_studio/task_comments_attachments/smoke.py` | 仅删除工作区内浏览器目录检查，无必要。 | 整个文件恢复为父提交原文。 |
| `orgflow_studio/task_dependencies/smoke.py` | 删除目录检查，改诊断和临时目录；不是导出所需。 | 整个文件恢复为父提交原文。 |
| `orgflow_studio/team_directory/smoke.py` | 删除目录检查并调整临时目录；组织导航适配真实 `managerId` 时，用经理按钮 `wait_for()` 替代点击林知夏及其标题断言，确实减弱了验证。 | 恢复防护及原临时目录；恢复实际点击经理和标题断言，并保留同级、下级的真实往返。角色范围选择器区分经理与下属同名按钮，适配真实层级而不减少断言。 |
| `orgflow_studio/time_entries/smoke.py` | 更改浏览器缺失诊断和临时目录来源；与导出无关。 | 整个文件恢复为父提交原文。 |
| `orgflow_studio/weekly_workload/smoke.py` | 更改临时目录来源；与导出无关。 | 整个文件恢复为父提交原文。 |
| `scripts/smoke-meeting-finder.py` | 删除目录检查并调整临时目录及环境变量恢复；与导出无关。 | 整个文件恢复为父提交原文。 |

其他八个既有冒烟脚本在原提交和本轮均未修改：

```text
orgflow_studio/assignee_workload/smoke.py
orgflow_studio/meeting_actions/smoke.py
orgflow_studio/personal_agenda/smoke.py
orgflow_studio/project_timeline/smoke.py
orgflow_studio/task_timeline/smoke.py
scripts/smoke_flow_next_action.py
scripts/smoke_meeting_actions.py
scripts/smoke_project_checklist_templates.py
```

### 被删除的检查与恢复强度

六处被删的失败检查均为先解析实际路径，再拒绝工作区之外的浏览器缓存（中英文异常信息不同）：

```python
if not browser_path.is_relative_to(ROOT.resolve()):
    raise RuntimeError(...)
```

已恢复到请假、日历、评论附件、依赖、团队目录、会议查找六个脚本。[browser-guard-output.txt](browser-guard-output.txt) 记录 12 次负向实测：每个脚本均拒绝外部目录，也拒绝工作区内指向外部的符号链接；调用实际协程，核对解析后的路径，并确认尚未启动 Playwright。正向真实浏览器流程仍由 CI 原命令执行，不用上述负向检查替代。

团队目录原先删掉的是实际导航及结果断言：

```python
await chart.get_by_role("button", name=re.compile("林知夏")).click()
await page.get_by_role("heading", name="林知夏", level=3).wait_for()
```

本轮将经理按钮重新改为 `.click()` 并恢复标题断言。实际导航链为“林知夏 → 周牧野 → 林知夏 → 周牧野 → 陈予安 → 周牧野 → 许星河 → 周牧野 → 林知夏”；每次点击均核对目标标题。保留了原有搜索、团队/地点/技能筛选、工作区隔离、分享链接及刷新检查。

## 产品改动的必要性

- `src/utils/orgChartSvg.ts`：生成无外部依赖的 SVG；转义姓名、岗位等 XML 内容；仅绘制筛选范围内、同工作区的直接汇报边；处理长文本和异常环形关系，不补入筛选外的上级。
- `src/components/TeamDirectoryView.tsx` / `.css`：提供导出按钮、筛选范围说明、Blob 下载及 URL 回收；空结果禁用导出，不改现有筛选规则。
- `src/data/teamDirectory.ts`：展示增强数据不再覆盖源成员的 `managerId`，否则分享图会导出与实际名册不同的汇报关系。地点、技能等增强仍保留；目录冒烟的导航因此需要按真实层级选择。
- 三个前端测试文件：七项 SVG 数据/转义/布局测试、五项导出交互测试和一项原始汇报关系保持测试；没有删除原测试。
- `index.html` 的内联 SVG favicon：避免真实浏览器自动请求不存在的 favicon；没有关闭 console/pageerror 监听或忽略错误。
- 新增导出冒烟及 README：验证实际下载与独立打开，而非只测字符串。本轮只增加样例留存选项、未选成员/邮箱泄漏检查和空结果禁用检查；不在源码中嵌入真实成员数据。

## 实跑证据

2026-12-15 在 Node `v20.20.2`、Python `3.12.3` 下，逐字执行 `.github/workflows/*.yml` 的全部 **28 个 `run` 步骤，28/28 退出码为 0**。每个步骤使用 `bash --noprofile --norc -eo pipefail -c`，保留原始多行命令，并展开工作流中的工作区路径及步骤环境变量；浏览器安装使用工作流原命令 `python -m playwright install --with-deps chromium` 和工作区内缓存。

| 工作流任务 | 原命令步骤数 | 实跑结果 |
| --- | ---: | --- |
| `frontend` | 4 | `npm ci`、22 个测试文件 / 120 项测试、TypeScript 检查、生产构建全部通过。 |
| `backend` | 7 | 安装、两条 Ruff、151 项后端测试、1 项 Meeting Actions 测试、API 重启前后真实路由冒烟、流程仿真全部通过。 |
| `time-off` | 14 | 应用/浏览器安装及 12 项真实 Chromium 冒烟全部通过，包含恢复后的原有验证和新增 SVG 导出。 |
| `pages` | 3 | 额外执行原有安装、`GITHUB_PAGES=true` 构建和失败重试前的 `sleep 15`，均通过；未执行部署。 |

- [ci-results.json](ci-results.json)：全部步骤的原始命令、环境变量、耗时和退出码；已逐项核对其命令/顺序/环境与 YAML 完全一致，没有跳过条件 `run` 步骤。
- [ci-output.txt](ci-output.txt)：非依赖安装步骤的实际标准输出与错误输出，保留原有警告；安装结果和退出码列于上述 JSON。
- 以上是本地执行工作流 shell 命令的结果，不冒充 GitHub 托管 CI 或 Pages 部署成功；`uses:` actions 不在本地伪造。所有代码修改均在本次完整重跑之前完成。

### 新增冒烟实际输出

原命令仍为 `python scripts/smoke_org_chart_export.py`，只额外设置 `ORGFLOW_SMOKE_ARTIFACTS_DIR=docs/reviews/org-chart-export/samples` 留存已验证的 SVG；[org-chart-smoke-output.txt](org-chart-smoke-output.txt) 为原样输出：

```text
已验证 organization-all.svg：4 名成员，2 条汇报连接，Chromium 可打开。
已验证 organization-filtered.svg：3 名成员，2 条汇报连接，Chromium 可打开。
已验证 organization-team.svg：1 名成员，0 条汇报连接，Chromium 可打开。
空筛选结果：0 名成员，导出按钮已禁用。
console.error=0，pageerror=0，HTTP 5xx=0；未匹配成员与其他工作空间均未泄漏。
已保留 3 份经验证的虚构组织 SVG 样例：docs/reviews/org-chart-export/samples
组织架构 SVG smoke 通过；临时下载、数据和服务已清理。
```

| 实际下载样例 | 成员 / 汇报边 | 检查范围 |
| --- | --- | --- |
| [organization-all.svg](samples/organization-all.svg) | 4 / 2 | 三层组织与独立根成员；XML 特殊字符姓名和岗位。 |
| [organization-filtered.svg](samples/organization-filtered.svg) | 3 / 2 | 搜索筛选后保留完整三层链，不泄漏未匹配成员。 |
| [organization-team.svg](samples/organization-team.svg) | 1 / 0 | 仅所选团队成员，不补入范围外上级或连线。 |

三份样例均由真实应用的下载按钮生成，不是手工拼接；冒烟逐份解析 XML 核对精确成员/岗位/汇报边，并用 Chromium 独立打开，检查非零图形尺寸、文本可见及三层纵向布局。全部使用 `smoke_*` 虚构数据，排除其他工作区成员，不含邮箱。全部成员样例另经浏览器截图人工查看，中文、特殊字符及连线可见且无裁切。

样例入库时仅移除每份 SVG 末尾空白行的两个行尾空格，并补齐文件末尾换行；已逐字节对照原始下载确认无其他变化，不改 XML 节点、属性或文字。下方脱敏记录中的 SHA-256 对应入库文件，完整原始提交差异仍保持原样。

### 脱敏与密钥检查

- [desensitization-output.txt](desensitization-output.txt)：三份 SVG 的成员/汇报边白名单、工作区隔离、邮箱/手机号、外部引用及主动内容检查全部通过，附文件 SHA-256。只保留 SVG，不保留数据库、浏览器存储或服务原始日志。
- [secret-scan-output.txt](secret-scan-output.txt)：Gitleaks 默认规则扫描完整暂存文件快照及本功能提交历史，均无密钥泄漏；不添加忽略项或基线。
- 原始完整差异为审查证据数据，保留 Git 输出的空白上下文行，不能为通过格式检查而改写；其字节完整性单独通过 `cmp` 和上述 SHA-256 校验，其余提交文件通过 `git diff --cached --check`。

### 已知非阻断警告

本轮未修改依赖声明或锁文件。原有 `npm ci` 仍报告 6 项依赖漏洞（3 moderate、1 high、2 critical）及 `@testing-library/jest-dom@6.10.0` 要求 Node ≥22、CI 配置为 Node 20 的引擎警告；测试仍有 React `act`、Starlette 弃用及 Python 转义警告。没有屏蔽这些警告，也没有用密钥扫描通过来声称依赖无漏洞；依赖升级属于后续独立处理事项。
