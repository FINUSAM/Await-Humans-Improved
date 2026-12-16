"use client";

import { FolderKanban } from "lucide-react";
import { useEffect, useState } from "react";

import { fetchMe, fetchProjects, type Project } from "@/lib/server";
import { useSelectedProject } from "@/lib/use-selected-project";

/**
 * Sidebar dropdown that narrows the case views (Tasks, Audit Log) to one
 * project. Lists only projects the server says this user can see; the
 * server still filters every case query, so this is convenience, not a
 * control.
 */
export function ProjectSwitcher() {
	const [projects, setProjects] = useState<Project[] | null>(null);
	const [selected, setSelected] = useSelectedProject();

	useEffect(() => {
		// Only projects whose cases this user can actually see. Platform
		// admins get every project back from the API but no case access,
		// so filtering by structure alone would offer empty views.
		Promise.all([fetchProjects(), fetchMe().catch(() => null)])
			.then(([all, me]) =>
				setProjects(
					me?.is_platform_auditor
						? all
						: all.filter((p) =>
								p.my_permissions.some((x) => x === "view_cases" || x === "decide_cases"),
							),
				),
			)
			.catch(() => setProjects([]));
	}, []);

	// A remembered project the user lost access to (or that was archived)
	// would silently filter everything to zero — fall back to "all".
	useEffect(() => {
		if (projects && selected && !projects.some((p) => p.slug === selected)) {
			setSelected("");
		}
	}, [projects, selected, setSelected]);

	if (!projects || projects.length === 0) return null;

	return (
		<div className="px-3 pt-4">
			<label
				htmlFor="project-switcher"
				className="flex items-center gap-1.5 px-1 pb-1.5 text-[10px] uppercase tracking-wider text-white/35"
			>
				<FolderKanban size={11} />
				Project
			</label>
			<select
				id="project-switcher"
				value={selected}
				onChange={(e) => setSelected(e.target.value)}
				className="w-full bg-white/5 border border-white/10 rounded-md px-2 py-1.5 text-xs focus:outline-none focus:border-brand/40"
			>
				<option value="">All my projects</option>
				{projects.map((p) => (
					<option key={p.id} value={p.slug}>
						{p.name}
					</option>
				))}
			</select>
		</div>
	);
}
