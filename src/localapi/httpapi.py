"""HTTP API utilities for the local prediction service.

This module defines a small wrapper around FastAPI that provides:
- an application and router setup,
- API key authentication dependency,
- endpoint registration helpers (GET/POST/PUT/DELETE),
- static directory mounting.
"""

import logging
from pathlib import Path
from typing import Callable, Dict

from fastapi import FastAPI, APIRouter, Security, HTTPException, status
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles


class HttpApi:
    """
    Wrapper around FastAPI for the local API.

    The class centralizes application setup, API key validation, and helper
    methods to register authenticated endpoints and static file directories.
    """

    def __init__(self, title: str, welcome_message: str, api_keys: Dict[str, str]):
        self._logger = logging.getLogger(__name__)
        self._logger.setLevel(logging.INFO)
        self.title = title
        self.welcome_message = welcome_message
        self.api_keys = api_keys

        # Initialize FastAPI application
        self.app = FastAPI(title=title)
        self._router = APIRouter()
        self._router.add_api_route("/", self._home, methods=["GET"])

    def start(self):
        """Attach the configured router to the FastAPI application."""
        self.app.include_router(self._router)

    def get_user(self, api_key_header: str = Security(APIKeyHeader(name="X-API-Key"))):
        """Validate the `X-API-Key` header and return the mapped user name."""
        if api_key_header not in self.api_keys:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing or invalid API key",
            )
        return self.api_keys[api_key_header]

    def _home(self):
        """Return a simple welcome payload for the root endpoint."""
        return {"message": self.welcome_message}

    def register_directory(self, name: str, api_path: str, directory: Path):
        """
        Mount a local directory as static files under an API path.

        Args:
            name (str): Mount name used by FastAPI.
            api_path (str): URL prefix where files are exposed.
            directory (Path): Local directory to expose.
        """
        self.app.mount(api_path, StaticFiles(directory=directory), name=name)

    def register_get_endpoint(self, path: str, handler: Callable, response_model=None):
        """
        Register an authenticated GET endpoint.

        Args:
            path (str): URL path for the endpoint.
            handler (Callable): Request handler function.
            response_model (Any, optional): FastAPI response model.
        """
        self._router.add_api_route(
            path,
            handler,
            methods=["GET"],
            dependencies=[Security(self.get_user)],
            response_model=response_model,
        )

    def register_post_endpoint(self, path: str, handler: Callable, response_model=None):
        """
        Register an authenticated POST endpoint.

        Args:
            path (str): URL path for the endpoint.
            handler (Callable): Request handler function.
            response_model (Any, optional): FastAPI response model.
        """
        self._router.add_api_route(
            path,
            handler,
            methods=["POST"],
            dependencies=[Security(self.get_user)],
            response_model=response_model,
        )

    def register_delete_endpoint(
        self, path: str, handler: Callable, response_model=None
    ):
        """
        Register an authenticated DELETE endpoint.

        Args:
            path (str): URL path for the endpoint.
            handler (Callable): Request handler function.
            response_model (Any, optional): FastAPI response model.
        """
        self._router.add_api_route(
            path,
            handler,
            methods=["DELETE"],
            dependencies=[Security(self.get_user)],
            response_model=response_model,
        )

    def register_put_endpoint(self, path: str, handler: Callable, response_model=None):
        """
        Register an authenticated PUT endpoint.

        Args:
            path (str): URL path for the endpoint.
            handler (Callable): Request handler function.
            response_model (Any, optional): FastAPI response model.
        """
        self._router.add_api_route(
            path,
            handler,
            methods=["PUT"],
            dependencies=[Security(self.get_user)],
            response_model=response_model,
        )
