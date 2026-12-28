"""`cas` command line entry point."""
from pathlib import Path
from typing import Annotated

import typer

from cli_agentic_society.registry.compile import CompileCollisionError, compile_skills
from cli_agentic_society.registry.skills import SkillLoadError, SkillRegistry

app = typer.Typer(
    help="cli-agentic-society: experiments on organizations of agents.",
    no_args_is_help=True,
)
skills_app = typer.Typer(help="Skill commands.", no_args_is_help=True)
app.add_typer(skills_app, name="skills")


@app.callback()
def main() -> None:
    """CAS command group."""


@skills_app.command("sync")
def skills_sync(
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="List planned changes, write nothing.")
    ] = False,
    skills_dir: Annotated[Path, typer.Option("--skills-dir")] = Path("skills"),
    run_dir: Annotated[Path, typer.Option("--run-dir")] = Path("runs/local/local"),
    experiment_id: Annotated[str, typer.Option("--experiment")] = "local",
) -> None:
    """Compile Skills into the run directory (never a global location)."""
    try:
        registry = SkillRegistry(skills_dir).load()
        planned = compile_skills(registry, experiment_id, run_dir, dry_run=dry_run)
    except (SkillLoadError, CompileCollisionError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    for item in planned:
        typer.echo(f"{item.action}\t{item.path}")
    if dry_run:
        typer.echo("dry-run: nothing written")


if __name__ == "__main__":
    app()
