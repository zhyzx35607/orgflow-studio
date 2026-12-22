# 请假浏览器流程故障记录

## 官方失败信息与访问边界

- GitHub Actions run：`49768532855`，job：`153321054571`（`Time Off Browser Smoke`）。
- 官方可确认的失败步骤：`Exercise employee and manager time-off flows`；workflow 执行命令为 `python scripts/smoke_timeoff_ci_recovery.py`；步骤于 `2026-12-16 09:52:52 UTC` 以退出码 1 结束。
- 官方 job 日志在当前环境不可读取：`gh auth status` 显示未登录，既有日志下载请求返回 HTTP 403；失败提交对象也不在本地 Git 对象库中。因此这里不把本地复现的错误、页面或断言冒称为官方日志中的具体首个失败点。
- 下方页面、角色、操作及断言映射，是对上述 workflow 命令在本次恢复提交中的脚本实现进行核验所得；它说明失败步骤覆盖的浏览器流程，但不能代替不可访问的官方逐行日志。

## 失败步骤对应的应用流程

CI 命令 `python scripts/smoke_timeoff_ci_recovery.py` 委托给 `examples/team_time_off/smoke.py`，使用真实 Chromium 和 FastAPI。按脚本执行顺序：

1. 员工申请页：选择演示成员 `许星河`（`mem_xu`），进入 `Request time off` → `New request`，填写单日 AM 半天和说明并提交。断言 POST 返回 201、API 记录为 `pending` / `am` / `0.5` 天且保留说明，页面显示“待审批”。
2. 经理审批收件箱：选择演示成员 `周牧野`（`mem_zhou`），进入“休假与团队日历” → `Manager inbox`，查看待审批申请及重叠休假、填写审批说明并批准。断言审批 POST 返回 200，API 状态为 `approved`、经理 ID 匹配，半天信息和审批说明持久保留。
3. 员工重新打开申请：员工刷新页面后进入“休假与团队日历” → `My requests`。断言列表及 API 对同一申请显示 `approved`，页面可见经理审批说明。

**角色限制：**该演示页面通过“当前成员”选择器模拟员工/经理身份，不是认证登录或安全边界测试。后端权限限制另由 `backend/tests/test_leave_requests.py` 覆盖。

## 本地浏览器证据

- 本次修复后按 CI 同一入口运行：`PLAYWRIGHT_BROWSERS_PATH=/root/.cache/ms-playwright python scripts/smoke_timeoff_ci_recovery.py`，结果为退出码 0；回放 ID 为 `time-off-20261222T150820Z-14612306`，申请 ID 为 `leave_fb7829d5ca`。证据位于 `$TMPDIR/time-off-browser-recovery/browser-results.json`。
- 本次回放确认员工申请从 `pending` 到经理批准后的 `approved`，员工刷新及 API/Vite 冷启动重开后仍看到批准状态和经理说明；另验证拒绝、取消及 API 重启持久化。`consoleErrors`、`pageErrors`、`http5xx` 均为空，四张关键流程截图均已生成；运行结束后未发现残留 Vite 或 Uvicorn 进程。
- 本地运行由 CI 同一入口命令生成，详情见同目录 `browser-results.json`。记录包含唯一 `runId`、逐阶段 `recordId`、UTC 时间、申请 ID、页面、演示角色、操作、断言、结果和截图文件名。
- 本次实际运行标识为 `time-off-20261217T062140Z-3f483d79`，申请标识为 `leave_a2458bd8a4`；逐阶段记录标识位于 JSON `replay.steps[].recordId`。
- `employee-submission.png` 记录员工提交后待审批页面；`manager-approval.png` 记录经理收件箱中的待审批记录和审批说明；`employee-approved-after-reload.png` 记录员工刷新后看到的批准状态与说明；`employee-approved-after-cold-start.png` 记录服务冷启动后员工重新打开看到的批准状态。
- 本地记录也包含浏览器控制台错误、页面异常及 HTTP 5xx 检查；不得将这些本地结果误写成官方 job 的浏览器日志。

## 本地复现观察及修复

此前本地对失败命令的复现记录在 `$TMPDIR/run142-repro-artifacts/`：员工提交、经理审批、员工刷新查看均成功；本地失败发生于服务冷启动，FastAPI 重启后 Vite 再启动报 `Port 56577 is already in use`。这是本地观察，不是已读取的官方日志结论。该旧记录涉及通过 npm 启动 Vite 的版本；当前基线已直接启动 Vite，但只管理单个子进程仍可能留下服务进程组中的后代进程。

本次针对这一类端口残留修复进程生命周期管理：FastAPI 和 Vite 各自在独立进程组启动，清理时向整个进程组发送终止信号，并在超时后强制结束残留进程。真实浏览器回放通过冷启动重启，结束后没有服务残留。由于官方逐行失败日志仍不可读，不能断言官方 CI 的首个异常就是本地观察到的端口占用；本地回放证明的是修复后的角色流程及重启路径。
