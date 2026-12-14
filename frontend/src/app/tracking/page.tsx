"use client";

import TrackingPanel from "./TrackingPanel";
import ProtectedRoute from "@/components/protected-route";

export default function TrackingPage() {
  return (
    <ProtectedRoute path="/tracking">
      <TrackingPanel />
    </ProtectedRoute>
  );
}
