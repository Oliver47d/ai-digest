# AI情报站 · 公开可移植版

这是经过脱敏的源码版本，保留暖白/深绿阅读界面、8类内容、两平台当日榜、候选修订审核、不可变冻结发布、防重复执行及状态通知台账。

**不包含线上数据，也不是线上私有应用的备份。** 生产账号、资源绑定、内部平台客户端、部署工具、私人消息/审核回执、原始采集资料和数据库备份都已排除。身份和存储接入已替换为标准OIDC/JWKS与PostgreSQL适配；不会借用原站身份或访问原数据库。

## 目录与运行

- `app/frontend`：React + TypeScript + Vite + Tailwind，深浅主题和中英文。
- `app/server/app`：FastAPI + MCP，共用业务服务；标准PostgreSQL适配。
- `scripts/collection-tools.py`：纯离线规划、已读XML解析、公平深读排队、精确修订选稿与文章/榜单独立统计。
- `scripts/collect_producthunt_mcp.py`：官方公开只读MCP客户端，不访问账户和管理工具。
- `skills/references/core-sources.json`：94个公开来源任务，不含生产健康记录或“已核验”声明。
- `schema.sql`：仅供自建空数据库显式初始化。运行服务不会自动创建数据库或表。
- `tests`：离线契约、权限、审核、防重、预算、引文与榜单测试。

Python 3.11+，Node.js 20+。在本目录运行：

```sh
python3.11 -m venv .venv
.venv/bin/pip install -r app/server/requirements.txt
PYTHONPATH=app/server .venv/bin/python -m unittest discover -s tests -v
cd app/frontend
npm ci
npm run typecheck
npm run build
```

API启动：

```sh
cd app/server
../../.venv/bin/python -m app.main
```

本地服务仅绑定127.0.0.1。对外部署需自己配置TLS、反向代理、可信OIDC与最小权限数据库。没有配置时身份接口明确拒绝，健康接口仍可读，不使用默认管理员或演示数据。

## 必需配置

环境变量仅由你自己的部署环境注入，**不要提交真实值**。

- `DATABASE_URL`：自己的PostgreSQL连接字符串，业务数据库账号按最小权限设置。
- `AUTH_ISSUER`、`AUTH_JWKS_URL`、`AUTH_AUDIENCE`：自己的可信OIDC提供方；后端验证RS256签名、issuer/audience/expiry。
- `INTEL_MEMBER_ROLES`：JSON形式的OIDC subject到admin/reader映射，默认空，未知成员拒绝。
- `INTEL_TENANT`：自建租户标识，不来自请求参数。
- `INTEL_SITE_URL`：自己的HTTPS站点入口，用于生成状态提醒文本，不自动发送。
- `MCP_ALLOWED_HOSTS`、`MCP_ALLOWED_ORIGINS`：自建MCP部署的明确Host/Origin白名单；默认只允许loopback。

前端不包含原平台SSO SDK。你的OIDC集成需在页面加载前提供`window.aiDigestAuth`，包含`getToken()`和`login()`；凭据由自己的OIDC库管理，不能放到源码、浏览器持久存储或示例文件。前端只显示身份，业务权限以后端验签和显式成员映射为准。

数据库显式初始化：

```sh
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f schema.sql
```

这是新环境初始化，不用于覆盖现有库。没有自动迁移、恢复或通知重放。

## 采编修复

详见`skills/SKILL.md`与每日流程。文字优先、影音后置，分阶段检查真实墙钟时间；为文字各栏目均衡安排实际深读，不让仓库小补丁占满预算。

XML解析只接受已经实际读到的RSS/Atom，损坏XML失败，不修补猜测。Atom updated不能冒充初次发布时间。精选仍要求原日、一手证据、至少两条连续原句、精确修订编辑绑定与重要性门槛；本地工具不代替原文核验或后台审核。

**来源计划、实际尝试、全文核验、批准、冻结和送达是不同阶段。** 文章与榜单快照单独统计；不把榜单内产品/仓库数当新闻。新增数量按发布执行日统计，阅读窗口按原发布日期筛选。

本项目没有内置定时采集任务，没有自动创建或修改任何调度。需要受授权的外部执行者按流程调用。原先已经终态的每日执行和已sent的提醒不得重复领取或发送。

## 限制

公开版标准身份与存储适配不是原平台集成。离线测试和前端构建不代表你的OIDC供应方、真实PostgreSQL或公开MCP Host已验收。来源清单是检查任务，不承诺每天有新文章；没有合格原文不凑数。不得绕过登录/验证或把节目简介当全文。
