"use client";

import { useRole } from "@/components/RoleProvider";
import { isRoleId, ROLES } from "@/lib/roles";

export function RoleSwitcher() {
  const { role, setRole } = useRole();
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="text-slate-300">Acting as</span>
      <select
        aria-label="Role"
        className="rounded bg-slate-800 px-2 py-1 text-white"
        value={role}
        onChange={(e) => {
          if (isRoleId(e.target.value)) setRole(e.target.value);
        }}
      >
        {ROLES.map((r) => (
          <option key={r.id} value={r.id}>
            {r.label}
          </option>
        ))}
      </select>
    </label>
  );
}
