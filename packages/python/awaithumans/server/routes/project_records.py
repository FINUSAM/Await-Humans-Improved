"""Decision-record read API — `/api/projects/{ref}/events` and `/records`.

For a records system that missed deliveries, or that reconciles daily:

- `GET /events` lists the project's case events oldest first — the
  exact bodies subscribers received — paged by `after` (the last
  `seq` seen) and filterable by time window, type and case.
- `GET /records` lists the current decision record of every finished
  case in a time window.

Readable by the admin token, this project's agent keys, platform
auditors, and members holding view_cases + view_audit.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from awaithumans.server.core.caller import resolve_caller
from awaithumans.server.core.project_auth import require_records_access
from awaithumans.server.db.connection import get_session
from awaithumans.server.db.models import Project
from awaithumans.server.schemas.webhook_subscription import CaseEventsPage, DecisionRecordsPage
from awaithumans.server.services import case_event_service, decision_record, project_service
from awaithumans.utils.constants import RECORDS_PAGE_DEFAULT, RECORDS_PAGE_MAX

router = APIRouter(prefix="/projects/{ref}", tags=["decision-records"])


async def _project(request: Request, session: AsyncSession, ref: str) -> Project:
    caller = await resolve_caller(request, session)
    project = await project_service.get_project(session, ref)
    await require_records_access(session, caller, project.id)
    return project


@router.get("/events", response_model=CaseEventsPage)
async def list_events(
    ref: str,
    request: Request,
    after: int | None = Query(default=None, ge=0, description="Last `seq` already read."),
    since: datetime | None = None,
    until: datetime | None = None,
    type: list[str] | None = Query(default=None),  # noqa: A002 — public query name
    case_id: str | None = None,
    limit: int = Query(default=RECORDS_PAGE_DEFAULT, ge=1, le=RECORDS_PAGE_MAX),
    session: AsyncSession = Depends(get_session),
) -> CaseEventsPage:
    project = await _project(request, session, ref)
    events = await case_event_service.list_events(
        session,
        project_id=project.id,
        after_seq=after,
        since=since,
        until=until,
        types=type,
        case_id=case_id,
        limit=limit,
    )
    return CaseEventsPage(
        events=[case_event_service.event_json(e) for e in events],
        next_after=events[-1].seq if len(events) == limit else None,
    )


@router.get("/records", response_model=DecisionRecordsPage)
async def list_records(
    ref: str,
    request: Request,
    since: datetime | None = None,
    until: datetime | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=RECORDS_PAGE_DEFAULT, ge=1, le=RECORDS_PAGE_MAX),
    session: AsyncSession = Depends(get_session),
) -> DecisionRecordsPage:
    project = await _project(request, session, ref)
    tasks = await decision_record.list_decided(
        session, project_id=project.id, since=since, until=until, limit=limit, offset=offset
    )
    return DecisionRecordsPage(
        records=[await decision_record.build_record(session, t) for t in tasks],
        next_offset=offset + limit if len(tasks) == limit else None,
    )
