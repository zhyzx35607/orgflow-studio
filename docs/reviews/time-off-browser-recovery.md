# 请假浏览器流程故障记录

## 失败运行

- GitHub Actions run：`49768532855`，job：`153321054571`（`Time Off Browser Smoke`）。
- 运行分支：`ai/auto-20261222-orgflow-timeoff-conflict-preview`；失败提交：`2860adb3d727bed4e8cb500fcdc86ad754392fd6`。
- 失败步骤：`Exercise employee and manager time-off flows`，于 `2026-12-16 09:52:52 UTC` 结束并返回退出码 1。
- 该 SHA 属于先前分支，不是本次恢复分支的当前提交。GitHub job 日志下载接口返回 403；本地对同一失败命令的复现日志及浏览器回放证据保存在 `$TMPDIR/run142-repro-artifacts/`。

## 首个实际失败点

本地真实浏览器回放已完成员工提交、主管审批及员工刷新查看；申请状态和页面截图均已记录，浏览器诊断没有控制台错误、页面异常或 HTTP 5xx。失败发生在烟测冷启动阶段：FastAPI 已重启后，第二次启动 Vite 因原 Vite 子进程仍占用同一端口而退出，日志为 `Port 56577 is already in use`。

因此，失败不在请假页面行为、审批 API 实现或应用启动配置，而在烟测进程管理：原脚本通过 `npm run dev` 启动，停止时只终止 npm 父进程，遗留了 Vite 子进程。修复为直接启动 `node_modules/vite/bin/vite.js`，让现有清理逻辑停止实际服务进程；完整冒烟仍验证服务重启和 SQLite 持久化。
