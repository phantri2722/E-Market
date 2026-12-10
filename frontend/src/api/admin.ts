import { requestForBuyer, type UserRole } from "./accounts";

export type AdminCategory = {
  id: string; slug: string; name: string; parent_id: string | null; version: number; product_count: number;
};
export type AdminUser = { id: string; email: string; full_name: string; role: UserRole };
export type AdminShop = {
  id: string; slug: string; name: string; province_code: string; member_count: number; product_count: number;
};
export type ShopMembership = { shop_id: string; user_id: string; email: string; full_name: string };
export type ReviewReport = {
  id: string; status: "open" | "retained" | "removed"; reason: string; details: string; created_at: string;
  resolved_at: string | null;
  review: { id: string; rating: number; body: string; status: string; product_id: string; product_name: string };
};
export type ProductReport = {
  id: string; status: "open" | "retained" | "withdrawn"; reason: string; details: string; created_at: string;
  resolved_at: string | null;
  product: { id: string; name: string; status: string; shop_name: string; unit_price_vnd: string };
};
export type SystemStatus = {
  database: "ok";
  outbox: { pending: number; oldest_pending_age_seconds: number | null; retried_pending: number };
  open_review_reports: number;
  open_product_reports: number;
  routes: { route: string; requests: number; server_errors: number; client_errors: number; mean_ms: number | null;
            p95_upper_bound_ms: number | null }[];
  dependencies: { name: string; status: "ok" | "degraded" | "down"; detail: string }[];
  queues: { name: string; messages: number; dead_letter: boolean }[];
  circuits: { name: string; state: "closed" | "open" | "half_open"; consecutive_failures: number; opened_count: number;
              rejected_calls: number; retry_after_seconds: number | null }[];
  alerts: { severity: "warning" | "critical"; code: string; message: string }[];
};

const admin = (path: string) => `/admin${path}`;

export const fetchCategories = (userId: string) =>
  requestForBuyer<{ items: AdminCategory[] }>(userId, admin("/categories"));
export const createCategory = (userId: string, body: { name: string; slug: string; parent_id: string | null }) =>
  requestForBuyer<AdminCategory>(userId, admin("/categories"), "POST", body);
export const updateCategory = (userId: string, id: string, body: { name?: string; parent_id?: string | null }) =>
  requestForBuyer<AdminCategory>(userId, admin(`/categories/${id}`), "PATCH", body);

export const fetchUsers = (userId: string, role: string | null, before: string | null) => {
  const params = new URLSearchParams();
  if (role) params.set("role", role);
  if (before) params.set("before_user_id", before);
  return requestForBuyer<{ items: AdminUser[]; next_before_user_id: string | null }>(userId, admin(`/users?${params}`));
};
export const createStaff = (userId: string,
                            body: { email: string; full_name: string; role: "seller" | "admin"; password: string }) =>
  requestForBuyer<AdminUser>(userId, admin("/users"), "POST", body);

export const fetchShops = (userId: string) => requestForBuyer<{ items: AdminShop[] }>(userId, admin("/shops"));
export const createShop = (userId: string, body: { slug: string; name: string; province_code: string }) =>
  requestForBuyer<AdminShop>(userId, admin("/shops"), "POST", body);
export const fetchMembers = (userId: string, shopId: string) =>
  requestForBuyer<{ items: ShopMembership[] }>(userId, admin(`/shops/${shopId}/members`));
export const addMember = (userId: string, shopId: string, memberId: string) =>
  requestForBuyer<ShopMembership>(userId, admin(`/shops/${shopId}/members/${memberId}`), "PUT");
export const removeMember = (userId: string, shopId: string, memberId: string) =>
  requestForBuyer<void>(userId, admin(`/shops/${shopId}/members/${memberId}`), "DELETE");

export const fetchReviewReports = (userId: string, status: string) =>
  requestForBuyer<{ items: ReviewReport[]; next_before_report_id: string | null }>(
    userId, admin(`/review-reports?status=${status}`));
export const resolveReviewReport = (userId: string, id: string, decision: "retain" | "remove") =>
  requestForBuyer<ReviewReport>(userId, admin(`/review-reports/${id}/resolve`), "POST", { decision });
export const fetchProductReports = (userId: string, status: string) =>
  requestForBuyer<{ items: ProductReport[]; next_before_report_id: string | null }>(
    userId, admin(`/product-reports?status=${status}`));
export const resolveProductReport = (userId: string, id: string, decision: "retain" | "withdraw") =>
  requestForBuyer<ProductReport>(userId, admin(`/product-reports/${id}/resolve`), "POST", { decision });
export const liftModeration = (userId: string, productId: string) =>
  requestForBuyer<void>(userId, admin(`/products/${productId}/lift-moderation`), "POST");

export const fetchSystemStatus = (userId: string) => requestForBuyer<SystemStatus>(userId, admin("/system/status"));
