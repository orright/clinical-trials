"""Batch study serialization and site-scoped case/report aggregation for Project Portal."""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext
from app.cases.models import CaseWorkflowStatus, ScreeningCase
from app.projects.models import (
    CriteriaVersion,
    CriteriaVersionStatus,
    Site,
    Study,
    StudyRole,
)
from app.projects.schemas import SiteOut, StudyCaseStatsOut, StudyOut
from app.workflow_engine.models import AssessmentRun, AssessmentRunStatus

_IN_REVIEW_WORKFLOW_STATES = {
    CaseWorkflowStatus.NEED_MORE_INFO.value,
    CaseWorkflowStatus.AMENDED.value,
}
_ACTIVE_OR_DONE_RUN_STATES = {
    AssessmentRunStatus.QUEUED.value,
    AssessmentRunStatus.RUNNING.value,
    AssessmentRunStatus.COMPLETED.value,
}


def resolve_display_pi(
    study: Study,
    authorized_sites: list[Site],
    *,
    is_study_wide: bool,
) -> str:
    """Resolve PI shown on Portal card.

    Study-wide roles display study Lead PI; site-scoped roles prefer site PI
    and fall back to study Lead PI when blank.
    """
    if not is_study_wide:
        site_pis = [
            s.principal_investigator.strip()
            for s in authorized_sites
            if s.principal_investigator.strip()
        ]
        if len(site_pis) == 1:
            return site_pis[0]
        if len(site_pis) > 1:
            unique_pis = list(dict.fromkeys(site_pis))
            if len(unique_pis) == 1:
                return unique_pis[0]
            if not study.principal_investigator.strip():
                return unique_pis[0]
    return study.principal_investigator.strip()


def _classify_review_bucket(
    *,
    workflow_status: str,
    latest_run_status: str | None,
    has_completed_run: bool,
) -> str:
    """Match PR #1 3-state review_status口径: reviewed / in_review / pending."""
    if workflow_status == CaseWorkflowStatus.FINALIZED.value:
        return "reviewed"
    if (
        workflow_status in _IN_REVIEW_WORKFLOW_STATES
        or latest_run_status in _ACTIVE_OR_DONE_RUN_STATES
        or has_completed_run
    ):
        return "in_review"
    return "pending"


