# 工作流交接文档导出：本地浏览器验证

此目录保留合成交接流程的真实浏览器 smoke 产物，便于复核导出内容和拓扑。该记录来自本地 FastAPI、Vite 与已有 Chromium 的实跑，**不代表 GitHub 托管 CI 运行结果**。

## 验证范围

- 通过真实 API 保存仓库内合成流程、创建工单，再更新流程定义以验证导出优先使用工单提交时的历史快照。
- 真实浏览器从“多级会签与工单流转”进入，选择该合成历史工单，确认拓扑仍显示提交时版本后，点击“导出交接文档”并接收真实下载；报告记录入口、工单、按钮、下载文件和拓扑截图。
- 在真实 UI 点击导出按钮并检查下载 Markdown；逐项核对中文标题、原始节点 ID、条件表达式，以及 Mermaid 图的全部节点和前向、条件、默认、退回边。
- 对合成流程中的 3 个负责人空缺节点逐节断言“未填写”；强制要求至少一条真实条件分支和显式退回边，并核对 Mermaid 与源定义中的完整边集合一致。
- 比较导出前后的源 JSON 字节、工作流定义和完整工作空间 API 快照；确认浏览器没有发出写请求。
- 检查浏览器 `console.error`、`pageerror`、HTTP 5xx 与写请求计数均为 0。仅复用已有 Chromium，不下载浏览器；服务、SQLite 数据库和原始日志均在 smoke 结束后清理。

## 基线差异复核

任务开始前基线为 `3fe8280fffb4b408d396261c29700de985309683`。复核本分支完整源码差异（含二进制截图及完整 blob 索引）可运行：

```bash
git diff --binary --full-index 3fe8280fffb4b408d396261c29700de985309683..HEAD
git diff --name-status 3fe8280fffb4b408d396261c29700de985309683..HEAD
```

完整差异涉及 16 个文件：`.github/workflows/ci.yml`、`README.md`、`docs/reviews/workflow-handoff-export/README.md`、`docs/reviews/workflow-handoff-export/handoff-smoke-output.txt`、`docs/reviews/workflow-handoff-export/samples/report.json`、`docs/reviews/workflow-handoff-export/samples/workflow-handoff.md`、`docs/reviews/workflow-handoff-export/samples/workflow-topology.png`、`examples/workflow_handoff/README.md`、`examples/workflow_handoff/workflow.json`、`orgflow_studio/task_comments_attachments/smoke.py`、`scripts/smoke_task_calendar.py`、`scripts/smoke_workflow_handoff_export.py`、`src/components/WorkflowCenterView.handoff.test.tsx`、`src/components/WorkflowCenterView.tsx`、`src/utils/workflowHandoff.test.ts`、`src/utils/workflowHandoff.ts`。上述命令可核对所有行级改动和新增截图，不只包含交接功能文件。

CI 的具体差异是：后端 Ruff 路径列表新增 `scripts/smoke_workflow_handoff_export.py`；Chromium job 新增交接导出 smoke，成功或失败时都尝试上传其产物；Pages job 原有本地等价构建命令仍为 `npm ci` 和 `GITHUB_PAGES=true npm run build`。

两处既有 smoke 的具体差异也在完整 diff 中：`scripts/smoke_task_calendar.py` 按当前周/月视图可见范围核对事件数量，并实际切换到下一周验证跨周任务；`orgflow_studio/task_comments_attachments/smoke.py` 在每次上传完成后等待上传控件重新可用，再继续上传或下载。这两处仅修正 smoke 与 UI 时序/可见范围的契合，不改变交接导出行为。

## 产物

- [workflow-handoff.md](samples/workflow-handoff.md)：真实 UI 下载的交接文档，内容来自合成示例。
- [workflow-topology.png](samples/workflow-topology.png)：真实应用拓扑区域截图；不是 Mermaid 独立渲染截图。
- [report.json](samples/report.json)：脱敏断言、计数和 SHA-256 摘要。
- [handoff-smoke-output.txt](handoff-smoke-output.txt)：成功运行的控制台摘要；不包含失败 traceback、私有路径或服务日志。

## 复跑

按[示例准备说明](../../../examples/workflow_handoff/README.md)安装应用依赖并准备已有 Playwright Chromium 后，在仓库根目录运行：

```bash
python scripts/smoke_workflow_handoff_export.py --output-dir "$TMPDIR/workflow-handoff"
```

该命令要求输出目录不存在或为空。脚本使用隔离的临时数据库，不写入日常数据库；不会自行下载浏览器。若要重新生成本目录证据，请将 `--output-dir` 指向一个新的空目录，检查产物后再更新样例。
