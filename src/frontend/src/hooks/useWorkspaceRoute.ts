import { useEffect, useState } from "react";
import { parseWorkspaceRoute } from "../workspaceRoutes";

export function useWorkspaceRoute() {
  const [route, setRoute] = useState(() => ({
    ...parseWorkspaceRoute(window.location.href),
    navigationId: 0,
  }));
  useEffect(() => {
    const update = () => {
      const next = parseWorkspaceRoute(window.location.href);
      setRoute((previous) => ({
        ...next,
        navigationId: previous.navigationId + 1,
      }));
    };
    window.addEventListener("popstate", update);
    window.addEventListener("workspace:navigate", update);
    return () => {
      window.removeEventListener("popstate", update);
      window.removeEventListener("workspace:navigate", update);
    };
  }, []);
  return route;
}
