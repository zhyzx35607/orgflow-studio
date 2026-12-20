# 工作流交接文档导出：本地浏览器验证

此目录保留合成交接流程的真实浏览器 smoke 产物，便于复核导出内容和拓扑。该记录来自本地 FastAPI、Vite 与已有 Chromium 的实跑，**不代表 GitHub 托管 CI 运行结果**。

## 验证范围

- 通过真实 API 保存仓库内合成流程、创建工单，再更新流程定义以验证导出优先使用工单提交时的历史快照。
- 在真实 UI 点击导出按钮并检查下载 Markdown；逐项核对中文标题、原始节点 ID、条件表达式，以及 Mermaid 图的全部节点和前向、条件、默认、退回边。
- 比较导出前后的源 JSON 字节、工作流定义和完整工作空间 API 快照；确认浏览器没有发出写请求。
- 检查浏览器 `console.error`、`pageerror`、HTTP 5xx 与写请求计数均为 0。仅复用已有 Chromium，不下载浏览器；服务、SQLite 数据库和原始日志均在 smoke 结束后清理。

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
