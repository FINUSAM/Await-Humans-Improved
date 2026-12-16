"""Create a project, optionally appointing its first project admin."""

from __future__ import annotations

import asyncio

import typer

from awaithumans.cli.commands._session import with_session
from awaithumans.server.core.permissions import ALL_PERMISSIONS
from awaithumans.server.services import membership_service, project_service
from awaithumans.server.services.access_log_service import Actor
from awaithumans.server.services.exceptions import ServiceError
from awaithumans.server.services.user_service import get_user_by_email


def create_project(
    slug: str = typer.Argument(..., help="URL-safe id, e.g. 'fraud'."),
    name: str = typer.Option(..., help="Display name, e.g. 'Fraud Operations'."),
    description: str | None = typer.Option(None, help="Optional description."),
    admin_email: str | None = typer.Option(
        None, help="Email of an existing user to make project admin (every permission)."
    ),
) -> None:
    """Create a project. Platform admins can also do this from the dashboard."""
    actor = Actor(kind="cli")

    async def _run() -> None:
        async with with_session() as session:
            try:
                admin = None
                if admin_email:
                    admin = await get_user_by_email(session, admin_email)
                    if admin is None:
                        raise typer.BadParameter(f"No user with email {admin_email}.")
                project = await project_service.create_project(
                    session, slug=slug, name=name, description=description, actor=actor
                )
                if admin is not None:
                    await membership_service.set_member(
                        session,
                        project=project,
                        user_id=admin.id,
                        permissions=ALL_PERMISSIONS,
                        role=None,
                        access_level=None,
                        pool=None,
                        actor=actor,
                        actor_permissions=None,
                    )
            except ServiceError as exc:
                typer.echo(f"Error: {exc.message}", err=True)
                raise typer.Exit(code=1) from exc
        typer.echo(f"Created project: {project.slug} ({project.id})")
        if admin is not None:
            typer.echo(f"  Project admin: {admin.email}")

    asyncio.run(_run())
