import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  Briefcase,
  Bug,
  FileCheck2,
  ChevronsUpDown,
  CircleDot,
  Cog,
  KeyRound,
  Layers,
  ListPlus,
  Tags,
  ClipboardList,
  FolderKanban,
  LayoutDashboard,
  FileBarChart,
  LayoutGrid,
  ListChecks,
  LogOut,
  Monitor,
  Moon,
  PlayCircle,
  Plus,
  ScrollText,
  Search,
  Settings,
  ShieldCheck,
  Sun,
  Trash2,
  UserRound,
  Users,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { NavLink, Outlet, useMatch, useNavigate } from "react-router";

import { api } from "../api/client";
import { keys, useMe } from "../api/hooks";
import type { Me, Theme } from "../api/types";
import { CreateProjectModal } from "../components/CreateProjectModal";
import { Avatar } from "../components/ui/Badge";
import {
  MenuContent,
  MenuItem,
  MenuLabel,
  MenuRoot,
  MenuSeparator,
  MenuTrigger,
} from "../components/ui/Menu";
import { useToast } from "../components/ui/Toast";
import { can } from "../lib/perms";
import { applyTheme } from "../lib/theme";
import { useCurrentProjectId } from "./currentProject";
import { Logo } from "./Logo";
import { NotificationBell } from "./NotificationBell";
import { SearchPalette } from "./SearchPalette";

function SideLink({
  to,
  icon: Icon,
  children,
  end,
}: {
  to: string;
  icon: typeof Users;
  children: ReactNode;
  end?: boolean;
}) {
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        clsx(
          "flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
          isActive
            ? "bg-sidebar-active text-white"
            : "text-sidebar-fg hover:bg-sidebar-hover",
        )
      }
    >
      <Icon className="size-4 shrink-0" />
      {children}
    </NavLink>
  );
}

function SectionLabel({ children }: { children: ReactNode }) {
  return (
    <p className="px-3 pt-5 pb-1.5 text-xs font-semibold tracking-wide text-sidebar-muted uppercase">
      {children}
    </p>
  );
}

function ProjectSwitcher({ me }: { me: Me }) {
  const [currentId, setCurrentId] = useCurrentProjectId();
  const navigate = useNavigate();
  const current = me.projects.find((p) => p.id === currentId);

  return (
    <MenuRoot>
      <MenuTrigger className="flex w-full items-center gap-3 rounded-lg border border-white/10 px-3 py-2.5 text-left hover:bg-sidebar-hover">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-brand font-bold text-on-brand">
          {current ? current.number : <FolderKanban className="size-4" />}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block text-xs text-sidebar-muted">
            Current project
          </span>
          <span className="block truncate text-sm font-semibold text-sidebar-fg">
            {current?.name ?? "None selected"}
          </span>
        </span>
        <ChevronsUpDown className="size-4 text-sidebar-muted" />
      </MenuTrigger>
      <MenuContent align="start">
        <MenuLabel>Switch project</MenuLabel>
        {me.projects.length === 0 && (
          <p className="px-3 py-2 text-sm text-muted">No projects yet</p>
        )}
        {me.projects.map((p) => (
          <MenuItem
            key={p.id}
            onSelect={() => {
              setCurrentId(p.id);
              navigate(`/projects/${p.id}`);
            }}
          >
            <span className="w-6 text-right text-muted tabular-nums">
              {p.number}.
            </span>
            <span className="truncate">{p.name}</span>
          </MenuItem>
        ))}
        <MenuSeparator />
        <MenuItem onSelect={() => navigate("/projects")}>All projects</MenuItem>
      </MenuContent>
    </MenuRoot>
  );
}

const THEMES: { value: Theme; label: string; icon: typeof Sun }[] = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
];

