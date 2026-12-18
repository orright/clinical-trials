"""Idempotent development seeder for local PostgreSQL verification.

Strictly prohibited in production (`APP_ENV == 'production'`).
Uses synthetic SaaS tenant accounts, synthetic studies/sites, and synthetic zero-PHI cases.
"""

import asyncio
import os
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit_event
from app.auth.models import Tenant, User
from app.auth.security import hash_password
from app.cases.models import CaseWorkflowStatus, ScreeningCase
from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.projects.criteria_router import infer_evidence_policy
from app.projects.models import (
    CriteriaVersion,
    CriteriaVersionStatus,
    Criterion,
    Site,
    Study,
    StudyMembership,
    StudyRole,
)
from app.schemas.criteria import CriterionType, parse_assessment_table_json
from app.workflow_engine.models import AssessmentRun, AssessmentRunStatus, OverallConclusion

DEFAULT_TENANT_CODE = "TENANT-SH-CRO"
DEFAULT_TENANT_NAME = "星海临床研发服务（上海）有限公司"

DEFAULT_PROTOCOL_JSON: dict[str, object] = {
    "入选标准评估": [
        {
            "序号": "1",
            "评估内容": "年龄1~18岁（不含18岁）的儿童或青少年患者（签署知情同意书日起）；",
        },
        {"序号": "2", "评估内容": "筛选时，患者预期寿命≥45天，并且Lansky评分体能状态（PS）≥30；"},
        {
            "序号": "3",
            "评估内容": (
                "首次化疗前或在第一个疗程的诱导化疗期间新诊断为血液恶性肿瘤"
                "（非霍奇金淋巴瘤或急性白血病）或实体瘤（神经母细胞瘤或横纹肌肉瘤）患者，"
                "筛选期基线血尿酸＞7.5mg/dL[446μmol/L]（≥13岁）或"
                "＞6.5mg/dL[387μmol/L]（<13岁）；"
            ),
        },
        {
            "序号": "4",
            "评估内容": (
                "自愿并且能够签署知情同意书（8岁以上需患儿及法定监护人共签，"
                "8岁以下由父母或法定监护人签署即可）。"
            ),
        },
    ],
    "排除标准评估": [
        {"序号": "1", "评估内容": "诊断为急性早幼粒细胞白血病患者；"},
        {"序号": "2", "评估内容": "患有严重感染或活动性出血患者；"},
        {"序号": "3", "评估内容": "注射用重组尿酸氧化酶给药前72小时内接受别嘌呤醇；"},
        {"序号": "4", "评估内容": "既往接受过拉布立酶或其他尿酸氧化酶治疗患者；"},
        {
            "序号": "5",
            "评估内容": (
                "患者有尚未纠正的肝功能不全和肾功能不全（AST/ALT＞正常上限2.5倍，"
                "肌酐清除率＜60ml/(min·1.73m2)），或正在使用有肾毒性的药物"
                "（四环素类、氨基糖苷类、糖肽类、两性霉素B、阿昔洛韦、利福平等）；"
            ),
        },
        {"序号": "6", "评估内容": "有支气管哮喘或遗传性过敏性病史或患者处于超敏状态；"},
        {"序号": "7", "评估内容": "葡萄糖-6-磷酸脱氢酶（G6PD）缺陷患者；"},
        {"序号": "8", "评估内容": "有高铁血红蛋白综合症或其他引起溶血性贫血的疾病患者；"},
        {"序号": "9", "评估内容": "已知对注射用重组尿酸氧化酶及其他成分有既往过敏史者；"},
        {"序号": "10", "评估内容": "最近一个月（28天）内接种活疫苗者；"},
        {
            "序号": "11",
            "评估内容": (
                "乙型肝炎表面抗原（HBsAg）、HBeAg、丙肝抗体（HCV）、"
                "HIV抗体、梅毒抗体（TP-Ab）任一初筛阳性者；"
            ),
        },
        {"序号": "12", "评估内容": "初始筛选前28天或研究化合物7倍半衰期内参加过任何临床试验者；"},
        {"序号": "13", "评估内容": "给药前72h至治疗期结束前不能接受避免摄入富含嘌呤饮食者；"},
        {"序号": "14", "评估内容": "对已有月经初潮的患儿妊娠检查结果阳性者；"},
        {"序号": "15", "评估内容": "研究者认为不适合入组的其他情况。"},
    ],
}

