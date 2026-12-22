# Agent Lab

用一条历史任务和一份 Skill 副本启动 [Harness²](https://github.com/google-research/harness2)。框架提出改动，试跑不同版本，比较回答，再组合候选和提炼经验。生成候选无需预设场景、标签或样本分区。是否值得采用，另用独立证据验证。

[操作指南](docs/cycle.md) · [进度与证据](docs/project-status.md) · [路线图](docs/roadmap.md)

## 工作流程

1. 从最近七个自然日的本机 Codex JSONL 选择任务，排除当前和来源会话。历史记录只读，不复验业务项目。
2. 指定 --model，用 Codex CLI 执行一轮。发送前自动过滤凭据、代码与图片。只有编辑和反思能参考历史表现，作答只看冻结请求和对应版本的 Skill。
3. 可选用桌面 Strata 归纳历史、定位独立证据。Jev 只做可选的匿名分类。两者均不影响候选生成。
4. 积累独立样本后，用 --evaluate 对保存的候选做重复盲测。检查退化与词元成本。只有符合条件的私有快照才可人工批准或回滚，不自动安装。

## 快速检查

使用 Python 3.12，在仓库外创建虚拟环境并激活。

~~~sh
python -m pip install -r requirements.txt
python -m unittest
python cycle.py --help
~~~
