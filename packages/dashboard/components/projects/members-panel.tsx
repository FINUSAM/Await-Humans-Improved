"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { TerminalSpinner } from "@/components/terminal-spinner";
import { PERMISSION_LABELS, PERMISSION_ORDER } from "@/lib/permissions";
import { fetchMembers, removeMember, setMember } from "@/lib/server";
import type { Permission, PermissionCatalog, Project, ProjectMember } from "@/lib/types";
import { AddMemberForm } from "./add-member-form";
import { type MemberEdit, MemberRow } from "./member-row";

/**
 * The Jenkins-style matrix: one row per member, one column per
 * permission. Managers (manage_members, or a platform admin) can add,
 * edit and remove; platform auditors see it read-only.
 */
export function MembersPanel({
	project,
	catalog,
	meUserId,
	isPlatformAdmin,
	onMembersLoaded,
}: {
	project: Project;
	catalog: PermissionCatalog | null;
	meUserId: string | null;
	isPlatformAdmin: boolean;
	onMembersLoaded?: (members: ProjectMember[]) => void;
}) {
	const [members, setMembers] = useState<ProjectMember[] | null>(null);
	const [error, setError] = useState<string | null>(null);

	const canManage =
		isPlatformAdmin || project.my_permissions.includes("manage_members");
	// Project managers can only grant what they hold; platform admins anything.
	const grantable: ReadonlySet<Permission> | null = isPlatformAdmin
		? null
		: new Set(project.my_permissions);

	const load = useCallback(async () => {
		try {
			const list = await fetchMembers(project.slug);
			setMembers(list);
			onMembersLoaded?.(list);
			setError(null);
		} catch (err) {
			setError(err instanceof Error ? err.message : "Failed to load members");
		}
	}, [project.slug, onMembersLoaded]);

	useEffect(() => {
		load();
	}, [load]);

	const existing = useMemo(
		() => new Set((members ?? []).map((m) => m.user_id)),
		[members],
	);

	const save = async (member: ProjectMember, edit: MemberEdit) => {
		try {
			await setMember(project.slug, member.user_id, edit);
			await load();
		} catch (err) {
			setError(err instanceof Error ? err.message : "Couldn't save the change.");
			throw err;
		}
	};

	const remove = async (member: ProjectMember) => {
		try {
			await removeMember(project.slug, member.user_id);
			await load();
		} catch (err) {
			setError(err instanceof Error ? err.message : "Couldn't remove the member.");
		}
	};

	return (
		<div className="border border-white/10 rounded-lg bg-white/[0.015]">
			{canManage && !project.archived_at && (
				<AddMemberForm
					projectRef={project.slug}
					existing={existing}
					presets={catalog?.presets ?? null}
					grantable={grantable}
					onAdded={load}
					onError={setError}
				/>
			)}
			{error && (
				<div className="px-4 py-2.5 text-red-400 text-xs border-b border-red-400/20 bg-red-400/5">
					{error}
				</div>
			)}
			{members === null ? (
				error ? null : (
					<div className="px-4 py-4">
						<TerminalSpinner label="listing members" />
					</div>
				)
			) : members.length === 0 ? (
				<div className="px-4 py-6 text-center text-white/35 text-sm">
					No members yet.
				</div>
			) : (
				<div className="overflow-x-auto">
					<table className="w-full text-left">
						<thead>
							<tr className="text-[10px] uppercase tracking-wider text-white/40">
								<th className="px-4 py-2 font-medium">Member</th>
								{PERMISSION_ORDER.map((p) => (
									<th key={p} className="px-2 py-2 font-medium text-center" title={PERMISSION_LABELS[p].help}>
										{PERMISSION_LABELS[p].short}
									</th>
								))}
								<th className="px-3 py-2" />
							</tr>
						</thead>
						<tbody>
							{members.map((m) => (
								<MemberRow
									key={`${m.user_id}:${m.permissions.join(",")}:${m.role}:${m.access_level}:${m.pool}`}
									member={m}
									presets={catalog?.presets ?? null}
									canManage={canManage && !project.archived_at}
									grantable={grantable}
									isSelf={m.user_id === meUserId}
									onSave={(edit) => save(m, edit)}
									onRemove={() => remove(m)}
								/>
							))}
						</tbody>
					</table>
				</div>
			)}
			<div className="px-4 py-2.5 border-t border-white/5 text-[10px] text-white/35">
				Hover a column for what it allows. A project always keeps at least one person who can
				manage members. Every change is recorded in the access log.
			</div>
		</div>
	);
}
