"""一个看板查询。字段说明写在 schema 上，查询页为 GET /graphql。"""
from __future__ import annotations

from typing import Optional

import strawberry
from fastapi import Request
from strawberry.fastapi import GraphQLRouter
from strawberry.schema.config import StrawberryConfig

from service.dashboard import assemble_dashboard


@strawberry.type(description="市场特征页一次取齐的字段")
class Dashboard:
    status: str = strawberry.field(description="OK、NO_DATA 或 ERROR")
    trade_date: str = strawberry.field(description="请求的交易日，用于取该日规则基线")
    message: Optional[str] = strawberry.field(description="无数据时的说明")
    hmm_label: Optional[str] = strawberry.field(description="最新 HMM 中文标签")
    posterior: Optional[float] = strawberry.field(description="最新 HMM 后验概率")
    model_version: Optional[str] = strawberry.field(description="HMM 模型版本")
    kind: Optional[str] = strawberry.field(description="统计模型种类，固定为 statistical_model")
    hmm_trade_date: Optional[str] = strawberry.field(description="最新 HMM 所在交易日")
    direction: Optional[str] = strawberry.field(description="看多、看空或中性")
    equity_weight: Optional[float] = strawberry.field(description="权益权重")
    defensive_weight: Optional[float] = strawberry.field(description="防御权重")
    basis: Optional[str] = strawberry.field(description="方向和权重的依据")
    baseline_regime: Optional[str] = strawberry.field(description="该日规则基线状态")
    baseline_model_version: Optional[str] = strawberry.field(description="规则基线版本")
    baseline_kind: Optional[str] = strawberry.field(description="规则基线种类，固定为 rule_based_baseline")
    disclosure_notice: Optional[str] = strawberry.field(description="披露提示。读取失败时为空")


@strawberry.type
class Query:
    @strawberry.field(description="看板聚合：最新 HMM、配置依据、指定日规则基线、披露提示")
    def dashboard(self, info: strawberry.Info, trade_date: str) -> Dashboard:
        request: Request = info.context["request"]
        body = assemble_dashboard(trade_date, request.headers.get("authorization"))
        return Dashboard(**body)


async def _context(request: Request) -> dict:
    return {"request": request}


def mount_graphql(app) -> None:
    schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(auto_camel_case=False),
    )
    app.include_router(GraphQLRouter(
        schema,
        path="/graphql",
        context_getter=_context,
        graphql_ide="graphiql",
    ))
