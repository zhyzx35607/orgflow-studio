# 请假浏览器流程故障记录

## 官方失败记录与证据边界

- GitHub Actions run `49768532855`、job `153321054571`、失败提交 `2860adb3d727bed4e8cb500fcdc86ad754392fd6`。官方页面可见失败步骤 `Exercise employee and manager time-off flows` 于 `2026-12-16 09:52:46–09:52:52 UTC` 结束，页面给出的具体错误只有 `Process completed with exit code 1`。
- 本环境无法读取该步骤的 stdout/stderr：`gh auth status` 显示未登录；匿名 `GET /repos/zhyzx35607/orgflow-studio/actions/jobs/153321054571/logs` 返回 HTTP 403，GitHub 响应为匿名 API rate limit 已耗尽（`x-ratelimit-remaining: 0`）；失败提交对象也不在本地 Git 对象库中。故目前无法如实提供官方日志中的首条异常、断言或端口错误，也不能把本地错误冒称为官方具体错误。
- 官方可确认的具体失败信息仅为上述步骤和退出码。不能仅凭退出码判断业务代码或测试基础设施是官方失败根因。访问日志的限制不是说官方日志中不存在更具体错误。

## 失败步骤覆盖的应用流程

CI 步骤运行 `python scripts/smoke_timeoff_ci_recovery.py`，委托给 `examples/team_time_off/smoke.py`，启动真实 Chromium 与 FastAPI。浏览器流程按以下顺序执行：

1. 员工申请页：选择演示成员许星河（`mem_xu`），进入 `Request time off` → `New request`，填写单日 AM 半天申请及说明并提交。断言 POST 返回 201、API 记录为 `pending` / `am` / `0.5` 天且保留说明，页面显示“待审批”。
2. 经理审批收件箱：选择演示成员周牧野（`mem_zhou`），进入“休假与团队日历” → `Manager inbox`，查看待审批申请及重叠休假、填写审批说明并批准。断言审批 POST 返回 200、API 状态为 `approved` 且经理 ID 匹配，半天信息和审批说明持久保留。
3. 员工重新打开申请：员工刷新页面后进入“休假与团队日历” → `My requests`。断言列表及 API 对同一申请显示 `approved`，页面可见经理审批说明。

**角色限制：**演示页面通过“当前成员”选择器模拟员工/经理身份，不是认证登录或安全边界测试。后端权限限制由 `backend/tests/test_leave_requests.py` 覆盖。

## 本地浏览器回放记录

- 回放命令：`python scripts/smoke_timeoff_ci_recovery.py`；结果 `passed`，退出码 `0`；run ID `time-off-20261218T171020Z-ce03c6a9`；开始时间 `2026-12-18T17:10:20.268936Z`，完成时间 `2026-12-18T17:11:07.717247Z`。原始记录及截图在 `/tmp/orgflow-timeoff-round2/runner/time-off-browser-recovery/`，详细结构化证据见 `browser-results.json`，逐行输出见 `smoke.log`。
- 同一申请 ID：`leave_15c2b95649`。员工提交阶段记录 `time-off-20261218T171020Z-ce03c6a9:employee-submit`，`17:10:38.915907Z`，HTTP 201，状态 `pending`，截图 `employee-submission.png`。
- 经理审批阶段记录 `time-off-20261218T171020Z-ce03c6a9:manager-approve`，`17:10:39.894136Z`，经理 `mem_zhou` 的审批 POST 返回 200，状态 `approved`，说明为 `Coverage confirmed for the demo.`，截图 `manager-approval.png`。
- 员工刷新核对阶段记录 `time-off-20261218T171020Z-ce03c6a9:employee-reopen-approved`，`17:10:41.197682Z`，员工 `mem_xu` 在 My requests 对同一申请看到“已批准”和经理说明，API 状态仍为 `approved`，截图 `employee-approved-after-reload.png`。
- 额外冷启动核对在 API/Vite 重启后使用新的 Chromium context，仍看到同一申请 `approved` 和说明，截图 `employee-approved-after-cold-start.png`。之后脚本继续验证取消流程，故该额外检查将申请变为 `cancelled`；这不改变上述员工审批结果核对时的 `approved` 状态。整次回放的浏览器 console errors、page errors、HTTP 5xx 均为 0。
- 以上是本地回放证据，不是官方失败步骤日志；截图、重放记录和服务日志均保留在上述本地目录，目录不属于仓库提交内容。

## 根因判断与修复边界

- 当前提交的代码修复位于浏览器冒烟测试基础设施，不改业务 API、页面或断言：`examples/team_time_off/smoke.py` 的 `stop()` 从只终止直接子进程，改为在 POSIX 上向独立进程组发送 SIGTERM、超时后 SIGKILL；API/Vite 的四处启动均设置 `start_new_session=True`，以便清理整个服务进程组。这是为避免冒烟测试重启服务时遗留子进程的防护。
- 对照基线 `e154dbf`，Vite 原本就是通过 `node_modules/vite/bin/vite.js` 直接启动；并非 `npm run dev`。此前记录中关于 `npm run dev` 和 `Port 56577 is already in use` 的因果说法没有可复核日志支撑，现撤回为未证实，不作为官方失败根因。当前成功回放验证了有该进程组清理变更时的端到端流程，但没有单独复现并证明官方失败由遗留进程导致。
- 因官方逐行日志不可访问，官方失败的准确根因仍未确认。可确认的是本次改动范围属于测试进程管理而非业务逻辑；不能将“基础设施修复”推断成已证实的官方故障归因。

