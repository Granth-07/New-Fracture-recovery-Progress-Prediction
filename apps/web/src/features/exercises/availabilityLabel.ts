import type { TodayAvailability } from "../../lib/api";

export function availabilityLabel(value: TodayAvailability): string {
  const labels: Record<TodayAvailability, string> = {
    active: "Clinician approved · active",
    ready_from_prescription: "Ready from recorded prescription",
    needs_clarification: "Needs clarification",
    awaiting_approval: "Legacy draft · awaiting clinician approval",
    awaiting_activation: "Legacy approved · awaiting activation",
    no_active_plan: "Instructions needed",
    scheduled: "Scheduled",
    paused: "Paused",
    expired: "Completed / Ended",
  };
  return labels[value];
}
