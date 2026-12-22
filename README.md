# Agent Lab

面向工程任务和个人工作习惯的独立 Agent 优化实验。当前原型使用 [Harness²](https://github.com/google-research/harness2) 的串行调度器与 Codex Skill 目录结构，在临时目录内比较两版字段检查规则。

[项目路线图](docs/roadmap.md) · [当前进度与验证记录](docs/project-status.md)

[P1 / P2 实验指南](docs/pilot.md) · 使用真实 Skill 的通用章节进行只读模型对照，或通过本地结构化事件复现旧规则的失败。首轮模型对照持平，保留原版。

## 从日常需求开始

[从历史提交生成案例](docs/reconstruct.md) · 从真实 Vue 任务提取输入，在临时工作树离线渲染两个版本，生成判定标准和去重案例，可选运行 P1 基线并写入 P2。

[一轮实验的操作指南](docs/cycle.md) · 在本地筛选可判定需求，Jev 对固定匿名摘要分类，P1 用替换后的数据测试验收建议，P2 记录结果并在下次运行时复用。当前支持方向标识和受限字段两类静态契约。

## 经验驱动验收实验

[P2.6 联调和 Jev 接入](docs/bridge.md) · 将本地失败案例及验收纠正标签转为定向实验，使用独立合成样本对照，结果写回本轮经验库。Jev 按需启用。

## 日常工作经验分析

[P2.5 使用指南](docs/history.md) · 本地按需读取 Codex 会话，发现用户纠正、工具失败与重复读取线索。只使用 Python 标准库，不调用模型。支持独立复核来源和策略练习。

## 快速体验

使用 Python 3.12、Git 和 uv。

```sh
uv venv --python 3.12
uv pip install -r requirements.txt
.venv/bin/python -m unittest
.venv/bin/python lab.py
.venv/bin/python lab.py --codex
```

默认使用固定候选，安装依赖后可离线运行。最后一条命令需要已登录的 Codex CLI，使用一次临时只读会话生成领域候选，会消耗模型额度。仅发送固定的合成任务提示。调用失败时停止，不切换到其他服务。

## 体验本地问题追踪

安装依赖后可离线运行。以下命令只读合成输入，将问题库和前后对照报告写入新目录。

```sh
ROOT=$(mktemp -d)
.venv/bin/python feedback.py "$ROOT/rules"
.venv/bin/python pilot.py issues "$ROOT/rules"
```

## 怎样读原型结果

首行是实验目录。report.json 中 baseline 和 candidate 分别记录原始和候选规则逐例判断是否正确。candidate.md 是供人工审核的修改。临时目录可能被系统回收。

检查顺序为必填值缺失、字段不一致、正常显示、正常隐藏、无权限却显示。优化阶段使用另外三行合成数据。通用候选增加一致性检查，领域候选由固定输入或 CLI 提供。组合器只接纳在训练数据中保留原检查并额外发现问题的候选。模型输出以白名单解析，执行与评分均为确定性 Python 逻辑。

## 数据边界

公开仓库仅存放通用代码和合成样本。请勿提交真实会话、业务数据、模型凭据或运行结果。
