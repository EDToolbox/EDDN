"""
Modern EDDN Gateway using FastAPI and async/await.
Replaces the old Bottle-based gateway with modern Python 3.13+ features.
"""

from __future__ import annotations

import asyncio
import hashlib
import zlib
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import orjson
import structlog
import zmq
import zmq.asyncio
from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import Counter, Histogram, generate_latest
from pydantic import BaseModel, ValidationError

from eddn.conf.modern_settings import EDDNSettings, get_settings
from eddn.core.modern_validator import ModernValidator, ValidationSeverity

# Configure structured logging
logger = structlog.get_logger(__name__)

# Prometheus metrics
REQUEST_COUNT = Counter(
    "eddn_gateway_requests_total",
    "Total number of requests",
    ["method", "endpoint", "status"]
)
REQUEST_DURATION = Histogram(
    "eddn_gateway_request_duration_seconds",
    "Request duration in seconds"
)
VALIDATION_COUNT = Counter(
    "eddn_gateway_validations_total",
    "Total number of validations",
    ["schema", "result"]
)
MESSAGE_SIZE = Histogram(
    "eddn_gateway_message_size_bytes",
    "Size of messages in bytes"
)


class UploadRequest(BaseModel):
    """Pydantic model for upload requests."""
    
    data: str
    
    class Config:
        extra = "forbid"


class StatsCollector:
    """Modern stats collector with async support."""
    
    def __init__(self) -> None:
        self._stats: Dict[str, int] = {}
        self._lock = asyncio.Lock()
    
    async def increment(self, key: str, value: int = 1) -> None:
        """Increment a stat counter."""
        async with self._lock:
            self._stats[key] = self._stats.get(key, 0) + value
    
    async def get_stats(self) -> Dict[str, int]:
        """Get current stats."""
        async with self._lock:
            return self._stats.copy()
    
    async def reset_stats(self) -> None:
        """Reset all stats."""
        async with self._lock:
            self._stats.clear()


