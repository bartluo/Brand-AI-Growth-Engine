"use client";

import GrowthPerformancePanel from "./GrowthPerformancePanel";
import ProtectedRoute from "@/components/protected-route";

export default function GrowthPerformancePage() {
  return (
    <ProtectedRoute path="/growth-performance">
      <GrowthPerformancePanel />
    </ProtectedRoute>
  );
}
