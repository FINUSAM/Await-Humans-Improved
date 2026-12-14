"""Mint an agent key bound to one project."""

from __future__ import annotations

import asyncio

import typer

from awaithumans.cli.commands._session import with_session
from awaithumans.server.services import agent_key_service, project_service
from awaithumans.server.services.access_log_service import Actor
from awaithumans.server.services.exceptions import ServiceError


def create_agent_key(
    project: str = typer.Argument(..., help="Project slug or id."),
    name: str = typer.Option(..., help="What this key is for, e.g. 'fraud-detector-prod'."),
) -> None:
    """Create an agent key. The raw key is printed once and never stored."""

    async def _run() -> str:
        async with with_session() as session:
            try:
                proj = await project_service.get_project(session, project)
                raw, _ = await agent_key_service.create_agent_key(
                    session, project=proj, name=name, actor=Actor(kind="cli")
                )
            except ServiceError as exc:
                typer.echo(f"Error: {exc.message}", err=True)
                raise typer.Exit(code=1) from exc
            return raw

    raw = asyncio.run(_run())
    typer.echo(f"Agent key for project '{project}' (shown once - store it now):")
    typer.echo(raw)
