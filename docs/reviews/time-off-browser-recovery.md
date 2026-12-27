# 请假浏览器流程故障记录

## 当前主线失败 run #258 与验收阻塞

- 主线基线 `63b1e0b47498fbfae1951ce9e4fa977ae2f970cb` 的 CI run #258（`51244542755`）失败。Frontend 和 Backend 成功，Pages 跳过。唯一失败作业为 `Time Off Browser Smoke`（`158288808507`），其第 14 步 `Exercise employee and manager time-off flows` 的公开注释为 `Process completed with exit code 1.`。[run #258](https://github.com/zhyzx35607/orgflow-studio/actions/runs/51244542755) · [第 14 步](https://github.com/zhyzx35607/orgflow-studio/actions/runs/51244542755/job/158288808507#step:14:16)
- 第 14 步的 workflow 命令为 `python scripts/smoke_timeoff_ci_recovery.py`。逐行步骤日志请求返回 HTTP 404，未认证的 GitHub REST 作业和日志请求返回 HTTP 403，剩余请求数为 0。`gh run view 51244542755 --repo zhyzx35607/orgflow-studio --job 158288808507 --log-failed` 实际退出码为 4，提示需要登录。因此 #258 的首个有效异常和触发断言**尚未核实**。[公开作业页面](https://github.com/zhyzx35607/orgflow-studio/actions/runs/51244542755/job/158288808507)
- 同名远端分支的 run #259（`51259662838`）在 `bee1466e446930987280f15569f8d419fca2969a` 上成功。目前独立核对到 run 级结论，全部 job 明细仍受 REST 限流和页面连接超时影响，待逐项核实。[run #259](https://github.com/zhyzx35607/orgflow-studio/actions/runs/51259662838)
- 当前验收状态为**阻塞**。用户要求取得失败步骤的首个有效异常，并核对最终精确 Git SHA 的 Frontend、Backend 和 Time Off Browser Smoke job。现有公开信息和本地回放尚未满足这两项验收要求。

## 历史 Ruff 红灯 run #255

- 当前分支相关的历史 Ruff 失败位于 run #255（`51223810308`），精确提交为 `40949b24c8b174d4e0dd33f0cad84bc951ca1452`，分支为 `ai/auto-20261224-orgflow-approval-list-completion`。Backend FastAPI Pytest job `158220063838` 的第 5 步 `ruff check backend --ignore B008,B023,TRY004,F841` 成功，第 6 步针对指定目录和脚本的 Ruff 检查于 `2026-12-23T02:00:49Z` 失败。[run #255 的 Ruff 步骤](https://github.com/zhyzx35607/orgflow-studio/actions/runs/51223810308/job/158220063838#step:6:1)
- 该次第 6 步的首条官方 Ruff 诊断仍未取得。`gh run view 51223810308 --repo zhyzx35607/orgflow-studio --job 158220063838 --log-failed` 实际退出码为 4，作业日志 REST 请求返回 HTTP 403。因此其规则代码、文件位置和根因仍待原始日志确认。
- 后续 run #256 对应 `0bc4d440469bfc7d3693d27d1e688e21bb31b0fe`，run #258 对应 `63b1e0b47498fbfae1951ce9e4fa977ae2f970cb`，两次 Backend job 的上述两条官方 Ruff 检查均成功。[run #256](https://github.com/zhyzx35607/orgflow-studio/actions/runs/51234045557) · [run #258 Backend](https://github.com/zhyzx35607/orgflow-studio/actions/runs/51244542755/job/158288808532)

## 更早的请假浏览器失败 run

- GitHub Actions run `49768532855`（job `153321054571`，`Time Off Browser Smoke`）的失败步骤为 `Exercise employee and manager time-off flows`，执行命令为 `python scripts/smoke_timeoff_ci_recovery.py`，于 `2026-12-16 09:52:52 UTC` 以退出码 1 结束。
- 该 run 的精确 `head_sha` 为 `2860adb3d727bed4e8cb500fcdc86ad754392fd6`。官方 job 原始日志仍不可读取，首个有效异常无法核实。下方流程映射来自脚本实现，不能代替官方逐行日志。

## 失败步骤对应的应用流程

CI 命令 `python scripts/smoke_timeoff_ci_recovery.py` 委托给 `examples/team_time_off/smoke.py`，使用真实 Chromium 和 FastAPI。按脚本执行顺序：

1. 员工申请页：选择演示成员 `许星河`（`mem_xu`），进入 `Request time off` → `New request`，填写单日 AM 半天和说明并提交。断言 POST 返回 201、API 记录为 `pending` / `am` / `0.5` 天且保留说明，页面显示“待审批”。
2. 经理审批收件箱：选择演示成员 `周牧野`（`mem_zhou`），进入“休假与团队日历” → `Manager inbox`，查看待审批申请及重叠休假、填写审批说明并批准。断言审批 POST 返回 200，API 状态为 `approved`、经理 ID 匹配，半天信息和审批说明持久保留。
3. 员工重新打开申请：员工刷新页面后进入“休假与团队日历” → `My requests`。断言列表及 API 对同一申请显示 `approved`，页面可见经理审批说明。

**角色限制：**该演示页面通过“当前成员”选择器模拟员工/经理身份，不是认证登录或安全边界测试。后端权限限制另由 `backend/tests/test_leave_requests.py` 覆盖。

