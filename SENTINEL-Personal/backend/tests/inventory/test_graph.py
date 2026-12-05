from sentinel.inventory.graph import DependencyGraph


def test_impacted_walks_up_to_apps(example_inventory):
    g = DependencyGraph(example_inventory)
    assert g.impacted("jenkins/db") >= {"jenkins/controller-1", "jenkins/controller-2", "app:jenkins"}


def test_cross_app_dependency(example_two_apps):
    assert "app:jenkins" in DependencyGraph(example_two_apps).impacted("artifactory/vip")


def test_depends_on_returns_transitive_dependencies(example_inventory):
    g = DependencyGraph(example_inventory)
    assert g.depends_on("jenkins/url") >= {"jenkins/vip"}
