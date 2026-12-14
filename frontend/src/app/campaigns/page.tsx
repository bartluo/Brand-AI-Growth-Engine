"use client";

import CampaignPanel from "./CampaignPanel";
import ProtectedRoute from "@/components/protected-route";

export default function CampaignsPage() {
  return (
    <ProtectedRoute path="campaigns">
      <CampaignPanel />
    </ProtectedRoute>
  );
}
