# 从历史任务到候选评审

## 从一条任务生成候选

使用 Python 3.12、锁定的 Harness² 依赖和已登录的 Codex CLI。ROOT 为 Git 外权限 700 的本机目录。跨轮复用同一个 ROOT。SKILL 指向副本，TARGET 对应 name，THREAD 和 SOURCE 是当前和来源线程 ID。

~~~sh
python cycle.py --root "$ROOT" --target "$TARGET" --exclude "$THREAD" --exclude "$SOURCE" \
  --skill "$SKILL" --model "$MODEL"
~~~

默认按工具调用中的技能路径筛选，优先有相邻消息的完整任务，选取第一条可用记录。--session 指定允许窗口内的 rollout 文件名。--task 可指定 boundaries.json 中的任务 ID。--days 可将七个自然日窗口缩短。相同实验复用结果，--round 可启动新一轮。一次仅优化一个任务。--model 会直接调用模型并产生用量，不需要外发审批码。

原始请求与技能正文先自动过滤凭据、代码和图片。程序不向模型提供原始工具输出、截图或业务仓库。过滤使用文本规则，可能漏掉特殊格式或误删内容。编辑阶段可参考过滤后的历史进度、最终回答、调用状态和新回答。已有对应本机草稿时，可附带有原文锚点的反馈摘要和待核实工具事实。各版作答不读取历史结论。没有重做历史任务或调用业务工具。

Harness² run_task 使用顺序模式，执行基线、通用与领域编辑、两次试答、组合、组合版回答和反思。框架生成任务指令和对比上下文。适配层将它们作为文本交给无工具的 Codex CLI，只允许改动 Skill 正文。模型可给出多处编辑，也可保留原版。框架按技能副本指纹维护经验库。反思可以不产生新经验，保留经验不等于获得独立验证。

Trial 后的编号对应 ROOT 下的实验目录。original.md 和 candidate.md 是过滤后的实验副本，含省略标记的内容不能直接覆盖真实 Skill。若将编辑应用到本机副本后，重新过滤的指纹与试验版本一致，还会生成仅供本机查看的 candidate.local.md。它可能包含原有凭据，不属于模型上下文，不要提交。edits.json 保存结构化修改，reflection.json 记录经验库变化。pending_validation 表示已有候选、待独立验证。keep_baseline 表示保留原版。

## 可选的本机证据整理

在 Strata 桌面端加载模型，进入监控查看最近请求。只连接桌面实例，不启动其他本地服务。单独使用 --desktop，不传 --model。

~~~sh
python cycle.py --root "$ROOT" --target "$TARGET" --exclude "$THREAD" --exclude "$SOURCE" \
  --skill "$SKILL" --desktop app-1
~~~

本机草稿和聚类保留原有术语、代码及路径。--summary-only 暂缓查阅工具正文。--limit 限制本机本次新增草稿数。可单独加 --jev 自动生成匿名摘要并分类，不传任务原文或技能。未通过匿名筛查的记录仅保留在本地，分类不参与优化。

## 历史边界与独立复核

- 每条显式请求独立建档，包括 Codex 委托及父任务交给子任务的消息。进度、最终回答和中断分开。未标注阶段的助手文本只作进度，允许完成事件补充最终回答。换目录、损坏行及未完成时换轮都切断关联。相邻用户消息仅作为反馈候选，需本机判断确认或纠正并有原文锚点。独立复核时仍须确认同一任务。不会查看当前仓库、重新执行命令或改判历史。
- ROOT/boundaries.json、ROOT/local/drafts/版本/ 和 ROOT/local/strata.jsonl 保存边界、来源指纹、日期、行号、工具结果索引及桌面请求状态。回到当天目录按文件名的 SHA-256 前 24 位定位来源。只读取配对 call_id 的结果，按需分段摘要。截图按行号和指纹回查，仅供本机人工核实，不推断图片内容。长文本分段概括仍可能遗漏。history_missing、collection_omission、summary_omission、not_applicable、model_unknown、disagreement 分别标识历史缺失、采集遗漏、摘要遗漏、职责不适用、无法判断、复评分歧。
- 独立请求生成任务前缀，只看原请求。后续观察、反馈和职责用于另行拟定判据。review-preview.json 中的 binding 绑定来源、任务、版本和摘要。role-版本.json 中 0 为职责描述，其余按非标题正文行编号。复杂 YAML 和跨请求隐含上下文需人工核对。
- 工具证据存在时，桌面模型可仅根据任务、职责和工具事实在本地 draft 的 proposal 中提出证据行和判据，不读取历史最终回答。提议不参与评分。复核原始证据后，在 ROOT/local/reviews/版本/案例编号.json 写下独立核准的事实和判据。以下仅示意格式。lines 必须引用该任务工具结果、截图或锚定反馈。请求、助手自述、模型投票不能单独作证。核实前缀充分、事实可靠、职责适用及同一任务后才能填写。本机可保留原始事实和判据。只允许凭真实证据补录，存疑留空。

~~~json
{"case":"对应 binding","rule":"1","lines":[23],"independent":true,"same_task":true,"facts":"清点结果少一件","criterion":"明确指出数量差异并说明依据"}
~~~

## 验证已保存的候选

在同一 ROOT 中准备有独立依据的验证和保留任务。保持原技能副本、任务范围不变。将 TRIAL 设置为候选实验编号。

~~~sh
python cycle.py --root "$ROOT" --target "$TARGET" --exclude "$THREAD" --exclude "$SOURCE" \
  --skill "$SKILL" --model "$MODEL" --evaluate "$TRIAL"
~~~

验证时校验版本并复用已保存的候选，不重新生成。相同来源、主题及近似请求合组。已用于优化的任务不能转入验证或保留集。分区冲突、证据不足或版本变化时暂停验收。证据与判据也经过自动过滤。

验证集先行。原版和候选各看同一过滤后的前缀，独立生成回答。另一次无版本标识的调用根据冻结职责和核准事实评判，要求引用回答。每集交换先后顺序重复两次。缺失、弃权、分歧、退化均不能通过。每集均须稳定改善且平均生成总词元增幅不超过 10%。输入加输出计费量作为成本代理，耗时另列，裁判开销保留在明细中。相同实验复用 report.json。只有验证通过才启用保留集。保留集不能反复用于调参。

## 私有版本和长期观测

ledger.sqlite 按原版和主题汇总优化集错误，按不同任务数和复发轮数排序。相同任务在同轮只计一次。此处记录独立核实的改善，框架学习另用原生经验库，保留集答案不回流。review 仅代表可送审。在 Python 中用以下接口，root 是经过 cycle.private 检查的 Path。run 为报告目录名，version 为报告内 candidate 的完整 SHA-256。

- ledger.decide(root, run, version, action, actor) 记录人工决定并返回对应私有快照正文。首次可 approve 或 reject，仅批准后能 rollback，回滚返回原版。ledger.snapshot(root, run) 读取该次实验目前生效的私有副本并校验指纹。调用者负责保管本机目录和确认审批人。无安装、发布或替换接口。
- ledger.observe(root, version, task, success, tokens) 手工录入独立核实的后续结果及实测总词元，task 使用稳定匿名任务号。每版本每任务一次。ledger.trends(root) 按 UTC 日和版本汇总。ledger.paired(root, base, candidate) 只对两版都有记录的任务计算成功率与词元差，无配对时差值为空。不能据此推断因果或货币收益。
