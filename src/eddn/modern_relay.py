"""
Modern EDDN Relay using FastAPI and async ZeroMQ.
Replaces the old synchronous relay with modern Python 3.13+ features.
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Set

import orjson
import structlog
import zmq
import zmq.asyncio
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from prometheus_client import Counter, Histogram, generate_latest

from eddn.conf.modern_settings import EDDNSettings, get_settings

# Configure structured logging
logger = structlog.get_logger(__name__)

# Prometheus metrics
RELAY_MESSAGES = Counter(
    "eddn_relay_messages_total",
    "Total number of relayed messages",
    ["schema", "action"]
)
RELAY_DUPLICATES = Counter(
    "eddn_relay_duplicates_total",
    "Total number of duplicate messages filtered"
)
RELAY_ERRORS = Counter(
    "eddn_relay_errors_total",
    "Total number of relay errors",
    ["error_type"]
)
MESSAGE_PROCESSING_TIME = Histogram(
    "eddn_relay_processing_seconds",
    "Message processing time in seconds"
)


class DuplicateFilter:
    """Async duplicate message filter with time-based expiration."""
    
    def __init__(self, max_age_minutes: int = 15) -> None:
        self.max_age = timedelta(minutes=max_age_minutes)
        self._seen_messages: Dict[str, datetime] = {}
        self._lock = asyncio.Lock()
    
    async def is_duplicate(self, message_data: str, uploader: str) -> bool:
        """Check if a message is a duplicate."""
        if self.max_age.total_seconds() <= 0:
            return False  # Duplicate filtering disabled
        
        # Create hash for message + uploader
        message_hash = hashlib.sha256(
            f"{message_data}-{uploader}".encode('utf-8')
        ).hexdigest()
        
        current_time = datetime.now(timezone.utc)
        
        async with self._lock:
            # Clean expired entries
            await self._cleanup_expired(current_time)
            
            # Check if message is duplicate
            if message_hash in self._seen_messages:
                return True
            
            # Record message
            self._seen_messages[message_hash] = current_time
            return False
    
    async def _cleanup_expired(self, current_time: datetime) -> None:
        """Remove expired message hashes."""
        cutoff_time = current_time - self.max_age
        expired_keys = [
            key for key, timestamp in self._seen_messages.items()
            if timestamp < cutoff_time
        ]
        
        for key in expired_keys:
            del self._seen_messages[key]
        
        if expired_keys:
            logger.debug(f"Cleaned up {len(expired_keys)} expired message hashes")
    
    async def get_stats(self) -> Dict[str, Any]:
        """Get filter statistics."""
        async with self._lock:
            return {
                "cached_messages": len(self._seen_messages),
                "max_age_minutes": self.max_age.total_seconds() / 60,
            }


class MessageSubscriber:
    """Async ZeroMQ message subscriber."""
    
    def __init__(
        self,
        context: zmq.asyncio.Context,
        bindings: list[str],
        subscriptions: Optional[Set[str]] = None
    ) -> None:
        self.context = context
        self.bindings = bindings
        self.subscriptions = subscriptions or set()
        self.socket: Optional[zmq.asyncio.Socket] = None
        self.logger = structlog.get_logger(__name__)
    
    async def start(self) -> None:
        """Start the subscriber."""
        self.socket = self.context.socket(zmq.SUB)
        
        # Configure socket
        self.socket.setsockopt(zmq.RCVHWM, 1000)
        self.socket.setsockopt(zmq.LINGER, 0)
        
        # Connect to publishers
        for binding in self.bindings:
            self.socket.connect(binding)
            self.logger.info("Connected to publisher", binding=binding)
        
        # Set subscriptions
        if self.subscriptions:
            for subscription in self.subscriptions:
                self.socket.setsockopt(zmq.SUBSCRIBE, subscription.encode('utf-8'))
                self.logger.info("Subscribed to", topic=subscription)
        else:
            # Subscribe to all messages
            self.socket.setsockopt(zmq.SUBSCRIBE, b"")
            self.logger.info("Subscribed to all messages")
    
    async def stop(self) -> None:
        """Stop the subscriber."""
        if self.socket:
            self.socket.close()
            self.socket = None
    
    async def receive_message(self) -> Optional[tuple[str, str, str]]:
        """Receive a message from the subscriber."""
        if not self.socket:
            return None
        
        try:
            # Receive multipart message: [schema_ref, timestamp, data]
            parts = await self.socket.recv_multipart(zmq.NOBLOCK)
            
            if len(parts) >= 3:
                schema_ref = parts[0].decode('utf-8')
                timestamp = parts[1].decode('utf-8')
                data = parts[2].decode('utf-8')
                return (schema_ref, timestamp, data)
            else:
                self.logger.warning("Received incomplete message", parts=len(parts))
                return None
                
        except zmq.Again:
            # No message available
            return None
        except Exception as e:
            self.logger.error("Error receiving message", error=str(e))
            return None


class MessagePublisher:
    """Async ZeroMQ message publisher."""
    
    def __init__(self, context: zmq.asyncio.Context, bindings: list[str]) -> None:
        self.context = context
        self.bindings = bindings
        self.socket: Optional[zmq.asyncio.Socket] = None
        self.logger = structlog.get_logger(__name__)
    
    async def start(self) -> None:
        """Start the publisher."""
        self.socket = self.context.socket(zmq.PUB)
        
        # Configure socket
        self.socket.setsockopt(zmq.SNDHWM, 1000)
        self.socket.setsockopt(zmq.LINGER, 0)
        
        # Bind to addresses
        for binding in self.bindings:
            self.socket.bind(binding)
            self.logger.info("Publisher bound to", binding=binding)
    
    async def stop(self) -> None:
        """Stop the publisher."""
        if self.socket:
            self.socket.close()
            self.socket = None
    
    async def send_message(self, schema_ref: str, timestamp: str, data: str) -> None:
        """Send a message to subscribers."""
        if not self.socket:
            raise RuntimeError("Publisher not started")
        
        try:
            await self.socket.send_multipart([
                schema_ref.encode('utf-8'),
                timestamp.encode('utf-8'),
                data.encode('utf-8')
            ])
        except Exception as e:
            self.logger.error("Error sending message", error=str(e))
            raise


class ModernRelay:
    """Modern EDDN Relay with FastAPI and async ZeroMQ."""
    
    def __init__(self, settings: EDDNSettings) -> None:
        self.settings = settings
        self.duplicate_filter = DuplicateFilter(
            settings.relay.duplicate_max_minutes or 0
        )
        self.zmq_context: Optional[zmq.asyncio.Context] = None
        self.subscriber: Optional[MessageSubscriber] = None
        self.publisher: Optional[MessagePublisher] = None
        self.relay_task: Optional[asyncio.Task] = None
        self.app = self._create_app()
        
        # Statistics
        self._stats = {
            "messages_received": 0,
            "messages_relayed": 0,
            "duplicates_filtered": 0,
            "errors": 0,
            "start_time": datetime.now(timezone.utc),
        }
        self._stats_lock = asyncio.Lock()
        
        self.logger = structlog.get_logger(__name__)
    
    def _create_app(self) -> FastAPI:
        """Create and configure the FastAPI application."""
        app = FastAPI(
            title="EDDN Relay",
            description="Elite Dangerous Data Network Relay Service",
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
                allow_methods=["GET"],
                allow_headers=["*"],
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
            """Root endpoint with service information."""
            return {
                "service": "EDDN Relay",
                "version": self.settings.version.version_string,
                "status": "online",
                "endpoints": {
                    "health": "/health/",
                    "metrics": "/metrics/",
                    "stats": "/stats/",
                    "stream": "/stream/",
                }
            }
        
        @app.get("/health/")
        async def health_check() -> Dict[str, Any]:
            """Health check endpoint."""
            async with self._stats_lock:
                stats = self._stats.copy()
            
            return {
                "status": "healthy",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "relay_active": self.relay_task is not None and not self.relay_task.done(),
                "stats": stats,
                "duplicate_filter": await self.duplicate_filter.get_stats(),
            }
        
        @app.get("/metrics/")
        async def metrics() -> Response:
            """Prometheus metrics endpoint."""
            return Response(
                content=generate_latest(),
                media_type="text/plain; version=0.0.4; charset=utf-8"
            )
        
        @app.get("/stats/")
        async def get_stats() -> Dict[str, Any]:
            """Get relay statistics."""
            async with self._stats_lock:
                stats = self._stats.copy()
            
            # Calculate uptime
            uptime = datetime.now(timezone.utc) - stats["start_time"]
            stats["uptime_seconds"] = uptime.total_seconds()
            stats["start_time"] = stats["start_time"].isoformat()
            
            return {
                "stats": stats,
                "duplicate_filter": await self.duplicate_filter.get_stats(),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        
        @app.get("/stream/")
        async def stream_messages() -> StreamingResponse:
            """Stream messages in real-time (Server-Sent Events)."""
            async def message_generator():
                """Generate SSE messages."""
                yield "data: {\"event\": \"connected\", \"timestamp\": \"" + \
                      datetime.now(timezone.utc).isoformat() + "\"}\n\n"
                
                # This is a simplified implementation
                # In a full implementation, you'd want to create a separate
                # message queue for streaming to avoid blocking the main relay
                while True:
                    await asyncio.sleep(1)
                    async with self._stats_lock:
                        stats = self._stats.copy()
                    
                    yield f"data: {orjson.dumps(stats).decode()}\n\n"
            
            return StreamingResponse(
                message_generator(),
                media_type="text/plain",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                }
            )
    
    async def _startup(self) -> None:
        """Application startup handler."""
        self.logger.info("Starting EDDN Relay")
        
        # Initialize ZeroMQ
        await self._init_zmq()
        
        # Start relay task
        self.relay_task = asyncio.create_task(self._relay_loop())
        
        self.logger.info("EDDN Relay started successfully")
    
    async def _shutdown(self) -> None:
        """Application shutdown handler."""
        self.logger.info("Shutting down EDDN Relay")
        
        # Cancel relay task
        if self.relay_task:
            self.relay_task.cancel()
            try:
                await self.relay_task
            except asyncio.CancelledError:
                pass
        
        # Stop ZeroMQ components
        if self.subscriber:
            await self.subscriber.stop()
        if self.publisher:
            await self.publisher.stop()
        if self.zmq_context:
            self.zmq_context.term()
        
        self.logger.info("EDDN Relay shutdown complete")
    
    async def _init_zmq(self) -> None:
        """Initialize ZeroMQ context and components."""
        try:
            self.zmq_context = zmq.asyncio.Context()
            
            # Create subscriber
            subscriptions = None
            if self.settings.relay.receive_only_gateway_extra_json:
                subscriptions = set(self.settings.gateway.json_schemas.keys())
                subscriptions.update(self.settings.relay.extra_json_schemas.keys())
            
            self.subscriber = MessageSubscriber(
                self.zmq_context,
                self.settings.relay.receiver_bindings,
                subscriptions
            )
            await self.subscriber.start()
            
            # Create publisher
            self.publisher = MessagePublisher(
                self.zmq_context,
                self.settings.relay.sender_bindings
            )
            await self.publisher.start()
            
        except Exception as e:
            self.logger.error("Failed to initialize ZeroMQ", error=str(e))
            raise
    
    async def _relay_loop(self) -> None:
        """Main relay loop."""
        self.logger.info("Starting relay loop")
        
        while True:
            try:
                # Receive message
                message = await self.subscriber.receive_message()
                if not message:
                    await asyncio.sleep(0.001)  # Small delay to prevent busy waiting
                    continue
                
                schema_ref, timestamp, data = message
                
                with MESSAGE_PROCESSING_TIME.time():
                    await self._process_message(schema_ref, timestamp, data)
                
            except asyncio.CancelledError:
                self.logger.info("Relay loop cancelled")
                break
            except Exception as e:
                self.logger.error("Error in relay loop", error=str(e))
                async with self._stats_lock:
                    self._stats["errors"] += 1
                RELAY_ERRORS.labels(error_type="relay_loop").inc()
                await asyncio.sleep(1)  # Brief pause before retrying
    
    async def _process_message(self, schema_ref: str, timestamp: str, data: str) -> None:
        """Process a received message."""
        async with self._stats_lock:
            self._stats["messages_received"] += 1
        
        # Parse message to get uploader info
        try:
            message_data = orjson.loads(data)
            uploader = message_data.get("header", {}).get("uploaderID", "unknown")
        except Exception as e:
            self.logger.warning("Failed to parse message for uploader", error=str(e))
            uploader = "unknown"
        
        # Check for duplicates
        if await self.duplicate_filter.is_duplicate(data, uploader):
            async with self._stats_lock:
                self._stats["duplicates_filtered"] += 1
            RELAY_DUPLICATES.inc()
            RELAY_MESSAGES.labels(schema=schema_ref, action="filtered").inc()
            return
        
        # Relay message
        try:
            await self.publisher.send_message(schema_ref, timestamp, data)
            
            async with self._stats_lock:
                self._stats["messages_relayed"] += 1
            
            RELAY_MESSAGES.labels(schema=schema_ref, action="relayed").inc()
            
            self.logger.debug(
                "Message relayed",
                schema_ref=schema_ref,
                uploader=uploader,
                data_size=len(data)
            )
            
        except Exception as e:
            self.logger.error("Failed to relay message", error=str(e))
            async with self._stats_lock:
                self._stats["errors"] += 1
            RELAY_ERRORS.labels(error_type="publish").inc()


def create_app(settings: Optional[EDDNSettings] = None) -> FastAPI:
    """Factory function to create the FastAPI application."""
    if settings is None:
        settings = get_settings()
    
    relay = ModernRelay(settings)
    return relay.app


async def main() -> None:
    """Main entry point for running the relay."""
    import uvicorn
    from eddn.conf.modern_settings import load_config
    
    # Load configuration
    settings = load_config()
    
    # Create application
    app = create_app(settings)
    
    # Configure uvicorn
    config = uvicorn.Config(
        app,
        host=settings.relay.http_bind_address,
        port=settings.relay.http_port,
        log_config=None,  # Use our structured logging
        access_log=False,  # We handle logging ourselves
        server_header=False,
        date_header=False,
    )
    
    server = uvicorn.Server(config)
    await server.serve()


if __name__ == "__main__":
    asyncio.run(main())