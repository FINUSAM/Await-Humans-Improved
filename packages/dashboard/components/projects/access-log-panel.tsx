"use client";

import { useCallback, useEffect, useState } from "react";

import { TerminalSpinner } from "@/components/terminal-spinner";
import { ACCESS_LOG_PAGE_SIZE } from "@/lib/constants";
import { PERMISSION_LABELS } from "@/lib/permissions";
import { fetchAccessLog } from "@/lib/server";
import type { AccessLogEntry, Permission, Project } from "@/lib/types";
import { formatRelativeTime } from "@/lib/utils";

const ACTION_TEXT: Record<string, string> = {
	member_added: "added",
	member_updated: "changed access for",
	member_removed: "removed",
	project_created: "created the project",
	project_updated: "updated the project",
	project_archived: "archived the project",
	project_unarchived: "restored the project",
	agent_key_created: "created agent key",
	agent_key_revoked: "revoked agent key",
};

function actorText(e: AccessLogEntry): string {
	if (e.actor_kind === "admin_token") return "Admin token";
	if (e.actor_kind === "cli") return "Server CLI";
	if (e.actor_kind === "migration") return "Upgrade";
	return e.actor_label ?? e.actor_user_id ?? "Someone";
}

function permsOf(snap: Record<string, unknown> | null): Permission[] {
	const v = snap?.permissions;
	return Array.isArray(v) ? (v.filter((x) => typeof x === "string") as Permission[]) : [];
}

/** "+Decide −Members" — what a member change actually granted / revoked. */
function permissionDiff(e: AccessLogEntry): { added: Permission[]; removed: Permission[] } {
	const before = new Set(permsOf(e.before));
	const after = new Set(permsOf(e.after));
	return {
		added: [...after].filter((p) => !before.has(p)),
		removed: [...before].filter((p) => !after.has(p)),
	};
}

const label = (p: Permission) => PERMISSION_LABELS[p]?.short ?? p;

/** Who changed what access, for whom, and when — newest first. */
export function AccessLogPanel({ project }: { project: Project }) {
	const [entries, setEntries] = useState<AccessLogEntry[] | null>(null);
	const [offset, setOffset] = useState(0);
	const [hasMore, setHasMore] = useState(false);
	const [error, setError] = useState<string | null>(null);

	const load = useCallback(
		async (from: number) => {
			try {
				const page = await fetchAccessLog(project.slug, {
					limit: ACCESS_LOG_PAGE_SIZE,
					offset: from,
				});
				setEntries((prev) => (from === 0 ? page : [...(prev ?? []), ...page]));
				setHasMore(page.length === ACCESS_LOG_PAGE_SIZE);
				setError(null);
			} catch (err) {
				setError(err instanceof Error ? err.message : "Failed to load the access log");
			}
		},
		[project.slug],
	);

	useEffect(() => {
		setOffset(0);
		load(0);
	}, [load]);

	if (error) {
		return <div className="text-red-400 text-xs">{error}</div>;
	}
	if (entries === null) return <TerminalSpinner label="reading access log" />;

	return (
		<div className="border border-white/10 rounded-lg bg-white/[0.015]">
			{entries.length === 0 ? (
				<div className="px-4 py-6 text-center text-white/35 text-sm">No access changes yet.</div>
			) : (
				<ul className="divide-y divide-white/5">
					{entries.map((e) => {
						const { added, removed } = permissionDiff(e);
						const target = e.target_label ?? e.target_user_id ?? e.target_agent_key_id;
						return (
							<li key={e.id} className="px-4 py-2.5 flex items-start justify-between gap-4">
								<div className="text-xs min-w-0">
									<span className="text-fg">{actorText(e)}</span>{" "}
									<span className="text-white/50">{ACTION_TEXT[e.action] ?? e.action}</span>
									{target && <span className="text-fg"> {target}</span>}
									{(added.length > 0 || removed.length > 0) && (
										<span className="ml-2 font-mono text-[11px]">
											{added.map((p) => (
												<span key={`+${p}`} className="text-brand mr-1.5">
													+{label(p)}
												</span>
											))}
											{removed.map((p) => (
												<span key={`-${p}`} className="text-red-400 mr-1.5">
													−{label(p)}
												</span>
											))}
										</span>
									)}
								</div>
								<time
									dateTime={e.created_at}
									title={new Date(e.created_at).toLocaleString()}
									className="text-[11px] text-white/35 shrink-0"
								>
									{formatRelativeTime(e.created_at)}
								</time>
							</li>
						);
					})}
				</ul>
			)}
			{hasMore && (
				<div className="px-4 py-2 border-t border-white/5">
					<button
						type="button"
						onClick={() => {
							const next = offset + ACCESS_LOG_PAGE_SIZE;
							setOffset(next);
							load(next);
						}}
						className="text-xs text-white/55 hover:text-white"
					>
						Load older
					</button>
				</div>
			)}
		</div>
	);
}
