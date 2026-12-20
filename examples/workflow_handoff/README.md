# 工作流交接文档导出示例

[workflow.json](workflow.json) 是可直接交给现有保存接口的 `WorkflowDefinition`，不引入新的流程模型。它使用星云智造协同空间（`ws_nebula`）的种子表单 `schema_capex_procure`，流程 ID 为 `wf_handoff_example`。

## 示例内容

正常前向路径是「申请人发起 → 部门主管初审 → 架构与供应链联合会签 → 采购金额条件路由 → 财务终审或采购立项归档」。所有审批负责人均来自现有种子成员：

| 节点 | 已配置负责人 |
| --- | --- |
| 部门主管初审（`handoff_review`） | 周牧野（`mem_zhou`） |
| 架构与供应链联合会签（`handoff_countersign`） | 林知夏（`mem_lin`）、陈予安（`mem_chen`） |
| 财务终审（`handoff_finance`） | 苏瑾言（`mem_su`） |

- 开始、网关和结束节点没有配置负责人，导出应显示「未填写」，不以申请人或当前操作身份补齐。
- 网关显式分支 `handoff_high_value` 的条件是 `grandTotal >= 50000`，目标为财务终审；默认出口为采购立项归档。交接文档保留条件原文，不执行表达式，也不推断本次申请会走哪条分支。
- 审批节点使用 `allowReturnToNodeIds` 配置退回，其中包含起点 `handoff_start`，覆盖「退回申请人 → 补充后重提」的业务回路；正常前向边仍是合法 DAG，不把退回伪装成前向连线。
- 会签采用全票通过（`unanimous`、`passRatio: 1`），审批节点配置 24 或 48 小时 SLA；文档展示原配置，不据此生成新的负责人或业务规则。

## 首次准备

需要 Python 3.10+、Node.js 和 npm。以下命令均在仓库根目录运行；虚拟环境和验证产物放在 `TMPDIR`，未设置时使用 Git 忽略的 `.tmp`：

```bash
export TMPDIR="${TMPDIR:-$PWD/.tmp}"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/workflow-handoff-venv"
. "$TMPDIR/workflow-handoff-venv/bin/activate"
python -m pip install -r backend/requirements.txt -r examples/team_time_off/requirements.txt
npm ci
```

已有 Playwright Chromium 缓存时直接复用，也可用 `--browser-executable /path/to/chromium` 指定已安装的浏览器。仅在首次且没有可用浏览器时，另行执行以下安装命令（需要网络）；验证脚本本身不下载浏览器：

```bash
python -m playwright install chromium
```

## 一键导出验证

在已激活上述虚拟环境的终端运行：

```bash
python scripts/smoke_workflow_handoff_export.py --output-dir "$TMPDIR/workflow-handoff"
```

脚本读取本目录的 JSON，通过真实 API 保存到隔离的临时数据库，启动前后端，并在真实浏览器中点击「导出交接文档」下载 Markdown，不写入日常使用的数据库。验证产物保存在指定输出目录，便于检查下载内容和本地排查；这不是对远程 CI 结果的声明。

## 在应用中使用

1. 按[根目录快速运行说明](../../README.md#快速运行)启动应用，打开「多级会签与工单流转」。
2. 在工单队列选择需要交接的工单，确认上方「流程编排拓扑」的名称与版本，再点击「导出交接文档」。导出的是当前可见流程（`displayWorkflow`）：工单流程快照优先，没有快照时回退到对应流程定义；不会修改、保存或发布源工作流。
3. 将下载的 `.md` 作为普通文本或 Markdown 打开。不安装 OrgFlow Studio 也能阅读步骤、负责人、分支、默认出口和退回配置；支持 Mermaid 的阅读器还可显示流程图，不支持 Mermaid 也不影响文字步骤。

导出内容只依据原流程的名称、ID、负责人、条件和配置，不补造缺失信息。交接前检查 Markdown 是否适合分享；临时数据库、浏览器数据、完整空间快照和服务原始日志留在本地，不作为公开验证材料。
