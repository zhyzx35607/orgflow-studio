# 采购流程交接示例交接文档

## 流程概况

| 配置项 | 已记录内容 |
| --- | --- |
| 流程 ID | wf&#95;handoff&#95;example |
| 流程名称 | 采购流程交接示例 |
| 工作区 ID | ws&#95;nebula |
| 表单 ID | schema&#95;capex&#95;procure |
| 版本 | 1 |
| 流程说明 | 主管初审与联合会签后按含税总金额路由；审批可退回申请人补充后重提。 |
| 节点数 | 6 |

## 阅读说明

- 本文仅导出传入流程的已记录配置，不推断负责人，不补写节点操作说明。
- 节点按原配置顺序列出，仅用于查阅，不代表执行顺序；不会按数组相邻位置补连边。
- 实线依据节点类型记录下一节点或条件分支；结束节点没有前向出边，条件网关不使用 nextNodeId。其他已记录字段仍列于节点配置。
- 条件网关按优先级从小到大匹配，首个满足条件的分支生效，否则走默认分支。本文保留分支配置顺序，不执行表达式。
- 虚线仅表示显式配置的允许退回目标，不是普通后继。未填写或空退回列表时，运行时按祖先节点规则确定，不能解释为禁止退回。
- 并行会签是多人审批节点，不表示并行分支；角色代码仅展示记录值，不用于推断负责人。
- 图中保留已记录的分支和回路，不递归展开；未知引用目标标为“未找到节点”。

## 流程图

```mermaid
flowchart TD
  node_0(["申请人发起<br/>ID：handoff_start"])
  node_1["部门主管初审<br/>ID：handoff_review"]
  node_2["架构与供应链联合会签<br/>ID：handoff_countersign"]
  node_3{"采购金额条件路由<br/>ID：handoff_gateway"}
  node_4["财务终审<br/>ID：handoff_finance"]
  node_5(["采购立项归档<br/>ID：handoff_end"])
  node_0 --> node_1
  node_1 --> node_2
  node_1 -.->|"允许退回（配置）"| node_0
  node_2 --> node_3
  node_2 -.->|"允许退回（配置）"| node_0
  node_2 -.->|"允许退回（配置）"| node_1
  node_3 -->|"分支：含税总金额不少于 50,000 元；条件：grandTotal #62;= 50000；优先级：1；ID：handoff_high_value"| node_4
  node_3 -->|"默认分支"| node_5
  node_4 --> node_5
  node_4 -.->|"允许退回（配置）"| node_0
  node_4 -.->|"允许退回（配置）"| node_1
  node_4 -.->|"允许退回（配置）"| node_2
```

## 节点配置

### 申请人发起

| 配置项 | 已记录内容 |
| --- | --- |
| 原始节点 ID | handoff&#95;start |
| 节点名称 | 申请人发起 |
| 节点类型 | 开始（start） |
| 负责人（assigneeIds） | 未填写 |
| 角色代码（roleCode） | 未填写 |
| 会签策略（countersignPolicy） | 未填写 |
| 通过比例（passRatio） | 未填写 |
| 时限（slaHours，小时） | 未填写 |
| 自动跳过条件（autoSkipExpr） | 未填写 |
| 下一节点（nextNodeId） | 部门主管初审（ID：handoff&#95;review） |
| 默认下一节点（defaultNextNodeId） | 未填写 |
| 允许退回节点（allowReturnToNodeIds） | 未填写（运行时按祖先节点规则确定） |

#### 条件分支配置（branches）

未填写。

### 部门主管初审

| 配置项 | 已记录内容 |
| --- | --- |
| 原始节点 ID | handoff&#95;review |
| 节点名称 | 部门主管初审 |
| 节点类型 | 串行审批（serial&#95;approval） |
| 负责人（assigneeIds） | 周牧野（ID：mem&#95;zhou） |
| 角色代码（roleCode） | 未填写 |
| 会签策略（countersignPolicy） | 未填写 |
| 通过比例（passRatio） | 未填写 |
| 时限（slaHours，小时） | 24 |
| 自动跳过条件（autoSkipExpr） | 未填写 |
| 下一节点（nextNodeId） | 架构与供应链联合会签（ID：handoff&#95;countersign） |
| 默认下一节点（defaultNextNodeId） | 未填写 |
| 允许退回节点（allowReturnToNodeIds） | 申请人发起（ID：handoff&#95;start） |

