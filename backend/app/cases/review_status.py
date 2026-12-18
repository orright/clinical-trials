from datetime import UTC, date, datetime
from enum import StrEnum

from app.cases.models import CaseWorkflowStatus
from app.workflow_engine.models import AssessmentRunStatus


class ReviewStatus(StrEnum):
    PENDING = "pending"
    IN_REVIEW = "in_review"
    REVIEWED = "reviewed"


REVIEW_STATUS_LABELS_ZH: dict[ReviewStatus, str] = {
    ReviewStatus.PENDING: "待审核",
    ReviewStatus.IN_REVIEW: "审核中",
    ReviewStatus.REVIEWED: "已审核",
}


def derive_review_status(
    *,
    workflow_status: str,
    latest_run_status: str | None = None,
    has_completed_run: bool = False,
) -> tuple[ReviewStatus, str]:
    """Deterministically map existing case workflow & run state into 3-state 审核状态.

    Rules:
    1. workflow_status == 'finalized' -> 已审核 (reviewed)
    2. workflow_status in {'need_more_info', 'amended'}
       OR latest_run_status in {'queued', 'running', 'completed'}
       OR has_completed_run -> 审核中 (in_review)
    3. Otherwise (open with no active/completed run, including only failed/cancelled runs)
       -> 待审核 (pending)
    """
    if workflow_status == CaseWorkflowStatus.FINALIZED.value:
        state = ReviewStatus.REVIEWED
    elif (
        workflow_status
        in {
            CaseWorkflowStatus.NEED_MORE_INFO.value,
            CaseWorkflowStatus.AMENDED.value,
        }
        or latest_run_status
        in {
            AssessmentRunStatus.QUEUED.value,
            AssessmentRunStatus.RUNNING.value,
            AssessmentRunStatus.COMPLETED.value,
        }
        or has_completed_run
    ):
        state = ReviewStatus.IN_REVIEW
    else:
        state = ReviewStatus.PENDING
    return state, REVIEW_STATUS_LABELS_ZH[state]


def derive_review_date(latest_completed_at: datetime | None) -> date | None:
    """Return 审核日 (UTC date) from the latest completed run, or None if not completed."""
    if latest_completed_at is None:
        return None
    if latest_completed_at.tzinfo is not None:
        return latest_completed_at.astimezone(UTC).date()
    return latest_completed_at.date()
