"""Import every ORM model so Base.metadata is complete (used by Alembic and create_all)."""

import sentinel.actions.runner  # noqa: F401
import sentinel.alerts.engine  # noqa: F401
import sentinel.alerts.rules  # noqa: F401
import sentinel.api.auth  # noqa: F401
import sentinel.api.dashboards  # noqa: F401
import sentinel.approvals.requests  # noqa: F401
import sentinel.audit  # noqa: F401
import sentinel.changes_store  # noqa: F401
import sentinel.correlate.engine  # noqa: F401
import sentinel.correlate.missed  # noqa: F401
import sentinel.fleet  # noqa: F401
import sentinel.inventory.links  # noqa: F401
import sentinel.issues.models  # noqa: F401
import sentinel.itsm.models  # noqa: F401
import sentinel.maintenance  # noqa: F401
import sentinel.oncall.rota  # noqa: F401
import sentinel.packs.facts  # noqa: F401
import sentinel.predict.store  # noqa: F401
import sentinel.security.scan  # noqa: F401
import sentinel.settings_store  # noqa: F401
import sentinel.jobs.db_jobs  # noqa: F401
import sentinel.logs.saved  # noqa: F401
import sentinel.event_intake  # noqa: F401
import sentinel.predict.model_state  # noqa: F401
import sentinel.renewals  # noqa: F401
import sentinel.subscriptions  # noqa: F401
