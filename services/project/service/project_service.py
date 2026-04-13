"""Project service — business logic for project CRUD and GitHub integration."""

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decrypt_github_token
from services.auth.models.user import User
from services.project.models.project import Project
from services.project.repository import project_repository
from services.project.schemas.project import (
    GitHubBranchRead,
    GitHubRepoRead,
    ProjectCreate,
    ProjectRead,
)
from services.project.schemas.insights import (
    ActivityFeed,
    ActivityFeedItem,
    CommitActivity,
    CommitActivityPoint,
    ContributorItem,
    IssuePrStats,
    LanguageDistribution,
    LanguageSlice,
    RepositoryInsights,
    RepositorySummary,
    TopContributors,
)
from services.project.service import github_client


# ── Helpers ──────────────────────────────────────────────────────


def _get_github_token(user: User) -> str:
    """Decrypt and return the user's GitHub token, or raise 403."""
    if not user.github_token_encrypted:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Connect your GitHub account first (POST /auth/github).",
        )
    return decrypt_github_token(user.github_token_encrypted)


def _relative_time(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    now = datetime.now(UTC)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    delta = now - dt
    if delta.total_seconds() < 60:
        return "just now"
    if delta.total_seconds() < 3600:
        mins = int(delta.total_seconds() // 60)
        return f"{mins} minute{'s' if mins != 1 else ''} ago"
    if delta.total_seconds() < 86400:
        hrs = int(delta.total_seconds() // 3600)
        return f"{hrs} hour{'s' if hrs != 1 else ''} ago"
    days = int(delta.total_seconds() // 86400)
    return f"{days} day{'s' if days != 1 else ''} ago"


def _event_to_action(event: dict) -> tuple[str, str | None]:
    event_type = event.get("type", "UnknownEvent")
    payload = event.get("payload") or {}

    if event_type == "PushEvent":
        count = payload.get("size", 0)
        return (f"pushed {count} commit{'s' if count != 1 else ''}", None)
    if event_type == "IssuesEvent":
        action = payload.get("action", "updated")
        issue = payload.get("issue") or {}
        title = issue.get("title")
        return (f"{action} issue", title)
    if event_type == "PullRequestEvent":
        action = payload.get("action", "updated")
        pr = payload.get("pull_request") or {}
        title = pr.get("title")
        return (f"{action} pull request", title)
    if event_type == "PullRequestReviewEvent":
        return ("reviewed a pull request", None)
    return ("activity recorded", None)


# ── GitHub read helpers ──────────────────────────────────────────


async def list_github_repos(user: User) -> list[GitHubRepoRead]:
    """List GitHub repos accessible to the user."""
    token = _get_github_token(user)
    raw = await github_client.list_repos(token)
    return [
        GitHubRepoRead(
            id=r["id"],
            full_name=r["full_name"],
            private=r["private"],
            default_branch=r["default_branch"],
            description=r.get("description"),
            html_url=r["html_url"],
        )
        for r in raw
    ]


async def list_github_branches(
    user: User, owner: str, repo: str,
) -> list[GitHubBranchRead]:
    """List branches for a given repo."""
    token = _get_github_token(user)
    raw = await github_client.list_branches(token, owner, repo)
    return [
        GitHubBranchRead(name=b["name"], commit_sha=b["commit"]["sha"])
        for b in raw
    ]


async def get_project_insights(
    db: AsyncSession,
    user: User,
    project_id: uuid.UUID,
    days: int = 30,
    contributor_limit: int = 3,
    feed_limit: int = 3,
) -> RepositoryInsights:
    project = await get_project(db, user, project_id)
    token = _get_github_token(user)
    owner, repo = project.repo_full_name.split("/", 1)

    since = datetime.now(UTC) - timedelta(days=days)

    repo_data = await github_client.get_repo(token, owner, repo)
    languages = await github_client.get_languages(token, owner, repo)
    total_commits = await github_client.get_total_commits(token, owner, repo, project.branch)
    contributor_count = await github_client.get_contributor_count(token, owner, repo)
    top_contributors = await github_client.list_top_contributors(
        token, owner, repo, limit=contributor_limit
    )
    issue_pr_stats = await github_client.get_issues_pr_stats(token, owner, repo)
    recent_events = await github_client.list_recent_events(token, owner, repo, limit=feed_limit)
    files_count = await github_client.get_files_count(token, owner, repo, project.branch)
    recent_commits = await github_client.list_commits_since(
        token, owner, repo, project.branch, since=since
    )

    total_lang_bytes = sum(int(v) for v in languages.values())
    language_slices: list[LanguageSlice] = []
    for lang, amount in sorted(languages.items(), key=lambda x: x[1], reverse=True):
        percentage = (float(amount) / total_lang_bytes * 100.0) if total_lang_bytes else 0.0
        language_slices.append(
            LanguageSlice(language=lang, bytes=int(amount), percentage=round(percentage, 2))
        )

    daily_counts: dict[str, int] = defaultdict(int)
    for c in recent_commits:
        raw_date = (c.get("commit") or {}).get("committer", {}).get("date")
        if not raw_date:
            continue
        day = raw_date[:10]
        daily_counts[day] += 1

    points: list[CommitActivityPoint] = []
    for i in range(days - 1, -1, -1):
        day_dt = datetime.now(UTC) - timedelta(days=i)
        day = day_dt.date().isoformat()
        points.append(CommitActivityPoint(date=day, commits=daily_counts.get(day, 0)))

    contributor_items = [
        ContributorItem(
            username=c.get("login") or c.get("name") or "unknown",
            avatar_url=c.get("avatar_url"),
            profile_url=c.get("html_url"),
            commits=int(c.get("contributions", 0)),
        )
        for c in top_contributors[:contributor_limit]
    ]

    feed_items: list[ActivityFeedItem] = []
    for event in recent_events[:feed_limit]:
        action, title = _event_to_action(event)
        created_at_raw = event.get("created_at")
        if created_at_raw:
            created_at = datetime.fromisoformat(created_at_raw.replace("Z", "+00:00"))
        else:
            created_at = datetime.now(UTC)
        actor = (event.get("actor") or {}).get("login") or "unknown"
        feed_items.append(
            ActivityFeedItem(
                id=str(event.get("id", "")),
                actor=actor,
                event_type=event.get("type", "UnknownEvent"),
                action=action,
                title=title,
                created_at=created_at,
            )
        )

    pushed_at_raw = repo_data.get("pushed_at")
    pushed_at = (
        datetime.fromisoformat(pushed_at_raw.replace("Z", "+00:00"))
        if pushed_at_raw
        else None
    )

    return RepositoryInsights(
        project_id=project.id,
        repo_full_name=project.repo_full_name,
        branch=project.branch,
        summary=RepositorySummary(
            stars=int(repo_data.get("stargazers_count", 0)),
            forks=int(repo_data.get("forks_count", 0)),
            contributors=int(contributor_count),
            total_commits=int(total_commits),
            files_count=files_count,
            last_commit_at=pushed_at,
            last_commit_relative=_relative_time(pushed_at),
        ),
        languages=LanguageDistribution(total_bytes=total_lang_bytes, languages=language_slices),
        activity=CommitActivity(days=days, points=points),
        top_contributors=TopContributors(contributors=contributor_items),
        issues_prs=IssuePrStats(
            open_issues=int(issue_pr_stats.get("open_issues", 0)),
            open_prs=int(issue_pr_stats.get("open_prs", 0)),
            merged_prs=int(issue_pr_stats.get("merged_prs", 0)),
        ),
        feed=ActivityFeed(items=feed_items),
    )


# ── Project CRUD ─────────────────────────────────────────────────


async def create_project(
    db: AsyncSession, user: User, data: ProjectCreate,
) -> ProjectRead:
    """Create a new project after validating the repo/branch via GitHub API."""
    token = _get_github_token(user)

    # repo_full_name format is already guaranteed by the Pydantic schema validator.
    owner, repo = data.repo_full_name.split("/", 1)

    # Fetch the branch — validates both repo access and branch existence,
    # and gives us the latest commit SHA.
    branch_data = await github_client.get_branch(token, owner, repo, data.branch)
    last_commit_sha: str = branch_data["commit"]["sha"]

    project = Project(
        name=data.name,
        repo_full_name=data.repo_full_name,
        branch=data.branch,
        last_commit_sha=last_commit_sha,
        user_id=user.id,
    )

    try:
        project = await project_repository.create(db, project)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A project with this repo and branch already exists.",
        )

    return ProjectRead.model_validate(project)


async def list_projects(db: AsyncSession, user: User) -> list[ProjectRead]:
    """Return all projects belonging to the user."""
    projects = await project_repository.list_by_user(db, user.id)
    return [ProjectRead.model_validate(p) for p in projects]


async def get_project(
    db: AsyncSession, user: User, project_id: uuid.UUID,
) -> ProjectRead:
    """Return a single project or 404."""
    project = await project_repository.get_by_id(db, project_id, user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    return ProjectRead.model_validate(project)


async def delete_project(
    db: AsyncSession, user: User, project_id: uuid.UUID,
) -> None:
    """Delete a project or 404."""
    project = await project_repository.get_by_id(db, project_id, user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    await project_repository.delete_project(db, project)
    await db.commit()

