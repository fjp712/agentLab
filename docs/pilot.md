# 复现实验

[进度与实测结论](project-status.md) · [路线图](roadmap.md)

请先按首页安装依赖并激活虚拟环境。下面的目录必须是本机可信目录，不能使用他人提供的实验目录、数据库或技能，也不要放在 Git 工作树里。所有示例路径均为占位符。

## P2 离线体验

```sh
ROOT=$(mktemp -d)
python feedback.py "$ROOT/rules"
python pilot.py issues "$ROOT/rules"
```

第一条 Python 命令运行项目原有的字段检查器。它收集原版错误，从事件找到输入、版本与对应检查项，逐例确认能否重现，再根据预设映射提出规则组合。值错误对应 equality，权限遗漏对应 visibility。仅在优化集归纳，使用其他来源的保留样本复核。查看 feedback.json 内的 replayed、proposed 和 comparison。规则模拟器的判断能力有限，例如不能可靠区分 JSON 的 null 和缺失。

第二条命令重建问题摘要。重复执行应新增零条。每条记录按实验批次、版本角色和样本去重。重复实验属于新的观测。issues.json 统计的是失败观测次数，含专门执行的复现，不能视为生产问题发生频率。

## P1 真实模型对照

先生成预览，人工检查副本是否适合交给模型。明确选择三个通用章节及标题，排除环境和专用工具说明。原始文件必须是受信任、已经检查过的本机文件。程序做基本格式筛查，不能识别所有敏感信息。

```sh
ROOT=$(mktemp -d)
SKILL_PATH=/path/to/verify-implementation/SKILL.md
python pilot.py preview "$ROOT/run" --skill "$SKILL_PATH"
```

确认预览无敏感信息，复制末行指纹，填写本机可用模型名。下面的 run 会向现有 Codex CLI 发送预览文本、合成输入及优化集判定记录，消耗模型额度。没有后台自动调用。

```sh
python pilot.py run "$ROOT/run" --skill "$SKILL_PATH" --approved-sha REVIEWED_SHA --model MODEL
python pilot.py issues "$ROOT/run"
```

- 正常流程安排 11 次模型调用。优化阶段依次涉及基线、一次双建议生成、两个探测和一次组合回放。验证阶段两次，保留阶段四次。单次超时 180 秒。网络重试和框架异常重试可能额外耗时或消耗配额。
- Codex CLI 以临时只读模式运行，关闭用户配置、常用工具和联网搜索。执行提示内联 Skill，末尾校验码只说明读到了文本。未验证自动发现、逐条遵从或系统级隔离。请勿输入生产数据。
- Harness² 使用串行一步调度。编辑器只追加中文检查建议，组合时仅使用优化集判定全部正确的探测结果。优化、验证、保留分别使用不同字段来源。输入不给出标准答案，评分由独立函数比较结论和原始字段证据。三组共享合成模板，不能推断对复杂工程场景的迁移能力。
- lock.json 固定版本和案例指纹。skill.diff 呈现变化。report.json 按组列出指标、差异、错误和用量。保留集重复两次，需区分样本数与观测数。用量缺失记为空，不能按零计费。若验证退化或调用失败，不进入保留集。
- 任一正确项退化则拒绝，执行不完整则证据不足，持平保留原版。仅当存在改善且无退化时进入人工审核。审核仍需评估成本和稳定性。以下命令记录决定，不写入日常技能。

```sh
python pilot.py decide "$ROOT/run" --decision keep_baseline
```

可选决定还有 reject 和 accept_for_review。若真实模型实验出现问题，可在 issues.json 找到对应的 trial、role、sample，再用下面的命令重新执行该批次，保留上下文。此操作另计一次模型调用。

```sh
python pilot.py replay "$ROOT/run" --event TRIAL ROLE SAMPLE
```

## 数据与故障

只读取实验根目录自己的 events.jsonl。仅接收四个白名单字段，不复制原始自由文本。非法字段、未知样本、冲突记录和格式异常会拒绝入库并计数。原始输入文件不会被改写。SQLite 仅存结构化观测，技能副本、轨迹和报告另存本机。缺校验码、超时、模型输出错误、工具调用和业务漏检分开记录。若优化阶段中断，检查运行目录中的事件和调度摘要；重试请用新目录。任何阶段均不自动替换 Skill。
