import { useEffect, useLayoutEffect, useState } from "react";

const LEGACY_ROUTES = {
  "#check": "/verify",
  "#career": "/verify#career",
  "#history": "/history",
};

function readLocation() {
  const { pathname, hash } = window.location;
  const path = pathname.replace(/\/$/, "") || "/";
  return path === "/" ? (LEGACY_ROUTES[hash] ?? path + hash) : path + hash;
}

export function usePageRoute() {
  const [location, setLocation] = useState(readLocation);
  const [path, anchor] = location.split("#", 2);
  const page = path === "/verify" ? "verify" : path === "/history" ? "history" : "home";

  const navigate = (href) => {
    if (readLocation() === href) {
      if (anchor) document.getElementById(anchor)?.scrollIntoView();
      else window.scrollTo(0, 0);
      return;
    }
    window.history.pushState(null, "", href);
    setLocation(readLocation());
  };

  useEffect(() => {
    if (window.location.pathname === "/" && LEGACY_ROUTES[window.location.hash]) {
      window.history.replaceState(null, "", readLocation());
    }
    const sync = () => setLocation(readLocation());
    window.addEventListener("popstate", sync);
    window.addEventListener("hashchange", sync);
    return () => {
      window.removeEventListener("popstate", sync);
      window.removeEventListener("hashchange", sync);
    };
  }, []);

  useLayoutEffect(() => {
    const section = anchor && document.getElementById(anchor);
    if (section) section.scrollIntoView();
    else window.scrollTo(0, 0);
  }, [page, anchor]);

  return { page, anchor, navigate };
}
