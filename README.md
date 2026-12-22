# Agent Lab

一个 Skill，一次 Harness² 任务，一份候选。将最近七个自然日内匹配的完整会话作为同一任务的材料。模型通过只读工具查阅原生工作目录，按需打开会话、历史经验、候选、执行轨迹和交付物。采用原生 Propose、Probe、Compose、Reflect，由 Harness² 原生 Library 按 Skill 管理经验，从空库开始，不迁移旧经验。

~~~sh
./agentlab --skill verify-implementation
# 使用旧实验的原版与会话快照，仅运行一个新任务
./agentlab --skill verify-implementation --from-stream "$STREAM"
~~~

需要 uv、已登录的 Codex CLI 和排除线程配置。命令使用外部模型。**模型可读取完整 Skill 与匹配会话中的原文、工具结果、代码、凭据和内嵌图片。** 仅在信任所选模型接收这些内容时使用。模拟不会重放历史命令、访问业务系统或自动替换已安装技能。

[命令与数据范围](docs/cycle.md) · [当前状态](docs/project-status.md) · [路线图](docs/roadmap.md) · [论文第 2 章](https://arxiv.org/pdf/2610.14224#page=4)

## 离线检查

~~~sh
uv run --no-project --python 3.12 --with-requirements requirements.txt python -m unittest
~~~