#### 条件分支配置（branches）

未填写。

### 架构与供应链联合会签

| 配置项 | 已记录内容 |
| --- | --- |
| 原始节点 ID | handoff&#95;countersign |
| 节点名称 | 架构与供应链联合会签 |
| 节点类型 | 并行会签（parallel&#95;countersign） |
| 负责人（assigneeIds） | 林知夏（ID：mem&#95;lin）<br>陈予安（ID：mem&#95;chen） |
| 角色代码（roleCode） | 未填写 |
| 会签策略（countersignPolicy） | 全员通过（unanimous） |
| 通过比例（passRatio） | 1 |
| 时限（slaHours，小时） | 48 |
| 自动跳过条件（autoSkipExpr） | 未填写 |
| 下一节点（nextNodeId） | 采购金额条件路由（ID：handoff&#95;gateway） |
| 默认下一节点（defaultNextNodeId） | 未填写 |
| 允许退回节点（allowReturnToNodeIds） | 申请人发起（ID：handoff&#95;start）<br>部门主管初审（ID：handoff&#95;review） |

#### 条件分支配置（branches）

未填写。

### 采购金额条件路由

| 配置项 | 已记录内容 |
| --- | --- |
| 原始节点 ID | handoff&#95;gateway |
| 节点名称 | 采购金额条件路由 |
| 节点类型 | 条件网关（condition&#95;gateway） |
| 负责人（assigneeIds） | 未填写 |
| 角色代码（roleCode） | 未填写 |
| 会签策略（countersignPolicy） | 未填写 |
| 通过比例（passRatio） | 未填写 |
| 时限（slaHours，小时） | 未填写 |
| 自动跳过条件（autoSkipExpr） | 未填写 |
| 下一节点（nextNodeId） | 未填写 |
| 默认下一节点（defaultNextNodeId） | 采购立项归档（ID：handoff&#95;end） |
| 允许退回节点（allowReturnToNodeIds） | 未填写（运行时按祖先节点规则确定） |

#### 条件分支配置（branches）

| 分支 ID | 名称 | 条件表达式 | 优先级 | 目标节点 |
| --- | --- | --- | --- | --- |
| handoff&#95;high&#95;value | 含税总金额不少于 50,000 元 | grandTotal &#62;= 50000 | 1 | 财务终审（ID：handoff&#95;finance） |

### 财务终审

| 配置项 | 已记录内容 |
| --- | --- |
| 原始节点 ID | handoff&#95;finance |
| 节点名称 | 财务终审 |
| 节点类型 | 串行审批（serial&#95;approval） |
| 负责人（assigneeIds） | 苏瑾言（ID：mem&#95;su） |
| 角色代码（roleCode） | 未填写 |
| 会签策略（countersignPolicy） | 未填写 |
| 通过比例（passRatio） | 未填写 |
| 时限（slaHours，小时） | 24 |
| 自动跳过条件（autoSkipExpr） | 未填写 |
| 下一节点（nextNodeId） | 采购立项归档（ID：handoff&#95;end） |
| 默认下一节点（defaultNextNodeId） | 未填写 |
| 允许退回节点（allowReturnToNodeIds） | 申请人发起（ID：handoff&#95;start）<br>部门主管初审（ID：handoff&#95;review）<br>架构与供应链联合会签（ID：handoff&#95;countersign） |

#### 条件分支配置（branches）

未填写。

### 采购立项归档

| 配置项 | 已记录内容 |
| --- | --- |
| 原始节点 ID | handoff&#95;end |
| 节点名称 | 采购立项归档 |
| 节点类型 | 结束（end） |
| 负责人（assigneeIds） | 未填写 |
| 角色代码（roleCode） | 未填写 |
| 会签策略（countersignPolicy） | 未填写 |
| 通过比例（passRatio） | 未填写 |
| 时限（slaHours，小时） | 未填写 |
| 自动跳过条件（autoSkipExpr） | 未填写 |
| 下一节点（nextNodeId） | 未填写 |
| 默认下一节点（defaultNextNodeId） | 未填写 |
| 允许退回节点（allowReturnToNodeIds） | 未填写（运行时按祖先节点规则确定） |

#### 条件分支配置（branches）

未填写。
