"use client";

import SeoOptimizationPanel from "./SeoOptimizationPanel";
import ProtectedRoute from "@/components/protected-route";

export default function SeoOptimizationPage() {
  return (
    <ProtectedRoute path="/seo-optimization">
      <SeoOptimizationPanel />
    </ProtectedRoute>
  );
}
