"""Root-app API for static analysis scans."""

import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.scans import service
from app.modules.scans.schemas import (
    LanguageListResponse,
    ScanCreatedResponse,
    ScanRequest,
    ScanStatusResponse,
)

router = APIRouter()


@router.post(
    "/scan",
    response_model=ScanCreatedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_scan(
    body: ScanRequest,
    x_github_token: str | None = Header(default=None, alias="X-GitHub-Token"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await service.start_project_scan(
        db=db,
        body=body,
        current_user=current_user,
        github_token=x_github_token,
    )


@router.get("/scan/{scan_id}", response_model=ScanStatusResponse)
async def get_scan_status(
    scan_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    scan = await service.get_scan(db=db, scan_id=scan_id)
    if scan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Scan not found",
        )
    return ScanStatusResponse.model_validate(scan)


@router.delete("/scan/{scan_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_scan(
    scan_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    scan = await service.get_scan(db=db, scan_id=scan_id)
    if scan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Scan not found",
        )

    await service.delete_scan(
        db=db,
        scan_id=scan_id,
        scan_status=scan.status,
    )


@router.get("/languages", response_model=LanguageListResponse)
async def list_languages():
    return service.list_languages()