async def build_studies_out(
    db: AsyncSession,
    auth: AuthContext,
    studies: list[Study],
) -> list[StudyOut]:
    """Batch-load sites, published criteria metadata, and strictly site-scoped case/report stats."""
    if not studies:
        return []

    study_ids = [s.id for s in studies]

    # 1. Load all sites for these studies, then filter per caller's authorized_site_ids
    all_sites = list(
        (
            await db.execute(
                select(Site)
                .where(Site.tenant_id == auth.tenant.id, Site.study_id.in_(study_ids))
                .order_by(Site.code)
            )
        )
        .scalars()
        .all()
    )
    sites_by_study: dict[uuid.UUID, list[Site]] = {sid: [] for sid in study_ids}
    authorized_sites_map: dict[uuid.UUID, set[uuid.UUID] | None] = {
        sid: auth.authorized_site_ids(sid) for sid in study_ids
    }
    for site in all_sites:
        allowed_sites = authorized_sites_map[site.study_id]
        if allowed_sites is None or site.id in allowed_sites:
            sites_by_study[site.study_id].append(site)

    # 2. Load latest published criteria version per study
    published_versions = list(
        (
            await db.execute(
                select(CriteriaVersion)
                .where(
                    CriteriaVersion.tenant_id == auth.tenant.id,
                    CriteriaVersion.study_id.in_(study_ids),
                    CriteriaVersion.status == CriteriaVersionStatus.PUBLISHED.value,
                )
                .order_by(CriteriaVersion.published_at.desc(), CriteriaVersion.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    latest_pub_by_study: dict[uuid.UUID, CriteriaVersion] = {}
    for ver in published_versions:
        if ver.study_id not in latest_pub_by_study:
            latest_pub_by_study[ver.study_id] = ver

    # 3. Load non-deleting cases for these studies, strictly filtered by authorized_site_ids
    case_rows = (
        await db.execute(
            select(
                ScreeningCase.id,
                ScreeningCase.study_id,
                ScreeningCase.site_id,
                ScreeningCase.workflow_status,
                ScreeningCase.updated_at,
            ).where(
                ScreeningCase.tenant_id == auth.tenant.id,
                ScreeningCase.study_id.in_(study_ids),
                ScreeningCase.deleted_at.is_(None),
                ScreeningCase.workflow_status != CaseWorkflowStatus.DELETING.value,
            )
        )
    ).all()

    scoped_cases: list[tuple[uuid.UUID, uuid.UUID, str, datetime]] = []
    scoped_case_ids: list[uuid.UUID] = []
    for case_id, study_id, site_id, wf_status, updated_at in case_rows:
        allowed_sites = authorized_sites_map[study_id]
        if allowed_sites is not None and site_id not in allowed_sites:
            continue
        scoped_cases.append((case_id, study_id, wf_status, updated_at))
        scoped_case_ids.append(case_id)

    # 4. Load assessment runs only for the scoped cases (prevents cross-site stat leakage)
    latest_run_status_by_case: dict[uuid.UUID, str] = {}
    has_completed_run_by_case: set[uuid.UUID] = set()
    latest_completed_at_by_study: dict[uuid.UUID, datetime] = {}

    if scoped_case_ids:
        run_rows = (
            await db.execute(
                select(
                    AssessmentRun.case_id,
                    AssessmentRun.study_id,
                    AssessmentRun.run_number,
                    AssessmentRun.status,
                    AssessmentRun.completed_at,
                )
                .where(
                    AssessmentRun.tenant_id == auth.tenant.id,
                    AssessmentRun.case_id.in_(scoped_case_ids),
                )
                .order_by(AssessmentRun.case_id, AssessmentRun.run_number.desc())
            )
        ).all()

        for case_id, study_id, _run_num, run_status, completed_at in run_rows:
            if case_id not in latest_run_status_by_case:
                latest_run_status_by_case[case_id] = run_status
            if run_status == AssessmentRunStatus.COMPLETED.value:
                has_completed_run_by_case.add(case_id)
                if completed_at is not None:
                    prev = latest_completed_at_by_study.get(study_id)
                    if prev is None or completed_at > prev:
                        latest_completed_at_by_study[study_id] = completed_at

    # 5. Aggregate stats per study
    counts_by_study: dict[uuid.UUID, dict[str, int]] = {
        sid: {
            "total": 0,
            "pending": 0,
            "in_review": 0,
            "reviewed": 0,
            "report_ready": 0,
        }
        for sid in study_ids
    }
    latest_activity_by_study: dict[uuid.UUID, datetime] = {s.id: s.created_at for s in studies}

    for case_id, study_id, wf_status, updated_at in scoped_cases:
        bucket = _classify_review_bucket(
            workflow_status=wf_status,
            latest_run_status=latest_run_status_by_case.get(case_id),
            has_completed_run=case_id in has_completed_run_by_case,
        )
        c = counts_by_study[study_id]
        c["total"] += 1
        c[bucket] += 1
        if case_id in has_completed_run_by_case:
            c["report_ready"] += 1
        prev_act = latest_activity_by_study.get(study_id)
        if prev_act is None or updated_at > prev_act:
            latest_activity_by_study[study_id] = updated_at

    # 6. Assemble StudyOut payloads
    results: list[StudyOut] = []
    for study in studies:
        allowed_sites = authorized_sites_map[study.id]
        is_study_wide = allowed_sites is None
        visible_sites = sites_by_study[study.id]
        latest_pub = latest_pub_by_study.get(study.id)

        study_memberships = auth.memberships_for_study(study.id)
        roles = list(dict.fromkeys(m.role for m in study_memberships))
        if auth.user.is_tenant_admin and StudyRole.ADMIN.value not in roles:
            roles.insert(0, StudyRole.ADMIN.value)

        has_auditor = any(m.role == StudyRole.AUDITOR.value for m in study_memberships)
        has_pii = (not has_auditor) and any(
            m.unredacted_pii_view and m.role != StudyRole.AUDITOR.value for m in study_memberships
        )

        # Forward-compatible with PR #1 CriteriaVersion.protocol_version
        raw_proto_ver = getattr(latest_pub, "protocol_version", None) if latest_pub else None
        active_protocol_version = str(raw_proto_ver) if raw_proto_ver else None

        c = counts_by_study[study.id]
        results.append(
            StudyOut(
                id=study.id,
                code=study.code,
                name=study.name,
                tenant_name=auth.tenant.name,
                tenant_code=auth.tenant.code,
                sponsor_name=study.sponsor_name,
                principal_investigator=study.principal_investigator,
                display_pi=resolve_display_pi(study, visible_sites, is_study_wide=is_study_wide),
                strict_pii_redaction=study.strict_pii_redaction,
                sites=[
                    SiteOut(
                        id=s.id,
                        code=s.code,
                        name=s.name,
                        coordinator_name=s.coordinator_name,
                        principal_investigator=s.principal_investigator,
                    )
                    for s in visible_sites
                ],
                active_version_label=latest_pub.version_label if latest_pub else None,
                active_protocol_version=active_protocol_version,
                active_version_published_at=latest_pub.published_at if latest_pub else None,
                case_stats=StudyCaseStatsOut(
                    total_cases=c["total"],
                    pending_cases=c["pending"],
                    in_review_cases=c["in_review"],
                    reviewed_cases=c["reviewed"],
                    report_ready_cases=c["report_ready"],
                    latest_report_at=latest_completed_at_by_study.get(study.id),
                    latest_activity_at=latest_activity_by_study.get(study.id),
                ),
                user_roles=roles,
                is_study_wide_scope=is_study_wide,
                has_unredacted_pii_access=has_pii,
            )
        )

    return results
