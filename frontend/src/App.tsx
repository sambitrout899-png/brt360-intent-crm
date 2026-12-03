import TrainingPage from "./pages/TrainingPage";
import AssessmentPage from "./pages/AssessmentPage";
import ParticipantPortal from "./pages/training/ParticipantPortal";
import CustomerPortal from "./pages/portal/CustomerPortal";
import FieldApp from "./pages/mobile/FieldApp";
import { LearningPage } from "./pages/training/LearningPages";
import { LEARNING_PAGES } from "./pages/training/learningMeta";
import type { LearningPageKey } from "./pages/training/learningMeta";
import { useCallback, useEffect, useMemo, useState } from "react";
import IntentDrawer from "./components/IntentDrawer";
import { ApprovalBell, LoginApprovals, NoticeTicker } from "./components/NoticeBar";
import PaneKit from "./components/layout/PaneKit";
import ColumnResize from "./components/layout/ColumnResize";
import GlobalSearch from "./components/search/GlobalSearch";
import PageFind, { onSearchRequest } from "./components/search/PageFind";
import RecordPanel from "./components/RecordPanel";
import AboutRecordModal from "./components/AboutRecordModal";
import AccountSecurity from "./components/shell/AccountSecurity";
import IdleWatch from "./components/shell/IdleWatch";
import { BrtEmblem, BrtFooter, PoweredByBrt } from "./components/shell/BrtBrand";
import NavIcon from "./components/shell/NavIcon";
import CreateMenu from "./components/shell/CreateMenu";
import PopupMessages from "./components/shell/PopupMessages";
import Configure360Studio from "./pages/customer360/Configure360Studio";
import AdminPage from "./pages/AdminPage";
import AnalyticsPage from "./pages/AnalyticsPage";
import AuditLogPage from "./pages/AuditLogPage";
import ArchitecturePage from "./pages/ArchitecturePage";
import CatalogPage from "./pages/CatalogPage";
import CustomerPage from "./pages/CustomerPage";
import DashboardPage from "./pages/DashboardPage";
import FieldServicePage from "./pages/FieldServicePage";
import IntentCommandBar from "./pages/IntentCommandBar";
import InventoryPage from "./pages/InventoryPage";
import LoginPage from "./pages/LoginPage";
import MobilePage from "./pages/MobilePage";
import BulkOrdersPage from "./pages/BulkOrdersPage";
import MaterialsPage from "./pages/MaterialsPage";
import GisPage from "./pages/GisPage";
import PerformancePage from "./pages/PerformancePage";
import CampaignsPage from "./pages/CampaignsPage";
import CsrDeskPage from "./pages/CsrDeskPage";
import ServiceManagementPage from "./pages/ServiceManagementPage";
import MyWorkPage from "./pages/MyWorkPage";
import OrdersPage from "./pages/OrdersPage";
import PipelinePage from "./pages/PipelinePage";
import PlatformAdminPage from "./pages/PlatformAdminPage";
import { UserThemeButton } from "./components/ThemePicker";
import { applyOrganizationTheme } from "./theme";
import { setLayout, toggleGroup, useLayout } from "./layoutPrefs";
import RecordsPage from "./pages/RecordsPage";
import { currentUser, getAccessToken, getBranding, getWorkContext, intentCatalog, logout, myAccess, setWorkContext, UnauthorizedError } from "./api/client";
import { keepMobileUser, keptMobileUser } from "./pages/mobile/api";
import { ENTITY_LABELS } from "./api/types";
import type { Branding, CurrentUser, EntityType, MyAccess } from "./api/types";
import { WorkspaceContext } from "./workspace";
import EnvironmentBadge from "./components/shell/EnvironmentBadge";

type Tab = "training" | LearningPageKey | "dashboard" | "mywork" | "csr" | "customer" | "pipeline" | "campaigns" | "orders" | "tickets" | "field" | "inventory" | "mobile" | "bulk_orders" | "materials" | "gis" | "performance" | "catalog" | "analytics" | "records" | "intent" | "audit" | "architecture" | "admin";

const TABS: { id: Tab; label: string; group: string }[] = [
  { id: "training", label: "Learning home", group: "Learning" },
  ...LEARNING_PAGES.map((p) => ({ id: p.id, label: p.label, group: "Learning" })),
  { id: "dashboard", label: "Dashboard", group: "Workspace" },
  { id: "mywork", label: "My Work", group: "Workspace" },
  { id: "intent", label: "Intent Command Bar", group: "Workspace" },
  { id: "analytics", label: "Analytics & Reports", group: "Workspace" },
  { id: "records", label: "Custom Records", group: "Workspace" },
  { id: "csr", label: "CSR Desk", group: "Customers & Sales" },
  { id: "customer", label: "Customer 360", group: "Customers & Sales" },
  { id: "pipeline", label: "Sales Pipeline", group: "Customers & Sales" },
  { id: "campaigns", label: "Campaigns", group: "Customers & Sales" },
  { id: "orders", label: "Orders & Billing", group: "Operations" },
  { id: "tickets", label: "Service Management", group: "Operations" },
  { id: "field", label: "Field Service", group: "Operations" },
  { id: "inventory", label: "Network Inventory", group: "Operations" },
  { id: "mobile", label: "Mobile Subscribers", group: "Operations" },
  { id: "bulk_orders", label: "Bulk Orders", group: "Operations" },
  { id: "gis", label: "Map & Coverage", group: "Operations" },
  { id: "materials", label: "Material Management", group: "Materials" },
  { id: "performance", label: "Performance & Incentives", group: "Performance" },
  { id: "catalog", label: "Catalog", group: "Product & Governance" },
  { id: "audit", label: "Audit Log", group: "Product & Governance" },
  { id: "architecture", label: "Architecture", group: "Product & Governance" },
  { id: "admin", label: "Admin", group: "Product & Governance" },
];

