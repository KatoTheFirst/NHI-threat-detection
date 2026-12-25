"""Ghép ba loại quyền của một identity mà không trộn chúng với nhau.

- declared: quyền khai báo trong policy đã chụp.
- expected: phạm vi nghiệp vụ trong hồ sơ đã duyệt.
- observed: thao tác AWS đã cho phép hoặc từ chối theo CloudTrail.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select

from app.analysis.policy import UNEVALUATED_LAYERS, PolicyDocument, declared_grants
from app.db.models import BusinessProfile, EventOutcome, NormalizedEvent
from app.repository import DatasetRepository

MAX_OBSERVED_ROWS = 200


@dataclass(frozen=True)
class PolicySet:
    policies: list[PolicyDocument] = field(default_factory=list)
    observed_at: datetime | None = None
    # "before": chụp trước hoặc đúng thời điểm xét. "after": chỉ có bản chụp sau đó.
    relation: str | None = None

    @property
    def refs(self) -> list[dict[str, Any]]:
        return [
            {
                "policy": p.name,
                "policy_type": p.policy_type.value,
                "policy_version": p.version,
                "sha256": p.sha256,
            }
            for p in self.policies
        ]


def load_policies(repository: DatasetRepository, identity_id: uuid.UUID, at: datetime) -> PolicySet:
    found = repository.policy_job(identity_id, at)
    if found is None:
        return PolicySet()
    job_id, observed_at = found
    policies = [
        PolicyDocument(
            row.policy_type,
            row.policy_name,
            row.document,
            row.policy_arn,
            row.policy_version,
            row.document_sha256,
        )
        for row in repository.policies_in_job(identity_id, job_id)
    ]
    return PolicySet(policies, observed_at, "before" if observed_at <= at else "after")


def permission_report(
    repository: DatasetRepository,
    identity_id: uuid.UUID,
    profile: BusinessProfile | None,
    at: datetime,
    normalizer_version: str,
) -> dict[str, Any]:
    policy_set = load_policies(repository, identity_id, at)
    grants, problems = declared_grants(policy_set.policies)
    if policy_set.observed_at is None:
        problems.add("no_policy_snapshot")
    return {
        "declared": {
            # Không bao giờ là complete: các lớp trong not_evaluated không được thu thập.
            "completeness": "unknown" if policy_set.observed_at is None else "partial",
            "not_evaluated": list(UNEVALUATED_LAYERS),
            "problems": sorted(problems),
            "observed_at": policy_set.observed_at,
            "policies": policy_set.refs,
            "grants": [
                {
                    "action": grant.action,
                    "resource": grant.resource,
                    "certain": grant.certain,
                    "notes": sorted(grant.notes),
                    "sources": list(grant.sources),
                }
                for grant in grants
            ],
        },
        "expected": None
        if profile is None
        else {
            "profile_id": profile.id,
            "version": profile.version,
            "scopes": [
                {"action": s.action, "bucket": s.bucket, "prefix": s.prefix} for s in profile.scopes
            ],
        },
        "observed": _observed(repository, identity_id, normalizer_version),
    }


def _observed(
    repository: DatasetRepository, identity_id: uuid.UUID, normalizer_version: str
) -> list[dict[str, Any]]:
    event = NormalizedEvent
    rows = repository.session.execute(
        select(
            event.event_name,
            event.iam_actions,
            event.outcome,
            func.count(),
            func.min(event.occurred_at),
            func.max(event.occurred_at),
        )
        .where(
            event.dataset_id == repository.dataset_id,
            event.identity_id == identity_id,
            event.normalizer_version == normalizer_version,
            event.event_source == "s3.amazonaws.com",
            event.outcome.in_([EventOutcome.SUCCEEDED, EventOutcome.DENIED]),
        )
        .group_by(event.event_name, event.iam_actions, event.outcome)
        .order_by(func.max(event.occurred_at).desc())
        .limit(MAX_OBSERVED_ROWS)
    )
    return [
        {
            "event_name": name,
            "iam_actions": actions,
            "outcome": outcome,
            "events": count,
            "first_at": first,
            "last_at": last,
        }
        for name, actions, outcome, count, first, last in rows
    ]
