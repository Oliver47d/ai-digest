"""MCP ingress wrappers reuse the HTTP business service and verified OIDC identity."""

from typing import Annotated

from fastapi import HTTPException
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, Field

from .. import editorial_execution, notification_ledger, operational_health
from ..identity import principal_from_headers
from ..intel_service import service


class EditorialResult(BaseModel):
    result: dict = Field(description="Canonical business result, without credentials.")


def actor(ctx: Context, admin=False):
    request = ctx.request_context.request
    if request is None:
        raise HTTPException(401, "authentication_required")
    principal = principal_from_headers(request.headers)
    if admin and principal.role != "admin":
        raise HTTPException(403, "administrator_required")
    return principal


def execute(operation):
    try:
        data = operation()
        return CallToolResult(
            content=[
                TextContent(
                    type="text",
                    text="AI情报站操作成功；结果以result字段和权威读回为准。",
                )
            ],
            structured_content=EditorialResult(result=data).model_dump(),
        )
    except HTTPException as error:
        return CallToolResult(
            is_error=True,
            content=[
                TextContent(
                    type="text",
                    text=f"AI情报站操作未完成：HTTP {error.status_code} {error.detail}。写入结果未知时先核对，勿重发。",
                )
            ],
        )


def register_editorial_tools(server):
    @server.tool(
        name="import-candidates",
        title="导入候选",
        description="管理员导入1至80条IntelItem2.0候选；不审核、不发布。",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def import_candidates(
        run_id: Annotated[str, Field(description="本次采集独立运行标识，1至150字符。")],
        items: Annotated[
            list[dict],
            Field(
                description="1至80条完整IntelItem2.0对象，必须有真实发布日期、来源和证据。",
                min_length=1,
                max_length=80,
            ),
        ],
        ctx: Context,
    ) -> EditorialResult:
        return execute(
            lambda: service.import_items(
                actor(ctx, True), {"run_id": run_id, "items": items}
            )
        )

    @server.tool(
        name="review-candidate",
        title="审核候选修订",
        description="管理员审核指定不可变修订；依据必须对应原文核对，批准不等于发布。",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def review_candidate(
        candidate_id: Annotated[str, Field(description="导入返回的候选记录标识。")],
        revision: Annotated[
            str, Field(description="导入返回的完整修订哈希；必须与候选相同。")
        ],
        payload_hash: Annotated[
            str, Field(description="导入返回的完整载荷哈希；审核绑定此值。")
        ],
        decision: Annotated[
            str,
            Field(
                description="approved或rejected；终态不可改写。",
                pattern="^(approved|rejected)$",
            ),
        ],
        comment: Annotated[
            str,
            Field(
                description="真实审核依据：官方一手来源、两条连续原文整句、日期与限制核对。",
                min_length=1,
                max_length=2000,
            ),
        ],
        ctx: Context,
    ) -> EditorialResult:
        return execute(
            lambda: service.review(
                actor(ctx, True),
                {
                    "candidate_id": candidate_id,
                    "revision": revision,
                    "payload_hash": payload_hash,
                    "decision": decision,
                    "comment": comment,
                },
            )
        )

    @server.tool(
        name="publish-batch",
        title="冻结发布批次",
        description="管理员冻结已审核的明确修订；同一幂等键不能改载荷，不发送提醒。",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def publish_batch(
        title: Annotated[
            str, Field(description="批次可读标题。", min_length=1, max_length=200)
        ],
        publication_key: Annotated[
            str,
            Field(
                description="稳定幂等键，重查同批次沿用。", min_length=1, max_length=150
            ),
        ],
        candidates: Annotated[
            list[dict],
            Field(
                description="每项包含candidate_id、revision和payload_hash；明确冻结这些已审版本。",
                min_length=1,
                max_length=80,
            ),
        ],
        ctx: Context,
    ) -> EditorialResult:
        return execute(
            lambda: service.publish(
                actor(ctx, True),
                {
                    "title": title,
                    "publication_key": publication_key,
                    "candidates": candidates,
                },
            )
        )

    @server.tool(
        name="register-sources",
        title="登记核心每日来源",
        description="管理员登记或按明确来源标识更新来源任务；不采集、不核验文章、不发布。保留已记录的运行健康状态。",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def register_sources(
        sources: Annotated[
            list[dict],
            Field(
                description="1至100条来源任务，每条含source_id/name/url/slices/method(browser|rss|atom|mcp)/enabled/core_daily/health/audit；启用每日检查不代表每天都有新闻或文章已验证。",
                min_length=1,
                max_length=100,
            ),
        ],
        ctx: Context,
    ) -> EditorialResult:
        return execute(lambda: service.register_sources(actor(ctx, True), sources))

    @server.tool(
        name="record-collection-run",
        title="登记采集覆盖与榜单状态",
        description="管理员保存本轮真实来源执行记录及当日榜单隐藏或失败状态；不导入新闻、不发布、不提醒。",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def record_collection_run(
        run_id: Annotated[
            str,
            Field(
                description="稳定且独立的采集运行标识，1至150字符。",
                min_length=1,
                max_length=150,
            ),
        ],
        collection_report: Annotated[
            dict,
            Field(
                description="包含status、expected_source_ids、source_runs；每源含source_id/url/status/checked_at。可附最多两条board_observations，含board_id/date/state/observed_at/source_url/count。缺查或失败不得设complete。"
            ),
        ],
        ctx: Context,
    ) -> EditorialResult:
        return execute(
            lambda: service.record_run(
                actor(ctx, True), {"run_id": run_id, "payload": collection_report}
            )
        )

    @server.tool(
        name="reserve-self-notification",
        title="预留本人状态提醒",
        description="管理员按上海日预留唯一本人提醒，返回仅状态与站点链接；不发送消息，已有预留不放行重发。",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=False,
        ),
    )
    def reserve_self_notification(
        day: Annotated[str, Field(description="执行时上海当日YYYY-MM-DD。")],
        outcome: Annotated[
            str,
            Field(
                description="updated/partial/failed。",
                pattern="^(updated|partial|failed)$",
            ),
        ],
        ctx: Context,
        publication_id: Annotated[
            str, Field(description="更新成功时真实今天已冻结批次。失败时为空。")
        ] = "",
        reason: Annotated[
            str,
            Field(
                description="失败代码authentication_failed/collection_failed/publication_failed/verification_failed/no_eligible_items。"
            ),
        ] = "",
    ) -> EditorialResult:
        return execute(
            lambda: notification_ledger.reserve(
                service, actor(ctx, True), day, outcome, publication_id, reason
            )
        )

    @server.tool(
        name="confirm-self-notification",
        title="核实本人提醒送达",
        description="记录真实飞书发送回执或分类失败/未知；不发送消息，不自动重发；unknown仅凭核到的回执转sent。",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def confirm_self_notification(
        notification_key: Annotated[str, Field(description="预留返回的稳定业务标识。")],
        state: Annotated[
            str,
            Field(
                description="sent/failed/unknown。", pattern="^(sent|failed|unknown)$"
            ),
        ],
        ctx: Context,
        receipt_id: Annotated[
            str, Field(description="sent时提供飞书实际发送message_id，不猜测。")
        ] = "",
        error_code: Annotated[
            str, Field(description="failed/unknown时简短分类错误，无凭据或正文。")
        ] = "",
    ) -> EditorialResult:
        return execute(
            lambda: notification_ledger.confirm(
                service,
                actor(ctx, True),
                notification_key,
                state,
                receipt_id,
                error_code,
            )
        )

    @server.tool(
        name="read-editorial-status",
        title="核对采编发布与提醒状态",
        description="管理员按明确运行、发布幂等键或提醒日只读核对权威状态，用于处理写入结果未知；无发送副作用。",
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def read_editorial_status(
        ctx: Context,
        run_id: Annotated[str, Field(description="要核对的明确采编run_id。")] = "",
        publication_key: Annotated[
            str, Field(description="要核对的明确冻结幂等键。")
        ] = "",
        day: Annotated[str, Field(description="要核对本人提醒的YYYY-MM-DD。")] = "",
    ) -> EditorialResult:
        return execute(
            lambda: notification_ledger.status(
                service, actor(ctx, True), run_id, publication_key, day
            )
        )

    @server.tool(
        name="read-operational-health",
        title="核查情报站业务运行健康",
        description="管理员只读核对数据库可达、最新来源覆盖、发布与本日执行提醒状态；不自动修复、不发送告警。",
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def read_operational_health(ctx: Context) -> EditorialResult:
        return execute(lambda: operational_health.inspect(service, actor(ctx, True)))

    @server.tool(
        name="begin-editorial-execution",
        title="领取本日采编执行权",
        description="管理员按上海日唯一领取采编执行权；已有运行或终态不再放行，工具不采集、不发布、不提醒。",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=False,
        ),
    )
    def begin_editorial_execution(
        day: Annotated[str, Field(description="执行时上海当日YYYY-MM-DD。")],
        execution_id: Annotated[
            str,
            Field(
                description="本次独立执行标识，8至80位字母数字下划线或连字符；不是身份凭据。",
                min_length=8,
                max_length=80,
            ),
        ],
        ctx: Context,
    ) -> EditorialResult:
        return execute(
            lambda: editorial_execution.begin(
                service, actor(ctx, True), day, execution_id
            )
        )

    @server.tool(
        name="finish-editorial-execution",
        title="结束本日采编执行",
        description="管理员结束本人领取的执行；complete须完整覆盖及本日冻结批次，partial可无合格发布；未知不自动接管或重发。",
        annotations=ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def finish_editorial_execution(
        execution_key: Annotated[
            str, Field(description="领取返回的daily-execution日期业务键。")
        ],
        execution_id: Annotated[
            str, Field(description="领取时相同执行标识，不可借其他执行者。")
        ],
        outcome: Annotated[
            str,
            Field(
                description="complete/partial/no_new_items/failed/unknown。",
                pattern="^(complete|partial|no_new_items|failed|unknown)$",
            ),
        ],
        ctx: Context,
        collection_run_id: Annotated[
            str, Field(description="成功或无新增时对应已登记真实终态覆盖run_id。")
        ] = "",
        publication_key: Annotated[
            str, Field(description="complete/partial时本日已冻结批次幂等键，其余为空。")
        ] = "",
        failure_code: Annotated[
            str,
            Field(
                description="failed/unknown时authentication_failed/collection_failed/publication_failed/verification_failed/budget_exhausted/interrupted/unknown_write。"
            ),
        ] = "",
    ) -> EditorialResult:
        return execute(
            lambda: editorial_execution.finish(
                service,
                actor(ctx, True),
                execution_key,
                execution_id,
                outcome,
                collection_run_id,
                publication_key,
                failure_code,
            )
        )

    @server.tool(
        name="read-library",
        title="读取正式情报",
        description="读取当前身份可见的正式冻结情报分页，排除候选和撤回批次。",
        annotations=ToolAnnotations(
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    def read_library(
        ctx: Context,
        range: Annotated[
            str, Field(description="3d、7d或all；按真实发布日期筛选。")
        ] = "3d",
        slice: Annotated[
            str,
            Field(
                description="all或8个切片：model/agent/hardware/vc/opinion/paper/benchmark/media。"
            ),
        ] = "all",
        offset: Annotated[int, Field(description="分页偏移量。", ge=0)] = 0,
        limit: Annotated[int, Field(description="本页条数1至50。", ge=1, le=50)] = 20,
    ) -> EditorialResult:
        return execute(
            lambda: service.library(actor(ctx), range, slice, "", offset, limit)
        )
