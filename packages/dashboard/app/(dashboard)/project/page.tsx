"use client";

/**
 * One project: members matrix, agent keys, access log, settings.
 * `?ref=<slug>&tab=<tab>` — query params rather than a dynamic route
 * because the dashboard ships as a static export.
 */

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { ErrorBanner } from "@/components/error-banner";
import { Eyebrow } from "@/components/eyebrow";
import { AccessLogPanel } from "@/components/projects/access-log-panel";
import { AgentKeysPanel } from "@/components/projects/agent-keys-panel";
import { MembersPanel } from "@/components/projects/members-panel";
import { ProjectSettingsPanel } from "@/components/projects/project-settings-panel";
import { WebhooksPanel } from "@/components/projects/webhooks-panel";
import { TerminalSpinner } from "@/components/terminal-spinner";
import { matchingPreset, PRESET_LABELS } from "@/lib/permissions";
import {
	fetchMe,
	fetchPermissionCatalog,
	fetchProject,
	type MeResponse,
	type PermissionCatalog,
	type Project,
} from "@/lib/server";
import { useSelectedProject } from "@/lib/use-selected-project";
import { cn } from "@/lib/utils";

type Tab = "members" | "agents" | "webhooks" | "access-log" | "settings";

const TAB_LABELS: Record<Tab, string> = {
	members: "Members",
	agents: "Agent keys",
	webhooks: "Webhooks",
	"access-log": "Access log",
	settings: "Settings",
};

/** Which tabs this viewer may open — mirrors the server's checks. */
function visibleTabs(project: Project, me: MeResponse | null): Tab[] {
	const mine = new Set(project.my_permissions);
	const admin = !!me?.is_operator;
	const auditor = !!me?.is_platform_auditor;
	const tabs: Tab[] = [];
	if (admin || auditor || mine.has("manage_members")) tabs.push("members");
	if (mine.has("manage_agents")) tabs.push("agents");
	if (mine.has("configure_project")) tabs.push("webhooks");
	if (admin || auditor || mine.has("view_audit") || mine.has("manage_members")) {
		tabs.push("access-log");
	}
	tabs.push("settings");
	return tabs;
}

function ProjectPageInner() {
	const params = useSearchParams();
	const router = useRouter();
	const ref = params.get("ref") ?? "";
	const [me, setMe] = useState<MeResponse | null>(null);
	const [project, setProject] = useState<Project | null>(null);
	const [catalog, setCatalog] = useState<PermissionCatalog | null>(null);
	const [error, setError] = useState<string | null>(null);
	const [, setSelectedProject] = useSelectedProject();

	useEffect(() => {
		if (!ref) {
			setError("No project given.");
			return;
		}
		Promise.all([
			fetchProject(ref),
			fetchMe().catch(() => null),
			fetchPermissionCatalog().catch(() => null),
		])
			.then(([p, m, c]) => {
				setProject(p);
				setMe(m);
				setCatalog(c);
				setError(null);
			})
			.catch((err) => setError(err instanceof Error ? err.message : "Failed to load project"));
	}, [ref]);

	if (error) {
		return (
			<div className="max-w-5xl">
				<Link href="/projects" className="text-white/40 text-sm hover:text-white/60 mb-4 block">
					← Projects
				</Link>
				<ErrorBanner message={error} />
			</div>
		);
	}
	if (!project) return <TerminalSpinner label="loading project" size="md" />;

	const tabs = visibleTabs(project, me);
	const requested = params.get("tab") as Tab | null;
	const tab: Tab = requested && tabs.includes(requested) ? requested : tabs[0];
	const preset = matchingPreset(project.my_permissions, catalog?.presets ?? null);
	const canViewCases = project.my_permissions.includes("view_cases") ||
		project.my_permissions.includes("decide_cases");

	return (
		<div className="max-w-5xl">
			<Link href="/projects" className="text-white/40 text-sm hover:text-white/60 mb-2 block">
				← Projects
			</Link>
			<div className="flex items-start justify-between gap-4 mb-6">
				<div>
					<div className="flex items-center gap-3">
						<h1 className="text-2xl font-bold">{project.name}</h1>
						<span className="text-xs font-mono text-white/35">{project.slug}</span>
						{project.archived_at && (
							<Eyebrow size="micro" tone="muted" mono>
								archived
							</Eyebrow>
						)}
					</div>
					{project.description && (
						<p className="text-white/45 text-sm mt-1">{project.description}</p>
					)}
					<p className="text-[11px] text-white/35 mt-2">
						Your access:{" "}
						<span className="text-white/60">
							{project.my_permissions.length === 0
								? "none — you can manage structure but not see cases"
								: preset
									? PRESET_LABELS[preset]
									: project.my_permissions.join(", ")}
						</span>
					</p>
				</div>
				{canViewCases && (
					<button
						type="button"
						onClick={() => {
							setSelectedProject(project.slug);
							router.push("/");
						}}
						className="shrink-0 px-3 py-1.5 text-xs rounded-md border border-white/15 text-white/70 hover:text-white hover:bg-white/5"
					>
						View cases →
					</button>
				)}
			</div>

			<div className="flex gap-1 border-b border-white/10 mb-5">
				{tabs.map((t) => (
					<Link
						key={t}
						href={`/project?ref=${encodeURIComponent(project.slug)}&tab=${t}`}
						className={cn(
							"px-3 py-2 text-sm -mb-px border-b-2 transition-colors",
							t === tab
								? "border-brand text-fg"
								: "border-transparent text-white/50 hover:text-white",
						)}
					>
						{TAB_LABELS[t]}
					</Link>
				))}
			</div>

			{tab === "members" && (
				<MembersPanel
					project={project}
					catalog={catalog}
					meUserId={me?.user_id ?? null}
					isPlatformAdmin={!!me?.is_operator}
				/>
			)}
			{tab === "agents" && <AgentKeysPanel project={project} />}
			{tab === "webhooks" && <WebhooksPanel project={project} />}
			{tab === "access-log" && <AccessLogPanel project={project} />}
			{tab === "settings" && (
				<ProjectSettingsPanel
					project={project}
					canConfigure={!!me?.is_operator || project.my_permissions.includes("configure_project")}
					isPlatformAdmin={!!me?.is_operator}
					onChanged={setProject}
				/>
			)}
		</div>
	);
}

export default function ProjectPage() {
	return (
		<Suspense fallback={<TerminalSpinner label="loading project" size="md" />}>
			<ProjectPageInner />
		</Suspense>
	);
}
