import {
  Activity,
  ArrowDownToLine,
  ChevronLeft,
  ChevronRight,
  ChevronsUpDown,
  CircleHelp,
  FileInput,
  GitMerge,
  House,
  Monitor,
  Moon,
  Settings,
  Sun,
} from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";

import { listRecentReconciliationRuns } from "../api/reconciliation";
import { useAuth } from "../auth/useAuth";
import { PeriodProvider } from "../contexts/PeriodContext";
import { usePeriod } from "../contexts/usePeriod";
import { gsap, motionAllowed, revealChildren } from "../theme/motion";
import { useTheme } from "../theme/theme";
import type { ThemePreference } from "../theme/theme";
import { CapabilityNavLink } from "./CapabilityNavLink";
import { ErrorBoundary } from "./ErrorBoundary";
import type { Capability } from "../auth/session";

const mainNavigation = [
  { to: "/home", label: "Home", icon: House, motion: "home" },
  { to: "/ingestion", label: "Ingestion", icon: FileInput, motion: "ingest" },
  { to: "/mapping", label: "Mapping", icon: GitMerge, motion: "map" },
  { to: "/reconciliation", label: "Reconciliation", icon: ArrowDownToLine, motion: "recon" },
  { to: "/health", label: "System Health", icon: Activity, motion: "health" },
];

const themeOptions: ReadonlyArray<[ThemePreference, string, typeof Sun]> = [
  ["light", "Light theme", Sun],
  ["dark", "Dark theme", Moon],
  ["system", "Match system theme", Monitor],
];

const COLLAPSE_KEY = "rb-sidebar-collapsed";

function readCollapsed(): boolean {
  try { return window.localStorage.getItem(COLLAPSE_KEY) === "1"; } catch { return false; }
}

/** Moves a YYYY-MM period by whole months. */
function shiftPeriod(period: string, months: number): string {
  const year = Number(period.slice(0, 4));
  const month = Number(period.slice(5, 7)) - 1 + months;
  const date = new Date(year, month, 1);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
}

export function AppShell() {
  return <PeriodProvider><AppShellContent /></PeriodProvider>;
}

