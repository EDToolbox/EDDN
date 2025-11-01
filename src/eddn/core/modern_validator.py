"""
Modern async JSON schema validator for EDDN using Python 3.13+ features.
Replaces the old synchronous validator with async, type-safe implementation.
"""

from __future__ import annotations

import asyncio
from enum import IntEnum
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import orjson
from jsonschema import Draft7Validator, ValidationError, validators
from jsonschema.protocols import Validator as JSONSchemaValidator
import structlog

logger = structlog.get_logger(__name__)


class ValidationSeverity(IntEnum):
    """Severity levels for validation results."""
    
    OK = 0
    WARN = 1
    ERROR = 2
    FATAL = 3


class ValidationMessage:
    """Container for validation messages with structured data."""
    
    def __init__(
        self,
        severity: ValidationSeverity,
        message: str,
        path: Optional[str] = None,
        schema_path: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.severity = severity
        self.message = message
        self.path = path
        self.schema_path = schema_path
        self.details = details or {}
        self.timestamp = asyncio.get_event_loop().time()
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "severity": self.severity.name,
            "message": self.message,
            "path": self.path,
            "schema_path": self.schema_path,
            "details": self.details,
            "timestamp": self.timestamp,
        }
    
    def __str__(self) -> str:
        path_info = f" at {self.path}" if self.path else ""
        return f"[{self.severity.name}] {self.message}{path_info}"