function UserMenu({ me }: { me: Me }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();

  const logout = useMutation({
    mutationFn: () => api("/auth/logout", { method: "POST" }),
    onSettled: () => {
      queryClient.clear();
      navigate("/login");
    },
  });

  const setTheme = useMutation({
    mutationFn: (theme: Theme) =>
      api("/me", { method: "PATCH", body: { theme } }),
    onMutate: (theme) => applyTheme(theme),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: keys.me }),
    onError: () => toast("Could not save your theme", "error"),
  });

  return (
    <MenuRoot>
      <MenuTrigger className="flex items-center gap-2 rounded-md px-2 py-1 text-sm hover:bg-surface-2">
        <Avatar initials={me.user.initials} />
        <span className="hidden font-medium sm:inline">{me.user.name}</span>
      </MenuTrigger>
      <MenuContent>
        <div className="px-3 py-2">
          <p className="font-medium">{me.user.name}</p>
          <p className="text-xs text-muted">{me.user.email}</p>
          <p className="mt-0.5 text-xs text-muted">{me.org.name}</p>
        </div>
        <MenuSeparator />
        <MenuItem onSelect={() => navigate("/profile")}>
          <UserRound className="size-4" /> Profile
        </MenuItem>
        <MenuSeparator />
        <MenuLabel>Theme</MenuLabel>
        {THEMES.map(({ value, label, icon: Icon }) => (
          <MenuItem key={value} onSelect={() => setTheme.mutate(value)}>
            <Icon className="size-4" /> {label}
            {me.user.theme === value && (
              <span className="ml-auto text-brand">✓</span>
            )}
          </MenuItem>
        ))}
        <MenuSeparator />
        <MenuItem onSelect={() => logout.mutate()} danger>
          <LogOut className="size-4" /> Sign out
        </MenuItem>
      </MenuContent>
    </MenuRoot>
  );
}

