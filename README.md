# Agent Lab

用 [Harness²](https://github.com/google-research/harness2) 和 Codex CLI 联合分析一个技能最近七个自然日的本机 Codex 历史。只按手动命令运行。试答阶段不操作业务系统。

~~~sh
./agentlab --skill verify-implementation
~~~

**这条命令可能修改已安装的 SKILL.md。** 框架明确支持最终改动时，程序先备份原文件，再替换并校验。只看建议可加 `--preview`。未获得明确支持时原文件不变。

初次使用需安装 uv、登录 Codex CLI，并指定要排除的会话。详见[命令与回滚](docs/cycle.md)、[实测记录](docs/project-status.md)和[路线图](docs/roadmap.md)。

## 离线检查

~~~sh
uv run --no-project --python 3.12 --with-requirements requirements.txt python -m unittest
~~~
