# 任务日历 smoke：原始失败证据与诊断

核对日期：2026-12-21。本文保留原始失败及最短复现；本轮完整运行、逐项断言审计和公开截图见 [交付审计](audit.md)。严格区分修复前基线、接手时已恢复的输入提交与最终提交，不将其他分支的绿色运行当作本次验收。

## 原始远端失败

- 仓库：`zhyzx35607/orgflow-studio`；PR #65；CI run #206，run ID `50557443756`。
- 触发时间：`2026-12-20T00:06:46Z`（周日）；提交：`e8521a0fa3d2eb6f6af4e612f3a6671bb120c89d`。
- 失败 job：`Time Off Browser Smoke`（`155999974591`）；失败 step：第 8 步 `Exercise task calendar in Chromium`。
- 原始运行：`https://github.com/zhyzx35607/orgflow-studio/actions/runs/50557443756`。
- 原始 artifact：`task-calendar-browser-smoke-log`，artifact ID `17336734420`；ZIP SHA-256 为 `d1510eceac850d294d4b00fa693877fb060cd31fa9a1e727977da44d9a64e197`，与该运行页面公布的 digest 一致。
- 从公开镜像 `https://nightly.link/zhyzx35607/orgflow-studio/actions/runs/50557443756/task-calendar-browser-smoke-log.zip` 取回 ZIP；其中唯一成员 `task-calendar-browser-smoke.log` 为 3348 字节。ZIP 与未脱敏源文件仅保留在 `$TMPDIR/remote-failure-evidence/`，不提交仓库。
- 完整脱敏日志：`run-206-task-calendar-browser-smoke.log.txt`；首个异常是 `Locator expected to have count '1'` / `Actual value: 0`，locator 等待 30000ms，64 次解析为 0 个元素。

## 已核验历史远端失败：#212

