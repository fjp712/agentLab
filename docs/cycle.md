# 手动运行与回滚

在 agentLab 仓库根目录运行。需要 uv、已登录的 Codex CLI 和可用的模型。启动器使用 Python 3.12 及 requirements.txt 锁定的 Harness²。可在已有依赖环境中改用 python cycle.py。

~~~sh
./agentlab --skill verify-implementation
./agentlab --skill verify-implementation --preview
./agentlab --skill verify-implementation --rollback "$TRIAL"
~~~

三条命令分别用于执行、只预览和回滚，按需选择。默认查找 ~/.codex/skills 和 ~/.agents/skills。遇到同名冲突时指定 SKILL.md 的完整路径。--model 可更换模型。只有手动触发，没有定时任务。

## 范围与输入

默认目录为 ~/Library/Application Support/AgentLab/weekly，可用 --root 更改为 Git 外的本机私有目录。使用 excluded-threads.txt 每行设置一个要排除的线程 ID，或传入可重复的 --exclude。自动排除 CODEX_THREAD_ID。至少需要一个排除项。

按本机日期选取今天及前六天创建的 rollout 文件。同时检查 sessions 和 archived_sessions，按文件名去重。匹配工具参数中的技能路径、用户请求、进度和最终回答中的独立技能名。命中仅代表相关，不能证明实际调用。每个片段保留来源指纹、日期和行号。复制的相同观察去重。相同过滤后请求只试答一次。中断和不完整片段供分析，不能作为成功或失败依据。相邻消息只有明确提及目标时才记作未确认线索。

历史只读。输入包含过滤后的任务、技能、进度、最终回答和工具结果状态，不传原始工具正文和截图。程序自动过滤常见凭据、代码和图片，文本规则存在误删和漏检风险。Codex CLI 在临时空目录以只读、关闭工具的模式生成模拟回答，不重放历史命令。每个版本的试答只看到技能与请求。编辑、组合和反思可看历史观察和试答结果。无需另行标注、分组或准备独立验证集。超出模型容量或调用失败时不安装，不丢掉部分任务强行发布。

## 决策与恢复

一次试验联合处理所有请求。典型过程为基线回答、两次提议、两组试答、一次组合、一次组合版回答、一次反思。无效提议可能重试。命令会产生模型用量。

当前锁定版本的 Harness² 对编辑给出文字判断。只有明确归属于最终组合版 SKILL.md 的记录包含改动、观察依据，且均为 helped 时才支持替换。其他版本的好评、候选被选中或经验被收录，都不足以单独触发替换。hurt、confounded、no observed effect 或缺乏明确判断时保留原版。此结论限于模拟回答，不代表业务成功率。

终端打印 Trial 编号。目录下的 sources.json 记录覆盖范围，reflection.json 保存判断行，report.json 保存决策。original.local.md 和 candidate.local.md 是完整本机副本，可能包含凭据，不要提交或外传。替换前校验源文件未变，写入并核对 backup.md，随后原子替换并校验。回滚需要指定原 Trial 编号和同一个技能，仅当文件仍为该候选时可回滚。回滚前另存 before-rollback.md。

相同输入和轮次复用已完成的报告。--round 可指定新一轮编号。失败后检查记录并用新轮次重试。预览不替换技能，但会产生调用和框架经验。
