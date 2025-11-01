#!/usr/bin/env python3
"""
Modern setup script for EDDN Python 3.13+ using pathlib and type hints.
Replaces the old setup.py with modern Python features.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

console = Console()


def create_directory_with_permissions(path: Path, mode: int = 0o755) -> None:
    """Create directory with specific permissions."""
    path.mkdir(parents=True, exist_ok=True, mode=mode)
    console.print(f"✓ Created directory: {path}")


def copy_files_with_permissions(
    source: Path, 
    destination: Path, 
    file_mode: int = 0o644,
    dir_mode: int = 0o755
) -> None:
    """Copy files and set permissions."""
    if source.is_file():
        shutil.copy2(source, destination)
        destination.chmod(file_mode)
        console.print(f"✓ Copied file: {source} → {destination}")
    elif source.is_dir():
        shutil.copytree(source, destination, dirs_exist_ok=True)
        # Set permissions recursively
        for root, dirs, files in os.walk(destination):
            root_path = Path(root)
            root_path.chmod(dir_mode)
            for file in files:
                (root_path / file).chmod(file_mode)
        console.print(f"✓ Copied directory: {source} → {destination}")


@click.group()
def cli() -> None:
    """Modern EDDN setup and management tool."""
    pass


@cli.command()
@click.option(
    "--share-dir",
    default="/usr/share/eddn",
    help="Directory for shared EDDN files",
    type=click.Path(path_type=Path)
)
@click.option(
    "--config-dir", 
    default="/etc/eddn",
    help="Directory for configuration files",
    type=click.Path(path_type=Path)
)
@click.option(
    "--log-dir",
    default="/var/log/eddn", 
    help="Directory for log files",
    type=click.Path(path_type=Path)
)
def install(
    share_dir: Path,
    config_dir: Path, 
    log_dir: Path
) -> None:
    """Install EDDN files and directories."""
    console.print("[bold blue]Installing EDDN Modern Python 3.13+ Version[/bold blue]")
    
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        
        # Create directories
        task = progress.add_task("Creating directories...", total=None)
        
        create_directory_with_permissions(share_dir)
        create_directory_with_permissions(config_dir)
        create_directory_with_permissions(log_dir)
        
        # Install monitor files
        progress.update(task, description="Installing monitor files...")
        monitor_dir = share_dir / "monitor"
        create_directory_with_permissions(monitor_dir)
        
        contrib_monitor = Path("contrib/monitor")
        if contrib_monitor.exists():
            copy_files_with_permissions(contrib_monitor, monitor_dir)
        
        # Install schema files
        progress.update(task, description="Installing schema files...")
        schema_dir = share_dir / "schemas" 
        create_directory_with_permissions(schema_dir)
        
        schemas_path = Path("schemas")
        if schemas_path.exists():
            copy_files_with_permissions(schemas_path, schema_dir)
        
        # Install configuration
        progress.update(task, description="Installing configuration...")
        config_example = Path("docs/config-EXAMPLE.json")
        config_file = config_dir / "config.json"
        
        if not config_file.exists() and config_example.exists():
            copy_files_with_permissions(config_example, config_file)
            console.print(f"[yellow]Please review and edit {config_file}[/yellow]")
        
        # Install environment file
        env_example = Path(".env.example")
        env_file = config_dir / ".env"
        
        if not env_file.exists() and env_example.exists():
            copy_files_with_permissions(env_example, env_file)
            console.print(f"[yellow]Please review and edit {env_file}[/yellow]")
        
        progress.remove_task(task)
    
    console.print("[bold green]✓ Installation completed successfully![/bold green]")
    console.print("\n[bold]Next steps:[/bold]")
    console.print("1. Review and edit configuration files")
    console.print("2. Install Python dependencies: pip install -r requirements-python313.txt")
    console.print("3. Run services: python -m eddn.modern_gateway")


@cli.command()
@click.option(
    "--service",
    type=click.Choice(["gateway", "relay", "monitor", "all"]),
    default="all",
    help="Service to start"
)
@click.option(
    "--config",
    type=click.Path(exists=True, path_type=Path),
    help="Configuration file path"
)
def start(service: str, config: Optional[Path]) -> None:
    """Start EDDN services."""
    console.print(f"[bold blue]Starting EDDN {service}...[/bold blue]")
    
    if config:
        os.environ["EDDN_CONFIG_FILE"] = str(config)
    
    if service == "gateway" or service == "all":
        console.print("Starting Gateway...")
        # Import here to avoid circular imports
        import asyncio
        from eddn.modern_gateway import main as gateway_main
        asyncio.run(gateway_main())
    
    if service == "relay" or service == "all":
        console.print("Starting Relay...")
        import asyncio
        from eddn.modern_relay import main as relay_main
        asyncio.run(relay_main())


@cli.command()
def validate_config() -> None:
    """Validate EDDN configuration."""
    console.print("[bold blue]Validating EDDN configuration...[/bold blue]")
    
    try:
        from eddn.conf.modern_settings import load_config
        
        settings = load_config()
        console.print("[bold green]✓ Configuration is valid![/bold green]")
        
        # Print configuration summary
        console.print(f"Environment: {settings.environment}")
        console.print(f"Debug mode: {settings.debug}")
        console.print(f"Gateway port: {settings.gateway.http_port}")
        console.print(f"Relay port: {settings.relay.http_port}")
        
    except Exception as e:
        console.print(f"[bold red]✗ Configuration error: {e}[/bold red]")
        sys.exit(1)


@cli.command()
def check_dependencies() -> None:
    """Check Python dependencies."""
    console.print("[bold blue]Checking Python dependencies...[/bold blue]")
    
    try:
        import fastapi
        import uvicorn
        import pydantic
        import orjson
        import structlog
        import zmq
        
        console.print("[bold green]✓ All core dependencies are available![/bold green]")
        console.print(f"FastAPI: {fastapi.__version__}")
        console.print(f"Uvicorn: {uvicorn.__version__}")
        console.print(f"Pydantic: {pydantic.__version__}")
        
    except ImportError as e:
        console.print(f"[bold red]✗ Missing dependency: {e}[/bold red]")
        console.print("Please run: pip install -r requirements-python313.txt")
        sys.exit(1)


@cli.command()
def run_tests() -> None:
    """Run the test suite."""
    console.print("[bold blue]Running EDDN test suite...[/bold blue]")
    
    import subprocess
    
    result = subprocess.run([
        sys.executable, "-m", "pytest",
        "tests/",
        "--cov=src/eddn",
        "--cov-report=term-missing",
        "--cov-report=html",
        "-v"
    ])
    
    if result.returncode == 0:
        console.print("[bold green]✓ All tests passed![/bold green]")
    else:
        console.print("[bold red]✗ Some tests failed![/bold red]")
        sys.exit(result.returncode)


if __name__ == "__main__":
    cli()