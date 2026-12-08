"""Idempotent development seeder for M1 local PostgreSQL verification.

Strictly prohibited in production (`APP_ENV == 'production'`).
Uses synthetic institutional accounts and the frozen 19-item protocol criteria.
"""

import asyncio
import os
from datetime import UTC, datetime

from sqlalchemy import select

from app.audit.service import record_audit_event
from app.auth.models import Organization, User
from app.auth.security import hash_password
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
from app.schemas.criteria import parse_assessment_table_json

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


async def seed_dev_data() -> None:
    settings = get_settings()
    if settings.app_env == "production":
        raise RuntimeError("Development seed script cannot run when APP_ENV=production")

    seed_password = os.getenv("DEV_SEED_PASSWORD", "CraDev!2026")
    pw_hash = hash_password(seed_password)

    async with AsyncSessionLocal() as db:
        org = (
            await db.execute(select(Organization).where(Organization.code == "ORG-PED-CN"))
        ).scalar_one_or_none()
        if org is None:
            org = Organization(code="ORG-PED-CN", name="华东儿科临床研究联盟")
            db.add(org)
            await db.flush()

        users_spec = [
            ("admin@huadong-ped.org", "沈默", True),
            ("linqing.cra@huadong-ped.org", "林清", False),
            ("chenning.crc@huadong-ped.org", "陈宁", False),
            ("auditor@huadong-ped.org", "顾衡", False),
        ]
        user_map: dict[str, User] = {}
        for email, full_name, is_admin in users_spec:
            user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
            if user is None:
                user = User(
                    org_id=org.id,
                    email=email,
                    full_name=full_name,
                    password_hash=pw_hash,
                    is_org_admin=is_admin,
                )
                db.add(user)
                await db.flush()
            user_map[email] = user

        study = (
            await db.execute(
                select(Study).where(Study.org_id == org.id, Study.code == "CT-2026-PED-04")
            )
        ).scalar_one_or_none()
        if study is None:
            study = Study(
                org_id=org.id,
                code="CT-2026-PED-04",
                name="儿科恶性肿瘤预防与治疗急性高尿酸血症 III 期多中心研究",
                strict_pii_redaction=True,
            )
            db.add(study)
            await db.flush()

        sites_spec = [
            ("Site 01", "京津儿童血液中心", "周敏 (CRC)"),
            ("Site 02", "华东儿童医学中心", "陈宁 (CRC)"),
            ("Site 03", "华南妇儿临床中心", "吴越 (CRC)"),
        ]
        site_map: dict[str, Site] = {}
        for code, name, coord in sites_spec:
            site = (
                await db.execute(select(Site).where(Site.study_id == study.id, Site.code == code))
            ).scalar_one_or_none()
            if site is None:
                site = Site(
                    org_id=org.id,
                    study_id=study.id,
                    code=code,
                    name=name,
                    coordinator_name=coord,
                )
                db.add(site)
                await db.flush()
            site_map[code] = site

        memberships_spec = [
            ("admin@huadong-ped.org", None, StudyRole.ADMIN.value, False),
            ("linqing.cra@huadong-ped.org", site_map["Site 02"].id, StudyRole.CRA.value, False),
            ("chenning.crc@huadong-ped.org", site_map["Site 02"].id, StudyRole.CRC.value, True),
            ("auditor@huadong-ped.org", None, StudyRole.AUDITOR.value, False),
        ]
        for email, site_id, role, pii_view in memberships_spec:
            user = user_map[email]
            exists = (
                await db.execute(
                    select(StudyMembership).where(
                        StudyMembership.user_id == user.id,
                        StudyMembership.study_id == study.id,
                        StudyMembership.site_id == site_id,
                    )
                )
            ).scalar_one_or_none()
            if exists is None:
                db.add(
                    StudyMembership(
                        org_id=org.id,
                        user_id=user.id,
                        study_id=study.id,
                        site_id=site_id,
                        role=role,
                        unredacted_pii_view=pii_view,
                    )
                )
        await db.flush()

        version = (
            await db.execute(
                select(CriteriaVersion).where(
                    CriteriaVersion.study_id == study.id,
                    CriteriaVersion.version_label == "V2.1",
                )
            )
        ).scalar_one_or_none()
        if version is None:
            bundle = parse_assessment_table_json(DEFAULT_PROTOCOL_JSON)
            version = CriteriaVersion(
                org_id=org.id,
                study_id=study.id,
                version_label="V2.1",
                status=CriteriaVersionStatus.PUBLISHED.value,
                created_by=user_map["admin@huadong-ped.org"].id,
                published_at=datetime.now(UTC),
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
            await record_audit_event(
                db,
                org_id=org.id,
                study_id=study.id,
                actor_user_id=user_map["admin@huadong-ped.org"].id,
                actor_name="沈默",
                actor_role="项目管理员",
                action_code="CRITERIA_VERSION_PUBLISHED",
                action_label="发布并锁定入排标准",
                target_label="CT-2026-PED-04 · V2.1",
                detail="导入入组审核评估表（4 条入选 + 15 条排除）并锁定只读版本",
            )

        await db.commit()
        print("SEED_OK: ORG-PED-CN / CT-2026-PED-04 / V2.1 (19 criteria)")


if __name__ == "__main__":
    asyncio.run(seed_dev_data())
