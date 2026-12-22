# P2.6 验收 Skill 定向实验

[进度](project-status.md) · [P1 对照方法](pilot.md) · [P2.5 本地历史](history.md)

当前只接入 verify-implementation 的三个通用章节。P2 读取指定实验目录的 issues.json，P2.5 读取已生成的 history.json。原始输入只读，无需重新扫描日常会话。

## 选择训练信号

- P2 只接受基线在优化集的漏检、误报和证据不符。按案例编号去重。保留集、验证集、候选自身的错误、超时及未知类别不进入提案。旧规则检查器的失败只说明某种问题值得测试。
- P2.5 仅当类型为 correction 且主题为 verification 时加入证据检查提示。范围和工具偏好交给其他优化对象。模型接收固定的通用中文建议，不接收历史文本、行号、会话 ID 或自由文本标签。
- 两个来源可以单独贡献有效信号。若两者均不相关，停止运行，不调用模型。已有观察只决定优化方向，不能证明 Skill 存在缺陷。

## 使用方式

使用 Python 3.12 并按首页安装依赖。在可信的本机目录操作。以下为 zsh 示例，替换本地路径和模型名，P2 目录参数可重复指定。

```sh
source .venv/bin/activate
DATA=$(mktemp -d)
ARGS=(--p2 /path/to/rules --p2 /path/to/experiment
      --history /path/to/history-folder
      --skill /path/to/verify-implementation/SKILL.md
      --model MODEL)
python bridge.py preview "${ARGS[@]}"
```

预览只在本地执行。确认提取的 Skill 内容、来源、样本分组和建议，再填入最后一行指纹。run 会调用 Codex CLI，正常流程约 11 次调用，消耗模型额度。

```sh
python bridge.py run "${ARGS[@]}" --approve REVIEWED_SHA --output "$DATA/run"
python pilot.py issues "$DATA/run"
```

## 如何判断

Harness² 使用新合成优化组和去重后的历史训练样本。候选只追加建议。验证组与保留组使用其他字段，检查嵌套类型、相邻字段、权限隐藏和空值。对照输入相同，标记正确性及证据由程序评分。出现退化则拒绝，持平保留原版，有改善才提交审核。样本来自小规模静态模板，请勿外推到真实应用。

| 文件 | 用途 |
| --- | --- |
| routing.json | 训练来源、跳过原因、样本分组与方向 |
| skill.diff | 候选改动，待人工审核 |
| report.json | 新旧版本逐组结果及用量 |
| issues.json 与 issues.sqlite | 新的 P2 事件和问题，供下一次显式选取 |
| outcome.json 与 experiment_feedback 表 | 按来源编号关联本次组合实验的结论，重复写入不重复计数 |

结论属于整个组合，不代表每条建议分别有效。反馈写入本次运行目录，保留原始索引。模型调用中断时只保留已有执行证据，不自动发布。原版 Skill 不变。复核需要改动代码时在对应项目创建临时工作树并于结束后移除。

## 可选的 TypeSafe Jev 语义分类

按[官方 HTTP 契约](https://docs.typesafe.ai/api/system-one)调用 `jev-latest`，记录实际返回版本。使用 [Choice](https://docs.typesafe.ai/primitives/choice) 路由至验收、范围、工具或其他。保留概率分布与 confidence，供预览时人工判断。置信度不是准确率。

在本机仓库根目录的 .env 中填写 TYPESAFE_API_KEY 的值，只填令牌，不含 Bearer。若文件尚不存在，在仓库外另存凭据或以 600 权限自行新建。环境变量优先于本地文件。不要提交、分享或打印令牌。命令不会将文件内容注入其他进程。

```sh
# 离线检查内置合成语句的请求
python jev.py preview
# 在线测试四条固定样例，每条一次请求
python jev.py demo
# 检查来自已脱敏索引的标签对应的固定请求
python jev.py preview --history /path/to/history-folder
# 在线分类，每种标签一次请求，输出到索引目录下的 jev.json
python jev.py classify --history /path/to/history-folder
# 在前文准备的 ARGS 中启用结果。preview 与 run 均需传 --jev
python bridge.py preview "${ARGS[@]}" --jev
python bridge.py run "${ARGS[@]}" --jev --approve REVIEWED_SHA --output "$DATA/jev-run"
```

在 jev.py 的子命令中仅 demo 和 classify 调用 TypeSafe 并可能产生费用。固定 API 主机，不接受任意输入语句、历史原文或原始工具参数。索引中的日期、行号、编号、频次也不会发送。请求内容由内置白名单生成，多个相同标签共享一次推断。已有 jev.json 不会被覆盖，重新分类前请在本地另存旧文件。分类失败不自动重试或降级。

启用 --jev 后，只有本地验收纠正标签与 Jev 的验收判断一致才纳入 P1。其他主题即便被判为验收也不扩大范围。未启用时保持原有规则。此方法只能复核已有分类，无法发现本地规则丢掉的原文语义，不能据此判断某个真实用户意图。