class ValidationResults:
    """Container for validation results with async-safe operations."""
    
    def __init__(self) -> None:
        self.severity = ValidationSeverity.OK
        self.messages: List[ValidationMessage] = []
        self._lock = asyncio.Lock()
    
    async def add_message(
        self,
        severity: ValidationSeverity,
        message: str,
        path: Optional[str] = None,
        schema_path: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Add a validation message (thread-safe)."""
        async with self._lock:
            validation_message = ValidationMessage(
                severity=severity,
                message=message,
                path=path,
                schema_path=schema_path,
                details=details,
            )
            self.messages.append(validation_message)
            self.severity = max(severity, self.severity)
    
    async def add_exception(
        self,
        severity: ValidationSeverity,
        exception: Exception,
        path: Optional[str] = None,
    ) -> None:
        """Add an exception as a validation message."""
        if isinstance(exception, ValidationError):
            await self.add_message(
                severity=severity,
                message=exception.message,
                path=".".join(str(p) for p in exception.absolute_path),
                schema_path=".".join(str(p) for p in exception.schema_path),
                details={
                    "failed_value": exception.instance,
                    "schema": exception.schema,
                    "validator": exception.validator,
                },
            )
        else:
            await self.add_message(
                severity=severity,
                message=str(exception),
                path=path,
                details={"exception_type": type(exception).__name__},
            )
    
    @property
    def is_valid(self) -> bool:
        """Check if validation passed (no errors or fatal issues)."""
        return self.severity <= ValidationSeverity.WARN
    
    @property
    def has_errors(self) -> bool:
        """Check if there are any error-level or higher messages."""
        return self.severity >= ValidationSeverity.ERROR
    
    @property
    def error_count(self) -> int:
        """Count of error and fatal messages."""
        return sum(
            1 for msg in self.messages
            if msg.severity >= ValidationSeverity.ERROR
        )
    
    @property
    def warning_count(self) -> int:
        """Count of warning messages."""
        return sum(
            1 for msg in self.messages
            if msg.severity == ValidationSeverity.WARN
        )
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert results to dictionary for serialization."""
        return {
            "severity": self.severity.name,
            "is_valid": self.is_valid,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "messages": [msg.to_dict() for msg in self.messages],
        }


class SchemaCache:
    """Async-safe cache for compiled JSON schemas."""
    
    def __init__(self) -> None:
        self._schemas: Dict[str, JSONSchemaValidator] = {}
        self._lock = asyncio.Lock()
    
    async def get_schema(self, schema_ref: str) -> Optional[JSONSchemaValidator]:
        """Get a cached schema validator."""
        async with self._lock:
            return self._schemas.get(schema_ref)
    
    async def add_schema(
        self,
        schema_ref: str,
        schema_data: Dict[str, Any],
    ) -> JSONSchemaValidator:
        """Add a schema to the cache."""
        async with self._lock:
            if schema_ref in self._schemas:
                logger.warning(f"Schema {schema_ref} already exists, overwriting")
            
            # Create validator with format checking enabled
            validator_cls = validators.validator_for(schema_data)
            validator_cls.check_schema(schema_data)
            validator = validator_cls(schema_data)
            
            self._schemas[schema_ref] = validator
            logger.info(f"Added schema {schema_ref} to cache")
            
            return validator
    
    async def remove_schema(self, schema_ref: str) -> bool:
        """Remove a schema from the cache."""
        async with self._lock:
            if schema_ref in self._schemas:
                del self._schemas[schema_ref]
                logger.info(f"Removed schema {schema_ref} from cache")
                return True
            return False
    
    async def clear(self) -> None:
        """Clear all cached schemas."""
        async with self._lock:
            self._schemas.clear()
            logger.info("Cleared schema cache")
    
    @property
    def schema_count(self) -> int:
        """Get the number of cached schemas."""
        return len(self._schemas)


class ModernValidator:
    """
    Modern async JSON schema validator for EDDN.
    
    Features:
    - Async validation for better performance
    - Type hints throughout
    - Structured logging
    - Schema caching
    - Detailed validation results
    """
    
    def __init__(self) -> None:
        self.schema_cache = SchemaCache()
        self.logger = structlog.get_logger(__name__)
    
    async def add_schema_from_file(
        self,
        schema_ref: str,
        schema_path: Union[str, Path],
    ) -> None:
        """Load and add a schema from a file."""
        schema_path = Path(schema_path)
        
        if not schema_path.exists():
            raise FileNotFoundError(f"Schema file not found: {schema_path}")
        
        try:
            async with asyncio.to_thread(open, schema_path, "rb") as f:
                schema_content = await asyncio.to_thread(f.read)
                schema_data = orjson.loads(schema_content)
            
            await self.schema_cache.add_schema(schema_ref, schema_data)
            
        except orjson.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON in schema file {schema_path}: {e}")
        except Exception as e:
            raise RuntimeError(f"Failed to load schema from {schema_path}: {e}")
    
    async def add_schema_from_string(
        self,
        schema_ref: str,
        schema_content: str,
    ) -> None:
        """Add a schema from a JSON string."""
        try:
            schema_data = orjson.loads(schema_content)
            await self.schema_cache.add_schema(schema_ref, schema_data)
        except orjson.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON in schema content: {e}")
    
    async def add_schema_from_dict(
        self,
        schema_ref: str,
        schema_data: Dict[str, Any],
    ) -> None:
        """Add a schema from a dictionary."""
        await self.schema_cache.add_schema(schema_ref, schema_data)
    
    async def validate_json(
        self,
        json_data: Union[str, bytes, Dict[str, Any]],
    ) -> ValidationResults:
        """
        Validate JSON data against its schema.
        
        Args:
            json_data: JSON data as string, bytes, or dict
            
        Returns:
            ValidationResults containing validation outcome
        """
        results = ValidationResults()
        
        # Parse JSON if needed
        try:
            if isinstance(json_data, (str, bytes)):
                parsed_data = orjson.loads(json_data)
            else:
                parsed_data = json_data
        except orjson.JSONDecodeError as e:
            await results.add_message(
                ValidationSeverity.FATAL,
                f"Invalid JSON: {e}",
                details={"parse_error": str(e)},
            )
            return results
        
        # Check for schema reference
        if not isinstance(parsed_data, dict):
            await results.add_message(
                ValidationSeverity.FATAL,
                "JSON data must be an object (dictionary)",
            )
            return results
        
        schema_ref = parsed_data.get("$schemaRef")
        if not schema_ref:
            await results.add_message(
                ValidationSeverity.FATAL,
                "No $schemaRef found in JSON data",
            )
            return results
        
        # Get validator for schema
        validator = await self.schema_cache.get_schema(schema_ref)
        if not validator:
            await results.add_message(
                ValidationSeverity.FATAL,
                f"Unknown schema: {schema_ref}",
                details={"schema_ref": schema_ref},
            )
            return results
        
        # Perform validation
        try:
            # Run validation in thread pool to avoid blocking
            errors = await asyncio.to_thread(
                list,
                validator.iter_errors(parsed_data)
            )
            
            for error in errors:
                await results.add_exception(ValidationSeverity.ERROR, error)
                
        except Exception as e:
            await results.add_message(
                ValidationSeverity.FATAL,
                f"Validation failed with unexpected error: {e}",
                details={"exception_type": type(e).__name__},
            )
        
        # Log validation result
        if results.is_valid:
            self.logger.debug(
                "Validation successful",
                schema_ref=schema_ref,
                warnings=results.warning_count,
            )
        else:
            self.logger.warning(
                "Validation failed",
                schema_ref=schema_ref,
                errors=results.error_count,
                warnings=results.warning_count,
            )
        
        return results
    
    async def get_schema_list(self) -> List[str]:
        """Get list of all cached schema references."""
        async with self.schema_cache._lock:
            return list(self.schema_cache._schemas.keys())
    
    async def clear_schemas(self) -> None:
        """Clear all cached schemas."""
        await self.schema_cache.clear()


class EDDNValidationError(Exception):
    """Custom exception for EDDN validation errors."""
    
    def __init__(
        self,
        message: str,
        results: Optional[ValidationResults] = None,
    ) -> None:
        super().__init__(message)
        self.results = results


# Global validator instance for backward compatibility
_global_validator: Optional[ModernValidator] = None


async def get_validator() -> ModernValidator:
    """Get the global validator instance."""
    global _global_validator
    if _global_validator is None:
        _global_validator = ModernValidator()
    return _global_validator


async def validate_json_data(
    json_data: Union[str, bytes, Dict[str, Any]],
) -> ValidationResults:
    """Convenience function for validating JSON data."""
    validator = await get_validator()
    return await validator.validate_json(json_data)