## 本地浏览器证据

### 2026-12-23 本地回放记录

- 既有本地记录使用 `scripts/smoke_orgflow_current_ci_recovery.py` 完整执行请假流程，输出目录中的 `review.json` 和 `browser-results.json` 记录机器结果。回放 ID 为 `time-off-20261223T053219Z-34f0f795`，开始时间为 `2026-12-23T05:32:19.372037+00:00`，完成时间为 `2026-12-23T05:33:16.563397+00:00`，退出码为 0。
- 员工提交、经理审批、员工刷新、API/Vite 冷重启、新 Chromium 会话重新打开，以及冷启动后取消均通过。同一申请的 request ID 为 `leave_4a2d2c178e`，最终取消状态为 `cancelled`。
- 浏览器诊断均为空，`consoleErrors: []`、`pageErrors: []`、`http5xx: []`，`firstValidException` 为 `null`。证据目录还包含 `smoke.log`、`api.log`、`vite.log`、`api-responses.json`，以及 `employee-submission.png`、`manager-approval.png`、`employee-approved-after-reload.png`、`employee-approved-after-cold-start.png` 四张截图。

### 历史本地回放与公开成功 run #251

- 修复后按 CI 同一入口复测：`python scripts/smoke_timeoff_ci_recovery.py`；本地回放 ID 为 `time-off-20261222T235332Z-3f9234c6`，运行时间为 `2026-12-22T23:53:32.053349+00:00` 至 `2026-12-22T23:56:50.444076+00:00`，退出码为 0，精确源 `head_sha` 为 `72c70a10009a069c5f95d70e34176981ec7eccc1`。此 ID 是本地脚本回放 ID，不是 GitHub Actions run ID；完整机器结果见 [browser-results.json](time-off-browser-recovery/browser-results.json)。
- 该次回放首个有效异常为**无**（`firstValidException: null`、`error: null`）；提交、经理审批、员工刷新、FastAPI/Vite 冷启动重开、冷启动后取消均通过，`consoleErrors`、`pageErrors`、`http5xx` 均为空。申请 ID 为 `leave_641e2bef5d`；经理 `mem_zhou` 批准后状态为 `approved`，员工冷启动重新打开仍看到批准状态及说明，随后取消并持久化为 `cancelled`。
- 该次全量 smoke 还验证拒绝记录及经理说明在 API 重启后持久化、员工申请历史恢复、团队日历仅保留仍批准的同事休假，以及 ICS 保留批准的半天事件而 ICS/CSV 不泄漏申请说明。逐阶段 `recordId`、断言、状态、截图文件名和 UTC 时间均记录在 `browser-results.json`；四张申请、审批、刷新、冷启动截图均生成。
- 公开 CI run `51198180645`（run #251）已完成，GitHub 公开页面显示 `Success`。其 workflow 页面链接到精确提交 `72c70a10009a069c5f95d70e34176981ec7eccc1`；Frontend、Backend、Time Off Browser Smoke 三个 job 均 completed successfully，Pages job 按 PR 条件 skipped。三个已执行 job 的公开页另列出 Node.js 20 弃用/强制切换 Node.js 24 提示，以及 `Post Run actions/checkout@v4` exit code 128 注释；这些注释未改变 job 的 `success` 结论。公开 run 与本地复测是两种独立运行，不能把本地浏览器日志误称为该官方 job 的日志。取证 URL、job ID、状态与注释见 [public-ci-results.json](time-off-browser-recovery/public-ci-results.json)。
- 修复后 `.github/workflows/ci.yml` 声明的本地命令均通过：前端 `npm test`、TypeScript 检查与构建；两条 Ruff；`pytest backend/tests -v`（169 passed）及 Meeting Actions pytest（1 passed）；Meeting Actions 跨重启 smoke 两次；工作流模拟（500/500 approved、3500/3500 audit logs、零泄漏/无效转换/失败）；20 项 Chromium browser smoke（含本请假流程及会议跟进清单）；以及 `GITHUB_PAGES=true npm run build`。CI 平台的 setup/upload/deploy action 不计作本地执行；本地 Node 为 22.23.1，工作流配置为 Node 20。
- 修复前官方失败 run `49768532855` 的 job 原始日志仍不可读取，因此**原失败首个异常无法核实**。旧本地复现观察到的 `Port 56577 is already in use` 仍只作为本地观察，不冒称为官方异常。

## 本地复现观察及修复

此前本地对失败命令的复现记录在 `$TMPDIR/run142-repro-artifacts/`：员工提交、经理审批、员工刷新查看均成功；本地失败发生于服务冷启动，FastAPI 重启后 Vite 再启动报 `Port 56577 is already in use`。这是本地观察，不是已读取的官方日志结论。该旧记录涉及通过 npm 启动 Vite 的版本；当前基线已直接启动 Vite，但只管理单个子进程仍可能留下服务进程组中的后代进程。

该提交针对这一类端口残留调整了进程生命周期管理：FastAPI 和 Vite 各自在独立进程组启动，清理时向整个进程组发送终止信号，并在超时后强制结束残留进程。真实浏览器回放通过冷启动重启，结束后没有服务残留。由于官方逐行失败日志仍不可读，不能断言官方 CI 的首个异常就是本地观察到的端口占用，也不能据此认定 #258 的根因已经修复。本地回放只证明该环境中的角色流程及重启路径。
