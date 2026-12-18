# 会议会后跟进清单浏览器验收说明

## 验收范围

`smoke_meeting_followup_checklist.py` 在隔离的 FastAPI、SQLite、Vite 和真实 Chromium 中检查「会议纪要行动项」的会后摘要分享。测试数据只在临时数据库中创建，截图只保留会后摘要区域。运行结束后，脚本比较会议、行动项和任务的完整前后快照，并只在报告中保存 SHA-256 摘要，确认预览、编辑和复制没有写回源数据且不公开源数据快照。

## 运行命令

在仓库根目录准备 Node.js、npm、Python 3.10 及以上版本、项目虚拟环境和与 Playwright 版本匹配的已有 Chromium。使用已有浏览器缓存运行下面的命令。

```bash
PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}" \
ORGFLOW_FOLLOWUP_SMOKE_OUTPUT_DIR="${TMPDIR:-/tmp}/meeting-followup-checklist" \
python scripts/smoke_meeting_followup_checklist.py
```

也可以用 `PLAYWRIGHT_EXECUTABLE_PATH` 或 `--browser-executable` 指定已有 Chromium，用 `ORGFLOW_FOLLOWUP_SMOKE_OUTPUT_DIR` 或 `--output-dir` 指定证据目录。依赖安装和完整前提见 [README 的会后跟进清单浏览器冒烟](../README.md#会后跟进清单浏览器冒烟)。

## 浏览器断言

冒烟脚本按以下顺序检查。

1. 创建含四个行动项的会议，其中行动项分属两名负责人，另有一个缺少截止日期。打开「预览分享摘要」后，四个行动项默认勾选，按负责人显示两个分组。
2. 清除一个行动项的负责人和截止日期。分组预览显示「未分配（待确认）」和「待确认」，Markdown 清单保留负责人、截止日期、纪要原句、来源会议编号及行动项编号。
3. 在本次分享草稿中改动另一项的负责人和截止日期，并取消一项勾选。分组预览即时反映改动，取消的行动项不出现在 Markdown 清单中。
4. 点击「复制摘要」，核对系统剪贴板与只读摘要文本完全一致。随后模拟剪贴板写入失败，确认页面提示手动复制、文本框保持只读，并能选中完整摘要。
5. 点击「清空选择」后，分组消失且清单没有勾选条目，再点击「全选行动项」确认四项恢复。
6. 打开没有行动项的会议，确认显示「暂无行动事项。」且仍可复制摘要，清单保留明确的中文空状态。
7. 检查浏览器控制台错误、页面异常、HTTP 5xx 和非 GET API 写请求，比较源数据前后快照，并要求源数据保持不变。

## 输出证据

脚本在输出目录写入以下文件。

- `grouped.png` 记录缺少负责人和截止日期后的分组预览。
- `selected.png` 记录改动负责人、截止日期并取消一项后的预览。
- `manual-copy.png` 记录剪贴板受限时的手动复制提示。
- `no-selection.png` 记录清空行动项选择后的空分组状态。
- `empty.png` 记录没有行动项的会议状态。
- `checklist.md` 保存通过系统剪贴板读取的 Markdown 摘要。
- `empty-checklist.md` 保存无行动项会议的可复制 Markdown 摘要。
- `review.json` 保存断言结果、源数据前后 SHA-256 摘要、浏览器错误收集结果和最终 `result`，不包含源数据、剪贴板全文、浏览器路径或本机服务地址。
- `backend.log`、`frontend.log` 仅保存在本地运行输出目录，不作为公开验收证据提交。

CI 会把该目录作为 `meeting-followup-checklist-browser-smoke` artifact 上传。本地验收运行生成的截图、合成数据 Markdown 摘要及脱敏 JSON 报告已随仓库保存，下面的截图均来自真实 Chromium 浏览器运行。

## 运行结果

2026 年 12 月 18 日运行 `python scripts/smoke_meeting_followup_checklist.py`，退出码为 `0`，报告结果为 `passed`。JSON 报告的九项断言全部为 `true`：两位负责人分组、未分配及缺失期限待确认、草稿编辑及取消选择、复制文本与预览一致、手动复制后备、清空及恢复选择、空会议摘要复制、源数据不变、无浏览器错误或写请求。完整源数据前后 SHA-256 均为 `9904415500754df2a874cc3472dcdd04aea818337a36b12898c9ef4d6a042a3c`；`consoleErrors`、`pageErrors`、`http5xx` 和 `browserWriteRequests` 均为空。Markdown 证据见[跟进清单](assets/meeting-followup-checklist/checklist.md)和[空会议摘要](assets/meeting-followup-checklist/empty-checklist.md)，机器可读结果见[JSON 验收报告](assets/meeting-followup-checklist/review.json)。

### 浏览器截图

![分组预览，含待确认负责人和截止日期](assets/meeting-followup-checklist/grouped.png)

![编辑负责人和日期并取消一项后的清单](assets/meeting-followup-checklist/selected.png)

![剪贴板受限时的手动复制状态](assets/meeting-followup-checklist/manual-copy.png)

![清空选择后的预览状态](assets/meeting-followup-checklist/no-selection.png)

![没有行动项的会议状态](assets/meeting-followup-checklist/empty.png)
