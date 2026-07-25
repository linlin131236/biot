"""Project Profile API router. Read-only project portrait."""
from pathlib import Path

from fastapi import APIRouter

from bolt_core.project_profile import ProjectProfileService


def create_project_profile_router(project_dir: str | Path | None = None) -> APIRouter:
    router = APIRouter(tags=["project-profile"])
    service = ProjectProfileService(project_dir or ".")

    @router.get("/project/profile")
    def get_profile() -> dict:
        """Build the locked desktop workspace's read-only project profile."""
        return service.build().to_dict()

    return router
