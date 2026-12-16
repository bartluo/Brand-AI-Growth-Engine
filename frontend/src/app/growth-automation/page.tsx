"use client";

import GrowthAutomationPanel from "./GrowthAutomationPanel";
import ProtectedRoute from "@/components/protected-route";

export default function GrowthAutomationPage() {
  return (
    <ProtectedRoute path="/growth-automation">
      <GrowthAutomationPanel />
    </ProtectedRoute>
  );
}
