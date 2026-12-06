"""
Game Group Backend API - Main Application Entry Point

This module initializes and configures the FastAPI application for the Game Group backend service.
It sets up logging, CORS middleware, database connections, and registers all API routers.

Routers included:
    - admin: Administrative endpoints for user and system management
    - auth: Authentication and user session management
    - game: Game library management and BoardGameGeek integration
    - game_night: Game night event tracking and logging
"""

import logging
import os

from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from database_service import DatabaseService
from escaping_response import EscapingJSONResponse

# Import routers from the routers package
from routers import (
    admin_router,
    auth_router,
    game_night_router,
    game_router,
)


class Application:
    """
    Main application class that encapsulates the FastAPI app setup and configuration.
    
    This class handles:
    - Logging configuration
    - Database service initialization
    - FastAPI app creation and configuration
    - Router registration
    """
    
    def __init__(self):
        """
        Initialize the Application instance.
        
        Sets up logging, creates the database service, and creates the FastAPI app.
        """
        self._configure_logging()
        self.db_service = DatabaseService()
        self.app = self._create_app()

    def _configure_logging(self):
        """
        Configure application logging based on environment variables.
        
        Reads LOG_LEVEL from environment (defaults to INFO) and sets up
        console logging with a standardized format including timestamp,
        logger name, level, and message.
        """
        log_level = os.getenv("LOG_LEVEL", "INFO").upper()
        logging.basicConfig(
            level=getattr(logging, log_level, logging.INFO),
            format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
            handlers=[logging.StreamHandler()],
        )
        self.logger = logging.getLogger(__name__)

    def _create_app(self) -> FastAPI:
        """
        Create and configure the FastAPI application instance.
        
        Returns:
            FastAPI: Configured FastAPI application instance
        """
        # Default response class escapes HTML-significant characters in every
        # JSON string value (see escaping_response.py) — the stored-XSS fix.
        app = FastAPI(default_response_class=EscapingJSONResponse)
        self._configure_cors(app)
        self._register_exception_handlers(app)
        self._register_startup_events(app)
        self._include_routers(app)
        return app

    def _register_exception_handlers(self, app: FastAPI):
        """Route framework-generated error payloads through the escaping class.

        FastAPI's built-in handlers return plain JSONResponse, so without
        these overrides error details (which can echo user input, e.g. a
        rejected MIME type or a validation error's "input" field) would skip
        escaping.
        """

        @app.exception_handler(StarletteHTTPException)
        def http_exception_handler(request, exc):
            return EscapingJSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
                headers=getattr(exc, "headers", None),
            )

        @app.exception_handler(RequestValidationError)
        def validation_exception_handler(request, exc):
            return EscapingJSONResponse(
                status_code=422,
                content={"detail": jsonable_encoder(exc.errors())},
            )

    def _configure_cors(self, app: FastAPI):
        """
        Configure Cross-Origin Resource Sharing (CORS) middleware.
        
        Sets allowed origins from the ALLOWED_ORIGINS environment variable
        (comma-separated list). Defaults to local development origins.
        Methods and headers are limited to what the routers and the Brython
        frontend actually use: GET/POST/DELETE (no PUT/PATCH routes exist;
        OPTIONS preflight is handled by CORSMiddleware itself) and the
        Authorization/Content-Type request headers.  Credentials stay off —
        auth is a Bearer JWT in localStorage, never a cookie (no Set-Cookie
        anywhere in the backend).

        Args:
            app: The FastAPI application instance to configure
        """
        allowed_origins = os.getenv(
            "ALLOWED_ORIGINS", "http://localhost:8080,http://127.0.0.1:8080"
        ).split(",")
        app.add_middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )

    def _register_startup_events(self, app: FastAPI):
        """
        Register application startup event handlers.
        
        Registers an event handler that runs when the application starts up.
        This handler initializes the database tables by calling the database
        service's initialize_database method.
        
        Args:
            app: The FastAPI application instance
        """
        @app.on_event("startup")
        def startup_event():
            """Initialize database tables on startup"""
            try:
                self.db_service.initialize_database()
            except Exception:
                self.logger.exception("Error during startup")

    def _include_routers(self, app: FastAPI):
        """
        Register all API routers with the FastAPI application.
        
        Includes routers for:
        - Admin endpoints (user management, system administration)
        - Authentication endpoints (login, registration, token management)
        - Game endpoints (library management, BGG scraping)
        - Game night endpoints (event tracking, logging)
        
        Args:
            app: The FastAPI application instance
        """
        app.include_router(admin_router)
        app.include_router(auth_router)
        app.include_router(game_router)
        app.include_router(game_night_router)


# Create the application instance and expose the FastAPI app
application = Application()
app = application.app
