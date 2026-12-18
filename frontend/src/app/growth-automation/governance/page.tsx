"use client";

import GrowthAutomationGovernancePanel from "./GrowthAutomationGovernancePanel";
import ProtectedRoute from "@/components/protected-route";

export default function GrowthAutomationGovernancePage() {
  return (
    <ProtectedRoute path="/growth-automation/governance">
      <GrowthAutomationGovernancePanel />
    </ProtectedRoute>
  );
}
