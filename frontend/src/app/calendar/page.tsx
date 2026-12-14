"use client";

import CalendarPanel from "./CalendarPanel";
import ProtectedRoute from "@/components/protected-route";

export default function CalendarPage() {
  return (
    <ProtectedRoute path="calendar">
      <CalendarPanel />
    </ProtectedRoute>
  );
}
