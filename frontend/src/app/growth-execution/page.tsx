"use client";

import GrowthExecutionPanel from "./GrowthExecutionPanel";
import ProtectedRoute from "@/components/protected-route";

export default function GrowthExecutionPage() {
  return (
    <ProtectedRoute path="/growth-execution">
      <GrowthExecutionPanel />
    </ProtectedRoute>
  );
}
