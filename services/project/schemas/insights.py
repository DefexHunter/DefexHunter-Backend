import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class RepositorySummary(BaseModel):
    stars: int
    forks: int
    contributors: int
    total_commits: int
    files_count: int | None = None
    last_commit_at: datetime | None = None
    last_commit_relative: str | None = None


class LanguageSlice(BaseModel):
    language: str
    bytes: int
    percentage: float


class LanguageDistribution(BaseModel):
    total_bytes: int
    languages: list[LanguageSlice]


class CommitActivityPoint(BaseModel):
    date: str = Field(..., description="Date in YYYY-MM-DD format")
    commits: int


class CommitActivity(BaseModel):
    days: int
    points: list[CommitActivityPoint]


class ContributorItem(BaseModel):
    username: str
    avatar_url: str | None = None
    profile_url: str | None = None
    commits: int


class TopContributors(BaseModel):
    contributors: list[ContributorItem]


class IssuePrStats(BaseModel):
    open_issues: int
    open_prs: int
    merged_prs: int


class ActivityFeedItem(BaseModel):
    id: str
    actor: str
    event_type: str
    action: str
    title: str | None = None
    created_at: datetime


class ActivityFeed(BaseModel):
    items: list[ActivityFeedItem]


class RepositoryInsights(BaseModel):
    project_id: uuid.UUID
    repo_full_name: str
    branch: str
    summary: RepositorySummary
    languages: LanguageDistribution
    activity: CommitActivity
    top_contributors: TopContributors
    issues_prs: IssuePrStats
    feed: ActivityFeed

