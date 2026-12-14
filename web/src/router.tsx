import { createBrowserRouter, Navigate } from "react-router";

import { AppShell } from "./layout/AppShell";
import { RequireAuth } from "./layout/RequireAuth";
import { AdminCaseTypes } from "./pages/admin/CaseTypes";
import { AdminCustomFields } from "./pages/admin/CustomFields";
import { AdminFieldSets } from "./pages/admin/FieldSets";
import { AdminApiTokens } from "./pages/admin/ApiTokens";
import { AdminAuditLog } from "./pages/admin/AuditLog";
import { AdminJobs } from "./pages/admin/Jobs";
import { AdminRecycleBin } from "./pages/admin/RecycleBin";
import { AdminRoles } from "./pages/admin/Roles";
import { AdminSettings } from "./pages/admin/Settings";
import { AdminStatuses } from "./pages/admin/Statuses";
import { AdminUsers } from "./pages/admin/Users";
import { AcceptInvite } from "./pages/auth/AcceptInvite";
import { Login } from "./pages/auth/Login";
import { OAuthConsent } from "./pages/auth/OAuthConsent";
import { ChangePassword } from "./pages/auth/ChangePassword";
import { ForgotPassword } from "./pages/auth/ForgotPassword";
import { ResetPassword } from "./pages/auth/ResetPassword";
import { MyWork } from "./pages/MyWork";
import { Overview } from "./pages/Overview";
import { Reports } from "./pages/Reports";
import { Welcome } from "./pages/onboarding/Welcome";
import { Profile } from "./pages/Profile";
import { TestCases } from "./pages/cases/TestCases";
import { ProjectHome } from "./pages/project/ProjectHome";
import { Projects } from "./pages/Projects";
import { IssuesPage } from "./pages/issues/Issues";
import { PlanPage } from "./pages/plans/PlanPage";
import { RequirementsPage } from "./pages/requirements/Requirements";
import { RunPage } from "./pages/runs/RunPage";
import { TestRuns } from "./pages/runs/TestRuns";

export const router = createBrowserRouter([
  { path: "/login", element: <Login /> },
  { path: "/forgot-password", element: <ForgotPassword /> },
  { path: "/reset-password/:token", element: <ResetPassword /> },
  {
    path: "/change-password",
    element: (
      <RequireAuth>
        <ChangePassword />
      </RequireAuth>
    ),
  },
  { path: "/invite/:token", element: <AcceptInvite /> },
  {
    // An app (Claude, ChatGPT) asking to act as the signed-in person (5B).
    path: "/oauth/consent/:id",
    element: (
      <RequireAuth>
        <OAuthConsent />
      </RequireAuth>
    ),
  },
  {
    path: "/welcome",
    element: (
      <RequireAuth>
        <Welcome />
      </RequireAuth>
    ),
  },
  {
    path: "/",
    element: (
      <RequireAuth>
        <AppShell />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <Navigate to="/projects" replace /> },
      { path: "my-work", element: <MyWork /> },
      { path: "projects", element: <Projects /> },
      { path: "overview", element: <Overview /> },
      { path: "reports", element: <Reports /> },
      { path: "projects/:projectId", element: <ProjectHome /> },
      { path: "projects/:projectId/cases", element: <TestCases /> },
      { path: "projects/:projectId/runs", element: <TestRuns key="runs" /> },
      { path: "projects/:projectId/runs/:runId", element: <RunPage /> },
      {
        path: "projects/:projectId/plans",
        element: <TestRuns view="plans" key="plans" />,
      },
      { path: "projects/:projectId/plans/:planId", element: <PlanPage /> },
      { path: "projects/:projectId/issues", element: <IssuesPage /> },
      {
        path: "projects/:projectId/requirements",
        element: <RequirementsPage />,
      },
      { path: "admin/users", element: <AdminUsers /> },
      { path: "admin/roles", element: <AdminRoles /> },
      { path: "admin/statuses", element: <AdminStatuses /> },
      { path: "admin/settings", element: <AdminSettings /> },
      { path: "admin/api-tokens", element: <AdminApiTokens /> },
      { path: "admin/custom-fields", element: <AdminCustomFields /> },
      { path: "admin/field-sets", element: <AdminFieldSets /> },
      { path: "admin/case-types", element: <AdminCaseTypes /> },
      { path: "admin/jobs", element: <AdminJobs /> },
      { path: "admin/recycle-bin", element: <AdminRecycleBin /> },
      { path: "admin/audit-log", element: <AdminAuditLog /> },
      { path: "profile", element: <Profile /> },
      { path: "*", element: <Navigate to="/projects" replace /> },
    ],
  },
]);
