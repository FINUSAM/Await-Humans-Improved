"use client";

import { Pencil } from "lucide-react";
import { useState } from "react";

import { DestructiveInlineButton } from "@/components/settings/inline-confirm";
import { Eyebrow } from "@/components/eyebrow";
import {
	matchingPreset,
	PERMISSION_LABELS,
	PERMISSION_ORDER,
	PRESET_LABELS,
	PRESET_ORDER,
} from "@/lib/permissions";
import type { Permission, Preset, ProjectMember } from "@/lib/types";
import { cn } from "@/lib/utils";

const smallInput =
	"w-24 bg-white/5 border border-white/10 rounded px-1.5 py-0.5 text-[11px] placeholder:text-white/20 focus:outline-none focus:border-brand/40";

export interface MemberEdit {
	permissions: Permission[];
	role: string | null;
	access_level: string | null;
	pool: string | null;
}

/**
 * One row of the members matrix. Read-only ticks by default; a manager
 * flips it into edit mode, where a column they don't hold themselves is
 * disabled (the server refuses granting what you don't have, and we'd
 * rather not offer it).
 */
export function MemberRow({
	member,
	presets,
	canManage,
	grantable,
	isSelf,
	onSave,
	onRemove,
}: {
	member: ProjectMember;
	presets: Record<Preset, Permission[]> | null;
	canManage: boolean;
	/** Permissions the viewer may grant; `null` = all (platform admin). */
	grantable: ReadonlySet<Permission> | null;
	isSelf: boolean;
	onSave: (edit: MemberEdit) => Promise<void>;
	onRemove: () => Promise<void>;
}) {
	const [editing, setEditing] = useState(false);
	const [perms, setPerms] = useState<Set<Permission>>(new Set(member.permissions));
	const [role, setRole] = useState(member.role ?? "");
	const [accessLevel, setAccessLevel] = useState(member.access_level ?? "");
	const [pool, setPool] = useState(member.pool ?? "");
	const [busy, setBusy] = useState(false);
	const [removing, setRemoving] = useState(false);

	const reset = () => {
		setPerms(new Set(member.permissions));
		setRole(member.role ?? "");
		setAccessLevel(member.access_level ?? "");
		setPool(member.pool ?? "");
		setEditing(false);
	};

	const toggle = (p: Permission) => {
		const next = new Set(perms);
		if (next.has(p)) next.delete(p);
		else next.add(p);
		setPerms(next);
	};

	const applyPreset = (preset: Preset) => {
		if (presets) setPerms(new Set(presets[preset]));
	};

	const save = async () => {
		setBusy(true);
		try {
			await onSave({
				permissions: PERMISSION_ORDER.filter((p) => perms.has(p)),
				role: role.trim() || null,
				access_level: accessLevel.trim() || null,
				pool: pool.trim() || null,
			});
			setEditing(false);
		} finally {
			setBusy(false);
		}
	};

	const shown = editing ? perms : new Set(member.permissions);
	const preset = matchingPreset([...shown], presets);
	const labels = [member.role, member.access_level, member.pool].filter(Boolean);

	return (
		<tr className={cn("border-t border-white/5 align-top", editing && "bg-white/[0.02]")}>
			<td className="px-4 py-2.5 min-w-[200px]">
				<div className="flex items-center gap-2">
					<span className="text-sm truncate">
						{member.display_name || member.email || member.user_id}
					</span>
					{isSelf && (
						<Eyebrow size="micro" tone="brand" mono>
							you
						</Eyebrow>
					)}
					{!member.active && (
						<Eyebrow size="micro" tone="muted" mono>
							inactive
						</Eyebrow>
					)}
				</div>
				{member.display_name && member.email && (
					<div className="text-[11px] text-white/35 font-mono truncate">{member.email}</div>
				)}
				{editing ? (
					<div className="mt-2 space-y-1.5">
						<select
							value={preset ?? ""}
							onChange={(e) => e.target.value && applyPreset(e.target.value as Preset)}
							className="bg-white/5 border border-white/10 rounded px-1.5 py-0.5 text-[11px]"
						>
							<option value="">Custom</option>
							{PRESET_ORDER.map((p) => (
								<option key={p} value={p}>
									{PRESET_LABELS[p]}
								</option>
							))}
						</select>
						<div className="flex gap-1.5" title="Routing labels — used to pick reviewers">
							<input className={smallInput} placeholder="role" value={role} onChange={(e) => setRole(e.target.value)} />
							<input className={smallInput} placeholder="access level" value={accessLevel} onChange={(e) => setAccessLevel(e.target.value)} />
							<input className={smallInput} placeholder="pool" value={pool} onChange={(e) => setPool(e.target.value)} />
						</div>
					</div>
				) : (
					<div className="flex items-center gap-1.5 mt-1">
						<span className="text-[10px] text-white/45">
							{preset ? PRESET_LABELS[preset] : "Custom"}
						</span>
						{labels.map((l) => (
							<span key={l} className="text-[10px] font-mono text-white/40 px-1.5 py-0.5 rounded bg-white/5">
								{l}
							</span>
						))}
					</div>
				)}
			</td>
			{PERMISSION_ORDER.map((p) => {
				const allowed = grantable === null || grantable.has(p);
				return (
					<td key={p} className="px-2 py-2.5 text-center">
						<input
							type="checkbox"
							aria-label={`${PERMISSION_LABELS[p].short} for ${member.email ?? member.user_id}`}
							title={editing && !allowed ? "You can only grant permissions you hold" : PERMISSION_LABELS[p].help}
							checked={shown.has(p)}
							disabled={!editing || !allowed}
							onChange={() => toggle(p)}
							className="accent-[#00E676] disabled:opacity-60"
						/>
					</td>
				);
			})}
			<td className="px-3 py-2.5 text-right whitespace-nowrap">
				{canManage &&
					(editing ? (
						<span className="inline-flex gap-1">
							<button type="button" onClick={reset} disabled={busy} className="px-2 py-1 text-xs text-white/55 hover:text-white">
								Cancel
							</button>
							<button
								type="button"
								onClick={save}
								disabled={busy || perms.size === 0}
								title={perms.size === 0 ? "Use Remove to take away all access" : undefined}
								className="px-2 py-1 text-xs rounded bg-brand text-black font-semibold disabled:opacity-40"
							>
								{busy ? "Saving…" : "Save"}
							</button>
						</span>
					) : (
						<span className="inline-flex items-center gap-1">
							<button type="button" onClick={() => setEditing(true)} className="p-1.5 text-white/50 hover:text-white" aria-label="Edit permissions">
								<Pencil size={13} />
							</button>
							<DestructiveInlineButton
								label="Remove"
								armedLabel="Yes, remove"
								busy={removing}
								onConfirm={async () => {
									setRemoving(true);
									try {
										await onRemove();
									} finally {
										setRemoving(false);
									}
								}}
							/>
						</span>
					))}
			</td>
		</tr>
	);
}
