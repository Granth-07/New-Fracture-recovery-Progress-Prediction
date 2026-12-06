import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { Layout } from "../components/Layout";
import { AuthProvider } from "../features/auth/AuthContext";
import {
  CaseDetailPage,
  ClinicianReviewPage,
  DashboardPage,
  DiagnosticsPage,
  ExercisesPage,
  ModelsPage,
  ProgressPage,
  ScanResultsPage,
  XraysPage,
} from "../features/pages";

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<DashboardPage />} />
        <Route path="/xrays" element={<XraysPage />} />
        <Route path="/cases/:caseId" element={<CaseDetailPage />} />
        <Route path="/scans/:scanId" element={<ScanResultsPage />} />
        <Route path="/exercises" element={<ExercisesPage />} />
        <Route path="/progress" element={<ProgressPage />} />
        <Route path="/models" element={<ModelsPage />} />
        <Route path="/clinician-review" element={<ClinicianReviewPage />} />
        <Route path="/admin" element={<ClinicianReviewPage />} />
        <Route path="/diagnostics" element={<DiagnosticsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

export function AppProviders({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 10_000,
            refetchOnWindowFocus: false,
          },
        },
      }),
  );

  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>{children}</AuthProvider>
    </QueryClientProvider>
  );
}

export function App() {
  return (
    <AppProviders>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </AppProviders>
  );
}

export default App;
