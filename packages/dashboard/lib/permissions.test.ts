import { describe, expect, it } from "vitest";

import type { MeResponse } from "@/lib/server/auth";
import type { Permission, Preset } from "@/lib/types";
import {
	can,
	decidesAnywhere,
	matchingPreset,
	permissionsIn,
	projectName,
	seesAnyCases,
} from "./permissions";

const PRESETS: Record<Preset, Permission[]> = {
	viewer: ["view_cases"],
	reviewer: ["decide_cases"],
	lead: ["view_cases", "decide_cases", "reassign_cases", "view_audit"],
	project_admin: [
		"view_cases",
		"decide_cases",
		"reassign_cases",
		"cancel_cases",
		"view_audit",
		"manage_agents",
		"configure_project",
		"manage_members",
	],
};

function me(overrides: Partial<MeResponse> = {}): MeResponse {
	return {
		authenticated: true,
		user_id: "u-1",
		email: "a@example.com",
		display_name: "A",
		is_operator: false,
		is_platform_auditor: false,
		projects: [
			{ id: "p-fraud", slug: "fraud", name: "Fraud", permissions: ["decide_cases"] },
			{ id: "p-loyal", slug: "loyalty", name: "Loyalty", permissions: ["view_cases"] },
		],
		...overrides,
	};
}

describe("permissionsIn / can", () => {
	it("returns the user's permissions in that project only", () => {
		expect(can(me(), "p-fraud", "decide_cases")).toBe(true);
		expect(can(me(), "p-loyal", "decide_cases")).toBe(false);
		expect(can(me(), "p-other", "view_cases")).toBe(false);
	});

	it("grants a platform admin nothing implicitly", () => {
		const admin = me({ is_operator: true, projects: [] });
		expect(permissionsIn(admin, "p-fraud").size).toBe(0);
	});

	it("is empty with no user or no project", () => {
		expect(permissionsIn(null, "p-fraud").size).toBe(0);
		expect(permissionsIn(me(), null).size).toBe(0);
	});
});

describe("decidesAnywhere", () => {
	it("is true when any membership can decide", () => {
		expect(decidesAnywhere(me())).toBe(true);
	});
	it("is false for viewers and platform admins without memberships", () => {
		expect(
			decidesAnywhere(
				me({ projects: [{ id: "p", slug: "p", name: "P", permissions: ["view_cases"] }] }),
			),
		).toBe(false);
		expect(decidesAnywhere(me({ is_operator: true, projects: [] }))).toBe(false);
	});
});

describe("matchingPreset", () => {
	it("matches regardless of order", () => {
		expect(
			matchingPreset(["view_audit", "decide_cases", "reassign_cases", "view_cases"], PRESETS),
		).toBe("lead");
	});
	it("returns null for a custom mix", () => {
		expect(matchingPreset(["view_cases", "cancel_cases"], PRESETS)).toBeNull();
	});
	it("returns null when presets aren't loaded", () => {
		expect(matchingPreset(["view_cases"], null)).toBeNull();
	});
});

describe("projectName", () => {
	it("names the project from the user's memberships", () => {
		expect(projectName(me(), "p-loyal")).toBe("Loyalty");
		expect(projectName(me(), "p-unknown")).toBeNull();
	});
});

describe("seesAnyCases", () => {
	it("is true for members who can view or decide", () => {
		expect(seesAnyCases(me())).toBe(true);
	});
	it("is false for a platform admin with no memberships", () => {
		expect(seesAnyCases(me({ is_operator: true, projects: [] }))).toBe(false);
	});
	it("is false for a member who can only manage agents", () => {
		expect(
			seesAnyCases(
				me({ projects: [{ id: "p", slug: "p", name: "P", permissions: ["manage_agents"] }] }),
			),
		).toBe(false);
	});
	it("is true for a platform auditor", () => {
		expect(seesAnyCases(me({ is_platform_auditor: true, projects: [] }))).toBe(true);
	});
});
