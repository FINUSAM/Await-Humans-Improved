"use client";

import { Archive, FolderKanban, Plus } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { ErrorBanner } from "@/components/error-banner";
import { Eyebrow } from "@/components/eyebrow";
import { CreateProjectForm } from "@/components/projects/create-project-form";
import { SettingsSection } from "@/components/settings/section";
import { TerminalSpinner } from "@/components/terminal-spinner";
import { matchingPreset, PRESET_LABELS } from "@/lib/permissions";
import {
	fetchMe,
	fetchPermissionCatalog,
	fetchProjects,
	type MeResponse,
	type PermissionCatalog,
	type Project,
} from "@/lib/server";

export default function ProjectsPage() {
	const [me, setMe] = useState<MeResponse | null>(null);
	const [projects, setProjects] = useState<Project[] | null>(null);
	const [catalog, setCatalog] = useState<PermissionCatalog | null>(null);
	const [showArchived, setShowArchived] = useState(false);
	const [creating, setCreating] = useState(false);
	const [error, setError] = useState<string | null>(null);

	const load = useCallback(async () => {
		try {
			setProjects(await fetchProjects(showArchived));
			setError(null);
		} catch (err) {
			setError(err instanceof Error ? err.message : "Failed to load projects");
		}
	}, [showArchived]);

	useEffect(() => {
		fetchMe()
			.then(setMe)
			.catch(() => setMe(null));
		fetchPermissionCatalog()
			.then(setCatalog)
			.catch(() => setCatalog(null));
	}, []);

	useEffect(() => {
		load();
	}, [load]);

	const isPlatformAdmin = !!me?.is_operator;

	return (
		<div className="max-w-4xl">
			<div className="mb-8">
				<h1 className="text-2xl font-bold">Projects</h1>
				<p className="text-white/45 text-sm mt-1">
					Each team gets its own project with its own people, agents and cases. You only
					see projects you belong to
					{isPlatformAdmin || me?.is_platform_auditor
						? " — plus every project, as a platform " +
							(isPlatformAdmin ? "admin" : "auditor") +
							" (structure only; cases still need a project permission)"
						: ""}
					.
				</p>
			</div>

			{error && <ErrorBanner message={error} />}

			<SettingsSection
				icon={FolderKanban}
				title="All projects"
				action={
					<div className="flex items-center gap-3">
						<label className="flex items-center gap-1.5 text-xs text-white/50">
							<input
								type="checkbox"
								checked={showArchived}
								onChange={(e) => setShowArchived(e.target.checked)}
							/>
							Show archived
						</label>
						{isPlatformAdmin && !creating && (
							<button
								type="button"
								onClick={() => setCreating(true)}
								className="inline-flex items-center gap-1.5 px-3 py-1.5 border border-brand/30 text-brand hover:bg-brand/5 rounded-md text-xs font-medium transition-colors"
							>
								<Plus size={13} />
								New project
							</button>
						)}
					</div>
				}
			>
				{creating && (
					<CreateProjectForm
						onCancel={() => setCreating(false)}
						onCreated={async () => {
							setCreating(false);
							await load();
						}}
					/>
				)}
				{projects === null ? (
					<div className="px-5 py-4">
						<TerminalSpinner label="listing projects" />
					</div>
				) : projects.length === 0 ? (
					<div className="px-5 py-6 text-center text-white/35 text-sm">
						{isPlatformAdmin
							? "No projects yet. Create one for each team that reviews agent actions."
							: "You aren't a member of any project yet. Ask a project admin to add you."}
					</div>
				) : (
					<ul className="divide-y divide-white/5">
						{projects.map((p) => {
							const preset = matchingPreset(p.my_permissions, catalog?.presets ?? null);
							return (
								<li key={p.id}>
									<Link
										href={`/project?ref=${encodeURIComponent(p.slug)}`}
										className="px-5 py-3 flex items-center justify-between gap-4 hover:bg-white/[0.02] transition-colors"
									>
										<div className="min-w-0">
											<div className="flex items-center gap-2">
												<span className="text-sm font-medium truncate">{p.name}</span>
												<span className="text-[11px] font-mono text-white/35">{p.slug}</span>
												{p.archived_at && (
													<Eyebrow size="micro" tone="muted" mono>
														<Archive size={9} className="inline mr-1" />
														archived
													</Eyebrow>
												)}
											</div>
											{p.description && (
												<div className="text-xs text-white/40 truncate mt-0.5">
													{p.description}
												</div>
											)}
										</div>
										<span className="text-[11px] text-white/45 shrink-0">
											{p.my_permissions.length === 0
												? "no access"
												: preset
													? PRESET_LABELS[preset]
													: `${p.my_permissions.length} permissions`}
										</span>
									</Link>
								</li>
							);
						})}
					</ul>
				)}
			</SettingsSection>
		</div>
	);
}
