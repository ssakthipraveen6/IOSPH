DEMO_DATA: dict[str, dict] = {
    "health": {
        "apps": [{"app_id": "jenkins", "status": "warning", "counts": {"healthy": 5, "warning": 1, "critical": 0, "no_data": 0, "maintenance": 0}, "worst": ["jenkins/vip"]}],
        "issues": [{"component_id": "jenkins/vip", "status": "warning", "reason": "Pool members degraded"}],
        "degraded": False,
    },
    "topology": {
        "apps": [{"app": "jenkins", "name": "CloudBees Jenkins", "status": "warning", "layers": {"edge": [], "hosts": [], "data": [], "custom": []}}],
        "edges": [],
        "problems": [],
    },
    "apps": {"apps": [{"app": "jenkins", "name": "CloudBees Jenkins", "owner_group": "devops-platform", "status": "warning", "components": 6}]},
    "hosts": {"hosts": [{"host": "jnk-ctl-01", "app": "jenkins", "status": "healthy", "site": "primary", "not_in_inventory": False}]},
    "databases": {"databases": [{"id": "jenkins/db", "app": "jenkins", "engine": "postgresql", "status": "healthy"}]},
    "checks": {"checks": [{"id": "jenkins/url", "name": "Jenkins Web UI", "kind": "url", "status": "healthy", "success_24h_pct": 99.9}]},
    "problems": {"problems": []},
    "changes": {"changes": [], "timeline": []},
    "management": {"days": 30, "apps": [{"app": "jenkins", "incidents": 1, "changes": 3, "availability_pct": 99.95, "mttr_minutes": 18.0}]},
    "slos": {"slos": [{"app": "jenkins", "objective": 99.9, "sli": 99.95, "budget_left_pct": 50.0}]},
    "status": {"tools": [{"app": "jenkins", "name": "CloudBees Jenkins", "status": "warning"}], "current_problems": [], "planned_maintenance": []},
}
