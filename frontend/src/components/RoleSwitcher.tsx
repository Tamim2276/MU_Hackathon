"use client";

import { useRole } from "@/components/RoleProvider";
import { isRoleId, ROLES } from "@/lib/roles";

export function RoleSwitcher() {
  const { role, setRole } = useRole();
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="text-slate-200">Acting as</span>
      <select
        aria-label="Role"
        className="border-slate-300 bg-white font-medium text-slate-900"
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