export function AppShell() {
  const { data: me } = useMe();
  const [createOpen, setCreateOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [currentId, setCurrentId] = useCurrentProjectId();

  // Ctrl K / ⌘K opens search from anywhere.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen(true);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  // A layout route can't see its children's params, so match the URL directly.
  const projectId = useMatch("/projects/:projectId/*")?.params.projectId;

  // Opening a project page makes it the current project.
  useEffect(() => {
    if (
      projectId &&
      projectId !== currentId &&
      me?.projects.some((p) => p.id === projectId)
    ) {
      setCurrentId(projectId);
    }
  }, [projectId, currentId, setCurrentId, me]);

  // Forget a current project the user can no longer see (deleted or access removed).
  useEffect(() => {
    if (me && currentId && !me.projects.some((p) => p.id === currentId))
      setCurrentId(null);
  }, [me, currentId, setCurrentId]);

  if (!me) return null;
  const current = me.projects.find((p) => p.id === currentId);

  return (
    <div className="flex h-full">
      <aside className="flex min-h-0 w-64 shrink-0 flex-col overflow-y-auto bg-sidebar px-3 py-4 text-sidebar-fg">
        <div className="px-2 pb-5">
          <Logo />
        </div>
        <SideLink to="/my-work" icon={ClipboardList}>
          My Work
        </SideLink>
        <div className="mt-4">
          <ProjectSwitcher me={me} />
        </div>
        {current && (
          <nav className="mt-2 space-y-0.5 border-l border-white/10 pl-2 ml-3">
            <SideLink to={`/projects/${current.id}`} icon={LayoutDashboard} end>
              Dashboard
            </SideLink>
            {can(me, current.id, "requirement.view") && (
              <SideLink
                to={`/projects/${current.id}/requirements`}
                icon={FileCheck2}
              >
                Requirements
              </SideLink>
            )}
            {can(me, current.id, "test_case.view") && (
              <SideLink to={`/projects/${current.id}/cases`} icon={ListChecks}>
                Test Cases
              </SideLink>
            )}
            {can(me, current.id, "test_run.view") && (
              <SideLink to={`/projects/${current.id}/runs`} icon={PlayCircle}>
                Test Runs
              </SideLink>
            )}
            {can(me, current.id, "test_run.view") && (
              <SideLink
                to={`/projects/${current.id}/plans`}
                icon={FolderKanban}
              >
                Test Plans
              </SideLink>
            )}
            {can(me, current.id, "issue.view") && (
              <SideLink to={`/projects/${current.id}/issues`} icon={Bug}>
                Issues
              </SideLink>
            )}
          </nav>
        )}

        <SectionLabel>General</SectionLabel>
        <SideLink to="/projects" icon={Briefcase} end>
          All Projects
        </SideLink>
        {(me.user.is_admin ||
          me.projects.some((p) =>
            p.permissions.includes("dashboard.view"),
          )) && (
          <SideLink to="/overview" icon={LayoutGrid}>
            Overview
          </SideLink>
        )}
        {(me.user.is_admin ||
          me.projects.some((p) => p.permissions.includes("report.view"))) && (
          <SideLink to="/reports" icon={FileBarChart}>
            Reports
          </SideLink>
        )}

        {me.user.is_admin && (
          <>
            <SectionLabel>Administration</SectionLabel>
            <div className="space-y-0.5">
              <SideLink to="/admin/users" icon={Users}>
                Users
              </SideLink>
              <SideLink to="/admin/roles" icon={ShieldCheck}>
                Roles
              </SideLink>
              <SideLink to="/admin/statuses" icon={CircleDot}>
                Statuses
              </SideLink>
              <SideLink to="/admin/custom-fields" icon={ListPlus}>
                Custom fields
              </SideLink>
              <SideLink to="/admin/field-sets" icon={Layers}>
                Field sets
              </SideLink>
              <SideLink to="/admin/case-types" icon={Tags}>
                Case types
              </SideLink>
              <SideLink to="/admin/settings" icon={Settings}>
                Settings
              </SideLink>
              <SideLink to="/admin/api-tokens" icon={KeyRound}>
                API tokens
              </SideLink>
              <SideLink to="/admin/jobs" icon={Cog}>
                Jobs
              </SideLink>
              <SideLink to="/admin/recycle-bin" icon={Trash2}>
                Recycle bin
              </SideLink>
              <SideLink to="/admin/audit-log" icon={ScrollText}>
                Audit log
              </SideLink>
            </div>
          </>
        )}
        <p className="mt-auto px-3 text-xs text-sidebar-muted">{me.org.name}</p>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-surface px-5">
          <button
            type="button"
            onClick={() => setSearchOpen(true)}
            aria-keyshortcuts="Control+K Meta+K"
            className="flex h-9 w-full max-w-md items-center gap-2 rounded-md border border-border bg-surface-2 px-3 text-left text-sm text-muted hover:border-brand/50"
          >
            <Search className="size-4 shrink-0" aria-hidden />
            <span className="flex-1">Search…</span>
            <kbd className="rounded border border-border px-1.5 text-[10px]">
              Ctrl K
            </kbd>
          </button>
          {me.user.is_admin && (
            <MenuRoot>
              <MenuTrigger className="inline-flex h-9 items-center gap-1.5 rounded-md bg-brand px-3 text-sm font-medium text-on-brand hover:bg-brand-hover">
                <Plus className="size-4" /> Create
              </MenuTrigger>
              <MenuContent align="start">
                <MenuLabel>Quick create</MenuLabel>
                <MenuItem onSelect={() => setCreateOpen(true)}>
                  <FolderKanban className="size-4" /> Project
                </MenuItem>
              </MenuContent>
            </MenuRoot>
          )}
          <div className="ml-auto flex items-center gap-1">
            <NotificationBell />
            <UserMenu me={me} />
          </div>
        </header>
        <main className="flex-1 overflow-y-auto px-6 py-6">
          <Outlet />
        </main>
      </div>
      <CreateProjectModal open={createOpen} onOpenChange={setCreateOpen} />
      <SearchPalette
        open={searchOpen}
        onOpenChange={setSearchOpen}
        userId={me.user.id}
      />
    </div>
  );
}
