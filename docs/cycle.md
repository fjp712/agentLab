# 从日常验收需求到可重复实验

[项目进度](project-status.md) · [本地历史索引](history.md) · [独立对照](bridge.md)

cycle.py 按需运行一轮。任务来源是 Codex 用户提出的可判定需求。历史命令、原始附件和模型答复不当作标准答案。没有启动常驻进程，也不会自动发布 Skill。

## 一轮操作

按首页安装依赖并激活虚拟环境，配置仅本机可读的 .env 中的 TYPESAFE_API_KEY。先在普通终端替换以下参数。若环境已经提供 CODEX_THREAD_ID，可省略 --exclude CURRENT_UUID。例子使用 zsh。

```sh
DATA="$HOME/Library/Application Support/AgentLab/cycles"
ARGS=("$DATA" --days 7 --exclude CURRENT_UUID --skill "$HOME/.codex/skills/verify-implementation/SKILL.md" --model MODEL)
python cycle.py preview "${ARGS[@]}"
```

预览只读最近 1 至 7 个自然日的本地会话，复用 P2.5 的文件选择、排除和用户消息过滤。只显示将使用的通用 Skill 章节、固定摘要、命中数和指纹。确认允许发送这些内容后，用末行指纹启动。

```sh
python cycle.py run "${ARGS[@]}" --approve REVIEWED_SHA
python cycle.py status "$DATA"
```

没有符合条件的任务时直接结束。每类新实验通常需要一次 Jev 分类和 11 次 Codex CLI 调用。Jev 判断非验收任务时跳过 P1。网络错误、模型错误和评分异常不能当成验收通过。重复运行前检查消耗。不要在同一目录并发启动两轮。

## 数据经过哪些地方

1. P2.5 在本机匹配有明确条件的短消息。只允许内置转换规则，遇到未覆盖的任务跳过。来源摘要和行号只在本机保留。当前只支持下行图标与数值负号重复、无权限时接口不得返回指定字段两类要求。需要人工检查摘要有无误解。
2. Jev 收到去标识化的固定任务摘要和四选一分类条件。选择 verification 才生成实验。Jev 不接收原文、业务名称、文件路径、会话编号和行号。返回概率用于参考，不作为改动授权。
3. 用抽取到的判定条件选择独立的优化集、验证集和保留集。具体数值、字段和静态显示样例由程序替换。展示类仅判断图标与数值区是否重复表达负方向，证据必须保留原始显示字符。不会重放真实项目或据此判定线上已经修复。
4. P1 调用现有 Codex CLI 和 Harness²。执行请求包含已审核的 Skill 通用副本、静态要求与样例。编辑请求只使用训练阶段的输入、状态和通用建议。验证失败则提前停止。每个保留案例重复两次，任何退化均拒绝。持平保留原版。
5. P2 将来源与结论关联到本轮 issues.sqlite，并将实验指纹和来源关联保存在根目录 memory.sqlite。下次以同一数据目录运行时，重复要求共享既有实验。模型名、技能副本、实验协议或样例变化后可重新实验。再次实验只允许从上一轮同类基线训练失败中提取检查方向。验证集与保留集不回流。固定样本多次使用后不能视为全新盲测。

## 结果与限制

每轮目录下的 routing.json 记录实际模型判断与案例分组，skill.diff 记录建议，report.json 记录评分和消耗，outcome.json 记录组合实验结论。运行目录外的 source.json 或带编号的 .source.json 属于本地来源记录。查看拒绝原因可运行：

```sh
python pilot.py issues "$DATA/RUN_ID"
```

索引和运行产物均应放在可信的私有目录，禁止提交。默认没有定时扫描、自动修改和自动推送。模型别名背后的版本变化无法自动触发复测。已完成实验的报告若被改动，复用会停止。要验证业务代码改动，先在对应项目创建独立临时工作树，完成后移除。
