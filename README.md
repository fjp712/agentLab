# Agent Lab

从真实 Codex 会话提炼任务，依据目标 Skill 的职责判断历史动作是否履职，单独记录业务条件是否满足。业务主题由本机模型归纳。新增主题不需要编写场景文件。当前评估方式是对匿名任务和交付摘要做判断，不能代替真实工具执行。

[操作指南](docs/cycle.md) · [进度与证据](docs/project-status.md) · [路线图](docs/roadmap.md)

## 工作流程

1. 指定 Skill，或直接选取最近七个自然日内的会话。排除当前会话。
2. Strata 桌面端在本机概括目标、实际动作、后续反馈、判定条件及问题类型，按语义聚类。
3. 查看匿名预览。确认后 Jev 判断用户是纠正、确认、追加任务还是没有提供足够证据。
4. 按技能副本生成职责清单和角色案例。相同来源、近似目标和同类问题留在同一分组。缺少独立依据的记录进入待复核队列。
5. 有足够独立样本时，[Harness²](https://github.com/google-research/harness2) 调度 Codex CLI 在副本上提出候选。仅用优化集改写，分别用验证集和保留集比较。原件不变。
6. P2 在本机记录每轮结果，分开统计模型判断、可核实错误与待复核项。

## 快速检查

使用 Python 3.12 和 [锁定的依赖](requirements.txt)。在仓库外创建虚拟环境并激活。

~~~sh
python -m pip install -r requirements.txt
python -m unittest
python cycle.py --help
~~~

P2.8 移除了旧的固定案例库、项目专用渲染器和多个独立脚本。唯一实验入口为 cycle.py。旧版实验记录保留在 Git 历史和原本机目录。
