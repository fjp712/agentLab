# 真实会话实验

## 本机准备

在 Strata 桌面端加载本地模型。确认左下角显示已就绪，切到「监控 → 详细 → 最近请求」。Agent Lab 读取桌面端的活动配置，仅连接 127.0.0.1。不会单独启动服务、切换到云模型或自动卸载桌面模型。当前适配 macOS 的 Strata 桌面端，可用 --desktop app-1 指定配置。没有活动实例时先在桌面端加载。

使用受信任的本地配置。将实验目录 ROOT 放在 Git 仓库之外，权限为 700。设置 TARGET 为技能名。SKILL 指向经审核的匿名副本，保留与 TARGET 一致的 name 和 description，去掉项目标识、路径、代码、凭据等。MODEL 为 Codex CLI 可用的模型名。当前线程 ID 来自 CODEX_THREAD_ID，在独立终端中请给 THREAD 设置要排除的当前线程 ID。

~~~sh
THREAD="${CODEX_THREAD_ID:-$THREAD}"
python cycle.py --root "$ROOT" --target "$TARGET" --exclude "$THREAD" \
  --skill "$SKILL" --model "$MODEL" --desktop
~~~

默认按工具调用中出现的 Skill 路径查找，引用只能说明有关联。也可追加一个或多个 --session "$ROLLOUT" 直接给出会话，按文件名与允许窗口内的本机记录核对，无需该会话引用过目标技能。两阶段要使用相同选择。--days 范围为 1 至 7，--limit 默认每次新增 10 条。优先有后续反馈的记录。已提取的条目按内容指纹复用。

每个窗口取一条用户请求、该轮最后一条助手消息、工具结果计数及下一条用户消息。长消息、注入的上下文和代码块可能被过滤或截断。模型仅在本机处理这些内容。每批最多 24 种问题做语义聚类，跨批还按来源和文字相似度合并，可能漏掉跨批的同义表述。

可追加 --repo "$PROJECT" 指向受信任的本地 Git 根目录。仅在会话工作目录与仓库一致、找到关联的提交输出且父提交唯一时创建临时工作树。记录清单指纹、差异检查和变更的 Python、JSON 文件语法检查。不会重跑历史命令、下载依赖或访问数据库。输出位于 *.environment.json，环境检查不能自动证明业务行为。工作树在检查后移除。

## 审核与评分

查看 ROOT 中的 preview.json 和将要使用的技能副本。自动检查可拒绝部分原文重叠、非中文标识和明显敏感格式，不能保证发现所有中文专名。发现问题时停止外发并核对 drafts 中相应记录。将预览打印的摘要值填入 APPROVAL。Jev 的 TYPESAFE_API_KEY 由环境变量或仓库本地权限 600 的 .env 提供。不要提交密钥。

~~~sh
python cycle.py --root "$ROOT" --target "$TARGET" --exclude "$THREAD" \
  --skill "$SKILL" --model "$MODEL" --approve "$APPROVAL"
~~~

预览阶段不调用 Jev 或 Codex。省略两个阶段的 --skill 和 --model 可只做发现和分类。Jev 收到经检查的匿名摘要。Codex 判题只接收匿名目标、动作、条件及已审核的技能副本。生成候选时可使用优化集的标签及运行状态。真实历史、源码、身份信息和保留集答案不能进入候选生成。原始摘要中的判断条件是草案，仍可能误解需求。

## 同一份记录如何切换角色

指定相同的 --session 和 ROOT，更换 --target 与 --skill，重新预览并审核。会话摘要及 Jev 的反馈分类可复用。角色来自已审核副本中单行 name、description 和正文。每条非标题正文按行编号，适合一行一条职责。当前不解析复杂 YAML。这份职责清单在原版与候选评分时保持不变，避免候选通过降低标准得分。

每道题有两个独立判断。business 表示摘要中的业务条件是否满足，取 met、unmet、unknown。verdict 表示历史动作是否履行指定职责，取 ok、miss、unknown。业务未达标时，准确报告问题可能符合检查者职责。若职责是交付修复，仅报告问题无法证明修复完成。摘要缺少证明或职责不适用时应给出 unknown 和证据缺口。判断仅限摘要能支持的行为。

没有预先指定职责时，模型从清单选取最相关一项做诊断。findings 逐项记录 rule、business、verdict、basis 和 gap。引用编号必须存在，动作需与匿名摘要一致。原始用户反馈、Jev 分类、业务达标与否都不能直接作为 Skill 对错的标签。诊断记录保持未验证。

若有独立核查证据，在 ROOT/reviews/技能版本指纹/案例编号.json 写入 case、rule、line、expected 四个字段。case 取 cases-版本指纹.json 内的 binding。rule 为 role-版本指纹.json 中的字符串编号。line 取来源请求或反馈的行号。expected 填历史动作就该项职责应判的 ok 或 miss。复评会指定这条职责，不展示答案。修改角色、版本或输入都会使原标签失效。没有明确证据时不补录。当前需要独立复核后才能进入有标签的对照实验。

## 结果在哪

- strata.jsonl 记录桌面请求的时间、配置名、模型、端口、状态、词元数及耗时，不保存请求文本和认证信息。
- drafts、clusters.json、routes、cases-版本指纹.json 保存本机来源索引、相近问题、Jev 分类和案例。每次运行使用独立的 ROOT 管理一个实验范围，复跑沿用同一 ROOT。
- partitions 文件固定历史分组。冲突分组不训练。不同阶段隔离，训练、验证和保留集缺一就不生成候选。完全相同的实验复用报告。
- 实验子目录的 report.json 记录结论，events.jsonl 和 issues.json 分开列出问题与待复核记录。模型给出的 miss 只是一项判断，必须对照独立标签才知道模型是否判对。
- 原版通过而候选失败时拒绝候选。验证与保留集均改善且无退化时仅提交人工评审。不会自动替换 Skill。