## 原有检查保留审计

- 对 `e154dbf..HEAD` 的 `examples/team_time_off/smoke.py` 完整差异只涉及 `signal` 导入、`stop()` 的进程组清理、四次服务进程的独立会话启动及相应 group ID 的清理传递。员工申请、经理审批、员工刷新、冷启动、取消/拒绝、数据库持久化、ICS/CSV 脱敏、浏览器 console/page/HTTP 5xx 断言均未删除、跳过或弱化；业务调用和断言行没有差异。
- `.github/workflows/ci.yml` 只将原有 `python scripts/smoke_timeoff_ci_recovery.py` 包在日志采集管道中，并保留同一命令、同一环境、同一失败状态（`set -o pipefail`）；另外新增 `if: always()` 的日志/证据上传步骤。没有新增条件跳过、`continue-on-error`、忽略失败退出码或缩减冒烟步骤。该 workflow 变更用于诊断，不是绕过失败的修复，因此保留。
- 以下是指定文件相对于基线 `e154dbf` 的完整 `git diff --unified=0` 输出；无省略段：

```diff
diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
index 9359178..8b1813a 100644
--- a/.github/workflows/ci.yml
+++ b/.github/workflows/ci.yml
@@ -135 +135,12 @@ jobs:
-        run: python scripts/smoke_timeoff_ci_recovery.py
+          TIME_OFF_SMOKE_ARTIFACT_DIR: ${{ runner.temp }}/time-off-browser-recovery
+        run: |
+          set -o pipefail
+          mkdir -p "$TIME_OFF_SMOKE_ARTIFACT_DIR"
+          python scripts/smoke_timeoff_ci_recovery.py 2>&1 | tee "$TIME_OFF_SMOKE_ARTIFACT_DIR/smoke.log"
+      - name: Upload time-off browser recovery evidence
+        if: always()
+        uses: actions/upload-artifact@v4
+        with:
+          name: time-off-browser-recovery
+          path: ${{ runner.temp }}/time-off-browser-recovery/
+          if-no-files-found: ignore
diff --git a/examples/team_time_off/smoke.py b/examples/team_time_off/smoke.py
index 6a58a97..3d6af1f 100644
--- a/examples/team_time_off/smoke.py
+++ b/examples/team_time_off/smoke.py
@@ -12,0 +13 @@ import shutil
+import signal
@@ -691,2 +692,2 @@ async def verify_approved_after_cold_start(
-def stop(process: subprocess.Popen[bytes] | None) -> None:
-    if process is None or process.poll() is not None:
+def stop(process: subprocess.Popen[bytes] | None, process_group_id: int | None = None) -> None:
+    if process is None:
@@ -694 +695,10 @@ def stop(process: subprocess.Popen[bytes] | None) -> None:
-    process.terminate()
+    if process.poll() is not None and process_group_id is None:
+        return
+    process_group = process_group_id or process.pid
+    if os.name == "posix":
+        try:
+            os.killpg(process_group, signal.SIGTERM)
+        except ProcessLookupError:
+            pass
+    elif process.poll() is None:
+        process.terminate()
@@ -698 +708,7 @@ def stop(process: subprocess.Popen[bytes] | None) -> None:
-        process.kill()
+        if os.name == "posix":
+            try:
+                os.killpg(process_group, signal.SIGKILL)
+            except ProcessLookupError:
+                pass
+        else:
+            process.kill()
@@ -731,0 +748,2 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
+    api_process_group_id: int | None = None
+    web_process_group_id: int | None = None
@@ -764,0 +783 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
+                start_new_session=True,
@@ -765,0 +785 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
+        api_process_group_id = api_process.pid
@@ -784,0 +805 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
+                start_new_session=True,
@@ -785,0 +807 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
+        web_process_group_id = web_process.pid
@@ -793 +815 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
-        stop(web_process)
+        stop(web_process, web_process_group_id)
@@ -795 +817,2 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
-        stop(api_process)
+        web_process_group_id = None
+        stop(api_process, api_process_group_id)
@@ -796,0 +820 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
+        api_process_group_id = None
@@ -803,0 +828 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
+                start_new_session=True,
@@ -804,0 +830 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
+        api_process_group_id = api_process.pid
@@ -811,0 +838 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
+                start_new_session=True,
@@ -812,0 +840 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
+        web_process_group_id = web_process.pid
@@ -884,2 +912,2 @@ def main(command: str = "python examples/team_time_off/smoke.py") -> int:
-            stop(web_process)
-            stop(api_process)
+            stop(web_process, web_process_group_id)
+            stop(api_process, api_process_group_id)
```

## CI 本地验证

按 `.github/workflows/ci.yml` 中的 `run:` 命令，在 Node 20 / Python 3.12 环境逐项验证后，将命令、退出码和结果补记于此。安装依赖使用 `/tmp/orgflow-ci-venv` 隔离环境，以匹配 CI 而不修改系统 Python。
