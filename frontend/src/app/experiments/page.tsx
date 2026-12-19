"use client";

import ExperimentsPanel from "./ExperimentsPanel";
import ProtectedRoute from "@/components/protected-route";

export default function ExperimentsPage() {
  return (
    <ProtectedRoute path="/experiments">
      <ExperimentsPanel />
    </ProtectedRoute>
  );
}
