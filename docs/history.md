# P2.5 日常工作经验接入

[路线图](roadmap.md) · [项目状态](project-status.md)

这套命令只在本机运行。读取范围是本机日期下当天及往前共 1 至 7 个自然日的 Codex 会话文件夹，按文件起始日期筛选。不会读取其他工具的聊天记录。跨日会话若起始目录不在范围内则不会入选。没有后台采集、网络请求、模型调用或自动发布。

## 操作

使用 Python 3.12。选择仓库外、仅自己可读写的专用目录。Codex 环境提供 CODEX_THREAD_ID 时自动排除当前对话。在普通终端中请将 CURRENT_UUID 换成要排除的会话编号。可多次传入 --exclude。无排除项时禁止读取历史。

```sh
DATA="$HOME/Library/Application Support/AgentLab/history"
python3 history.py sync "$DATA" --days 7 --exclude CURRENT_UUID
python3 history.py report "$DATA"
```

sync 扫描标准 ~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl。未变的文件复用索引，变化文件完整重算，原子替换本地 history.json。下次同步时移出窗口、排除或不可用的文件从索引消失。不可读文件见 unavailable。排除按文件名中的会话编号匹配，不保证识别其他会话中复制的片段。避免对同一目录并发同步。

report 只读索引。opportunities 按类型和可能关联的位置汇总。cases 给出匿名编号、日期、行号、观察次数、建议和预期策略。episode 表示一段可疑行为，不能当作已经确认的错误。将以下 CASE_ID 替换为 cases 中的 id。

```sh
python3 history.py locate "$DATA" --case CASE_ID --exclude CURRENT_UUID
python3 history.py verify "$DATA" --case CASE_ID --exclude CURRENT_UUID
python3 history.py replay "$DATA" --case CASE_ID
python3 history.py replay "$DATA" --case CASE_ID --action diagnose
```

- locate 只在本机显示源文件名和行号。不要分享文件名或原文。
- verify 重新读取匹配文件并核对能否提取同一线索。文件变化、日期过期或排除范围不匹配时拒绝，先核对授权再同步。
- replay 只读取脱敏后的特征，生成一道策略选择题。传入动作后返回 matched。其含义仅为是否命中预设策略，不证明真实缺陷已修复。不会执行原命令、向模型发送数据或改动项目。P1 的字段验收评分和这里的行为题分别统计。
- 只有人工核实问题后才考虑改动。若需改文件复核，在对应项目的独立临时 Git 工作树中验证，结束后移除工作树。涉及外部系统的操作另行核实授权，工作树不能隔离远端写入。

## 识别与建议

| 信号 | 当前判据 | 优先复核位置与可选动作 |
| --- | --- | --- |
| correction | 已有回复或工具操作后，用户短消息命中纠正词 | 范围用 AGENTS.md 对齐目标 realign，验收用 Skill 补证据 check_evidence，工具偏好用 check_tool |
| repeat_failure | 同轮串行两次完全相同的调用均返回失败 | 工具重试策略 diagnose |
| failure_cluster | 同轮同类工具有三种不同调用返回失败 | 工具诊断策略 triage，分别归因 |
| repeat_read | 同轮同一读取连续成功至少三次 | 读取策略 check_freshness |
| same_observation | 同轮连续读取期间相同调用返回相同非短内容 | 读取策略 check_freshness，注意必要的状态复查 |

识别依赖 response_item 消息和工具输出格式。只匹配短文本，忽略长上下文、代码块等。判断工具结果时识别退出码和错误标记。非零退出码也可能是预期的空搜索。仅有外层完成标记时记为 unknown。并行、封装、多语言和截断均可能导致漏检。此处是规则筛查，不能据此计算真实任务失败率或归因到具体代码。

## 数据范围

原文、指令、结果内容和参数只在本机内存中处理。索引保存文件名摘要、日期、文件状态、计数、行号和分类。它仍属于私有数据。索引目录需为本人所有且不开放组和其他用户权限。程序跳过符号链接及多重硬链接的输入。移除专用目录下的 history.json 即可清除该份索引，不影响原始会话。测试使用合成样本，不需要读取本机历史。

```sh
python3 -B -m unittest test_history
```
