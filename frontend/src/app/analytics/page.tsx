"use client";

import AnalyticsPanel from "./AnalyticsPanel";
import ProtectedRoute from "@/components/protected-route";

export default function AnalyticsPage() {
  return (
    <ProtectedRoute path="/analytics">
      <AnalyticsPanel />
    </ProtectedRoute>
  );
}
