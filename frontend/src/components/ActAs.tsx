"use client";

import { useRole } from "@/components/RoleProvider";
import { PERMISSIONS, can, type Permission } from "@/lib/permissions";
import { roleLabel, type RoleId } from "@/lib/roles";

/**
 * Beginner mode asks for a role only when an action needs it (final plan, track 3, step 3):
 * "To approve, act as SRE on call [Switch]". Renders nothing when the current role may already do it.
 */
export function ActAs({
  permission,
  verb,
}: {
  permission: Permission;
  verb: string;
}) {
  const { role, setRole } = useRole();
  if (can(role, permission)) return null;
  const next = PERMISSIONS[permission][0] as RoleId;
  return (
    <p className="flex flex-wrap items-center gap-2 rounded-md bg-amber-50 px-3 py-2 text-sm text-slate-900">
      <span>
        To {verb}, act as <strong>{roleLabel(next)}</strong> (you are{" "}
        {roleLabel(role)}).
      </span>
      <button
        type="button"
        className="rounded-md border border-amber-700 px-3 py-1 text-sm font-semibold text-amber-900 hover:bg-amber-100"
        onClick={() => setRole(next)}
      >
        Act as {roleLabel(next)}
      </button>
    </p>
  );
}
