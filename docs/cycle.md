# 手动运行

需要 uv 和已登录的 Codex CLI。启动器使用 Python 3.12 和 requirements.txt 锁定的 Harness²。默认在 ~/.codex/skills 和 ~/.agents/skills 查找技能。重名时传入 SKILL.md 完整路径。

~~~sh
./agentlab --skill verify-implementation --exclude "$CURRENT_THREAD" --exclude "$SOURCE_THREAD"
./agentlab --skill verify-implementation --baseline-backup "$TRIAL"
./agentlab --skill verify-implementation --from-stream "$STREAM"
~~~

运行前配置排除项。程序合并可重复的 --exclude、环境变量 CODEX_THREAD_ID 和私有目录下每行一个线程 ID 的 excluded-threads.txt。至少需要一个排除项。默认私有目录是 ~/Library/Application Support/AgentLab/weekly，可用 --root 指定 Git 外的仅本人可读写目录。

第一条命令从已安装文件读取基线。第二条从旧版试验的 backup.md 读取基线，核对路径和内容指纹，仅供这次实验使用。第三条从此前已完成的多任务试验目录读取原版和所有会话事件，检查技能名、指纹、数量和线程排除项，不重新扫描历史或执行旧任务。--model 选择模型。--round 指定新实验编号。相同输入默认复用已完成的任务，--preview 保留兼容性，所有优化命令均只生成候选。需要恢复旧版试验安装的文件时，单独使用 --rollback "$TRIAL"，仅在当前版本和原始备份都匹配时执行。

## 会话与模型

按本机当天及前六天创建的 Codex rollout 文件筛选，包含 sessions 和 archived_sessions。只有在窗口内的线程参与归组。排除自动审批线程、指定线程及可追溯到指定线程的派生分支。用户或助手明确提及技能、委派消息提及技能、工具调用引用技能路径均可命中。自动注入的通用技能目录和项目规则不单独触发匹配。命中只表示有关联。

一个主会话及其子线程组成一组材料。所有组放入同一个任务，保留原始顺序、消息、工具输入与输出、图片引用、时间、线程和委派关系。重复提问也会保留。排除内部推理和用量遥测。历史中的本机路径不作为打开外部文件的授权。

## 一次任务

原生 run_task 使用 seq、k=1。基线试答、通用和领域提议及试用、组合、组合版试答和反思都在同一任务中。试答以归档为依据模拟实际交付。没有额外整合任务，也没有自动安装。任务完成不代表业务改善，候选和基线可以相同。

每个 Codex CLI 调用都从临时目录开始，关闭用户配置、shell、网络搜索、应用和子代理。只读 MCP 仅允许访问当前阶段的文件清单。执行者可以看到当前版本的 harness 和 source。编辑与反思使用 Harness² 为该阶段构建的目录，包括可用的 library、rollouts、deliverables、pool、decisions 和版本文件。模型按需列目录、读取分页文本、检索行号或打开内嵌图片。文件先保存在本机，模型提示词不拼接全目录内容。外部模型可以按需取得未脱敏的材料。不要把试验目录、原文、候选或经验加入 Git。

source/INDEX.md 列出每组会话路径，组内 index.md 指向具体请求、委派和 Skill 引用，events.jsonl 保存完整事件。library/INDEX.md 按框架原生方式列出可用经验和组件路径。命中、检索、打开与采纳是不同概念。模型可能只读部分文件。

## 版本与观察

每轮目录有 base、sources、executions、editor、runs 和 library。最终输出为 SKILL.md 和对照本轮原版的 changes.diff。report.json 保存候选指纹、回退状态、阶段用量与读取文件路径。每个调用的 archive-access.jsonl 可追溯行范围、搜索命中数和图片编号。usage.json 的 input_tokens 已包含 cached_input_tokens，汇总总量时仅加 output_tokens。没有上报用量时不视为零。

同一私有根目录按 Skill 名称隔离跨周经验。快照 prior.json 通过原生 Library.add 加载历史候选与经验，跳过相同单任务指纹。旧多任务试验的每组经验仍可检索。用同一批材料观察经验复用时，数据存在重叠，不属于独立盲测。成功且未回退时，仅保存框架原生保留的经验。
