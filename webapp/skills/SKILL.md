---
name: ai-intel-studio
metadata:
  display_name: "AI情报站"
description: 对公开AI进展进行证据核验、候选审核、冻结发布和可追溯阅读；来源与身份由使用者配置，不自动发送。
---

# AI情报站

本目录是公开脱敏源码，账户、站点、数据库与通知接收目标必须由使用者显式配置。使用标准OIDC与自建PostgreSQL适配，不绑定原作者私有平台。

采编前读[每日流程](references/daily-workflow.md)与[核心公开来源](references/core-sources.json)。默认使用当前环境Browser Use读RSS/Atom/索引和原文；Product Hunt官方公共只读MCP是明确例外。纯工具仅解析已读内容，不爬取网页、不审核、不发布、不发送。

## 业务工具

| Tool | 用途 |
|---|---|
| import-candidates | 导入完整IntelItem2.0候选，不发布 |
| review-candidate | 审核精确revision/payload_hash，不发布 |
| publish-batch | 单批原子冻结明确已审修订，不发送 |
| register-sources | 登记来源任务，不采编或核验 |
| record-collection-run | 记录真实逐源覆盖与两榜状态 |
| read-library | 分页读取当前身份可见的正式冻结情报 |
| read-editorial-status | 核对已有采编/批次/提醒与文章、榜单分离统计 |
| read-operational-health | 只读核运行健康，不自动修复 |
| begin-editorial-execution | 唯一天执行权领取，已有running/终态拒绝重复 |
| finish-editorial-execution | 结束原领取，complete必须真实完整覆盖与已发批次 |
| reserve-self-notification | 首次预留本人状态链接，不发送 |
| confirm-self-notification | 根据实际消息回执记录送达，不发送 |

先读实际Tool Schema，以已授权自己的身份调用，不用参数指定操作者。工具名称及副作用以实际注册为准。

发布要求：一手原文、真实原发布日期在门禁内、importance至少4、verified、至少两条不同连续原文整句及locator，独立编辑绑定精确修订。字段完整不等verified。使用contracts/intel_contract计算item_id/revision，不手写或改hash绕审。批准不等发布，冻结必须精确读回。

GitHub整体Repositories/Any/Any/Today原顺序与stars today；Product Hunt官方MCP执行时Pacific当日，原rank/points及launch链接，隐藏不补零、不昨日替代。两个快照单列，不计文章。

通知仅状态+自己的站点链接，接收目标与发送身份需明确授权。Tool只维护台账；实际发送在外部授权渠道完成。reserved/unknown/failed/sent均不自动重发，unknown要核真实回执。不得创建机器人、复制凭据、迁移原作者数据或自动修改调度。
