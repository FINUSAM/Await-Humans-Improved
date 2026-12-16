/**
 * Dashboard types — mirrors the Python API server's response models.
 *
 * Core type definitions live here. Form primitive types live in form-types.ts
 * (one file, twenty-seven field shapes) and are re-exported below.
 */

export * from "@/lib/form-types";
import type { FormDefinition } from "@/lib/form-types";

export interface Task {
	id: string;
	idempotency_key: string;
	task: string;
	payload: Record<string, unknown> | null;
	payload_schema: Record<string, unknown>;
	response_schema: Record<string, unknown>;
	form_definition: FormDefinition | null;
	/**
	 * Caller-supplied free-form context shown to the reviewer
	 * verbatim. Examples: customer company, business vertical,
	 * escalation tier. Free-form string→string map; nested
	 * structures are rejected at the server schema layer.
	 */
	task_metadata: Record<string, string> | null;
	/**
	 * Pre-computed extraction snapshot (AwaitVerify Flow A / Flow B).
	 * Matches the shape of `response_schema`. The form renderer mounts
	 * the form with these values pre-populated so the reviewer
	 * verifies/corrects rather than re-types. Null for pure-human
	 * review or non-AwaitVerify await_human callers.
	 */
	initial_response: Record<string, unknown> | null;
	/**
	 * Whether the server should clear `response` after a successful
	 * callback delivery (AwaitVerify pattern). The customer's process
	 * is the canonical destination; the dashboard's read-back falls
	 * back to a placeholder once redaction has happened.
	 */
	redact_response_after_submit: boolean;
	/**
	 * Stamped when redaction actually fires. Non-null means
	 * `response` has been cleared and the dashboard should render
	 * the "Response delivered" placeholder instead of the structured
	 * read-back. ISO 8601 UTC string.
	 */
	response_redacted_at: string | null;
	status: TaskStatus;
	/** The project this case belongs to — decides who can see / decide it. */
	project_id: string;
	assign_to: Record<string, unknown> | null;
	assigned_to_email: string | null;
	assigned_to_user_id: string | null;
	assigned_to_display_name: string | null;
	assigned_to_slack_user_id: string | null;
	response: Record<string, unknown> | null;
	verifier_result: Record<string, unknown> | null;
	verification_attempt: number;
	timeout_seconds: number;
	redact_payload: boolean;
	created_at: string;
	updated_at: string;
	completed_at: string | null;
	timed_out_at: string | null;
	completed_by_email: string | null;
	completed_by_user_id: string | null;
	completed_by_display_name: string | null;
	completed_by_slack_user_id: string | null;
	completed_via_channel: string | null;
	/** Review stages after the analyst's decision; null = no chain. */
	approval_chain: ApprovalStageSpec[] | null;
	/** 0 = waiting for the analyst; n = waiting for review stage n. */
	approval_stage: number;
	/** Bumped each time a reviewer sends the case back. */
	approval_round: number;
	/** The analyst's decision while reviewers look at it. */
	proposed_response: Record<string, unknown> | null;
	/** The exact action the agent will execute if approved. */
	action: Record<string, unknown> | null;
	action_fingerprint: string | null;
	/** Per-case reminder / escalation override sent by the agent. */
	escalation_policy: Record<string, unknown> | null;
	/** When the current holder is reminded / the case escalates. */
	remind_at: string | null;
	escalate_at: string | null;
	reminded_at: string | null;
	escalated_at: string | null;
}

/** The signed-in person's out-of-office status. */
export interface AwayStatus {
	away_until: string | null;
	delegate_user_id: string | null;
	delegate_label: string | null;
	/** Cases handed to the delegate by the last change. */
	handed_over: number;
}

export interface ApprovalStageSpec {
	name?: string;
	required?: number;
	role?: string;
	access_level?: string;
	pool?: string;
	emails?: string[];
}

export type ApprovalVerdict =
	| "pending"
	| "submitted"
	| "approved"
	| "sent_back"
	| "rejected"
	| "superseded";

