export type PlatformSession = {
  authenticated: boolean;
  is_platform_operator: boolean;
  account: {
    id: string;
    email: string | null;
    display_name: string | null;
    account_status: string;
  } | null;
  roles: string[];
  permissions: string[];
  error?: string;
};

export type PlatformListResponse<T> = {
  items: T[];
  total: number;
  limit: number;
  offset: number;
};

export type PageApiStatus = "real" | "partial" | "missing";

export type EnterpriseRow = {
  id: string;
  legal_name: string;
  country_code: string;
  registration_status: string;
  record_status: string;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  membership_count: number;
  factory_count: number;
  product_count: number;
  admission_status: string | null;
};

export type EnterpriseDetail = EnterpriseRow & {
  registration_authority: string | null;
  registration_number: string | null;
  legal_form: string | null;
  established_on: string | null;
  profile_description: string | null;
  memberships: Array<{
    id: string;
    membership_role: string;
    membership_status: string;
    joined_at: string | null;
    created_at: string;
    user_account_id: string;
    email: string | null;
    display_name: string | null;
    account_status: string;
  }>;
  applications: Array<{
    id: string;
    application_kind: string;
    status: string;
    current_revision_no: number;
    submitted_at: string | null;
    decided_at: string | null;
    created_at: string;
    updated_at: string;
    latest_review_action: string | null;
  }>;
  admissions: Array<{
    id: string;
    admission_status: string;
    valid_from: string;
    valid_until: string | null;
    approved_at: string;
    application_id: string;
    factory_profile_id: string | null;
  }>;
  factories: Array<{
    id: string;
    profile_name: string;
    profile_status: string;
    relation_type: string;
    relation_status: string;
  }>;
  recent_audit_events: AuditEvent[];
};

export type UserRow = {
  id: string;
  email: string | null;
  display_name: string | null;
  account_status: string;
  identity_provider: string;
  created_at: string;
  updated_at: string;
  membership_count: number;
  enterprise_memberships: string | null;
  platform_roles: string | null;
};

export type UserDetail = {
  id: string;
  email: string | null;
  display_name: string | null;
  account_status: string;
  identity_provider: string;
  created_at: string;
  updated_at: string;
  enterprise_memberships: Array<{
    id: string;
    membership_role: string;
    membership_status: string;
    joined_at: string | null;
    created_at: string;
    enterprise_id: string;
    legal_name: string;
  }>;
  platform_roles: Array<{
    id: string;
    role_code: string;
    scope_type: string;
    assignment_status: string;
    assigned_at: string;
    expires_at: string | null;
    revoked_at: string | null;
    revoke_reason: string | null;
  }>;
  recent_audit_events: AuditEvent[];
};

export type ReviewRow = {
  id: string;
  application_kind: string;
  status: string;
  current_revision_no: number;
  submitted_at: string | null;
  decided_at: string | null;
  created_at: string;
  updated_at: string;
  enterprise_id: string | null;
  target_factory_profile_id: string | null;
  enterprise_name: string | null;
  applicant_email: string | null;
  applicant_name: string | null;
  review_event_count: number;
  latest_review: string | null;
};

export type FactoryRow = {
  id: string;
  profile_name: string;
  profile_status: string;
  created_at: string;
  updated_at: string;
  enterprises: string | null;
  facility_count: number;
  equipment_count: number;
  capacity_record_count: number;
};

export type ProductRow = {
  id: string;
  product_name: string;
  created_at: string;
  updated_at: string;
  enterprise_id: string;
  enterprise_name: string | null;
  model_count: number;
  image_count: number;
  primary_category: string | null;
};

export type FileRow = {
  id: string;
  application_id: string;
  enterprise_id: string | null;
  enterprise_name: string | null;
  step_code: string;
  file_name: string | null;
  detected_mime_type: string | null;
  file_size_bytes: number | null;
  sha256: string | null;
  attachment_status: string;
  scan_status: string;
  created_at: string;
  latest_scan_job_status: string | null;
  latest_scan_verdict: string | null;
};

export type AuditEvent = {
  id: string;
  actor_account_id: string | null;
  actor_type: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  outcome: "success" | "denied" | "failure";
  request_id: string | null;
  metadata: Record<string, unknown>;
  occurred_at: string;
  actor_email?: string | null;
  actor_display_name?: string | null;
};

export type OverviewResponse = {
  counts: Record<string, number>;
  recent_audit_events: AuditEvent[];
  pending_applications: Array<{
    id: string;
    application_kind: string;
    status: string;
    submitted_at: string | null;
    enterprise_name: string | null;
  }>;
};

export type SystemConfigResponse = {
  read_only: boolean;
  app_env: string;
  api_v1_prefix: string;
  identity: {
    provider_id: string;
    issuer_configured: boolean;
    audience_configured: boolean;
    jwks_configured: boolean;
    configured: boolean;
  };
  cors: { origin_count: number };
  private_storage: { configured: boolean; adapter: string };
  supplier_attachments: { max_bytes: number; upload_intent_ttl_seconds: number };
  malware_scanner: { provider_configured: boolean; webhook_secret_configured: boolean };
  generated_at: string;
};

export type EnterpriseRegistrationRow = {
  id: string;
  enterprise_id: string;
  legal_name: string;
  country_code: string;
  registration_authority: string | null;
  registration_number: string | null;
  legal_form: string | null;
  record_status: string;
  review_status: "pending_review" | "approved" | "rejected";
  submitted_at: string;
  reviewed_at: string | null;
  review_reason: string | null;
  created_by_account_id: string;
  created_by_email: string | null;
  created_by_name: string | null;
  reviewed_by_email: string | null;
  membership_count: number;
};

export type OwnershipClaimRow = {
  id: string;
  enterprise_id: string;
  enterprise_name: string | null;
  enterprise_record_status: string | null;
  claimant_account_id: string;
  claimant_email: string | null;
  claimant_name: string | null;
  requested_role: string;
  justification: string;
  status: "submitted" | "under_review" | "approved" | "rejected" | "withdrawn";
  created_at: string;
  decided_at: string | null;
  decided_by_email: string | null;
  decision_reason: string | null;
};