- 仓库：`zhyzx35607/orgflow-studio`；PR #69；CI run #212，run ID `50672142090`。这是已核验的历史失败，不声称其为当前最新运行。
- 触发时间：`2026-12-20T19:52:19Z`（周日）；完整提交：`7b7bf01c71a2d55712d0f0c9a2cd3a1af9ad2ef8`，由公开 job 页及提交页交叉确认。
- 运行：`https://github.com/zhyzx35607/orgflow-studio/actions/runs/50672142090`；失败 job：`Time Off Browser Smoke`（`156358382264`）。
- 失败步骤：第 8 步 `Exercise task calendar in Chromium`，退出码 1；job 链接：`https://github.com/zhyzx35607/orgflow-studio/actions/runs/50672142090/job/156358382264#step:8:115`。
- 原始 artifact：`task-calendar-browser-smoke-log`，artifact ID `17385145447`；ZIP SHA-256 为 `b327eac7d7904e4509e3420947e534d1887c0efac0e8ca012f2d07ebae6135ab`，与公开运行页面公布的 digest 一致。
- 完整 ZIP 来自公开镜像 `https://nightly.link/zhyzx35607/orgflow-studio/actions/runs/50672142090/task-calendar-browser-smoke-log.zip`；唯一成员 `task-calendar-browser-smoke.log` 为 3335 字节、100 行。ZIP 仅保留在 `$TMPDIR/remote-failure-evidence/`，不提交仓库。
- 完整脱敏日志：`run-212-task-calendar-browser-smoke.log.txt`，保留全部 100 行；首异常仍为 `Locator expected to have count '1'` / `Actual value: 0`，locator 等待 30000ms，64 次解析为 0，目标任务为 `task_8d942a1b3050`。
- 页面仍显示 `2026年12月14日 至 2026年12月20日`，只出现 overdue/completed 任务，没有下一周的 upcoming 任务，与 #206 的周边界失配一致。
- 从 [#212 失败提交的原始脚本](https://github.com/zhyzx35607/orgflow-studio/raw/7b7bf01c71a2d55712d0f0c9a2cd3a1af9ad2ef8/scripts/smoke_task_calendar.py) 取回 16634 字节（HTTP 200），与 `git show 3fe8280fffb4b408d396261c29700de985309683:scripts/smoke_task_calendar.py` 的输出逐字节相同。`git hash-object` 得到 `da47183d7da3bafdf7e5c98c377556538e29895d`，即 #212、#206 和修复前的本地基线使用同一份 smoke 脚本。

## 根因与影响边界

修复前 `seed_tasks()` 以 UTC 今天为基准，分别创建昨天到期、明天到期、今天已完成及无截止日期任务；`verify_events()` 却立即要求三条带日期任务都在默认周视图各出现一次。产品默认周范围为周一至周日，因此：

| 修复前证据 | 当前周 | 被错误要求出现在当前周的任务 | 结果 |
| --- | --- | --- | --- |
| 远端 #206，周日 2026-12-20 | 2026-12-14 至 2026-12-20 | upcoming：2026-12-21，在下一周 | 64 次解析为 0；断言失败 |
| 远端 #212，周日 2026-12-20 | 2026-12-14 至 2026-12-20 | 页面没有下一周的 upcoming 任务 | 同一首异常；64 次解析为 0 |
| 本地周一 2026-12-21 | 2026-12-21 至 2026-12-27 | overdue：2026-12-20，在上一周 | 60 次解析为 0；断言失败 |

本地基线提交为 `3fe8280fffb4b408d396261c29700de985309683`；它与远端 #206、#212 失败提交中的 `scripts/smoke_task_calendar.py` blob 均为 `da47183d7da3bafdf7e5c98c377556538e29895d`。此前本地单项日志见 `local-baseline-task-calendar-smoke.log.txt`；本轮另外保留完整工作流失败日志、原异常和浏览器采证，见 [交付审计](audit.md)。

三份修复前日志均显示 `console.error=0，pageerror=0，HTTP 5xx=0`，后端请求返回 200/201；页面只展示落在当前周的任务。现有证据指向 **smoke 场景日期与所选视图范围不一致**，不支持将本次失败归因于产品周过滤、任务持久化或 Chromium 故障。修复前失败发生在首次周视图检查，不能据此声称后续月视图、打开任务流程已验证。修复不应放宽计数断言或修改产品日期语义。

## 最短复现与修复前后

在修复前提交 `3fe8280fffb4b408d396261c29700de985309683`、已安装项目 Python/npm 依赖及可用 Chromium，且 UTC 日期为 `2026-12-21`（周一）的环境中执行：

```sh
python scripts/smoke_task_calendar.py
```

脚本自动启动真实 FastAPI/Vite、创建临时数据库和任务、使用浏览器检查，并在退出时清理服务与临时文件；无需修改产品数据。若 Chromium 不在默认缓存，可追加 `--browser-executable <Chromium可执行文件>`。两次已核验远端失败均发生在 `2026-12-20`（周日），体现同一周边界失配的另一方向。

| 阶段 | 证据 | 状态 |
| --- | --- | --- |
| 修复前，原始远端 | run #206 原 artifact 完整脱敏日志 | 失败，退出于首次周视图计数断言 |
| 修复前，最新已核验远端失败 | `run-212-task-calendar-browser-smoke.log.txt`；原 ZIP digest 与运行页一致 | 同一首异常与周范围，失败 |
| 修复前，本地原 HEAD | `local-baseline-task-calendar-smoke.log.txt` | 相同首异常与周边界失配 |
| 修复后，原任务日历 smoke 单项 | 2026-12-21，主代理本地整轮 Time Off 中第 2 项已通过；命令、退出码及日志索引待归档 | **本项已通过**，不等同整轮通过 |
| 修复后，本地日期边界、恢复脚本与整轮验收 | 待补完整命令、日期、退出码与日志 | **待验证**，尚未宣称全部绿色 |
| 修复后，本次最终 HEAD 的远端必需检查 | 待补 PR、完整 SHA、check/run 链接及结论 | **待验证** |

最新已完整取回 artifact 并核验的失败为上述 #212。另观察到成功 run #214 / `50684554418`（`2026-12-20T21:49:47Z`，提交前缀 `8fd061d`），但它是其他 PR 分支运行，不能替代本次最终 HEAD 的远端验收。本地原任务日历 smoke 单项通过也不能替代恢复脚本、整轮全绿或最终 SHA 的远端必需检查。

## 脱敏与远端核对限制

三份修复前日志保留全部原始输出行、异常、日期、计数、请求状态和断言，仅移除 ANSI 格式码及行尾空白，并将回环 IP 替换为 `<回环地址>`、CI 工作目录替换为 `<CI工作目录>`、本地浏览器缓存个人路径替换为 `<本地浏览器缓存>`；原文未发现邮箱或其他 IP。#212 脱敏后为 3301 字节、100 行，SHA-256 为 `4c5522010536cd9408d5e9183438af42dd429de317ded37fb84265d5026eddee`；IP、邮箱、个人路径、ANSI 与行尾空白复查均无残留。

只读检查发现 `gh` 未登录 GitHub，未尝试登录、读取凭据或寻找令牌；匿名 REST API 返回 403 限流。公开 Actions 运行页面可读取状态、提交、job 与 artifact digest。后续可用公开 `/pull/<PR号>/checks`、`/commit/<完整SHA>/checks` 和对应 Actions run 页面核对，但在远端检查尚未附着到本次最终 SHA 前，不宣称必需检查通过。
