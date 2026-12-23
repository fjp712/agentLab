# Agent Lab

全局或项目 AGENTS.md、单个 Skill，一次 Harness² 任务，一份候选。将指定日期窗口（默认七个自然日，可传 `--days 30`）内匹配的完整会话作为同一任务的材料。模型通过只读工具查阅原生工作目录，按需打开会话、历史经验、候选、执行轨迹和交付物。采用原生 Propose、Probe、Compose、Reflect，由 Harness² 原生 Library 按目标隔离经验，从空库开始，不迁移旧经验。

~~~sh
# 优化全局规则，使用窗口内所有符合条件的会话
./agentlab --agents
# 仅使用项目范围内的会话
./agentlab --agents /path/to/project/AGENTS.md
./agentlab --skill verify-implementation
# 使用旧实验的原版与会话快照，仅运行一个新任务
./agentlab --skill verify-implementation --from-stream "$STREAM"
~~~

需要 uv、已登录的 Codex CLI 和排除线程配置。命令使用外部模型。**模型可读取完整目标文件 与匹配会话中的原文、工具结果、代码、凭据和内嵌图片。** 仅在信任所选模型接收这些内容时使用。模拟不会重放历史命令、访问业务系统或自动替换现用文件。

[命令与数据范围](docs/cycle.md) · [当前状态](docs/project-status.md) · [路线图](docs/roadmap.md) · [论文第 2 章](https://arxiv.org/pdf/2610.14224#page=4)

## 离线检查

~~~sh
uv run --no-project --python 3.12 --with-requirements requirements.txt python -m unittest
~~~
