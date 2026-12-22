# 手动运行

需要 uv 和已登录的 Codex CLI。启动器使用 Python 3.12 和 requirements.txt 锁定的 Harness²。默认在 ~/.codex/skills 和 ~/.agents/skills 查找技能。重名时传入 SKILL.md 完整路径。

~~~sh
./agentlab --skill verify-implementation --exclude "$CURRENT_THREAD" --exclude "$SOURCE_THREAD"
./agentlab --skill verify-implementation --baseline-backup "$TRIAL"
~~~

运行前配置排除项。程序合并可重复的 --exclude、环境变量 CODEX_THREAD_ID 和私有目录下每行一个线程 ID 的 excluded-threads.txt。至少需要一个排除项。默认私有目录是 ~/Library/Application Support/AgentLab/weekly，可用 --root 指定 Git 外的仅本人可读写目录。

第一条命令从已安装文件读取基线。第二条从旧版试验的 backup.md 读取基线，核对路径和内容指纹，仅供这次实验使用。--model 选择模型。--round 指定新实验编号。相同输入默认复用已完成的任务，--preview 保留兼容性，所有优化命令均只生成候选。需要恢复旧版试验安装的文件时，单独使用 --rollback "$TRIAL"，仅在当前版本和原始备份都匹配时执行。

## 会话与模型

按本机当天及前六天创建的 Codex rollout 文件筛选，包含 sessions 和 archived_sessions。只有在窗口内的线程参与归组。排除自动审批线程、指定线程及可追溯到指定线程的派生分支。用户或助手明确提及技能、委派消息提及技能、工具调用引用技能路径均可命中。自动注入的通用技能目录和项目规则不单独触发匹配。命中只表示有关联。

一个主会话连同窗口内关联的子线程构成一个框架任务。保留消息、时间、线程、行号、委派、工具调用与输出、进度、交付、反馈、中断和压缩记录。重复请求保留。排除内部推理和用量遥测。不会从历史记录指向的路径重新读取业务文件。

模型收到 Skill、用户与委派索引、技能引用位置和本任务的只读资料接口。长消息可分段连续读取，嵌入图片可按编号查看。上下文只在本机组装，原文按索引和实际读取请求交给 Codex CLI 的外部模型，不做脱敏。完整可读不代表模型逐条读过。archive-access.jsonl 保存查阅动作与范围。不要将原始记录、候选、经验或运行目录加入 Git。

## 实验

按会话顺序调用 Harness² run_domain，使用 seq、k=1。每个任务从共同基线开始，先模拟交付，再由框架提出通用和领域候选、分别试用、组合、执行组合版和反思。可编辑范围为目标 SKILL.md。回答和编辑调用均在临时目录中进行，关闭 shell、网页搜索、应用及多智能体，只提供本次归档的只读工具。没有真实业务操作。历史交付对模型可见，结果不能作为盲测准确率或真实业务收益。

每个试验目录中的 sources 保存会话，base 保存基线，executions 和 editor 保存运行信息，runs 保存原生候选和判断，library 保存有依据的经验。report.json 记录任务状态和各任务开始前的经验数量。框架可能不保留新经验，也可能保留原版。任务状态 ok 代表流程完成。具体是否发生回退需核对原生 summary.json。不同试验使用各自的经验库。
