import { lazy } from "react";
import { createBrowserRouter } from "react-router";

import { NotFoundPage, RouteErrorPage } from "@/features/system/error-pages";
import { ProjectPage } from "@/features/projects/project-page";
import { ProjectsPage } from "@/features/projects/projects-page";

import { AppShell } from "./app-shell";

const DatasetLayout = lazy(() => import("@/features/datasets/dataset-layout"));
const AskView = lazy(() => import("@/features/analysis/ask-view"));
const ProfileView = lazy(() => import("@/features/datasets/profile-view"));
const DataView = lazy(() => import("@/features/datasets/data-view"));
const ReportPage = lazy(() => import("@/features/reports/report-page"));
const StatusPage = lazy(() => import("@/features/system/status-page"));

export const router = createBrowserRouter([
  {
    path: "/",
    element: <AppShell />,
    errorElement: <RouteErrorPage />,
    children: [
      { index: true, element: <ProjectsPage /> },
      { path: "projects/:projectId", element: <ProjectPage /> },
      {
        path: "projects/:projectId/datasets/:datasetId",
        element: <DatasetLayout />,
        children: [
          { index: true, element: <AskView /> },
          { path: "profile", element: <ProfileView /> },
          { path: "data", element: <DataView /> },
        ],
      },
      { path: "projects/:projectId/reports/:reportId", element: <ReportPage /> },
      { path: "status", element: <StatusPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);
