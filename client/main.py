"""
A2A Chat Client — Ponto de entrada do chat CLI.
"""
from __future__ import annotations

import asyncio
import os
import sys

from dotenv import load_dotenv
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Prompt
from rich.rule import Rule
from rich.text import Text

from .orchestrator import Orchestrator

load_dotenv()

console = Console()

BANNER = """
╔═══════════════════════════════════════════════════╗
║           Pure A2A — Chat com Agentes             ║
║  Digite 'sair' ou 'exit' para encerrar            ║
║  Digite 'reset' para limpar o histórico           ║
╚═══════════════════════════════════════════════════╝
"""

COMMANDS = {"sair", "exit", "quit", "q"}


async def run_chat() -> None:
    server_url = os.getenv("A2A_SERVER_URL", "http://localhost:8000")
    orchestrator = Orchestrator(server_url=server_url)

    console.print(BANNER, style="bold cyan")
    console.print(
        f"[dim]Conectado ao servidor A2A: [bold]{server_url}[/bold][/dim]\n"
    )

    while True:
        try:
            user_input = Prompt.ask("[bold green]Você[/bold green]")
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]Encerrando...[/dim]")
            break

        if not user_input.strip():
            continue

        if user_input.lower() in COMMANDS:
            console.print("[dim]Até logo![/dim]")
            break

        if user_input.lower() == "reset":
            orchestrator.reset_conversation()
            console.print("[dim]Histórico limpo.[/dim]\n")
            continue

        console.print()
        console.print(Rule("[dim]Processando...[/dim]", style="dim"))

        try:
            full_response = ""
            async for chunk in orchestrator.chat(user_input):
                full_response += chunk

            console.print(Rule("[bold blue]Assistente[/bold blue]", style="blue"))
            console.print(Markdown(full_response))
            console.print()

        except Exception as exc:
            console.print(
                Panel(
                    f"[red]Erro: {exc}[/red]",
                    title="[red]Erro[/red]",
                    border_style="red",
                )
            )
            console.print()


def main() -> None:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(run_chat())


if __name__ == "__main__":
    main()
