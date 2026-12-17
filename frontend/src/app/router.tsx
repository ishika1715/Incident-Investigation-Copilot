import { createBrowserRouter } from "react-router";

import AppShell from "../components/AppShell";
import FoundationPage from "../pages/FoundationPage";
import IncidentDetailsPage from "../pages/IncidentDetailsPage";
import IncidentsPage from "../pages/IncidentsPage";
import NotFoundPage from "../pages/NotFoundPage";

export const router = createBrowserRouter([
  {
    path: "/",
    Component: AppShell,
    children: [
      { index: true, Component: FoundationPage },
      { path: "incidents", Component: IncidentsPage },
      { path: "incidents/:incidentId", Component: IncidentDetailsPage },
      { path: "*", Component: NotFoundPage },
    ],
  },
]);
