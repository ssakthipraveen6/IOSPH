from collections import defaultdict, deque

from sentinel.inventory.loader import Inventory


class DependencyGraph:
    """Directed dependency graph over components and applications."""

    def __init__(self, inventory: Inventory) -> None:
        self._inventory = inventory
        self._forward: dict[str, set[str]] = defaultdict(set)
        self._reverse: dict[str, set[str]] = defaultdict(set)

        for cid, comp in inventory.components.items():
            for dep in comp.depends_on:
                self._forward[cid].add(dep)
                self._reverse[dep].add(cid)

    def depends_on(self, component_id: str) -> set[str]:
        """Return all transitive dependencies of component_id."""
        visited: set[str] = set()
        queue = deque(self._forward.get(component_id, ()))
        while queue:
            cur = queue.popleft()
            if cur in visited:
                continue
            visited.add(cur)
            queue.extend(self._forward.get(cur, ()))
        return visited

    def impacted(self, component_id: str) -> set[str]:
        """Return all components that transitively depend on component_id, plus 'app:<id>'."""
        visited: set[str] = set()
        queue = deque(self._reverse.get(component_id, ()))
        while queue:
            cur = queue.popleft()
            if cur in visited:
                continue
            visited.add(cur)
            queue.extend(self._reverse.get(cur, ()))

        apps = {f"app:{cid.split('/', 1)[0]}" for cid in visited}
        if "/" in component_id and component_id in self._inventory.components:
            apps.add(f"app:{component_id.split('/', 1)[0]}")
        return visited | apps
