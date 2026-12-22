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

当前锁定版本的 Harness² 对编辑给出文字判断。只有明确归属于最终组合版 SKILL.md 的记录包含改动、观察依据，且均为 helped 时才支持替换。其他版本的好评、候选被选中或经验被收录，都不足以单独触发替换。若最终候选出现 `confounded`，自动进入下述复评流程。其余未获支持的情况保留原版。评价限于模拟回答，不代表业务成功率。

### 自动拆分复评

AgentLab 按最终候选的结构化编辑操作逐项拆分。每项都从同一个原版开始，单独无法应用的改动标为 incompatible。每项并行跑三轮，轮内由两个独立的 Codex CLI 调用分别生成原版与单项版的回答，再由 Harness² 的 reflect_adoption 通过 Codex CLI 评价差异。c1 是固定受评对象，未预设它更好。三轮之间不共享回答或判断。锁定版本的 Harness² 提示在差异只有一次试答支持时优先判为 confounded。每轮只看到本轮的一对回答，即使三轮出现相似差异，程序也不会自行将其改判为 helped。

每轮只计一票。归属于 c1 的目标技能判断全部为 helped 才记为 helped，任意 hurt 否决该项。三轮都有可识别的判断，至少两轮 helped，余下一轮允许 confounded 或 no observed effect。按原顺序合并通过项，即使只剩一项也重新与原版对照三轮。合并版满足同一条件才允许安装。没有入选项、合并冲突或复测未通过均保留原版。

每个可单独测试的操作额外使用 9 次模型调用，有入选项时再增加 9 次。初始报告保留不变。终端打印的 Isolation trial 是复评编号，回滚复评安装的版本要用这个编号。复评目录中的 report.json 通过 parent 指向原试验，selected 为从零开始的操作下标，scores 中 edit-1 为第一项，merged 为合并版。各项下按版本指纹和轮次保存 result.json 和执行记录。安装前会重新核对入选项和合并版的逐轮依据。

终端打印 Trial 编号。目录下的 sources.json 记录覆盖范围，reflection.json 保存判断行，report.json 保存决策。original.local.md 和 candidate.local.md 是完整本机副本，可能包含凭据，不要提交或外传。替换前校验源文件未变，写入并核对 backup.md，随后原子替换并校验。回滚需要指定原 Trial 编号和同一个技能，仅当文件仍为该候选时可回滚。回滚前另存 before-rollback.md。

相同输入和轮次复用已完成的报告。--round 可指定新一轮编号。复评中断后用原命令恢复，输入未变时复用已完成的对照轮。初始试验中断后检查记录并用新轮次重试。预览不替换技能，但会产生调用和框架经验。
