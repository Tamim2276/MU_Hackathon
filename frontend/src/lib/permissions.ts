import type { RoleId } from "@/lib/roles";

/** Permission matrix from BUILD_PLAN 6.2. The backend enforces it (403); the UI only disables buttons. */
export const PERMISSIONS = {
  replay_scenario: ["sre_oncall", "platform_engineer"],
  recompute: ["sre_oncall", "platform_engineer"],
  change_slo_config: ["platform_engineer"],
  confirm_attribution: ["sre_oncall", "platform_engineer", "service_owner"],
  change_severity: ["sre_oncall", "platform_engineer", "eng_manager"],
  approve_action: ["sre_oncall", "platform_engineer"],
  execute_action: ["sre_oncall", "platform_engineer"],
  close_incident: ["sre_oncall", "platform_engineer"],
  reopen_incident: ["sre_oncall", "platform_engineer"],
  kill_switch: ["sre_oncall", "platform_engineer", "eng_manager"],
  change_autonomy: ["sre_oncall", "platform_engineer"],
  release_app: ["platform_engineer"],
} as const satisfies Record<string, readonly RoleId[]>;

export type Permission = keyof typeof PERMISSIONS;

export function can(role: RoleId, permission: Permission): boolean {
  return (PERMISSIONS[permission] as readonly RoleId[]).includes(role);
}

/** Text for a disabled button, naming who may do it (mirrors the 403 body). */
export function whoCan(permission: Permission): string {
  return `Needs ${permission} — held by ${PERMISSIONS[permission].join(", ")}`;
}