SECONDARY_PROTOCOL_JSON: dict[str, object] = {
    "入选标准评估": [
        {"序号": "1", "评估内容": "年龄1~16岁经骨髓形态学及免疫分型确诊的急性淋巴细胞白血病患儿；"},
        {"序号": "2", "评估内容": "诱导缓解治疗结束达到完全缓解（CR），且签署知情同意书；"},
    ],
    "排除标准评估": [
        {"序号": "1", "评估内容": "存在未控制的活动性重度感染或中枢神经系统活动性出血；"},
        {"序号": "2", "评估内容": "重要脏器功能不全（ALT/AST＞3×ULN 或肌酐清除率＜60ml/min）。"},
    ],
}


async def _ensure_study(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    code: str,
    name: str,
    sponsor_name: str,
    principal_investigator: str,
) -> Study:
    study = (
        await db.execute(select(Study).where(Study.tenant_id == tenant_id, Study.code == code))
    ).scalar_one_or_none()
    if study is None:
        study = Study(
            tenant_id=tenant_id,
            code=code,
            name=name,
            sponsor_name=sponsor_name,
            principal_investigator=principal_investigator,
            strict_pii_redaction=True,
        )
        db.add(study)
        await db.flush()
    else:
        if not study.sponsor_name:
            study.sponsor_name = sponsor_name
        if not study.principal_investigator:
            study.principal_investigator = principal_investigator
    return study


async def _ensure_sites(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    study: Study,
    spec: list[tuple[str, str, str, str]],
) -> dict[str, Site]:
    result: dict[str, Site] = {}
    for code, name, coord, site_pi in spec:
        site = (
            await db.execute(select(Site).where(Site.study_id == study.id, Site.code == code))
        ).scalar_one_or_none()
        if site is None:
            site = Site(
                tenant_id=tenant_id,
                study_id=study.id,
                code=code,
                name=name,
                coordinator_name=coord,
                principal_investigator=site_pi,
            )
            db.add(site)
            await db.flush()
        elif not site.principal_investigator and site_pi:
            site.principal_investigator = site_pi
        result[code] = site
    return result


async def _ensure_memberships(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    study_id: uuid.UUID,
    user_map: dict[str, User],
    spec: list[tuple[str, uuid.UUID | None, str, bool]],
) -> None:
    for email, site_id, role, pii_view in spec:
        user = user_map[email]
        exists = (
            await db.execute(
                select(StudyMembership).where(
                    StudyMembership.user_id == user.id,
                    StudyMembership.study_id == study_id,
                    StudyMembership.site_id == site_id,
                )
            )
        ).scalar_one_or_none()
        if exists is None:
            db.add(
                StudyMembership(
                    tenant_id=tenant_id,
                    user_id=user.id,
                    study_id=study_id,
                    site_id=site_id,
                    role=role,
                    unredacted_pii_view=pii_view,
                )
            )


async def _ensure_criteria_version(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    study: Study,
    version_label: str,
    protocol_json: dict[str, object],
    status: str,
    admin_user: User,
    protocol_version: str | None = None,
) -> CriteriaVersion:
    version = (
        await db.execute(
            select(CriteriaVersion).where(
                CriteriaVersion.study_id == study.id,
                CriteriaVersion.version_label == version_label,
            )
        )
    ).scalar_one_or_none()
    if version is not None:
        if not version.protocol_version and protocol_version:
            version.protocol_version = protocol_version
        return version

    bundle = parse_assessment_table_json(protocol_json)
    version = CriteriaVersion(
        tenant_id=tenant_id,
        study_id=study.id,
        version_label=version_label,
        protocol_version=protocol_version,
        status=status,
        created_by=admin_user.id,
        published_at=datetime.now(UTC) if status == CriteriaVersionStatus.PUBLISHED.value else None,
    )
    db.add(version)
    await db.flush()
    for item in bundle.all_criteria:
        db.add(
            Criterion(
                version_id=version.id,
                code=item.code,
                criterion_type=item.criterion_type.value,
                sort_order=item.sort_order,
                text=item.text,
                evidence_policy=infer_evidence_policy(item.criterion_type.value, item.text),
                metadata_jsonb=dict(item.metadata),
            )
        )
    if status == CriteriaVersionStatus.PUBLISHED.value:
        inc_count = sum(
            1 for c in bundle.all_criteria if c.criterion_type == CriterionType.INCLUSION
        )
        exc_count = sum(
            1 for c in bundle.all_criteria if c.criterion_type == CriterionType.EXCLUSION
        )
        await record_audit_event(
            db,
            tenant_id=tenant_id,
            study_id=study.id,
            actor_user_id=admin_user.id,
            actor_name=admin_user.full_name,
            actor_role="租户管理员",
            action_code="CRITERIA_VERSION_PUBLISHED",
            action_label="发布并锁定入排标准",
            target_label=f"{study.code} · {version_label}",
            detail=f"导入入组审核评估表（{inc_count} 条入选 + {exc_count} 条排除）并锁定只读版本",
        )
    return version


