"""Project lifecycle — create, look up, update, archive."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.db.models import Project
from awaithumans.server.services import access_log_service
from awaithumans.server.services.access_log_service import Actor
from awaithumans.server.services.exceptions import (
    InvalidProjectError,
    ProjectArchivedError,
    ProjectNotFoundError,
    ProjectSlugTakenError,
)
from awaithumans.utils.constants import (
    DEFAULT_PROJECT_NAME,
    DEFAULT_PROJECT_SLUG,
    PROJECT_NAME_MAX_LENGTH,
    PROJECT_SLUG_MAX_LENGTH,
    PROJECT_SLUG_PATTERN,
)

_SLUG_RE = re.compile(PROJECT_SLUG_PATTERN)


async def ensure_default_project(session: AsyncSession) -> Project:
    """Return the default project, creating it if missing.

    The projects migration creates it for real deployments; this covers
    DBs built with `metadata.create_all` (tests, fresh dev DBs)."""
    existing = await _by_slug(session, DEFAULT_PROJECT_SLUG)
    if existing is not None:
        return existing
    project = Project(slug=DEFAULT_PROJECT_SLUG, name=DEFAULT_PROJECT_NAME)
    session.add(project)
    try:
        await session.commit()
    except IntegrityError:
        # Concurrent first use — someone else created it.
        await session.rollback()
        existing = await _by_slug(session, DEFAULT_PROJECT_SLUG)
        if existing is None:
            raise
        return existing
    await session.refresh(project)
    return project


async def get_project(session: AsyncSession, ref: str) -> Project:
    """Look up by id or slug. Raises ProjectNotFoundError."""
    result = await session.execute(
        select(Project).where(or_(Project.id == ref, Project.slug == ref))
    )
    project = result.scalars().first()
    if project is None:
        if ref == DEFAULT_PROJECT_SLUG:
            return await ensure_default_project(session)
        raise ProjectNotFoundError(ref)
    return project


async def resolve_project_for_new_task(session: AsyncSession, ref: str | None) -> Project:
    """The project a new case goes into; refuses archived projects."""
    project = await get_project(session, ref) if ref else await ensure_default_project(session)
    if project.archived_at is not None:
        raise ProjectArchivedError(project.slug)
    return project


async def list_projects(
    session: AsyncSession, *, ids: list[str] | None, include_archived: bool = False
) -> list[Project]:
    """`ids=None` means every project (platform admins / auditors)."""
    stmt = select(Project).order_by(Project.name)
    if ids is not None:
        if not ids:
            return []
        stmt = stmt.where(Project.id.in_(ids))  # type: ignore[attr-defined]
    if not include_archived:
        stmt = stmt.where(Project.archived_at.is_(None))  # type: ignore[union-attr]
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def create_project(
    session: AsyncSession,
    *,
    slug: str,
    name: str,
    description: str | None,
    actor: Actor,
) -> Project:
    slug = slug.strip().lower()
    name = name.strip()
    if not _SLUG_RE.match(slug) or len(slug) > PROJECT_SLUG_MAX_LENGTH:
        raise InvalidProjectError(
            f"Project slug '{slug}' must be lowercase letters, digits and single dashes, "
            f"start with a letter, and be at most {PROJECT_SLUG_MAX_LENGTH} characters."
        )
    if not name or len(name) > PROJECT_NAME_MAX_LENGTH:
        raise InvalidProjectError(f"Project name must be 1..{PROJECT_NAME_MAX_LENGTH} characters.")
    if await _by_slug(session, slug) is not None:
        raise ProjectSlugTakenError(slug)

    project = Project(
        slug=slug, name=name, description=description, created_by_user_id=actor.user_id
    )
    session.add(project)
    await session.flush()
    access_log_service.record(
        session,
        actor=actor,
        action="project_created",
        project_id=project.id,
        after={"slug": slug, "name": name},
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ProjectSlugTakenError(slug) from exc
    await session.refresh(project)
    return project


async def update_project(
    session: AsyncSession,
    project: Project,
    *,
    name: str | None,
    description: str | None,
    actor: Actor,
) -> Project:
    before = {"name": project.name, "description": project.description}
    if name is not None:
        name = name.strip()
        if not name or len(name) > PROJECT_NAME_MAX_LENGTH:
            raise InvalidProjectError(
                f"Project name must be 1..{PROJECT_NAME_MAX_LENGTH} characters."
            )
        project.name = name
    if description is not None:
        project.description = description or None
    project.updated_at = datetime.now(timezone.utc)
    session.add(project)
    access_log_service.record(
        session,
        actor=actor,
        action="project_updated",
        project_id=project.id,
        before=before,
        after={"name": project.name, "description": project.description},
    )
    await session.commit()
    await session.refresh(project)
    return project


async def update_approval_policy(
    session: AsyncSession,
    project: Project,
    *,
    min_approvers: int | None,
    max_send_backs: int | None,
    actor: Actor,
    reminder_at_percent: int | None = None,
    escalate_at_percent: int | None = None,
    escalation_role: str | None = None,
) -> Project:
    """Approval and escalation policy. The floor on people per case
    (0/1 clears it) and send-back limit apply to new cases; reminder and
    escalation points apply the next time a case reaches someone."""
    before = _policy(project)
    if min_approvers is not None:
        project.min_approvers = min_approvers if min_approvers > 1 else None
    if max_send_backs is not None:
        project.max_send_backs = max_send_backs
    if reminder_at_percent is not None:
        project.reminder_at_percent = reminder_at_percent or None
    if escalate_at_percent is not None:
        project.escalate_at_percent = escalate_at_percent or None
    if escalation_role is not None:
        project.escalation_role = escalation_role.strip() or None
    if (
        project.reminder_at_percent
        and project.escalate_at_percent
        and project.reminder_at_percent >= project.escalate_at_percent
    ):
        raise InvalidProjectError("The reminder must come before the escalation.")
    project.updated_at = datetime.now(timezone.utc)
    session.add(project)
    access_log_service.record(
        session,
        actor=actor,
        action="approval_policy_updated",
        project_id=project.id,
        before=before,
        after=_policy(project),
    )
    await session.commit()
    await session.refresh(project)
    return project


def _policy(project: Project) -> dict[str, object]:
    return {
        "min_approvers": project.min_approvers,
        "max_send_backs": project.max_send_backs,
        "reminder_at_percent": project.reminder_at_percent,
        "escalate_at_percent": project.escalate_at_percent,
        "escalation_role": project.escalation_role,
    }


async def set_archived(
    session: AsyncSession, project: Project, *, archived: bool, actor: Actor
) -> Project:
    if project.slug == DEFAULT_PROJECT_SLUG and archived:
        raise InvalidProjectError("The default project can't be archived.")
    now = datetime.now(timezone.utc)
    project.archived_at = now if archived else None
    project.updated_at = now
    session.add(project)
    access_log_service.record(
        session,
        actor=actor,
        action="project_archived" if archived else "project_unarchived",
        project_id=project.id,
    )
    await session.commit()
    await session.refresh(project)
    return project


async def _by_slug(session: AsyncSession, slug: str) -> Project | None:
    result = await session.execute(select(Project).where(Project.slug == slug))
    return result.scalar_one_or_none()
