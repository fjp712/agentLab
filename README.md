# Agent Lab

手动指定一个 Skill，将最近七个自然日的相关 Codex 会话交给 [Harness²](https://github.com/google-research/harness2) 逐组模拟。每组从同一份基线开始，原生调度器组织提议、试用、组合和反思，同一 Skill 可跨周复用经验。最后增加一个文档整合任务，输出统一候选和相对基线的差异。

~~~sh
./agentlab --skill verify-implementation
# 仅整合已完成的试验，不重跑历史任务
./agentlab --skill verify-implementation --integrate "$STREAM"
~~~

需要 uv、已登录的 Codex CLI 和排除线程配置。命令使用外部模型。**模型可读取完整 Skill 与匹配会话中的原文、工具结果、代码、凭据和内嵌图片。** 仅在信任所选模型接收这些内容时使用。模拟不会重放历史命令、访问业务系统或自动替换已安装技能。

[命令与数据范围](docs/cycle.md) · [当前状态](docs/project-status.md) · [路线图](docs/roadmap.md) · [论文第 2 章](https://arxiv.org/pdf/2610.14224#page=4)

## 离线检查

~~~sh
uv run --no-project --python 3.12 --with-requirements requirements.txt python -m unittest
~~~