/** One person's part in a case's approval chain. */
export interface Approval {
	id: string;
	round: number;
	stage: number;
	stage_name: string;
	user_id: string | null;
	user_label: string | null;
	verdict: ApprovalVerdict;
	comment: string | null;
	proposed_response: Record<string, unknown> | null;
	decision_fingerprint: string | null;
	created_at: string;
	decided_at: string | null;
}

export type TaskStatus =
	| "created"
	| "notified"
	| "assigned"
	| "in_progress"
	| "submitted"
	| "verified"
	| "completed"
	| "rejected"
	| "timed_out"
	| "cancelled"
	| "verification_exhausted";

export interface AuditEntry {
	id: string;
	task_id: string;
	from_status: string | null;
	to_status: string;
	action: string;
	actor_type: string;
	actor_email: string | null;
	channel: string | null;
	extra_data: Record<string, unknown> | null;
	created_at: string;
}

export interface CompleteTaskRequest {
	response: Record<string, unknown>;
	completed_by_email?: string;
	completed_via_channel?: string;
}

export interface HealthResponse {
	status: string;
	version: string;
}

// ─── Projects & access control ───────────────────────────────────────

/** Per-project permission — mirrors `core/permissions.py::Permission`. */
export type Permission =
	| "view_cases"
	| "decide_cases"
	| "reassign_cases"
	| "cancel_cases"
	| "view_audit"
	| "manage_agents"
	| "configure_project"
	| "manage_members";

export type Preset = "viewer" | "reviewer" | "lead" | "project_admin";

export interface PermissionCatalog {
	permissions: Permission[];
	presets: Record<Preset, Permission[]>;
}

/** A project as seen by the current user, with their permissions there. */
export interface ProjectAccess {
	id: string;
	slug: string;
	name: string;
	permissions: Permission[];
}

export interface Project {
	id: string;
	slug: string;
	name: string;
	description: string | null;
	created_at: string;
	archived_at: string | null;
	/** Floor on people per case (analyst + approvers); null = none. */
	min_approvers: number | null;
	/** Send-backs allowed before a further one rejects the case. */
	max_send_backs: number;
	/** Remind / escalate at this % of each holder's time left; null = off. */
	reminder_at_percent: number | null;
	escalate_at_percent: number | null;
	/** Role escalations go to; null = anyone who can reassign cases. */
	escalation_role: string | null;
	my_permissions: Permission[];
}

export interface ProjectMember {
	user_id: string;
	email: string | null;
	display_name: string | null;
	active: boolean;
	permissions: Permission[];
	role: string | null;
	access_level: string | null;
	pool: string | null;
}

export interface MemberCandidate {
	user_id: string;
	email: string | null;
	display_name: string | null;
}

/** Someone an open case can be reassigned to (a project decider). */
export type AssigneeCandidate = MemberCandidate;

export interface AgentKey {
	id: string;
	name: string;
	key_prefix: string;
	created_at: string;
	last_used_at: string | null;
	revoked_at: string | null;
}

/** Returned once at creation — `key` is never shown again. */
export interface CreatedAgentKey extends AgentKey {
	key: string;
}

export interface AccessLogEntry {
	id: string;
	action: string;
	actor_kind: string;
	actor_user_id: string | null;
	target_user_id: string | null;
	target_agent_key_id: string | null;
	before: Record<string, unknown> | null;
	after: Record<string, unknown> | null;
	created_at: string;
	/** Display names resolved by the server (null if the user/key is gone). */
	actor_label: string | null;
	target_label: string | null;
}

/** A project webhook that receives the project's case events. */
export interface WebhookSubscription {
	id: string;
	url: string;
	description: string | null;
	/** null = every event type. */
	event_types: string[] | null;
	active: boolean;
	created_at: string;
	health: "new" | "healthy" | "failing";
	consecutive_failures: number;
	failing_since: string | null;
	last_success_at: string | null;
	last_failure_at: string | null;
	last_error: string | null;
	/** Deliveries that gave up and can be retried. */
	failed_deliveries: number;
}

/** Returned once at creation — `secret` is never shown again. */
export interface CreatedWebhook {
	subscription: WebhookSubscription;
	secret: string;
}
