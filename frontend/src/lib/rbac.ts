import type { MeResponse } from "../lib/types";

/**
 * Role → permission mapping mirrors backend ROLE_PERMISSIONS in
 * backend/app/core/security.py. The UI only hides affordances; the backend
 * always re-checks and returns 403, which the pages surface as an error.
 */
const PERMISSIONS: Record<string, string[]> = {
  admin: ["read", "write", "approve", "admin", "cs", "eval"],
  reviewer: ["read", "write", "approve", "cs", "eval"],
  operator: ["read", "write", "eval"],
  cs_agent: ["read", "cs"],
  viewer: ["read"],
};

export function hasPermission(me: MeResponse | null, permission: string): boolean {
  if (!me) return false;
  return (PERMISSIONS[me.role] ?? []).includes(permission);
}

export function canApprove(me: MeResponse | null): boolean {
  return hasPermission(me, "approve");
}

export function canWrite(me: MeResponse | null): boolean {
  return hasPermission(me, "write");
}

export const ROLE_LABEL: Record<string, string> = {
  admin: "企业管理员",
  reviewer: "审核员",
  operator: "运营",
  cs_agent: "客服专员",
  viewer: "只读观察者",
};
