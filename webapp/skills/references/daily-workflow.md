# 文字优先每日采编

## 先核真实状态

取得上海和Pacific实时时间，经日期工具确认原日门禁（上海当日及前2日）。以自己的已授权身份读取业务健康与本日状态，再按唯一execution_id领取执行权。只有acquired=true继续；已有running、终态或写入未知先核权威记录，不重领、不抢占、不借新标识重复运行。人工补采须显式授权、独立manual run，不改变每日终态或已送达通知。

## 阶段预算

读取全部启用core-daily来源的配置，URL去重/跨切片共享。现行94源、300候选、80深读、45分钟、两轮仅失败/缺查补读，每8切片各5次预留，不是已读配额。

1. 执行`collection-tools.py plan`传入真实带时区started_at；计划是计划，不是执行。每次新读前guard，时间取当前实际时刻。
2. 前约11分钟发现入口，同时首轮各文字切片选出待深读稿；不要先堆满全部索引再只读一两篇。
3. 文字深读截至约34分钟，queue优先未充分读取的model/agent/hardware/vc/opinion/paper/benchmark，跨切片同文一次。小补丁、预发布和纯build不凑数量。
4. 后段仅处理直接可读的官方正文/字幕/逐字稿及两榜，截至38分钟，保留7分钟编辑、发布、读回和登记。没有原稿不为配额打开播放器。认证已发生仍立即按当前浏览器规则接管，不绕过；接管返回先核实际时间。工具不能取消人工接管或保证外部操作墙钟强制结束。
5. 总/阶段超预算停止新读，缺查missing、部分读取partial、空载不是success_empty。预算限制不降低日期、原文、论文方法/实验/限制或影音全文门槛。

每源保存真实source_id/url/status/checked_at/error/read_scope。允许success_new/success_empty/restricted/transient_failure/invalid/partial，未执行列missing。逐源登记不等文章verified。二手只发现，融资回公司/投资方原公告，政策回主管机关正文附件；区分募集/交易/承诺/拨付、征求意见/发布/生效，保留作者归因。

## 离线工具

从webapp根运行，输出为独立新文件：

```sh
python3 scripts/collection-tools.py plan --started-at <真实ISO时间> --out <计划.json>
python3 scripts/collection-tools.py guard --plan <计划.json> --now <真实ISO时间> --stage text --out <门禁.json>
python3 scripts/collection-tools.py feed --input <本轮BrowserUse已读XML.txt> --source-url <原URL> --observed-at <真实时间> --out <解析.json>
python3 scripts/collection-tools.py queue --plan <计划.json> --candidates <线索.json> --used <真实深读.json> --out <排队.json>
python3 scripts/collection-tools.py shortlist --items <完整条目.json> --review-facts <编辑事实.json> --observations <URL到原文映射.json> --day <上海日> --out <选稿.json>
python3 scripts/collection-tools.py metrics --library <完整分页读回.json> --day <执行日> --out <统计.json>
```

queue输入url/slices及可选pre_release/build_only/medium/transcript_available；used仅真实已深读url/slices。shortlist编辑事实以item_id索引，同revision及primary_source/original_date/verbatim_evidence/independent_review/substantive_change/not_pre_release/not_already_frozen=true，影音另full_transcript=true；必须来自真实编辑，不自动填true。原重要性不提高。

只解析已读XML；RFC和ISO分开，Atom updated不是初发日，解析unverified；未知原日回原文，不以采集日代替。损坏XML报错partial，不修补猜测。

## 审核、冻结与通知

候选按纯契约归一化，独立编辑核原日/版本/主体/数字/原句/已发或预告/归因/限制/去重。import核真实ID/revision/payload_hash；已冻结精确版本含撤回不得重发。逐版本approved后单批原子publish-batch，稳定publication_key。超时或输出未知先read-editorial-status，不盲重放。

库按原日筛选、分页读回本批精确版本，详情证据及两榜平台日期再核。登记真实source_runs，缺查或受限不complete，finish原执行标识：partial可无合格条目，无新增仅完整空覆盖，不能假批次。

外部本人通知需收件人/发送身份/纯状态链接明确授权。权威状态→首次reserve send_allowed→真实发送→实际回执confirm；预留不等送达、工具不发送；已reserved/sent/failed/unknown不得自动重发。

## 结果口径

先列新增文章与栏目分布/缺类，再列GH/PH快照、来源尝试/完整/部分/缺查、导入批准冻结精确读回和通知。一个快照里的仓库/产品不计新闻。文章新增按执行发布日，阅读窗口按原日期；切片可重叠但文章去重。12–25篇与各类1–3只是观察目标，不凑数。部分运行不能叫完整日更或全项目验收。
