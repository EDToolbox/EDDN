"""
Modern configuration management for EDDN using Pydantic and environment variables.
Replaces the old Settings.py with type-safe, validated configuration.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, validator
from pydantic_settings import BaseSettings
import orjson


class EDDNVersion(BaseModel):
    """Version information for EDDN."""
    
    major: int = 3
    minor: int = 0
    patch: int = 0
    
    @property
    def version_string(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


class TLSConfig(BaseModel):
    """TLS/SSL configuration."""
    
    cert_file: Path = Field(
        default=Path("/etc/letsencrypt/live/eddn.edcd.io/fullchain.pem"),
        description="Path to TLS certificate file"
    )
    key_file: Path = Field(
        default=Path("/etc/letsencrypt/live/eddn.edcd.io/privkey.pem"),
        description="Path to TLS private key file"
    )
    
    @validator("cert_file", "key_file")
    def validate_file_exists(cls, v: Path) -> Path:
        """Validate that TLS files exist if specified."""
        if v.exists() and not v.is_file():
            raise ValueError(f"TLS file must be a regular file: {v}")
        return v


class RelayConfig(BaseModel):
    """Configuration for EDDN Relay service."""
    
    http_bind_address: str = Field(default="0.0.0.0", description="HTTP bind address")
    http_port: int = Field(default=9090, ge=1, le=65535, description="HTTP port")
    
    receiver_bindings: List[str] = Field(
        default=["tcp://127.0.0.1:8500"],
        description="ZeroMQ receiver bindings"
    )
    sender_bindings: List[str] = Field(
        default=["tcp://*:9500"],
        description="ZeroMQ sender bindings"
    )
    
    duplicate_max_minutes: Optional[int] = Field(
        default=15,
        ge=0,
        description="Maximum minutes for duplicate detection (0 to disable)"
    )
    
    receive_only_gateway_extra_json: bool = Field(
        default=True,
        description="Only receive gateway extra JSON messages"
    )
    
    extra_json_schemas: Dict[str, str] = Field(
        default_factory=dict,
        description="Additional JSON schemas for relay"
    )


class GatewayConfig(BaseModel):
    """Configuration for EDDN Gateway service."""
    
    http_bind_address: str = Field(default="127.0.0.1", description="HTTP bind address")
    http_port: int = Field(default=8081, ge=1, le=65535, description="HTTP port")
    
    sender_bindings: List[str] = Field(
        default=["tcp://127.0.0.1:8500"],
        description="ZeroMQ sender bindings"
    )
    
    json_schemas: Dict[str, str] = Field(
        default_factory=lambda: {
            "https://eddn.edcd.io/schemas/commodity/3": "schemas/commodity-v3.0.json",
            "https://eddn.edcd.io/schemas/commodity/3/test": "schemas/commodity-v3.0.json",
            "https://eddn.edcd.io/schemas/shipyard/2": "schemas/shipyard-v2.0.json",
            "https://eddn.edcd.io/schemas/shipyard/2/test": "schemas/shipyard-v2.0.json",
            "https://eddn.edcd.io/schemas/outfitting/2": "schemas/outfitting-v2.0.json",
            "https://eddn.edcd.io/schemas/outfitting/2/test": "schemas/outfitting-v2.0.json",
            "https://eddn.edcd.io/schemas/journal/1": "schemas/journal-v1.0.json",
            "https://eddn.edcd.io/schemas/journal/1/test": "schemas/journal-v1.0.json",
        },
        description="JSON schema mappings"
    )


class MonitorConfig(BaseModel):
    """Configuration for EDDN Monitor service."""
    
    http_bind_address: str = Field(default="127.0.0.1", description="HTTP bind address")
    http_port: int = Field(default=9092, ge=1, le=65535, description="HTTP port")
    
    receiver_bindings: List[str] = Field(
        default=["tcp://127.0.0.1:9500"],
        description="ZeroMQ receiver bindings"
    )
    
    db_path: Path = Field(
        default=Path("./eddn_monitor.db"),
        description="Path to SQLite database"
    )
    
    stats_log_interval: int = Field(
        default=60,
        ge=1,
        description="Statistics logging interval in seconds"
    )


class DatabaseConfig(BaseModel):
    """Database configuration."""
    
    host: str = Field(default="localhost", description="Database host")
    port: int = Field(default=3306, ge=1, le=65535, description="Database port")
    user: str = Field(default="eddn", description="Database user")
    password: str = Field(default="", description="Database password")
    database: str = Field(default="eddn", description="Database name")
    
    # Connection pool settings
    pool_size: int = Field(default=10, ge=1, description="Connection pool size")
    max_overflow: int = Field(default=20, ge=0, description="Max overflow connections")
    pool_timeout: int = Field(default=30, ge=1, description="Pool timeout in seconds")


class LoggingConfig(BaseModel):
    """Logging configuration."""
    
    level: str = Field(default="INFO", description="Log level")
    format: str = Field(
        default="%(timestamp)s [%(level)s] %(logger)s: %(message)s",
        description="Log format"
    )
    structured: bool = Field(default=True, description="Use structured logging")
    
    # File logging
    log_file: Optional[Path] = Field(default=None, description="Log file path")
    max_file_size: int = Field(default=10_000_000, description="Max log file size in bytes")
    backup_count: int = Field(default=5, description="Number of backup log files")


class SecurityConfig(BaseModel):
    """Security configuration."""
    
    enable_rate_limiting: bool = Field(default=True, description="Enable rate limiting")
    rate_limit_requests: int = Field(default=100, description="Requests per minute")
    
    enable_cors: bool = Field(default=True, description="Enable CORS")
    cors_origins: List[str] = Field(
        default=["*"],
        description="Allowed CORS origins"
    )
    
    secret_key: str = Field(
        default="your-secret-key-change-this",
        description="Secret key for cryptographic operations"
    )


class PerformanceConfig(BaseModel):
    """Performance and optimization settings."""
    
    enable_compression: bool = Field(default=True, description="Enable response compression")
    compression_level: int = Field(default=6, ge=1, le=9, description="Compression level")
    
    max_request_size: int = Field(
        default=10_000_000,  # 10MB
        description="Maximum request size in bytes"
    )
    
    worker_processes: int = Field(default=1, ge=1, description="Number of worker processes")
    worker_connections: int = Field(default=1000, ge=1, description="Connections per worker")


class EDDNSettings(BaseSettings):
    """
    Main EDDN configuration using Pydantic BaseSettings.
    Automatically loads from environment variables with EDDN_ prefix.
    """
    
    model_config = {
        "env_prefix": "EDDN_",
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
        "extra": "ignore",
    }
    
    # Core settings
    version: EDDNVersion = Field(default_factory=EDDNVersion)
    environment: str = Field(default="production", description="Environment (dev/staging/production)")
    debug: bool = Field(default=False, description="Enable debug mode")
    
    # Service configurations
    tls: TLSConfig = Field(default_factory=TLSConfig)
    relay: RelayConfig = Field(default_factory=RelayConfig)
    gateway: GatewayConfig = Field(default_factory=GatewayConfig)
    monitor: MonitorConfig = Field(default_factory=MonitorConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    performance: PerformanceConfig = Field(default_factory=PerformanceConfig)
    
    @classmethod
    def load_from_file(cls, config_path: Path | str) -> "EDDNSettings":
        """Load configuration from a JSON file."""
        config_path = Path(config_path)
        
        if not config_path.exists():
            raise FileNotFoundError(f"Configuration file not found: {config_path}")
        
        with open(config_path, "rb") as f:
            config_data = orjson.loads(f.read())
        
        return cls(**config_data)
    
    def save_to_file(self, config_path: Path | str) -> None:
        """Save configuration to a JSON file."""
        config_path = Path(config_path)
        config_path.parent.mkdir(parents=True, exist_ok=True)
        
        config_data = self.model_dump(exclude_unset=True)
        
        with open(config_path, "wb") as f:
            f.write(orjson.dumps(config_data, option=orjson.OPT_INDENT_2))
    
    def get_schema_paths(self) -> Dict[str, Path]:
        """Get resolved paths for all schema files."""
        schema_paths = {}
        base_path = Path(__file__).parent.parent.parent  # Adjust based on file location
        
        for schema_ref, schema_file in self.gateway.json_schemas.items():
            schema_path = base_path / schema_file
            if schema_path.exists():
                schema_paths[schema_ref] = schema_path
        
        return schema_paths


# Global settings instance
settings = EDDNSettings()


def get_settings() -> EDDNSettings:
    """Get the global settings instance."""
    return settings


def load_config(config_file: Optional[Path | str] = None) -> EDDNSettings:
    """
    Load configuration from file or environment.
    
    Args:
        config_file: Optional path to configuration file
        
    Returns:
        Configured EDDNSettings instance
    """
    global settings
    
    if config_file:
        settings = EDDNSettings.load_from_file(config_file)
    else:
        settings = EDDNSettings()
    
    return settings