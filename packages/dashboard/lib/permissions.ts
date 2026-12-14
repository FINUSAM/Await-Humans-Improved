/**
 * Per-project permissions — display labels and lookup helpers.
 *
 * The server is the authority on every check; these helpers only decide
 * which buttons to show so people don't click into a guaranteed 403.
 */

import type { MeResponse } from "@/lib/server/auth";
import type { Permission, Preset } from "@/lib/types";

/** Column order for the members matrix. Mirrors the server's enum order. */
export const PERMISSION_ORDER: readonly Permission[] = [
	"view_cases",
	"decide_cases",
	"reassign_cases",
	"cancel_cases",
	"view_audit",
	"manage_agents",
	"configure_project",
	"manage_members",
] as const;

export const PERMISSION_LABELS: Record<Permission, { short: string; help: string }> = {
	view_cases: { short: "View", help: "See the project's cases and their history" },
	decide_cases: {
		short: "Decide",
		help: "Approve or reject cases — only ones assigned to them",
	},
	reassign_cases: { short: "Reassign", help: "Move a case to another member" },
	cancel_cases: { short: "Cancel", help: "Withdraw a case" },
	view_audit: { short: "Audit", help: "See the project's full decision and access trail" },
	manage_agents: { short: "Agents", help: "Create and revoke the project's agent keys" },
	configure_project: { short: "Configure", help: "Rename and describe the project" },
	manage_members: {
		short: "Members",
		help: "Add and remove people, grant or revoke their permissions",
	},
};

export const PRESET_ORDER: readonly Preset[] = [
	"viewer",
	"reviewer",
	"lead",
	"project_admin",
] as const;

export const PRESET_LABELS: Record<Preset, string> = {
	viewer: "Viewer",
	reviewer: "Reviewer",
	lead: "Lead",
	project_admin: "Project admin",
};

/** The current user's permissions in one project (empty if not a member). */
export function permissionsIn(
	me: MeResponse | null,
	projectId: string | null | undefined,
): ReadonlySet<Permission> {
	if (!me || !projectId) return new Set();
	const p = me.projects?.find((x) => x.id === projectId);
	return new Set(p?.permissions ?? []);
}

export function can(
	me: MeResponse | null,
	projectId: string | null | undefined,
	permission: Permission,
): boolean {
	return permissionsIn(me, projectId).has(permission);
}

/** The preset whose permission set equals `perms` exactly, else null ("Custom"). */
export function matchingPreset(
	perms: readonly Permission[],
	presets: Record<Preset, Permission[]> | null,
): Preset | null {
	if (!presets) return null;
	const have = [...perms].sort().join(",");
	for (const preset of PRESET_ORDER) {
		if ([...(presets[preset] ?? [])].sort().join(",") === have) return preset;
	}
	return null;
}

/** True if the user can decide cases in at least one project. */
export function decidesAnywhere(me: MeResponse | null): boolean {
	return !!me?.projects?.some((p) => p.permissions.includes("decide_cases"));
}

/** Project display name for a case's project_id, from the user's memberships. */
export function projectName(me: MeResponse | null, projectId: string): string | null {
	return me?.projects?.find((p) => p.id === projectId)?.name ?? null;
}

/**
 * True if the user can see any cases at all — a member who can view or
 * decide somewhere, or a platform auditor. A platform admin with no
 * memberships sees none.
 */
export function seesAnyCases(me: MeResponse | null): boolean {
	if (!me) return false;
	if (me.is_platform_auditor) return true;
	return !!me.projects?.some(
		(p) => p.permissions.includes("view_cases") || p.permissions.includes("decide_cases"),
	);
}