async def _ensure_synthetic_case(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    study: Study,
    site: Site,
    screening_id: str,
    screening_date: date,
    derived_sex: str,
    derived_age_label: str,
    workflow_status: str,
    creator_id: uuid.UUID,
    criteria_version: CriteriaVersion | None = None,
    with_completed_run: bool = False,
    completed_days_ago: int = 1,
) -> ScreeningCase:
    """Create a synthetic zero-PHI screening case (and optional completed run) if missing."""
    case = (
        await db.execute(
            select(ScreeningCase).where(
                ScreeningCase.study_id == study.id,
                ScreeningCase.site_id == site.id,
                ScreeningCase.screening_id == screening_id,
                ScreeningCase.deleted_at.is_(None),
                ScreeningCase.workflow_status != CaseWorkflowStatus.DELETING.value,
            )
        )
    ).scalar_one_or_none()
    if case is None:
        case = ScreeningCase(
            tenant_id=tenant_id,
            study_id=study.id,
            site_id=site.id,
            screening_id=screening_id,
            screening_date=screening_date,
            icf_date=screening_date,
            workflow_status=workflow_status,
            derived_sex=derived_sex,
            derived_age_label=derived_age_label,
            created_by=creator_id,
        )
        db.add(case)
        await db.flush()

    if with_completed_run and criteria_version is not None:
        existing_run = (
            await db.execute(
                select(AssessmentRun).where(
                    AssessmentRun.case_id == case.id,
                    AssessmentRun.run_number == 1,
                )
            )
        ).scalar_one_or_none()
        if existing_run is None:
            completed_ts = datetime.now(UTC) - timedelta(days=completed_days_ago)
            run = AssessmentRun(
                tenant_id=tenant_id,
                study_id=study.id,
                site_id=site.id,
                case_id=case.id,
                run_number=1,
                criteria_version_id=criteria_version.id,
                criteria_version_label=criteria_version.version_label,
                protocol_version=criteria_version.protocol_version,
                status=AssessmentRunStatus.COMPLETED.value,
                llm_provider="mock",
                llm_model="synthetic-seed",
                overall_conclusion=(
                    OverallConclusion.ELIGIBLE_PRELIMINARY.value
                    if workflow_status == CaseWorkflowStatus.FINALIZED.value
                    else OverallConclusion.PENDING_REVIEW.value
                ),
                created_by=creator_id,
                started_at=completed_ts - timedelta(minutes=2),
                completed_at=completed_ts,
            )
            db.add(run)
            await db.flush()
            case.active_run_id = run.id
    return case