const NAV_COLLAPSED_KEY = "brt360.nav.collapsed";
const ROLE_LABELS: Record<string, string> = { admin: "Administrator", agent: "Agent", viewer: "Viewer", platform_admin: "Platform administrator" };

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase() || "?";
}

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(NAV_COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
}

function CrmApp({ user, onLoggedOut }: { user: CurrentUser; onLoggedOut: () => void }) {
  const [tab, setTab] = useState<Tab>("dashboard");
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [navOpen, setNavOpen] = useState(false); // the menu as an overlay on small screens
  const [securityOpen, setSecurityOpen] = useState(false); // Account security: password and two-step sign-in
  const [search, setSearch] = useState<{ text: string; nonce: number } | null>(null); // the global search ("/" or the top bar)
  const [drawer, setDrawer] = useState<{
    open: boolean;
    text: string;
    nonce: number;
    intent: { code: string; entities: Record<string, unknown> } | null;
  }>({ open: false, text: "", nonce: 0, intent: null });
  const [record, setRecord] = useState<{ entityType: EntityType; entityId: number } | null>(null);
  // "About this record": the pop-up, and the record the floating button offers (the one open, or the one a page shows)
  const [about, setAbout] = useState<{ entityType: EntityType; entityId: number; nonce: number } | null>(null);
  const [current, setCurrent] = useState<{ entityType: EntityType; entityId: number; title?: string } | null>(null);
  const [access, setAccess] = useState<MyAccess | null>(null);
  const [accessError, setAccessError] = useState("");
  // Bumped when the position or data scope changes: remounts the page so
  // it refetches the records visible in the new context.
  const [generation, setGeneration] = useState(0);

  // The intents this user may run - in-page buttons for the others are hidden.
  const [runnable, setRunnable] = useState<Set<string> | null>(null);

  const loadAccess = useCallback(() => {
    intentCatalog()
      .then((c) => setRunnable(new Set(c.intents.map((i) => i.code))))
      .catch(() => setRunnable(null));
    myAccess()
      .then((a) => {
        setAccess(a);
        setAccessError("");
        // keep the stored context in step with what the server granted
        setWorkContext({ positionId: a.active_position_id, scope: a.scope });
      })
      .catch((e) => setAccessError(e instanceof Error ? e.message : "Could not load your access"));
  }, []);

  useEffect(loadAccess, [loadAccess]);
  // An administrator may change this user's roles, pages or positions while they are signed in:
  // pick that up when they come back to the tab (at most once a minute) instead of only at sign-in.
  useEffect(() => {
    let last = Date.now();
    const refresh = () => {
      if (document.visibilityState !== "visible" || Date.now() - last < 60_000) return;
      last = Date.now();
      loadAccess();
    };
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("focus", refresh);
    return () => {
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("focus", refresh);
    };
  }, [loadAccess]);

  // The tenant's own branding: logo + company name in the header and tab title.
  const [branding, setBranding] = useState<Branding | null>(null);
  useEffect(() => {
    getBranding()
      .then((b) => {
        setBranding(b);
        document.title = `${b.display_name} · Intent CRM | BRT 360`;
        applyOrganizationTheme(b.theme, b.theme_user_choice, b.accent, b.brand_color); // the organization's theme and accent (Platform Admin sets them)
      })
      .catch(() => setBranding(null));
  }, []);

  function changeContext(next: { positionId: number | null; scope: string | null }) {
    setWorkContext(next);
    setRecord(null);
    setGeneration((g) => g + 1);
    loadAccess();
  }
  const requestIntent = useCallback((text: string) => {
    setDrawer((d) => ({ open: true, text, nonce: d.nonce + 1, intent: null }));
  }, []);

  const runIntent = useCallback((code: string, entities: Record<string, unknown> = {}) => {
    setDrawer((d) => ({ open: true, text: "", nonce: d.nonce + 1, intent: { code, entities } }));
  }, []);

  const openRecord = useCallback((entityType: EntityType, entityId: number) => {
    setRecord({ entityType, entityId });
    setCurrent({ entityType, entityId });
    setDrawer((d) => (d.open ? { ...d, open: false } : d));
  }, []);
  const openAbout = useCallback((entityType: EntityType, entityId: number) => {
    setAbout({ entityType, entityId, nonce: Date.now() });
  }, []);
  const setCurrentRecord = useCallback((r: { entityType: EntityType; entityId: number; title?: string } | null) => setCurrent(r), []);

  // Configure 360 studio (admins) - opened from Customer 360 or the INT-33 intent.
  const [studio, setStudio] = useState<{ nonce: number; instruction?: string; partyId?: number; tab?: "ai" | "layout" | "look" | "sources" } | null>(null);
  const openConfigure360 = useCallback((opts: { instruction?: string; partyId?: number; tab?: "ai" | "layout" | "look" | "sources" } = {}) => {
    setDrawer((d) => (d.open ? { ...d, open: false } : d));
    setStudio({ nonce: Date.now(), ...opts });
  }, []);

  // Admins: jump from anywhere (the Catalog, a result) to a product in Admin > Product Modeller.
  const openProductModeller = useCallback((product?: string) => {
    try {
      localStorage.setItem("brt360.admin.section", "productmodel");
      if (product) localStorage.setItem("brt360.admin.product", product);
    } catch {
      /* private window - Admin opens on its overview instead */
    }
    setDrawer((d) => (d.open ? { ...d, open: false } : d));
    setTab("admin");
  }, []);

  // Jump from anywhere (the CSR Desk, a result) to Customer 360 showing that customer.
  const [c360Party, setC360Party] = useState<{ id: number; nonce: number } | null>(null);
  const openCustomer360 = useCallback((partyId: number) => {
    setC360Party({ id: partyId, nonce: Date.now() });
    setDrawer((d) => (d.open ? { ...d, open: false } : d));
    setTab("customer");
  }, []);

  const closeDrawer = useCallback(() => setDrawer((d) => ({ ...d, open: false })), []);
  const closeRecord = useCallback(() => setRecord(null), []);

  // "/" anywhere outside a text box, or Ctrl+Shift+K, opens the global search; a page's "Search all records" too
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      const typing = !!el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
      if ((e.key === "/" && !typing && !e.ctrlKey && !e.metaKey && !e.altKey) || ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "k")) {
        if (document.querySelector("[role=dialog]")) return;
        e.preventDefault();
        setSearch({ text: "", nonce: Date.now() });
      }
    };
    window.addEventListener("keydown", onKey);
    const off = onSearchRequest((text) => setSearch({ text, nonce: Date.now() }));
    return () => { window.removeEventListener("keydown", onKey); off(); };
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setDrawer((d) => (d.open ? { ...d, open: false } : { open: true, text: "", nonce: d.nonce + 1, intent: null }));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const canRun = useCallback((code: string) => runnable === null || runnable.has(code), [runnable]);

  const workspace = useMemo(
    () => ({
      role: user.role, requestIntent, runIntent, canRun, openRecord, openAbout, setCurrentRecord,
      openConfigure360: user.role === "admin" ? openConfigure360 : undefined,
      openProductModeller: user.role === "admin" ? openProductModeller : undefined,
      openCustomer360: access?.pages.includes("customer") ? openCustomer360 : undefined,
    }),
    [user.role, requestIntent, runIntent, canRun, openRecord, openAbout, setCurrentRecord, openConfigure360, openProductModeller, openCustomer360, access]
  );

  // Pages come from the union of the user's roles; Admin also needs the
  // built-in admin level, since the admin APIs require it.
  const tabs = access ? TABS.filter((t) => access.pages.includes(t.id) && ((t.id !== "admin" && t.id !== "architecture") || user.role === "admin")) : [];
  const activeTab = tabs.some((t) => t.id === tab) ? tab : tabs[0]?.id;
  // A second page docked beside the first (Layout menu, or "open beside" in the menu) - never the same page twice.
  const layout = useLayout();
  const besideTab = layout.split && layout.split !== activeTab && tabs.some((t) => t.id === layout.split) ? (layout.split as Tab) : null;
  function renderPage(id: Tab | undefined) {
    return (
      <>
        {(id === "dashboard" || id === "mywork") && <NoticeTicker place={id} onOpenTab={openTab} />}
        {id === "training" && <TrainingPage pages={access?.pages ?? []} onOpen={openTab} />}
        {id?.startsWith("training_") && <LearningPage key={id} page={id as LearningPageKey} />}
        {id === "dashboard" && <DashboardPage key={generation} onOpenTab={openTab} />}
        {id === "mywork" && <MyWorkPage />}
        {id === "csr" && <CsrDeskPage />}
        {id === "customer" && <CustomerPage onRequestIntent={requestIntent} open={c360Party} />}
        {id === "pipeline" && <PipelinePage onRequestIntent={requestIntent} isAdmin={user.role === "admin"} userId={user.id} userName={user.name} />}
        {id === "campaigns" && <CampaignsPage onOpenRecord={(type, id) => openRecord(type, id)} />}
        {id === "orders" && <OrdersPage onRequestIntent={requestIntent} />}
        {id === "tickets" && <ServiceManagementPage onRequestIntent={requestIntent} onOpenFieldService={tabs.some((t) => t.id === "field") ? () => setTab("field") : undefined} />}
        {id === "field" && <FieldServicePage onRequestIntent={requestIntent} />}
        {id === "inventory" && <InventoryPage onRequestIntent={requestIntent} />}
        {id === "mobile" && <MobilePage />}
        {id === "bulk_orders" && <BulkOrdersPage />}
        {id === "materials" && <MaterialsPage isAdmin={user.role === "admin"} />}
        {id === "gis" && <GisPage isAdmin={user.role === "admin"} />}
        {id === "performance" && <PerformancePage isAdmin={user.role === "admin"} />}
        {id === "catalog" && <CatalogPage />}
        {id === "analytics" && <AnalyticsPage />}
        {id === "records" && <RecordsPage />}
        {id === "intent" && <IntentCommandBar />}
        {id === "audit" && <AuditLogPage />}
        {id === "architecture" && <ArchitecturePage />}
        {id === "admin" && <AdminPage onAccessChanged={loadAccess} />}
      </>
    );
  }

  // the divider between the two pages
  const dragSplit = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const handle = e.currentTarget;
    const box = handle.parentElement!.getBoundingClientRect();
    handle.setPointerCapture(e.pointerId);
    const move = (ev: PointerEvent) => setLayout({ splitRatio: (ev.clientX - box.left) / box.width });
    const up = () => { handle.removeEventListener("pointermove", move); handle.removeEventListener("pointerup", up); };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
  };
  const activePosition = access?.positions.find((p) => p.id === access.active_position_id);
  // Approvals live in My Work; without that page the bell/notice opens the first page instead.
  const openTab = (id: string) => {
    if (tabs.some((t) => t.id === id)) setTab(id as typeof tab);
  };
  const openMyWork = () => openTab("mywork");
  const activeMeta = TABS.find((t) => t.id === activeTab);
  const groups = [...new Set(tabs.map((t) => t.group))].map((g) => [g, tabs.filter((t) => t.group === g)] as const);
  const toggleCollapsed = () =>
    setCollapsed((c) => {
      try {
        localStorage.setItem(NAV_COLLAPSED_KEY, c ? "0" : "1");
      } catch {
        /* private window - the choice lasts for this visit */
      }
      return !c;
    });
  // the top bar's menu button: folds the side menu on a wide screen, opens it as an overlay on a small one
  const menuButton = () => {
    if (window.matchMedia?.("(min-width: 1024px)").matches) toggleCollapsed();
    else setNavOpen((o) => !o);
  };
  const brandMark = branding?.logo_data_url ? (
    <img data-keep-white src={branding.logo_data_url} alt={`${branding.display_name} logo`} className="h-9 max-w-[120px] shrink-0 rounded-md bg-white object-contain p-0.5" />
  ) : (
    // no tenant logo: the BRT emblem is the mark
    <BrtEmblem size="h-9 w-9" />
  );
  const brandName = (
    <span className="min-w-0 leading-tight" title={branding?.name}>
      <span className="block truncate text-[17px] font-bold tracking-tight">{branding?.display_name ?? "BRT 360"}</span>
      <span className="shell-dim block text-[10.5px] font-semibold uppercase tracking-[0.16em]">Intent CRM</span>
    </span>
  );

  return (
    <WorkspaceContext.Provider value={workspace}>
    <div data-app-body className="flex min-h-screen flex-col bg-[var(--app-bg)]">
      {/* ---------- top bar: brand, menu, Create, search, notifications, theme, the user ---------- */}
      <header data-app-header className="shell-head sticky top-0 z-20 flex h-16 shrink-0 items-center">
        <div style={collapsed ? undefined : { width: "var(--nav-w, 16rem)" }} className={`shell-brand hidden h-full shrink-0 items-center gap-3 lg:flex ${collapsed ? "w-[76px] justify-center" : "px-5"}`}>
          {brandMark}
          {!collapsed && brandName}
        </div>
        <div className="flex min-w-0 flex-1 items-center gap-2 px-3 sm:gap-3 sm:px-5">
          <button type="button" onClick={menuButton} className="shell-btn shell-btn-solid h-10 w-10 shrink-0 justify-center"
            aria-label={navOpen ? "Close the menu" : "Open or fold the menu"} title="Menu">
            <NavIcon name="menu" className="h-5 w-5" />
          </button>
          {access && <CreateMenu canRun={canRun} onRun={(code) => runIntent(code)} onAsk={() => requestIntent("")} />}
          <span className="shell-env"><EnvironmentBadge admin={user.role === "admin"} /></span>

          <div className="mx-auto hidden w-full min-w-0 max-w-lg items-center gap-1.5 md:flex">
            <button type="button" onClick={() => setSearch({ text: "", nonce: Date.now() })} title="Search every record, page and action ( / )"
              className="shell-search flex h-10 min-w-0 flex-1 items-center gap-2.5 rounded-lg px-3.5 text-left text-sm">
              <NavIcon name="search" className="h-4 w-4 shrink-0" />
              <span className="min-w-0 flex-1 truncate">Search customers, orders, tickets…</span>
              <kbd className="shell-kbd hidden font-sans lg:inline">/</kbd>
            </button>
            <button type="button" onClick={() => requestIntent("")} title="Ask BRT 360 or run an action (Ctrl K)"
              className="shell-search flex h-10 shrink-0 items-center gap-1.5 rounded-lg px-3 text-sm">
              <span aria-hidden="true">✨</span><span className="hidden xl:inline">Ask</span>
              <kbd className="shell-kbd hidden font-sans xl:inline">Ctrl K</kbd>
            </button>
          </div>
          <span className="flex-1 md:hidden" />
          <button type="button" onClick={() => setSearch({ text: "", nonce: Date.now() })} aria-label="Search" title="Search"
            className="shell-icon flex h-10 w-10 shrink-0 items-center justify-center rounded-lg md:hidden">
            <NavIcon name="search" className="h-[18px] w-[18px]" />
          </button>

          <div className="flex shrink-0 items-center gap-1 sm:gap-1.5">
            {access && <span className="hidden lg:block"><PaneKit page={activeTab ?? "home"} pages={tabs} /></span>}
            {access && <ApprovalBell onOpenMyWork={openMyWork} />}
            <UserThemeButton />
            <span className="shell-divider mx-1.5 hidden h-8 w-px sm:block" />
            <button type="button" onClick={() => setSecurityOpen(true)} className="shell-btn gap-2.5 rounded-lg py-1 pl-1 pr-2 text-left"
              title={`${user.name} - account security`} aria-label="Account security">
              <span className="shell-avatar flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-xs font-bold">{initials(user.name)}</span>
              <span className="hidden leading-tight xl:block">
                <span className="block max-w-[190px] truncate text-sm font-semibold">{user.name}</span>
                <span className="shell-dim block max-w-[190px] truncate text-[11.5px]">{user.email}</span>
              </span>
            </button>
            {securityOpen && <AccountSecurity onClose={() => setSecurityOpen(false)} />}
            <button type="button" onClick={() => { logout(); onLoggedOut(); }} title="Log out" aria-label="Log out"
              className="shell-icon flex h-10 w-10 items-center justify-center rounded-lg">
              <NavIcon name="logout" className="h-[18px] w-[18px]" />
            </button>
          </div>
        </div>
      </header>

      <div className="flex min-h-0 flex-1">
      {/* ---------- side menu: you, then the pages by group (an overlay below lg) ---------- */}
      {navOpen && <div className="fixed inset-0 z-30 bg-slate-950/50 lg:hidden" onClick={() => setNavOpen(false)} aria-hidden="true" />}
      <aside
        data-app-nav
        style={collapsed ? undefined : { width: "var(--nav-w, 16rem)" }}
        className={`fixed inset-y-0 left-0 z-40 flex shrink-0 flex-col border-r border-slate-800 bg-[var(--app-panel)] transition-transform duration-200 lg:sticky lg:top-16 lg:z-10 lg:h-[calc(100vh-4rem)] lg:translate-x-0 ${
          navOpen ? "translate-x-0" : "-translate-x-full"
        } ${collapsed ? "w-[76px]" : ""}`}
      >
        {/* drag the menu's right edge to make it wider or narrower (double-click: standard width) */}
        {!collapsed && (
          <div role="separator" aria-orientation="vertical" aria-label="Resize the menu" title="Drag to resize the menu · double-click to reset"
            className="nav-grip hidden lg:block" onDoubleClick={() => setLayout({ navWidth: 256 })}
            onPointerDown={(e) => {
              if (e.button !== 0) return;
              e.preventDefault();
              const handle = e.currentTarget;
              handle.setPointerCapture(e.pointerId);
              document.body.style.cursor = "col-resize";
              const move = (ev: PointerEvent) => setLayout({ navWidth: ev.clientX });
              const up = () => { handle.removeEventListener("pointermove", move); handle.removeEventListener("pointerup", up); document.body.style.cursor = ""; };
              handle.addEventListener("pointermove", move);
              handle.addEventListener("pointerup", up);
            }} />
        )}
        {/* the brand on small screens, where the top bar has no room for it */}
        <div className={`shell-head flex h-16 shrink-0 items-center gap-3 lg:hidden ${collapsed ? "justify-center px-2" : "px-5"}`}>
          {brandMark}
          {!collapsed && brandName}
        </div>

        <div className="flex-1 overflow-y-auto overflow-x-hidden pb-4">
          {/* you: who you are, the position you work as and how much you see */}
          {collapsed ? (
            <button type="button" onClick={() => setSecurityOpen(true)} title={`${user.name} - account security`} aria-label="Account security"
              className="mx-auto mt-4 flex h-11 w-11 items-center justify-center rounded-full bg-indigo-500 text-sm font-bold text-white shadow-md">
              {initials(user.name)}
            </button>
          ) : (
            <div className="shell-usercard relative mx-3 mt-4 rounded-xl p-4">
              <button type="button" onClick={() => setSecurityOpen(true)} title="Account security: password and two-step sign-in" aria-label="Account security"
                className="absolute right-2.5 top-2.5 rounded-lg p-1.5 text-slate-500 hover:bg-slate-800/60 hover:text-sky-500">
                <NavIcon name="gear" className="h-[18px] w-[18px]" />
              </button>
              <span className="flex h-12 w-12 items-center justify-center rounded-full bg-indigo-500 text-base font-bold text-white shadow-md">{initials(user.name)}</span>
              <p className="mt-2.5 truncate pr-6 text-[15px] font-bold text-sky-500" title={user.name}>{user.name}</p>
              <p className="truncate text-xs font-medium text-slate-400">
                {activePosition?.name ?? ROLE_LABELS[user.role] ?? user.role}
                {activePosition?.department_name ? ` · ${activePosition.department_name}` : ""}
              </p>
              {access && (access.positions.length > 1 || access.available_scopes.length > 1) && (
                <div className="mt-3 space-y-1.5">
                  {access.positions.length > 1 && (
                    <select value={access.active_position_id ?? ""} onChange={(e) => changeContext({ positionId: Number(e.target.value), scope: null })}
                      title="The position you are working as - decides which records you see" aria-label="Working as"
                      className="h-8 w-full rounded-md border border-slate-700 bg-[var(--app-card)] px-2 text-xs font-medium text-slate-300">
                      {access.positions.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                          {p.department_name ? ` · ${p.department_name}` : ""}
                          {p.is_primary ? " (primary)" : ""}
                        </option>
                      ))}
                    </select>
                  )}
                  {access.available_scopes.length > 1 && (
                    <select value={access.scope} onChange={(e) => changeContext({ positionId: getWorkContext().positionId, scope: e.target.value })}
                      title={activePosition ? `Widest view for ${activePosition.name}: ${access.max_scope}` : "Data visibility"} aria-label="Records you see"
                      className="h-8 w-full rounded-md border border-slate-700 bg-[var(--app-card)] px-2 text-xs font-medium text-slate-300">
                      {access.available_scopes.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
                    </select>
                  )}
                </div>
              )}
            </div>
          )}

          <nav className="mt-5 px-3" aria-label="Main">
            {groups.map(([group, items]) => {
              // a folded group keeps showing the page you are on
              const folded = !collapsed && layout.foldedGroups.includes(group);
              const shown = folded ? items.filter((t) => t.id === activeTab || t.id === besideTab) : items;
              return (
                <div key={group} className="mb-5 last:mb-0">
                  {!collapsed && (
                    <button type="button" onClick={() => toggleGroup(group)} aria-expanded={!folded}
                      className="group/g mb-1.5 flex w-full items-center gap-1.5 rounded-md px-3 py-1 text-left text-[11px] font-bold uppercase tracking-[0.14em] text-slate-500 hover:text-slate-300"
                      title={folded ? `Show ${group}` : `Fold ${group} away`}>
                      <span className="flex-1">{group}</span>
                      {folded && <span className="rounded-full bg-slate-800 px-1.5 text-[10px] tracking-normal text-slate-400">{items.length}</span>}
                      <NavIcon name="chevron" className={`h-3.5 w-3.5 opacity-60 transition-transform group-hover/g:opacity-100 ${folded ? "-rotate-90" : ""}`} />
                    </button>
                  )}
                  {collapsed && <div className="mx-auto mb-2 h-px w-8 bg-slate-800" />}
                  <ul className="space-y-1">
                    {shown.map((t) => {
                      const active = activeTab === t.id;
                      const beside = besideTab === t.id;
                      return (
                        <li key={t.id} className="group/item relative">
                          <button
                            onClick={() => {
                              setTab(t.id);
                              setCurrent(null);
                              setNavOpen(false);
                            }}
                            title={collapsed ? t.label : undefined}
                            aria-current={active ? "page" : undefined}
                            className={`shell-nav-item group relative flex w-full items-center gap-3.5 rounded-lg py-2.5 text-[14px] font-medium transition ${collapsed ? "justify-center px-0" : "pl-3.5 pr-9"} ${
                              active ? "" : beside ? "bg-slate-800/50 text-slate-200" : "text-slate-400 hover:bg-slate-800/50 hover:text-slate-100"
                            }`}
                          >
                            <NavIcon name={t.id} className={`h-5 w-5 shrink-0 ${active ? "text-sky-500" : beside ? "text-[var(--a2-500)]" : "text-slate-500 group-hover:text-slate-300"}`} />
                            {!collapsed && <span className="truncate">{t.label}</span>}
                          </button>
                          {/* open this page beside the current one (wide screens) */}
                          {!collapsed && !active && (
                            <button type="button" onClick={() => setLayout({ split: beside ? null : t.id })}
                              className={`absolute right-1.5 top-1/2 hidden h-7 w-7 -translate-y-1/2 items-center justify-center rounded-md text-slate-500 hover:bg-slate-800 hover:text-slate-100 lg:flex ${beside ? "!flex text-[var(--a2-500)]" : "opacity-0 group-hover/item:opacity-100 focus:opacity-100"}`}
                              title={beside ? `Close ${t.label} beside` : `Open ${t.label} beside this page`} aria-label={beside ? `Close ${t.label} beside` : `Open ${t.label} beside`}>
                              <NavIcon name="beside" className="h-4 w-4" />
                            </button>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              );
            })}
          </nav>
        </div>

        <div className={`shrink-0 border-t border-slate-800 py-3.5 ${collapsed ? "flex justify-center px-2" : "px-5"}`}>
          <PoweredByBrt compact={collapsed} />
        </div>
        <div className="hidden shrink-0 border-t border-slate-800 p-2.5 lg:block">
          <button
            onClick={toggleCollapsed}
            className={`flex w-full items-center gap-3 rounded-lg px-3 py-2 text-xs font-medium text-slate-500 hover:bg-slate-800/50 hover:text-slate-200 ${collapsed ? "justify-center px-0" : ""}`}
            title={collapsed ? "Expand the menu" : "Collapse the menu"}
          >
            <NavIcon name={collapsed ? "expand" : "collapse"} className="h-4 w-4" />
            {!collapsed && "Collapse menu"}
          </button>
        </div>
      </aside>

      {/* ---------- the page ---------- */}
      <div className="flex min-w-0 flex-1 flex-col">
        <main key={generation} data-pane-root className={besideTab ? "flex-1" : "flex-1 px-4 py-6 sm:px-6 lg:px-10 lg:py-8"}>
          <div className="page">
            {accessError && <p className="text-sm text-red-400">{accessError}</p>}
            {!access && !accessError && <p className="text-sm text-slate-500">Loading your workspace…</p>}
            {access && tabs.length === 0 && (
              <p className="text-sm text-slate-400">
                {access.roles.length === 0
                  ? "You don't have a role yet - ask your administrator for access."
                  : "No pages are assigned to your roles yet - ask an administrator."}
              </p>
            )}
          </div>
          {besideTab ? (
            <div className="split-view" style={{ "--split-a": `${layout.splitRatio}fr`, "--split-b": `${1 - layout.splitRatio}fr` } as React.CSSProperties}>
              <div data-page={activeTab}>
                <div className="split-head">
                  <span className="split-head-title">{activeMeta?.label}</span>
                  <span className="ml-auto" />
                  <PageFind page={activeTab ?? ""} />
                  <button type="button" onClick={() => { setLayout({ split: activeTab ?? null }); if (besideTab) setTab(besideTab); }} title="Swap the two pages">⇄ Swap</button>
                </div>
                <div className="split-pad">{renderPage(activeTab)}</div>
              </div>
              <div className="split-gutter" onPointerDown={dragSplit} onDoubleClick={() => setLayout({ splitRatio: 0.5 })} role="separator" aria-orientation="vertical"
                title="Drag to share the width · double-click for half and half" />
              <div data-page={besideTab}>
                <div className="split-head">
                  <span className="split-head-title">Beside</span>
                  <select value={besideTab} onChange={(e) => setLayout({ split: e.target.value })} aria-label="Page shown beside">
                    {tabs.filter((t) => t.id !== activeTab).map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
                  </select>
                  <span className="ml-auto" />
                  <PageFind page={besideTab} />
                  <button type="button" onClick={() => { setTab(besideTab); setLayout({ split: null }); }} title="Make this the only page">Open alone</button>
                  <button type="button" onClick={() => setLayout({ split: null })} title="Close this page" aria-label="Close the page beside">✕</button>
                </div>
                <div className="split-pad">{renderPage(besideTab)}</div>
              </div>
            </div>
          ) : (
            <div data-page={activeTab}>
              {activeMeta && (
                <div className="page mb-4 flex flex-wrap items-center gap-x-3 gap-y-2">
                  <nav className="flex items-center gap-1.5 text-xs font-medium text-slate-500" aria-label="You are here">
                    <span>{activeMeta.group}</span>
                    <NavIcon name="chevron" className="h-3 w-3 -rotate-90 opacity-70" />
                    <span className="font-semibold text-slate-300">{activeMeta.label}</span>
                  </nav>
                  <span className="ml-auto" />
                  <PageFind page={activeTab ?? ""} />
                </div>
              )}
              {renderPage(activeTab)}
              <div className="page">
                <BrtFooter />
              </div>
            </div>
          )}
        </main>
        {access && <PopupMessages />}
        <ColumnResize />
        {search && access && (
          <GlobalSearch key={search.nonce} initial={search.text} userId={user.id} onClose={() => setSearch(null)}
            pages={tabs} onOpenTab={(id) => { setTab(id as Tab); setCurrent(null); }} openRecord={openRecord}
            openCustomer360={access.pages.includes("customer") ? openCustomer360 : undefined}
            requestIntent={requestIntent} runIntent={(code) => runIntent(code)} canRun={canRun} />
        )}
      </div>
      </div>

      {/* the assistant, always one click away (Ctrl K) */}
      {access && !drawer.open && (
        <button type="button" onClick={() => requestIntent("")} title="Ask BRT 360 or run an action (Ctrl K)" aria-label="Ask BRT 360"
          className="shell-fab fixed bottom-6 right-6 z-30 flex h-14 w-14 items-center justify-center rounded-full">
          <NavIcon name="chat" className="h-6 w-6" />
          <span className="shell-fab-dot absolute right-0.5 top-0.5 h-3.5 w-3.5 rounded-full" aria-hidden="true" />
        </button>
      )}

      {record && (
        <RecordPanel entityType={record.entityType} entityId={record.entityId} onClose={closeRecord} onOpenRecord={openRecord} />
      )}
      {/* About this record - on every page, for the record you are on */}
      {current && !about && (
        <button
          type="button"
          onClick={() => openAbout(current.entityType, current.entityId)}
          title="Everything about this record in one place"
          className="fixed bottom-5 left-1/2 z-30 flex -translate-x-1/2 items-center gap-2 rounded-full border border-sky-500/40 bg-slate-900/95 px-4 py-2 text-sm font-semibold text-sky-200 shadow-xl shadow-sky-950/40 backdrop-blur hover:border-sky-400 hover:text-white lg:left-[calc(50%+8rem)]"
        >
          <span className="flex h-5 w-5 items-center justify-center rounded-full bg-sky-500 text-xs font-bold text-white" aria-hidden>i</span>
          About this record
          <span className="max-w-[16rem] truncate text-xs font-normal text-slate-400">
            {current.title ?? `${ENTITY_LABELS[current.entityType]} #${current.entityId}`}
          </span>
          <span
            role="button"
            tabIndex={0}
            aria-label="Hide"
            onClick={(e) => {
              e.stopPropagation();
              setCurrent(null);
            }}
            onKeyDown={(e) => e.key === "Enter" && setCurrent(null)}
            className="ml-1 rounded-full px-1 text-slate-500 hover:text-slate-200"
          >
            ✕
          </span>
        </button>
      )}
      {about && <AboutRecordModal key={about.nonce} start={{ entityType: about.entityType, entityId: about.entityId }} onClose={() => setAbout(null)} />}
      <IntentDrawer
        open={drawer.open}
        initialText={drawer.text}
        intent={drawer.intent}
        nonce={drawer.nonce}
        context={record ? { page: activeTab, entity_type: record.entityType, entity_id: record.entityId } : { page: activeTab }}
        onClose={closeDrawer}
      />
      {access && <LoginApprovals userId={user.id} onOpenMyWork={openMyWork} />}
      {studio && user.role === "admin" && (
        <Configure360Studio
          key={studio.nonce}
          initialInstruction={studio.instruction}
          initialPartyId={studio.partyId}
          initialTab={studio.tab}
          onClose={() => setStudio(null)}
        />
      )}
    </div>
    </WorkspaceContext.Provider>
  );
}

export default function App() {
  const [user, setUser] = useState<CurrentUser | null | undefined>(undefined); // undefined = still checking
  const [signedOutNote, setSignedOutNote] = useState<string | null>(null); // why the last session ended, if not by choice

  const signedOut = useCallback((reason?: string) => {
    setSignedOutNote(reason ?? null);
    setUser(null);
  }, []);

  function refreshSession() {
    if (!getAccessToken()) {
      setUser(null);
      return;
    }
    const mobile = /^\/m(\/|$)/.test(window.location.pathname);
    currentUser()
      .then((u) => {
        setUser(u);
        if (mobile) keepMobileUser(u);
      })
      // the mobile app opens with no signal as whoever signed in on this phone - an expired sign-in still signs out
      .catch((e) => setUser(mobile && !(e instanceof UnauthorizedError) && getAccessToken() ? keptMobileUser() : null));
  }

  useEffect(refreshSession, []);

  const assessmentToken = window.location.pathname.match(/^\/assessment\/([A-Za-z0-9_-]+)$/)?.[1];
  if (assessmentToken) return <AssessmentPage token={assessmentToken} />;
  // participant links of the training module (no login): /p/a|q|r|u/<token or code>
  const participantRoute = window.location.pathname.match(/^\/p\/([aqru])\/([A-Za-z0-9_.=-]+)$/);
  if (participantRoute) return <ParticipantPortal kind={participantRoute[1] as "a" | "q" | "r" | "u"} value={participantRoute[2]} />;
  // the customer portal (its own sign-in): /portal/<operator>
  const portalSlug = window.location.pathname.match(/^\/portal\/([A-Za-z0-9_-]+)\/?$/)?.[1];
  if (portalSlug) return <CustomerPortal slug={portalSlug} />;

  if (user === undefined) {
    return <div className="flex min-h-screen items-center justify-center bg-slate-950 text-sm text-slate-500">Loading…</div>;
  }

  if (user === null) {
    return <LoginPage notice={signedOutNote} onLoggedIn={() => { setSignedOutNote(null); refreshSession(); }} />;
  }

  const idleWatch = user.idle_timeout_minutes ? <IdleWatch minutes={user.idle_timeout_minutes} onSignedOut={signedOut} /> : null;
  if (user.role === "platform_admin") {
    return <PlatformAdminPage onLoggedOut={refreshSession} />;
  }
  // the mobile app for sales executives and field delivery agents (same sign-in): /m
  if (/^\/m(\/|$)/.test(window.location.pathname)) {
    return (
      <>
        {idleWatch}
        <FieldApp user={user} onLoggedOut={refreshSession} />
      </>
    );
  }

  return (
    <>
      {idleWatch}
      <CrmApp user={user} onLoggedOut={refreshSession} />
    </>
  );
}
