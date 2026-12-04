/** Demo roles (BUILD_PLAN 6.2). The role is sent as X-Role; the actor id as X-Actor (A2 S2). */
export const ROLES = [
  { id: "sre_oncall", label: "SRE on call" },
  { id: "platform_engineer", label: "Platform engineer" },
  { id: "service_owner", label: "Service owner" },
  { id: "eng_manager", label: "Engineering manager" },
] as const;

export type RoleId = (typeof ROLES)[number]["id"];

export const DEFAULT_ROLE: RoleId = "sre_oncall";
export const ROLE_STORAGE_KEY = "chabagan.role";

export function isRoleId(value: unknown): value is RoleId {
  return ROLES.some((r) => r.id === value);
}

export function roleLabel(id: RoleId): string {
  return ROLES.find((r) => r.id === id)?.label ?? id;
}

/** Read the saved role; storage can be missing or blocked, so fall back to the default. */
export function loadRole(): RoleId {
  try {
    const saved = window.localStorage.getItem(ROLE_STORAGE_KEY);
    return isRoleId(saved) ? saved : DEFAULT_ROLE;
  } catch {
    return DEFAULT_ROLE;
  }
}

export function saveRole(id: RoleId): void {
  try {
    window.localStorage.setItem(ROLE_STORAGE_KEY, id);
  } catch {
    // storage unavailable: the role still works for this page view
  }
}