async def seed_dev_data() -> None:
    settings = get_settings()
    if settings.app_env == "production":
        raise RuntimeError("Development seed script cannot run when APP_ENV=production")

    seed_password = os.getenv("DEV_SEED_PASSWORD", "CraDev!2026")
    pw_hash = hash_password(seed_password)
    today = date.today()

    async with AsyncSessionLocal() as db:
        tenant = (
            await db.execute(
                select(Tenant).where(Tenant.code.in_([DEFAULT_TENANT_CODE, "ORG-PED-CN"]))
            )
        ).scalar_one_or_none()
        if tenant is None:
            tenant = Tenant(code=DEFAULT_TENANT_CODE, name=DEFAULT_TENANT_NAME)
            db.add(tenant)
            await db.flush()
        elif tenant.code == "ORG-PED-CN":
            tenant.code = DEFAULT_TENANT_CODE
            tenant.name = DEFAULT_TENANT_NAME

        users_spec = [
            ("admin@huadong-ped.org", "沈默", True),
            ("zhoulan.pm@huadong-ped.org", "周岚", False),
            ("linqing.cra@huadong-ped.org", "林清", False),
            ("chenning.crc@huadong-ped.org", "陈宁", False),
            ("auditor@huadong-ped.org", "顾衡", False),
        ]
        user_map: dict[str, User] = {}
        for email, full_name, is_admin in users_spec:
            user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
            if user is None:
                user = User(
                    tenant_id=tenant.id,
                    email=email,
                    full_name=full_name,
                    password_hash=pw_hash,
                    is_tenant_admin=is_admin,
                )
                db.add(user)
                await db.flush()
            user_map[email] = user

        admin_user = user_map["admin@huadong-ped.org"]
        crc_user = user_map["chenning.crc@huadong-ped.org"]

        # Study 1: Pediatric Hyperuricemia Phase III
        study1 = await _ensure_study(
            db,
            tenant_id=tenant.id,
            code="CT-2026-PED-04",
            name="儿科恶性肿瘤预防与治疗急性高尿酸血症 III 期多中心研究",
            sponsor_name="华东儿科生物制药有限公司",
            principal_investigator="张明远 主任医师",
        )
        s1_sites = await _ensure_sites(
            db,
            tenant_id=tenant.id,
            study=study1,
            spec=[
                ("Site 01", "京津儿童血液中心", "周敏 (CRC)", "王志远 主任医师"),
                ("Site 02", "华东儿童医学中心", "陈宁 (CRC)", "李明华 主任医师"),
                ("Site 03", "华南妇儿临床中心", "吴越 (CRC)", "赵景行 副主任医师"),
            ],
        )
        await _ensure_memberships(
            db,
            tenant_id=tenant.id,
            study_id=study1.id,
            user_map=user_map,
            spec=[
                ("admin@huadong-ped.org", None, StudyRole.ADMIN.value, False),
                ("zhoulan.pm@huadong-ped.org", None, StudyRole.PM.value, False),
                ("linqing.cra@huadong-ped.org", s1_sites["Site 02"].id, StudyRole.CRA.value, False),
                ("chenning.crc@huadong-ped.org", s1_sites["Site 02"].id, StudyRole.CRC.value, True),
                ("auditor@huadong-ped.org", None, StudyRole.AUDITOR.value, False),
            ],
        )
        v21 = await _ensure_criteria_version(
            db,
            tenant_id=tenant.id,
            study=study1,
            version_label="V2.1",
            protocol_version="V2.1",
            protocol_json=DEFAULT_PROTOCOL_JSON,
            status=CriteriaVersionStatus.PUBLISHED.value,
            admin_user=admin_user,
        )
        s1_cases = [
            (
                "Site 01",
                "S01-DEMO01",
                5,
                "男",
                "8岁5月",
                CaseWorkflowStatus.FINALIZED.value,
                True,
                3,
            ),
            ("Site 02", "S02-DEMO01", 2, "男", "9岁3月", CaseWorkflowStatus.OPEN.value, True, 1),
            ("Site 02", "S02-DEMO02", 1, "女", "11岁8月", CaseWorkflowStatus.OPEN.value, False, 1),
            (
                "Site 02",
                "S02-DEMO03",
                4,
                "男",
                "6岁1月",
                CaseWorkflowStatus.FINALIZED.value,
                True,
                2,
            ),
            ("Site 03", "S03-DEMO01", 1, "女", "7岁4月", CaseWorkflowStatus.OPEN.value, False, 1),
        ]
        for site_code, sid, days_ago, sex, age_lbl, wf, has_run, run_ago in s1_cases:
            await _ensure_synthetic_case(
                db,
                tenant_id=tenant.id,
                study=study1,
                site=s1_sites[site_code],
                screening_id=sid,
                screening_date=today - timedelta(days=days_ago),
                derived_sex=sex,
                derived_age_label=age_lbl,
                workflow_status=wf,
                creator_id=crc_user.id if site_code == "Site 02" else admin_user.id,
                criteria_version=v21 if has_run else None,
                with_completed_run=has_run,
                completed_days_ago=run_ago,
            )

        # Study 2: Pediatric ALL Consolidation Screening
        study2 = await _ensure_study(
            db,
            tenant_id=tenant.id,
            code="CT-2026-HEM-09",
            name="儿童急性淋巴细胞白血病巩固期入组筛选研究",
            sponsor_name="康润医药研发中心",
            principal_investigator="陈思远 主任医师",
        )
        s2_sites = await _ensure_sites(
            db,
            tenant_id=tenant.id,
            study=study2,
            spec=[
                ("Site 01", "京津儿童血液中心", "刘晓 (CRC)", "孙国栋 主任医师"),
                ("Site 02", "华东儿童医学中心", "陈宁 (CRC)", ""),
            ],
        )
        await _ensure_memberships(
            db,
            tenant_id=tenant.id,
            study_id=study2.id,
            user_map=user_map,
            spec=[
                ("admin@huadong-ped.org", None, StudyRole.ADMIN.value, False),
                ("zhoulan.pm@huadong-ped.org", None, StudyRole.PM.value, False),
                ("linqing.cra@huadong-ped.org", s2_sites["Site 02"].id, StudyRole.CRA.value, False),
                ("auditor@huadong-ped.org", None, StudyRole.AUDITOR.value, False),
            ],
        )
        v10 = await _ensure_criteria_version(
            db,
            tenant_id=tenant.id,
            study=study2,
            version_label="V1.0",
            protocol_json=SECONDARY_PROTOCOL_JSON,
            status=CriteriaVersionStatus.PUBLISHED.value,
            admin_user=admin_user,
        )
        await _ensure_synthetic_case(
            db,
            tenant_id=tenant.id,
            study=study2,
            site=s2_sites["Site 01"],
            screening_id="H01-DEMO01",
            screening_date=today - timedelta(days=3),
            derived_sex="女",
            derived_age_label="10岁2月",
            workflow_status=CaseWorkflowStatus.FINALIZED.value,
            creator_id=admin_user.id,
            criteria_version=v10,
            with_completed_run=True,
            completed_days_ago=2,
        )
        await _ensure_synthetic_case(
            db,
            tenant_id=tenant.id,
            study=study2,
            site=s2_sites["Site 02"],
            screening_id="H02-DEMO01",
            screening_date=today - timedelta(days=1),
            derived_sex="男",
            derived_age_label="5岁9月",
            workflow_status=CaseWorkflowStatus.OPEN.value,
            creator_id=admin_user.id,
        )

        # Study 3: High-Risk Neuroblastoma Phase II (Admin & PM only)
        study3 = await _ensure_study(
            db,
            tenant_id=tenant.id,
            code="CT-2026-NEU-12",
            name="高危神经母细胞瘤免疫维持治疗 II 期临床研究",
            sponsor_name="星辰生物医药有限公司",
            principal_investigator="高明哲 教授",
        )
        s3_sites = await _ensure_sites(
            db,
            tenant_id=tenant.id,
            study=study3,
            spec=[("Site 01", "华东儿童医学中心", "郑岚 (CRC)", "高明哲 教授")],
        )
        await _ensure_memberships(
            db,
            tenant_id=tenant.id,
            study_id=study3.id,
            user_map=user_map,
            spec=[
                ("admin@huadong-ped.org", None, StudyRole.ADMIN.value, False),
                ("zhoulan.pm@huadong-ped.org", None, StudyRole.PM.value, False),
            ],
        )
        await _ensure_criteria_version(
            db,
            tenant_id=tenant.id,
            study=study3,
            version_label="V1.0-draft",
            protocol_json=SECONDARY_PROTOCOL_JSON,
            status=CriteriaVersionStatus.DRAFT.value,
            admin_user=admin_user,
        )
        await _ensure_synthetic_case(
            db,
            tenant_id=tenant.id,
            study=study3,
            site=s3_sites["Site 01"],
            screening_id="N01-DEMO01",
            screening_date=today,
            derived_sex="女",
            derived_age_label="4岁11月",
            workflow_status=CaseWorkflowStatus.OPEN.value,
            creator_id=admin_user.id,
        )

        await db.commit()
        print(
            f"SEED_OK: {DEFAULT_TENANT_CODE} / 3 studies "
            "(CT-2026-PED-04, CT-2026-HEM-09, CT-2026-NEU-12)"
        )


if __name__ == "__main__":
    asyncio.run(seed_dev_data())
