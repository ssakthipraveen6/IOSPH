import { NAV, type NavItem } from "./nav";
import { useBootstrap } from "./useBootstrap";

/**
 * Which menu items are on: the UI phase and views switched off on the Features page,
 * read from /api/bootstrap. Props passed in (tests) win over the fetched values.
 */
export function useNavConfig(maxPhase?: number, viewsOff?: string[]) {
  const needsBootstrap = maxPhase === undefined || viewsOff === undefined;
  const boot = useBootstrap(needsBootstrap);

  return {
    maxPhase: maxPhase ?? boot.data?.ui_max_phase ?? 1,
    viewsOff: new Set(viewsOff ?? boot.data?.views_off ?? []),
  };
}

/** Every page a user can open now, with its menu group, in menu order. */
export function openPages(maxPhase: number, viewsOff: Set<string>): (NavItem & { group: string })[] {
  return NAV.flatMap((g) =>
    g.items
      .filter((i) => i.phase <= maxPhase && !viewsOff.has(i.id))
      .map((i) => ({ ...i, group: g.group }))
  );
}
