"""`cas` command line entry point."""

import typer

app = typer.Typer(
    help="cli-agentic-society: experiments on organizations of agents.",
    no_args_is_help=True,
)


@app.callback()
def main() -> None:
    """CAS command group."""


if __name__ == "__main__":
    app()