function AppShellContent() {
  const { user, signOut } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const { period, setPeriod } = usePeriod();
  const { preference, setPreference } = useTheme();
  const [activeRuns, setActiveRuns] = useState<string[]>([]);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [scrolled, setScrolled] = useState(false);
  const [motionOn, setMotionOn] = useState(() => document.documentElement.dataset["motion"] !== "reduce");
  const navRef = useRef<HTMLElement>(null);
  const indicatorRef = useRef<HTMLSpanElement>(null);
  const contentRef = useRef<HTMLElement>(null);

  useEffect(() => {
    let cancelled = false;
    const refresh = () => {
      void listRecentReconciliationRuns().then((runs) => {
        if (!cancelled) setActiveRuns(runs.filter((run) => run.status === "queued" || run.status === "running").map((run) => run.id));
      }).catch(() => undefined);
    };
    refresh();
    const timer = window.setInterval(refresh, 5000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, []);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 4);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // Sliding highlight behind the active navigation item.
  useLayoutEffect(() => {
    const nav = navRef.current;
    const indicator = indicatorRef.current;
    if (!nav || !indicator) return;
    const active = nav.querySelector<HTMLElement>(".nav-link.is-active");
    if (!active) { gsap.to(indicator, { autoAlpha: 0, duration: 0.2 }); return; }
    const target = { y: active.offsetTop, height: active.offsetHeight, autoAlpha: 1 };
    if (motionAllowed() && Number(gsap.getProperty(indicator, "opacity")) > 0) {
      gsap.to(indicator, { ...target, duration: 0.6, ease: "expo.out" });
    } else {
      gsap.set(indicator, target);
    }
  }, [location.pathname, collapsed]);

  // The newly active icon plays its own little move.
  useEffect(() => {
    const icon = navRef.current?.querySelector<SVGElement>(".nav-link.is-active svg");
    if (!icon || !motionAllowed()) return;
    gsap.fromTo(icon, { scale: 0.88, autoAlpha: 0.4 }, { scale: 1, autoAlpha: 1, duration: 0.7, ease: "expo.out", clearProps: "transform,opacity,visibility" });
  }, [location.pathname]);

  // Labels fade and slide when the sidebar folds or opens.
  const lastCollapsed = useRef(collapsed);
  useLayoutEffect(() => {
    if (lastCollapsed.current === collapsed) return;
    lastCollapsed.current = collapsed;
    const sidebar = navRef.current?.closest(".sidebar");
    if (!sidebar || !motionAllowed()) return;
    const labels = sidebar.querySelectorAll(".nav-link > span, .help-link > span, .brand-lockup > div:last-child, .sidebar-section-label, .user-menu-label, .environment-pill > span:last-child");
    const icons = sidebar.querySelectorAll(".nav-link svg, .help-link svg, .avatar");
    if (!collapsed) gsap.fromTo(labels, { autoAlpha: 0, x: -6 }, { autoAlpha: 1, x: 0, duration: 0.45, ease: "expo.out", stagger: 0.02, delay: 0.14, clearProps: "all" });
    gsap.fromTo(icons, { autoAlpha: 0.5 }, { autoAlpha: 1, duration: 0.5, ease: "power2.out", clearProps: "opacity,visibility" });
  }, [collapsed]);

  // Page entrance on every route change.
  useLayoutEffect(() => {
    revealChildren(contentRef.current);
    window.scrollTo?.({ top: 0 });
  }, [location.pathname]);

  if (!user) return null;

  const toggleCollapsed = () => {
    setCollapsed((current) => {
      const next = !current;
      try { window.localStorage.setItem(COLLAPSE_KEY, next ? "1" : "0"); } catch { /* storage blocked */ }
      return next;
    });
  };

  const handleSignOut = async () => {
    try {
      await signOut();
    } catch {
      // Session state is cleared even when the server cannot be reached.
    } finally {
      navigate("/login", { replace: true });
    }
  };

  const live = activeRuns.length > 0;
  const toggleMotion = () => {
    const next = !motionOn;
    document.documentElement.dataset["motion"] = next ? "full" : "reduce";
    try { window.localStorage.setItem("rb-motion", next ? "full" : "reduce"); } catch { /* storage blocked */ }
    setMotionOn(next);
  };

  return (
    <div className={`app-frame${collapsed ? " is-collapsed" : ""}`}>
      <aside className="sidebar" aria-label="Workspace sidebar">
        <div className="sidebar-top">
          <div className="brand-lockup">
            <div>
              <div className="brand-name">ReconBench</div>
              <div className="brand-caption">Finance operations</div>
            </div>
          </div>
          <button className="sidebar-collapse" type="button" onClick={toggleCollapsed} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} aria-expanded={!collapsed}>
            <ChevronLeft size={17} aria-hidden="true" />
          </button>
        </div>

        <div className="sidebar-section-label">Workspace</div>
        <nav className="main-nav has-indicator" aria-label="Main navigation" ref={navRef}>
          <span className="nav-indicator" ref={indicatorRef} aria-hidden="true" />
          {mainNavigation.map(({ to, label, icon: Icon, motion }) => (
            <NavLink className={({ isActive }) => `nav-link${isActive ? " is-active" : ""}`} data-motion={motion} key={to} to={to} title={collapsed ? label : undefined}>
              <Icon size={19} strokeWidth={1.75} aria-hidden="true" />
              <span>{label}</span>
              {to === "/reconciliation" && live ? <span className="nav-badge" aria-hidden="true">{activeRuns.length}</span> : null}
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-spacer" />
        <div className="sidebar-footer">
          <div className="environment-pill"><span className="environment-dot" /> <span>Local workspace</span></div>
          <CapabilityNavLink
            to="/settings"
            label="Settings"
            capability="settings.change"
            capabilities={user.capabilities as Capability[]}
            icon={Settings}
          />
          <button className="help-link" type="button">
            <CircleHelp size={18} strokeWidth={1.75} aria-hidden="true" />
            <span>Help and guidance</span>
          </button>
          <details className="user-menu">
            <summary aria-label={`${user.name}, ${user.role}`}>
              <span className="avatar" aria-hidden="true">{user.name.trim().slice(0, 2).toUpperCase()}</span>
              <span className="user-menu-label">
                <strong>{user.name}</strong>
                <small>{user.role.replaceAll("_", " ")}</small>
              </span>
              <ChevronsUpDown size={15} aria-hidden="true" />
            </summary>
            <div className="user-menu-popover">
              <strong>{user.name}</strong>
              <span>{user.role.replaceAll("_", " ")}</span>
              <button className="motion-toggle" type="button" role="switch" aria-checked={motionOn} onClick={toggleMotion}>
                <span>Animations</span><span className="motion-switch" aria-hidden="true"><span /></span>
              </button>
              <button className="button user-menu-signout" type="button" onClick={() => void handleSignOut()}>
                Sign out
              </button>
            </div>
          </details>
        </div>
      </aside>

      <div className="workspace">
        <header className={`topbar${scrolled ? " is-scrolled" : ""}`}>
          <div className="topbar-left">
            <div className="period-picker" aria-label="Current reconciliation period">
              <span className="period-label">Period</span>
              <button className="period-step" type="button" aria-label="Previous month" onClick={() => setPeriod(shiftPeriod(period, -1))}><ChevronLeft size={16} aria-hidden="true" /></button>
              <input className="period-button" type="month" aria-label="Select invoice date period" value={period} onChange={(event) => setPeriod(event.currentTarget.value)} />
              <button className="period-step" type="button" aria-label="Next month" onClick={() => setPeriod(shiftPeriod(period, 1))}><ChevronRight size={16} aria-hidden="true" /></button>
            </div>
          </div>
          <div className="topbar-right">
            <details className="job-status-menu">
              <summary className={`job-status${live ? " is-live" : ""}`}>
                {live ? <span className="live-dot" aria-hidden="true" /> : <Activity size={15} aria-hidden="true" />}
                {live ? `${activeRuns.length} run${activeRuns.length === 1 ? "" : "s"} active` : "No active runs"}
              </summary>
              <div className="job-status-popover">
                {live ? activeRuns.map((runId) => <NavLink key={runId} to={`/reconciliation?run_id=${encodeURIComponent(runId)}`}>Reconciliation run {runId.slice(0, 8)}</NavLink>) : <span>No queued or running reconciliation jobs.</span>}
              </div>
            </details>
            <div className="theme-switch" role="group" aria-label="Theme">
              {themeOptions.map(([value, label, Icon]) => (
                <button key={value} type="button" data-motion={value} aria-label={label} title={label} aria-pressed={preference === value} onClick={(event) => { const box = event.currentTarget.getBoundingClientRect(); setPreference(value, { x: box.left + box.width / 2, y: box.top + box.height / 2 }); }}>
                  <Icon size={15} aria-hidden="true" />
                </button>
              ))}
            </div>
          </div>
        </header>
        <main className="page-content" ref={contentRef}><ErrorBoundary resetKey={location.pathname}><Outlet /></ErrorBoundary></main>
      </div>
    </div>
  );
}
