/**
 * Projects, members, agent keys and the access log.
 *
 * Server-side authorisation is the control; these calls just surface
 * whatever the server allows. A 403 comes back as an ApiError whose
 * message is safe to show.
 */

import type {
	AccessLogEntry,
	AgentKey,
	CreatedAgentKey,
	MemberCandidate,
	Permission,
	PermissionCatalog,
	Preset,
	Project,
	ProjectMember,
} from "@/lib/types";
import { apiFetch } from "./client";

const p = (ref: string) => `/api/projects/${encodeURIComponent(ref)}`;

export async function fetchPermissionCatalog(): Promise<PermissionCatalog> {
	return apiFetch<PermissionCatalog>("/api/permissions");
}

export async function fetchProjects(includeArchived = false): Promise<Project[]> {
	const q = includeArchived ? "?include_archived=true" : "";
	return apiFetch<Project[]>(`/api/projects${q}`);
}

export async function fetchProject(ref: string): Promise<Project> {
	return apiFetch<Project>(p(ref));
}

export async function createProject(body: {
	slug: string;
	name: string;
	description?: string | null;
	admin_user_id?: string | null;
}): Promise<Project> {
	return apiFetch<Project>("/api/projects", {
		method: "POST",
		body: JSON.stringify(body),
	});
}

export async function updateProject(
	ref: string,
	body: {
		name?: string;
		description?: string | null;
		archived?: boolean;
		min_approvers?: number;
		max_send_backs?: number;
		reminder_at_percent?: number;
		escalate_at_percent?: number;
		escalation_role?: string;
	},
): Promise<Project> {
	return apiFetch<Project>(p(ref), {
		method: "PATCH",
		body: JSON.stringify(body),
	});
}

// ─── Members ─────────────────────────────────────────────────────────

export async function fetchMembers(ref: string): Promise<ProjectMember[]> {
	return apiFetch<ProjectMember[]>(`${p(ref)}/members`);
}

export interface SetMemberBody {
	/** Exactly one of `permissions` / `preset`. */
	permissions?: Permission[];
	preset?: Preset;
	role?: string | null;
	access_level?: string | null;
	pool?: string | null;
}

export async function setMember(
	ref: string,
	userId: string,
	body: SetMemberBody,
): Promise<ProjectMember> {
	return apiFetch<ProjectMember>(
		`${p(ref)}/members/${encodeURIComponent(userId)}`,
		{ method: "PUT", body: JSON.stringify(body) },
	);
}

export async function removeMember(ref: string, userId: string): Promise<void> {
	await apiFetch<void>(`${p(ref)}/members/${encodeURIComponent(userId)}`, {
		method: "DELETE",
	});
}

export async function searchMemberCandidates(
	ref: string,
	query: string,
): Promise<MemberCandidate[]> {
	const q = new URLSearchParams({ q: query }).toString();
	return apiFetch<MemberCandidate[]>(`${p(ref)}/member-candidates?${q}`);
}

// ─── Agent keys ──────────────────────────────────────────────────────

export async function fetchAgentKeys(ref: string): Promise<AgentKey[]> {
	return apiFetch<AgentKey[]>(`${p(ref)}/agent-keys`);
}

export async function createAgentKey(ref: string, name: string): Promise<CreatedAgentKey> {
	return apiFetch<CreatedAgentKey>(`${p(ref)}/agent-keys`, {
		method: "POST",
		body: JSON.stringify({ name }),
	});
}

export async function revokeAgentKey(ref: string, keyId: string): Promise<void> {
	await apiFetch<void>(`${p(ref)}/agent-keys/${encodeURIComponent(keyId)}`, {
		method: "DELETE",
	});
}

// ─── Access log ──────────────────────────────────────────────────────

export async function fetchAccessLog(
	ref: string,
	params?: { limit?: number; offset?: number },
): Promise<AccessLogEntry[]> {
	const sp = new URLSearchParams();
	if (params?.limit) sp.set("limit", String(params.limit));
	if (params?.offset) sp.set("offset", String(params.offset));
	const q = sp.toString();
	return apiFetch<AccessLogEntry[]>(`${p(ref)}/access-log${q ? `?${q}` : ""}`);
}
