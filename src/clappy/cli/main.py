"""Typer CLI entry point.

Milestone 1 provides ``clappy version``; ``load``/``ls``/``show``/``call``/
``auth``/``export`` land in milestone 2 on top of ``clappy.core``.
"""

from __future__ import annotations

import typer

from clappy import __version__

app = typer.Typer(
    name="clappy",
    help="A terminal client for any OpenAPI 3.x (Swagger-compatible) API.",
    no_args_is_help=True,
    add_completion=True,
)


@app.callback()
def _root() -> None:
    """Keep clappy a multi-command app so subcommands are always required."""


@app.command()
def version() -> None:
    """Print the clappy version."""
    typer.echo(f"clappy {__version__}")


def command_names() -> set[str]:
    """Names of the registered CLI subcommands.

    Used by the entry-point router to tell ``clappy <subcommand>`` apart from
    ``clappy <spec>``. Derived from the Typer app so new commands are picked up
    automatically.
    """
    from typer.main import get_command

    click_command = get_command(app)
    return set(getattr(click_command, "commands", {}).keys())


if __name__ == "__main__":
    app()
