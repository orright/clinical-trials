"""Central SQLAlchemy ORM model registration for standalone entrypoints (worker, Alembic)."""


def register_all_models() -> None:
    """Import every ORM model module so all ForeignKey targets exist in Base.metadata."""
    from app.audit import models as _audit_models  # noqa: F401
    from app.auth import models as _auth_models  # noqa: F401
    from app.cases import models as _cases_models  # noqa: F401
    from app.privacy import models as _privacy_models  # noqa: F401
    from app.projects import models as _projects_models  # noqa: F401
    from app.workflow_engine import models as _workflow_models  # noqa: F401
