/**
 * Wire protocol: request/response shapes exchanged with the Python server.
 *
 * The Python server uses snake_case JSON on the HTTP surface. The SDK
 * speaks camelCase internally (idiomatic TS). This file owns the
 * translation so the rest of the SDK doesn't have to think about it.
 *
 * Kept as plain `interface`s (not Zod schemas) — the server is the
 * source of truth for validation; the SDK trusts responses it receives
 * and only validates user inputs (payload/response against caller schemas).
 */

import type {
	ApprovalStage,
	EscalationPolicy,
	TaskStatus,
	VerifierConfig,
} from "../types/index.js";

// ─── POST /api/tasks ─────────────────────────────────────────────────

export interface CreateTaskRequestWire {
	task: string;
	payload: unknown;
	payload_schema: unknown;
	response_schema: unknown;
	form_definition: unknown | null;
	timeout_seconds: number;
	idempotency_key: string;
	assign_to: unknown | null;
	notify: string[] | null;
	verifier_config: unknown | null;
	redact_payload: boolean;
	callback_url: string | null;
	approvals?: ApprovalStageWire[] | null;
	action?: Record<string, unknown> | null;
	escalation?: EscalationPolicyWire | null;
}

export interface EscalationPolicyWire {
	remind_at_percent?: number;
	escalate_at_percent?: number;
	role?: string;
}

export function serializeEscalation(
	policy: EscalationPolicy | undefined,
): EscalationPolicyWire | null {
	if (!policy) return null;
	const wire: EscalationPolicyWire = {};
	if (policy.remindAtPercent !== undefined) wire.remind_at_percent = policy.remindAtPercent;
	if (policy.escalateAtPercent !== undefined) wire.escalate_at_percent = policy.escalateAtPercent;
	if (policy.role !== undefined) wire.role = policy.role;
	return wire;
}

export interface ApprovalStageWire {
	name?: string;
	required?: number;
	role?: string;
	access_level?: string;
	pool?: string;
	emails?: string[];
}

export function serializeApprovals(
	stages: ApprovalStage[] | undefined,
): ApprovalStageWire[] | null {
	if (!stages || stages.length === 0) return null;
	return stages.map((s) => {
		const wire: ApprovalStageWire = {};
		if (s.name !== undefined) wire.name = s.name;
		if (s.required !== undefined) wire.required = s.required;
		if (s.role !== undefined) wire.role = s.role;
		if (s.accessLevel !== undefined) wire.access_level = s.accessLevel;
		if (s.pool !== undefined) wire.pool = s.pool;
		if (s.emails !== undefined) wire.emails = s.emails;
		return wire;
	});
}

export interface CreateTaskResponseWire {
	id: string;
	status: TaskStatus;
	// The server returns the full TaskResponse on create, but the SDK
	// only needs the id — everything else comes back via poll.
}

// ─── GET /api/tasks/{id}/poll ────────────────────────────────────────

export interface PollResponseWire {
	status: TaskStatus;
	response: Record<string, unknown> | null;
	completed_at: string | null;
	timed_out_at: string | null;
	verification_attempt?: number;
}

// ─── Assignment translation ──────────────────────────────────────────

/**
 * Convert the caller-friendly `AssignTo` shape into the server's wire
 * format. Mirrors `awaithumans.client._serialize_assign_to`.
 */
export function serializeAssignTo(assignTo: unknown): unknown | null {
	if (assignTo == null) return null;
	if (typeof assignTo === "string") return { email: assignTo };
	if (Array.isArray(assignTo)) return { emails: assignTo };
	if (typeof assignTo === "object") {
		// The server reads snake_case keys. Passing camelCase through
		// verbatim silently dropped `accessLevel` (routing by role only)
		// and `userId` (task left unassigned).
		const wire: Record<string, unknown> = {};
		for (const [key, value] of Object.entries(assignTo)) {
			wire[ASSIGN_TO_WIRE_KEYS[key] ?? key] = value;
		}
		return wire;
	}
	return { value: String(assignTo) };
}

const ASSIGN_TO_WIRE_KEYS: Record<string, string> = {
	accessLevel: "access_level",
	userId: "user_id",
};

// ─── Verifier translation ────────────────────────────────────────────

interface VerifierConfigWire {
	provider: string;
	model?: string;
	instructions: string;
	max_attempts: number;
	api_key_env?: string;
}

/**
 * Convert the caller-facing `VerifierConfig` (camelCase, idiomatic TS)
 * into the snake_case wire shape the Python server's Pydantic
 * `VerifierConfig` validates against. Without this translation the
 * server's `extra="ignore"` default silently drops camelCase fields
 * and the verifier runs with `max_attempts=3` regardless of the
 * caller's choice.
 */
export function serializeVerifierConfig(
	config: VerifierConfig | undefined | null,
): VerifierConfigWire | null {
	if (config == null) return null;
	const wire: VerifierConfigWire = {
		provider: config.provider,
		instructions: config.instructions,
		max_attempts: config.maxAttempts,
	};
	if (config.model !== undefined) wire.model = config.model;
	if (config.apiKeyEnv !== undefined) wire.api_key_env = config.apiKeyEnv;
	return wire;
}
