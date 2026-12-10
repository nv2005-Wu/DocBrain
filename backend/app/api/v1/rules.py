"""自定义抽取规则 API（IE-05，Phase 1+）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import client_ip, current_user, require_engineer
from app.db.models import User
from app.db.session import get_session
from app.schemas import ExtractionRuleIn, ExtractionRuleOut, ExtractionRuleUpdateIn
from app.services import rule_service

router = APIRouter(prefix="/rules", tags=["抽取规则"])


@router.get("", response_model=list[ExtractionRuleOut], summary="当前用户的抽取规则")
async def list_rules(
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> list[ExtractionRuleOut]:
    rows = await rule_service.list_rules(session, user)
    return [ExtractionRuleOut.model_validate(row) for row in rows]


@router.post("", response_model=ExtractionRuleOut, summary="创建抽取规则（文档工程师+）")
async def create_rule(
    payload: ExtractionRuleIn,
    request: Request,
    user: User = Depends(require_engineer),
    session: AsyncSession = Depends(get_session),
) -> ExtractionRuleOut:
    rule = await rule_service.create_rule(
        session,
        user,
        name=payload.name,
        doc_class=payload.doc_class,
        pattern=payload.pattern,
        group_index=payload.group_index,
        flags=payload.flags,
        priority=payload.priority,
        is_active=payload.is_active,
        ip=client_ip(request),
    )
    await session.commit()
    return ExtractionRuleOut.model_validate(rule)


@router.patch("/{rule_id}", response_model=ExtractionRuleOut, summary="更新抽取规则")
async def update_rule(
    rule_id: uuid.UUID,
    payload: ExtractionRuleUpdateIn,
    request: Request,
    user: User = Depends(require_engineer),
    session: AsyncSession = Depends(get_session),
) -> ExtractionRuleOut:
    rule = await rule_service.update_rule(
        session,
        user,
        rule_id,
        values=payload.model_dump(exclude_unset=True),
        ip=client_ip(request),
    )
    await session.commit()
    return ExtractionRuleOut.model_validate(rule)


@router.delete("/{rule_id}", summary="删除抽取规则")
async def delete_rule(
    rule_id: uuid.UUID,
    request: Request,
    user: User = Depends(require_engineer),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await rule_service.delete_rule(session, user, rule_id, ip=client_ip(request))
    await session.commit()
    return {"message": "规则已删除"}