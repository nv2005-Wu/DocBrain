"""自定义抽取规则：正则校验、CRUD 与执行装载。"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationError_
from app.db.models import ExtractionRule, User
from app.services import audit_service

FLAG_MAP = {"i": re.IGNORECASE, "m": re.MULTILINE, "s": re.DOTALL, "x": re.VERBOSE}
_NESTED_QUANTIFIER = re.compile(r"\([^()]*[+*][^()]*\)\s*[+*{]")


def validate_rule(pattern: str, flags: str = "", group_index: int = 1) -> None:
    unknown = set(flags or "") - set(FLAG_MAP)
    if unknown:
        raise ValidationError_(f"不支持的 flags：{''.join(sorted(unknown))}")
    if _NESTED_QUANTIFIER.search(pattern):
        raise ValidationError_("正则包含嵌套量词，可能触发回溯爆炸，请改写为更具体的模式")
    try:
        compiled = re.compile(pattern, sum(FLAG_MAP[ch] for ch in flags or ""))
    except re.error as exc:
        raise ValidationError_(f"正则表达式非法：{exc}") from exc
    if group_index > compiled.groups:
        raise ValidationError_(f"捕获组 {group_index} 不存在，当前只有 {compiled.groups} 个")


async def list_rules(session: AsyncSession, user: User) -> list[ExtractionRule]:
    rows = await session.execute(
        select(ExtractionRule)
        .where(ExtractionRule.user_id == user.id)
        .order_by(ExtractionRule.priority.asc(), ExtractionRule.created_at.desc())
    )
    return list(rows.scalars().all())


async def create_rule(
    session: AsyncSession,
    user: User,
    *,
    name: str,
    pattern: str,
    doc_class: str = "",
    group_index: int = 1,
    flags: str = "",
    priority: int = 100,
    is_active: bool = True,
    ip: str = "",
) -> ExtractionRule:
    validate_rule(pattern, flags, group_index)
    rule = ExtractionRule(
        user_id=user.id,
        name=name[:64],
        doc_class=doc_class[:32],
        pattern=pattern,
        group_index=group_index,
        flags=flags,
        priority=priority,
        is_active=is_active,
    )
    session.add(rule)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ValidationError_("规则名称已存在") from exc
    await audit_service.log(
        session,
        action="rule.create",
        user_id=user.id,
        resource_type="extraction_rule",
        resource_id=str(rule.id),
        ip=ip,
        detail={"name": rule.name, "doc_class": rule.doc_class},
    )
    return rule


async def get_rule(session: AsyncSession, user: User, rule_id: uuid.UUID) -> ExtractionRule:
    rule = await session.get(ExtractionRule, rule_id)
    if not rule or rule.user_id != user.id:
        raise NotFoundError("抽取规则不存在")
    return rule


async def update_rule(
    session: AsyncSession,
    user: User,
    rule_id: uuid.UUID,
    *,
    values: dict[str, Any],
    ip: str = "",
) -> ExtractionRule:
    rule = await get_rule(session, user, rule_id)
    pattern = values.get("pattern", rule.pattern)
    flags = values.get("flags", rule.flags)
    group_index = values.get("group_index", rule.group_index)
    invalidate = any(key in values for key in ("pattern", "flags", "group_index"))
    if invalidate:
        validate_rule(pattern, flags, group_index)
    for field in ("name", "doc_class", "pattern", "group_index", "flags", "priority", "is_active"):
        if field in values and values[field] is not None:
            setattr(rule, field, values[field])
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ValidationError_("规则名称已存在") from exc
    await audit_service.log(
        session,
        action="rule.update",
        user_id=user.id,
        resource_type="extraction_rule",
        resource_id=str(rule.id),
        ip=ip,
        detail={"fields": sorted(values)},
    )
    return rule


async def delete_rule(
    session: AsyncSession,
    user: User,
    rule_id: uuid.UUID,
    *,
    ip: str = "",
) -> None:
    rule = await get_rule(session, user, rule_id)
    await session.delete(rule)
    await audit_service.log(
        session,
        action="rule.delete",
        user_id=user.id,
        resource_type="extraction_rule",
        resource_id=str(rule_id),
        ip=ip,
    )