class ModernGateway:
    """Modern EDDN Gateway with FastAPI and async ZeroMQ."""
    
    def __init__(self, settings: EDDNSettings) -> None:
        self.settings = settings
        self.validator = ModernValidator()
        self.stats = StatsCollector()
        self.zmq_context: Optional[zmq.asyncio.Context] = None
        self.zmq_socket: Optional[zmq.asyncio.Socket] = None
        self.app = self._create_app()
        
        # Configure logging
        self.logger = structlog.get_logger(__name__)
    
    def _create_app(self) -> FastAPI:
        """Create and configure the FastAPI application."""
        app = FastAPI(
            title="EDDN Gateway",
            description="Elite Dangerous Data Network Gateway API",
            version=self.settings.version.version_string,
            docs_url="/docs" if self.settings.debug else None,
            redoc_url="/redoc" if self.settings.debug else None,
        )
        
        # Add middleware
        if self.settings.security.enable_cors:
            app.add_middleware(
                CORSMiddleware,
                allow_origins=self.settings.security.cors_origins,
                allow_credentials=True,
                allow_methods=["GET", "POST"],
                allow_headers=["*"],
            )
        
        if self.settings.performance.enable_compression:
            app.add_middleware(
                GZipMiddleware,
                minimum_size=1000,
                compresslevel=self.settings.performance.compression_level,
            )
        
        # Add routes
        self._add_routes(app)
        
        # Add event handlers
        app.add_event_handler("startup", self._startup)
        app.add_event_handler("shutdown", self._shutdown)
        
        return app
    
    def _add_routes(self, app: FastAPI) -> None:
        """Add routes to the FastAPI application."""
        
        @app.get("/")
        async def root() -> Dict[str, Any]:
            """Root endpoint with API information."""
            return {
                "service": "EDDN Gateway",
                "version": self.settings.version.version_string,
                "status": "online",
                "endpoints": {
                    "upload": "/upload/",
                    "health": "/health/",
                    "metrics": "/metrics/",
                    "stats": "/stats/",
                }
            }
        
        @app.get("/health/")
        async def health_check() -> Dict[str, Any]:
            """Health check endpoint."""
            try:
                stats = await self.stats.get_stats()
                return {
                    "status": "healthy",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "stats": stats,
                    "zmq_connected": self.zmq_socket is not None,
                }
            except Exception as e:
                self.logger.error("Health check failed", error=str(e))
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Service unhealthy"
                )
        
        @app.get("/metrics/")
        async def metrics() -> Response:
            """Prometheus metrics endpoint."""
            return Response(
                content=generate_latest(),
                media_type="text/plain; version=0.0.4; charset=utf-8"
            )
        
        @app.get("/stats/")
        async def get_stats() -> Dict[str, Any]:
            """Get gateway statistics."""
            stats = await self.stats.get_stats()
            return {
                "stats": stats,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        
        @app.post("/upload/")
        async def upload_data(
            request: Request,
            upload_request: Optional[UploadRequest] = None
        ) -> PlainTextResponse:
            """
            Upload endpoint for EDDN data.
            Supports both JSON and form-encoded data.
            """
            with REQUEST_DURATION.time():
                try:
                    # Handle different content types
                    if upload_request:
                        # JSON request
                        message_data = upload_request.data
                    else:
                        # Form-encoded request (backward compatibility)
                        form_data = await request.form()
                        message_data = form_data.get("data")
                        
                        if not message_data:
                            raise HTTPException(
                                status_code=status.HTTP_400_BAD_REQUEST,
                                detail="No data provided"
                            )
                    
                    # Process the upload
                    result = await self._process_upload(message_data, request)
                    
                    REQUEST_COUNT.labels(
                        method=request.method,
                        endpoint="/upload/",
                        status="success"
                    ).inc()
                    
                    return PlainTextResponse(content=result)
                    
                except HTTPException:
                    REQUEST_COUNT.labels(
                        method=request.method,
                        endpoint="/upload/",
                        status="error"
                    ).inc()
                    raise
                except Exception as e:
                    self.logger.error("Upload failed", error=str(e))
                    REQUEST_COUNT.labels(
                        method=request.method,
                        endpoint="/upload/",
                        status="error"
                    ).inc()
                    raise HTTPException(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        detail="Internal server error"
                    )
    
    async def _process_upload(self, message_data: str, request: Request) -> str:
        """Process an upload request."""
        await self.stats.increment("uploads_received")
        
        # Get client information
        client_ip = self._get_client_ip(request)
        user_agent = request.headers.get("user-agent", "unknown")
        
        self.logger.info(
            "Processing upload",
            client_ip=client_ip,
            user_agent=user_agent,
            data_size=len(message_data)
        )
        
        # Record message size
        MESSAGE_SIZE.observe(len(message_data))
        
        try:
            # Decompress if needed
            try:
                decompressed_data = zlib.decompress(message_data.encode('utf-8'))
                message_data = decompressed_data.decode('utf-8')
            except zlib.error:
                # Data is not compressed, use as-is
                pass
        except Exception as e:
            await self.stats.increment("decompression_errors")
            self.logger.warning("Decompression failed", error=str(e))
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Decompression failed: {e}"
            )
        
        # Validate JSON
        try:
            json_data = orjson.loads(message_data)
        except orjson.JSONDecodeError as e:
            await self.stats.increment("json_parse_errors")
            self.logger.warning("JSON parse failed", error=str(e))
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid JSON: {e}"
            )
        
        # Validate against schema
        validation_results = await self.validator.validate_json(json_data)
        
        schema_ref = json_data.get("$schemaRef", "unknown")
        
        if validation_results.is_valid:
            VALIDATION_COUNT.labels(schema=schema_ref, result="valid").inc()
            await self.stats.increment("validations_passed")
            
            # Publish to ZeroMQ
            await self._publish_message(message_data, schema_ref)
            
            self.logger.info(
                "Message validated and published",
                schema_ref=schema_ref,
                client_ip=client_ip,
                warnings=validation_results.warning_count
            )
            
            return "OK"
        else:
            VALIDATION_COUNT.labels(schema=schema_ref, result="invalid").inc()
            await self.stats.increment("validations_failed")
            
            error_details = []
            for msg in validation_results.messages:
                if msg.severity >= ValidationSeverity.ERROR:
                    error_details.append(str(msg))
            
            self.logger.warning(
                "Validation failed",
                schema_ref=schema_ref,
                client_ip=client_ip,
                errors=validation_results.error_count,
                error_details=error_details[:5]  # Limit log spam
            )
            
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Validation failed: {'; '.join(error_details[:3])}"
            )
    
    async def _publish_message(self, message_data: str, schema_ref: str) -> None:
        """Publish message to ZeroMQ."""
        if not self.zmq_socket:
            await self.stats.increment("publish_errors")
            raise RuntimeError("ZeroMQ socket not available")
        
        try:
            # Create message with timestamp
            timestamp = datetime.now(timezone.utc).isoformat()
            
            # Send multipart message: [schema_ref, timestamp, data]
            await self.zmq_socket.send_multipart([
                schema_ref.encode('utf-8'),
                timestamp.encode('utf-8'),
                message_data.encode('utf-8')
            ])
            
            await self.stats.increment("messages_published")
            
        except Exception as e:
            await self.stats.increment("publish_errors")
            self.logger.error("Failed to publish message", error=str(e))
            raise
    
    def _get_client_ip(self, request: Request) -> str:
        """Get client IP address from request."""
        # Check for forwarded headers
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            return forwarded_for.split(",")[0].strip()
        
        real_ip = request.headers.get("x-real-ip")
        if real_ip:
            return real_ip
        
        # Fall back to direct connection
        return request.client.host if request.client else "unknown"
    
    async def _startup(self) -> None:
        """Application startup handler."""
        self.logger.info("Starting EDDN Gateway")
        
        # Initialize ZeroMQ
        await self._init_zmq()
        
        # Load schemas
        await self._load_schemas()
        
        self.logger.info("EDDN Gateway started successfully")
    
    async def _shutdown(self) -> None:
        """Application shutdown handler."""
        self.logger.info("Shutting down EDDN Gateway")
        
        # Close ZeroMQ
        if self.zmq_socket:
            self.zmq_socket.close()
        if self.zmq_context:
            self.zmq_context.term()
        
        self.logger.info("EDDN Gateway shutdown complete")
    
    async def _init_zmq(self) -> None:
        """Initialize ZeroMQ context and socket."""
        try:
            self.zmq_context = zmq.asyncio.Context()
            self.zmq_socket = self.zmq_context.socket(zmq.PUB)
            
            # Configure socket options
            self.zmq_socket.setsockopt(zmq.SNDHWM, 1000)
            self.zmq_socket.setsockopt(zmq.LINGER, 0)
            
            # Bind to configured addresses
            for binding in self.settings.gateway.sender_bindings:
                self.zmq_socket.bind(binding)
                self.logger.info("ZeroMQ bound to", binding=binding)
                
        except Exception as e:
            self.logger.error("Failed to initialize ZeroMQ", error=str(e))
            raise
    
    async def _load_schemas(self) -> None:
        """Load JSON schemas for validation."""
        schema_paths = self.settings.get_schema_paths()
        
        for schema_ref, schema_path in schema_paths.items():
            try:
                await self.validator.add_schema_from_file(schema_ref, schema_path)
                self.logger.info("Loaded schema", schema_ref=schema_ref, path=str(schema_path))
            except Exception as e:
                self.logger.error(
                    "Failed to load schema",
                    schema_ref=schema_ref,
                    path=str(schema_path),
                    error=str(e)
                )
                raise


def create_app(settings: Optional[EDDNSettings] = None) -> FastAPI:
    """Factory function to create the FastAPI application."""
    if settings is None:
        settings = get_settings()
    
    gateway = ModernGateway(settings)
    return gateway.app


async def main() -> None:
    """Main entry point for running the gateway."""
    import uvicorn
    from eddn.conf.modern_settings import load_config
    
    # Load configuration
    settings = load_config()
    
    # Create application
    app = create_app(settings)
    
    # Configure uvicorn
    config = uvicorn.Config(
        app,
        host=settings.gateway.http_bind_address,
        port=settings.gateway.http_port,
        log_config=None,  # Use our structured logging
        access_log=False,  # We handle logging ourselves
        server_header=False,
        date_header=False,
    )
    
    server = uvicorn.Server(config)
    await server.serve()


if __name__ == "__main__":
    asyncio.run(main())