"""SCA (Static Code Analysis) endpoints."""

import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.deps import get_db
from ...repositories import sca as sca_repo
from ...schemas.sca import (
    ScanRequest,
    ScanCreatedResponse,
    ScanStatusResponse,
    LanguageInfo,
    LanguageListResponse,
)
from ...logic.pipeline import launch_scan, cancel_scan, is_scan_active
from ...logic.languages import LANGUAGE_CONFIG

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
):
    """Start a new static code analysis scan (returns immediately)."""
    if body.language and body.language not in LANGUAGE_CONFIG:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported language '{body.language}'. "
                   f"Supported: {list(LANGUAGE_CONFIG.keys())}",
        )

    reusable_scan = await sca_repo.get_reusable_scan(
        db,
        source=body.source,
        source_type=body.source_type,
        language=body.language,
        enable_llm=body.enable_llm,
        branch=body.branch,
        commit_sha=body.commit_sha,
    )
    if reusable_scan and (
        reusable_scan.status in {"risk_ready", "llm_enriching", "completed"}
        or is_scan_active(reusable_scan.id)
    ):
        return ScanCreatedResponse(
            scan_id=reusable_scan.id,
            status=reusable_scan.status,
            message="Matching scan already exists for this commit.",
        )

    scan = await sca_repo.create_scan(
        db,
        source=body.source,
        source_type=body.source_type,
        language=body.language,
        enable_llm=body.enable_llm,
        branch=body.branch,
        commit_sha=body.commit_sha,
    )

    launch_scan(
        scan_id=scan.id,
        source=body.source,
        source_type=body.source_type,
        language=body.language,
        enable_llm=body.enable_llm,
        llm_workers=body.llm_workers,
        github_token=x_github_token,
        branch=body.branch,
        commit_sha=body.commit_sha,
    )

    return ScanCreatedResponse(
        scan_id=scan.id,
        status="queued",
        message="Scan started. Poll GET /scan/{scan_id} for progress.",
    )


@router.get("/scan/{scan_id}", response_model=ScanStatusResponse)
async def get_scan_status(
    scan_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """Poll scan status. Returns full results when completed."""
    scan = await sca_repo.get_scan(db, scan_id)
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
    """Cancel a running scan and clean up."""
    scan = await sca_repo.get_scan(db, scan_id)
    if scan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Scan not found",
        )

    was_active = await cancel_scan(scan_id)
    if not was_active and scan.status not in ("completed", "failed"):
        await sca_repo.update_scan_failed(
            db, scan_id, error_message="Cancelled by user"
        )


@router.get("/languages", response_model=LanguageListResponse)
async def list_languages():
    """Return the list of supported programming languages."""
    langs = [
        LanguageInfo(key=k, name=v["name"], extensions=v["extensions"])
        for k, v in LANGUAGE_CONFIG.items()
    ]
    return LanguageListResponse(languages=langs)
