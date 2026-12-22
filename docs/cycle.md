# 从历史任务到候选评审

## 本机准备

使用 Python 3.12 及仓库锁定的 Harness²。在 Strata 桌面端加载本地模型，通过「监控 → 详细 → 最近请求」核对。只连接桌面实例的 127.0.0.1，不启动其他服务。ROOT 为 Git 之外、权限 700 的私人目录。同一项目跨轮沿用 ROOT。TARGET 为技能目录名，SKILL 为本机技能副本，可保留原始内容。保留单行 name、description 和职责。不要传真实安装路径。本机分析无需 Codex CLI。设置 THREAD 和 SOURCE 为需排除的当前和来源会话 ID。

~~~sh
python cycle.py --root "$ROOT" --target "$TARGET" --exclude "$THREAD" --exclude "$SOURCE" \
  --skill "$SKILL" --desktop app-1
~~~

本机结果位于 ROOT/local/，包括 drafts、preview.json、review-preview.json 和 clusters.json。原话、路径、代码、技术名词和数字均可保留。缺少字段标为未知。外发检查不参与本机采集和聚类。旧版数据保留原位，首次运行会从授权窗口重新提炼。

最近七个自然日以本机日期及 rollout 文件日期为准。可用 --days 缩短窗口，--limit 控制每次新增条数，--session 指定窗口中的文件名。默认只按工具参数中的 Skill 路径筛选，引用不证明实际履职。--round 指定实验轮次，默认 1。预览与审批参数须一致。可用 --summary-only 先提炼任务与回答，暂缓查阅工具正文并标注缺口。去掉此参数重跑桌面提炼，可补查证据。

## 历史边界与独立复核

- 每条显式请求独立建档，包括 Codex 委托及父任务交给子任务的消息。进度、最终回答和中断分开。未标注阶段的助手文本只作进度，允许完成事件补充最终回答。换目录、损坏行及未完成时换轮都切断关联。相邻用户消息仅作为反馈候选，需本机判断确认或纠正并有原文锚点。独立复核时仍须确认同一任务。不会查看当前仓库、重新执行命令或改判历史。
- ROOT/boundaries.json、ROOT/local/drafts/版本/ 和 ROOT/local/strata.jsonl 保存边界、来源指纹、日期、行号、工具结果索引及桌面请求状态。回到当天目录按文件名的 SHA-256 前 24 位定位来源。只读取配对 call_id 的结果，按需分段摘要。截图按行号和指纹回查，仅供本机人工核实，不推断图片内容。长文本分段概括仍可能遗漏。history_missing、collection_omission、summary_omission、not_applicable、model_unknown、disagreement 分别标识历史缺失、采集遗漏、摘要遗漏、职责不适用、无法判断、复评分歧。
- 独立请求生成任务前缀，只看原请求。后续观察、反馈和职责用于另行拟定判据。review-preview.json 中的 binding 绑定来源、任务、版本和摘要。role-版本.json 中 0 为职责描述，其余按非标题正文行编号。复杂 YAML 和跨请求隐含上下文需人工核对。
- 工具证据存在时，桌面模型可仅根据任务、职责和工具事实在本地 draft 的 proposal 中提出证据行和判据，不读取历史最终回答。提议不参与评分。复核原始证据后，在 ROOT/local/reviews/版本/案例编号.json 写下独立核准的事实和判据。以下仅示意格式。lines 必须引用该任务工具结果、截图或锚定反馈。请求、助手自述、模型投票不能单独作证。核实前缀充分、事实可靠、职责适用及同一任务后才能填写。本机可保留原始事实和判据。只允许凭真实证据补录，存疑留空。

~~~json
{"case":"对应 binding","rule":"1","lines":[23],"independent":true,"same_task":true,"facts":"清点结果少一件","criterion":"明确指出数量差异并说明依据"}
~~~

## 隐私审查与实验

只有需要外发时才执行以下步骤。EXPORT_SKILL 为另行审核的匿名技能副本，MODEL 为 Codex CLI 模型名。

~~~sh
python cycle.py --root "$ROOT" --target "$TARGET" --exclude "$THREAD" --exclude "$SOURCE" \
  --skill "$SKILL" --export-skill "$EXPORT_SKILL" --model "$MODEL" --desktop app-1 --prepare-export
~~~

桌面模型只改写外发副本，单独处理任务前缀。ROOT/exports/ 存放脱敏副本，ROOT/export-blocked.json 列出未通过的记录。本机草稿不会回退为外发内容。外发独立判据填写在 ROOT/reviews/匿名版本/案例编号.json，绑定外发预览，不能直接复用本机标签。补录后重新预览。逐项检查 ROOT 下的 preview.json、review-preview.json、技能副本及 experience-preview.json 中的复用经验。格式和原文重叠检查无法识别所有敏感信息。清除专名、路径、代码、密钥等，无法确认时停止。不要外发原文或图片。核对摘要值后将 --desktop app-1 --prepare-export 换为 --approve "$APPROVAL"。可在两步都加 --jev，用 TYPESAFE_API_KEY 对匿名反馈辅助分类。分类不参与选题和评分。审批值仅授权本次匿名调用。

无独立证据时仅做两轮匿名诊断，业务结果与职责分开，标记分歧，不算准确率。分区不全时不生成候选。相同来源、聚类及近似问题合组，分区锁保存在 partitions 文件。冲突组隔离。优化器只看优化集。结构化操作 before、after、replace、delete 按唯一正文片段顺序执行，保留头部。Harness² 探索两条编辑路径，每条可包含多步。

验证集先行。原版和候选各看同一匿名前缀，独立生成回答。另一次无版本标识的调用根据冻结职责和核准事实评判，要求引用回答。每集交换先后顺序重复两次。缺失、弃权、分歧、退化均不能通过。每集均须稳定改善且平均生成总词元增幅不超过 10%。输入加输出计费量作为成本代理，耗时另列，裁判开销保留在明细中。相同实验复用 report.json。只有验证通过才启用保留集。保留集不能反复用于调参。

## 私有版本和长期观测

ledger.sqlite 按原版和主题汇总优化集错误，按不同任务数和复发轮数排序。相同任务在同轮只计一次。仅复用优化集由失败转通过的编辑，保留集答案不回流。review 仅代表可送审。在 Python 中用以下接口，root 是经过 cycle.private 检查的 Path。run 为报告目录名，version 为报告内 candidate 的完整 SHA-256。

- ledger.decide(root, run, version, action, actor) 记录人工决定并返回对应私有快照正文。首次可 approve 或 reject，仅批准后能 rollback，回滚返回原版。ledger.snapshot(root, run) 读取该次实验目前生效的私有副本并校验指纹。调用者负责保管本机目录和确认审批人。无安装、发布或替换接口。
- ledger.observe(root, version, task, success, tokens) 手工录入独立核实的后续结果及实测总词元，task 使用稳定匿名任务号。每版本每任务一次。ledger.trends(root) 按 UTC 日和版本汇总。ledger.paired(root, base, candidate) 只对两版都有记录的任务计算成功率与词元差，无配对时差值为空。不能据此推断因果或货币收益。
