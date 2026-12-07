import { request } from "@/api/client";

export type UserRole = "admin" | "editor" | "user";

export interface UserLimits {
  max_projects?: number;
  max_uploads_per_day?: number;
  max_renders_per_day?: number;
  max_publishes_per_day?: number;
  max_ai_rub_month?: number;
}

export interface UserUsage {
  projects?: number;
  sources?: number;
  accounts?: number;
  uploads_today?: number;
  renders_today?: number;
  publishes_today?: number;
}

export interface CurrentUser {
  id: number;
  username: string;
  display_name: string;
  role: UserRole;
  role_label: string;
  is_admin: boolean;
  is_owner_token: boolean;
  is_active: boolean;
  limits: UserLimits;
  allowed_modules: string[] | null;
  usage: UserUsage;
}

export interface AdminUser extends CurrentUser {
  notes: string;
  last_login_at: string | null;
  created_at: string;
  updated_at: string;
  project_ids: number[];
}

export interface RolePreset {
  id: UserRole;
  label: string;
  default_limits: UserLimits;
}

export interface AdminUsersResponse {
  users: AdminUser[];
  roles: RolePreset[];
}

export interface AdminUserCreate {
  username: string;
  password: string;
  display_name?: string;
  role: UserRole;
  limits?: UserLimits;
  allowed_modules?: string[] | null;
  project_ids?: number[];
  notes?: string;
  is_active?: boolean;
}

export interface AdminUserUpdate {
  display_name?: string;
  role?: UserRole;
  is_active?: boolean;
  limits?: UserLimits;
  allowed_modules?: string[] | null;
  clear_allowed_modules?: boolean;
  project_ids?: number[];
  notes?: string;
}

export const usersApi = {
  me: () => request<CurrentUser>("/api/me"),
  list: () => request<AdminUsersResponse>("/api/admin/users"),
  create: (body: AdminUserCreate) => request<AdminUser>("/api/admin/users", { method: "POST", body }),
  update: (id: number, body: AdminUserUpdate) =>
    request<AdminUser>(`/api/admin/users/${id}`, { method: "PATCH", body }),
  resetPassword: (id: number, new_password: string, revoke_sessions = true) =>
    request<AdminUser>(`/api/admin/users/${id}/password`, {
      method: "POST",
      body: { new_password, revoke_sessions },
    }),
  remove: (id: number) => request<{ deleted: boolean }>(`/api/admin/users/${id}`, { method: "DELETE" }),
};
