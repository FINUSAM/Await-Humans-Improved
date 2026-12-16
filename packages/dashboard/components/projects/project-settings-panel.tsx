"use client";

import { useState } from "react";

import {
	APPROVERS_PER_CASE_MAX,
	PROJECT_NAME_MAX_LENGTH,
	SEND_BACKS_MAX,
} from "@/lib/constants";
import { updateProject } from "@/lib/server";
import type { Project } from "@/lib/types";

const inputClass =
	"w-full bg-white/5 border border-white/10 rounded-md px-2.5 py-1.5 text-xs placeholder:text-white/20 focus:outline-none focus:border-brand/40";

/**
 * Name / description (configure_project or platform admin) and archive
 * (platform admin only). The slug is fixed: agents and links use it.
 */
export function ProjectSettingsPanel({
	project,
	canConfigure,
	isPlatformAdmin,
	onChanged,
}: {
	project: Project;
	canConfigure: boolean;
	isPlatformAdmin: boolean;
	onChanged: (p: Project) => void;
}) {
	const [name, setName] = useState(project.name);
	const [description, setDescription] = useState(project.description ?? "");
	const [busy, setBusy] = useState(false);
	const [error, setError] = useState<string | null>(null);
	// Which form last saved, so its own "Saved" shows.
	const [saved, setSaved] = useState<"details" | "policy" | null>(null);

	const dirty = name.trim() !== project.name || (description.trim() || null) !== project.description;
	const [minApprovers, setMinApprovers] = useState(String(project.min_approvers ?? ""));
	const [maxSendBacks, setMaxSendBacks] = useState(String(project.max_send_backs));
	const [remindPct, setRemindPct] = useState(String(project.reminder_at_percent ?? ""));
	const [escalatePct, setEscalatePct] = useState(String(project.escalate_at_percent ?? ""));
	const [escalationRole, setEscalationRole] = useState(project.escalation_role ?? "");
	const policyDirty =
		(Number(minApprovers) || null) !== (project.min_approvers ?? null) ||
		Number(maxSendBacks) !== project.max_send_backs ||
		(Number(remindPct) || null) !== (project.reminder_at_percent ?? null) ||
		(Number(escalatePct) || null) !== (project.escalate_at_percent ?? null) ||
		(escalationRole.trim() || null) !== (project.escalation_role ?? null);

	const run = async (
		body: Parameters<typeof updateProject>[1],
		form: "details" | "policy" | null = null,
	) => {
		setBusy(true);
		setError(null);
		setSaved(null);
		try {
			onChanged(await updateProject(project.slug, body));
			setSaved(form);
		} catch (err) {
			setError(err instanceof Error ? err.message : "Couldn't save.");
		} finally {
			setBusy(false);
		}
	};

	return (
		<div className="space-y-6">
			<form
				onSubmit={(e) => {
					e.preventDefault();
					if (dirty)
						run({ name: name.trim(), description: description.trim() || null }, "details");
				}}
				className="border border-white/10 rounded-lg bg-white/[0.015] px-4 py-4 space-y-3"
			>
				<label className="block space-y-1">
					<span className="text-[11px] text-white/50">Name</span>
					<input className={inputClass} value={name} maxLength={PROJECT_NAME_MAX_LENGTH} disabled={!canConfigure} onChange={(e) => setName(e.target.value)} />
				</label>
				<label className="block space-y-1">
					<span className="text-[11px] text-white/50">Description</span>
					<input className={inputClass} value={description} disabled={!canConfigure} onChange={(e) => setDescription(e.target.value)} />
				</label>
				<div className="text-[11px] text-white/35">
					Slug <span className="font-mono text-white/55">{project.slug}</span> can't be changed —
					agents and links use it.
				</div>
				{error && <div className="text-xs text-red-400">{error}</div>}
				{canConfigure && (
					<div className="flex items-center justify-end gap-3">
						{saved === "details" && !dirty && (
							<span className="text-[11px] text-brand">Saved</span>
						)}
						<button type="submit" disabled={!dirty || busy} className="px-3 py-1.5 text-xs rounded-md bg-brand text-black font-semibold disabled:opacity-40">
							{busy ? "Saving…" : "Save"}
						</button>
					</div>
				)}
			</form>

			<form
				onSubmit={(e) => {
					e.preventDefault();
					if (policyDirty)
						run({
							min_approvers: Number(minApprovers) || 0,
							max_send_backs: Number(maxSendBacks),
							reminder_at_percent: Number(remindPct) || 0,
							escalate_at_percent: Number(escalatePct) || 0,
							escalation_role: escalationRole.trim(),
						}, "policy");
				}}
				className="border border-white/10 rounded-lg bg-white/[0.015] px-4 py-4 space-y-3"
			>
				<div>
					<div className="text-sm font-medium">Approval policy</div>
					<div className="text-xs text-white/45 mt-0.5 max-w-lg">
						Agents choose how many people approve each case. These settings set the floor
						and how often reviewers can send a case back. They apply to new cases.
					</div>
				</div>
				<label className="block space-y-1">
					<span className="text-[11px] text-white/50">
						Minimum people per case (analyst + approvers; empty = no minimum)
					</span>
					<input
						type="number"
						min={0}
						max={APPROVERS_PER_CASE_MAX}
						className={inputClass}
						value={minApprovers}
						disabled={!canConfigure}
						onChange={(e) => setMinApprovers(e.target.value)}
					/>
				</label>
				<label className="block space-y-1">
					<span className="text-[11px] text-white/50">
						Send-backs allowed before a further one rejects the case
					</span>
					<input
						type="number"
						min={0}
						max={SEND_BACKS_MAX}
						className={inputClass}
						value={maxSendBacks}
						disabled={!canConfigure}
						onChange={(e) => setMaxSendBacks(e.target.value)}
					/>
				</label>
				<div className="pt-2 text-xs text-white/45 max-w-lg">
					Reminders and escalation: each time a case reaches someone, they're reminded
					and then the case moves to a backup, at these points of the time they have
					left. Empty turns a step off. Agents can override both per case.
				</div>
				<div className="grid grid-cols-2 gap-3">
					<label className="block space-y-1">
						<span className="text-[11px] text-white/50">Remind at (% of time left)</span>
						<input
							type="number"
							min={0}
							max={99}
							className={inputClass}
							value={remindPct}
							disabled={!canConfigure}
							onChange={(e) => setRemindPct(e.target.value)}
						/>
					</label>
					<label className="block space-y-1">
						<span className="text-[11px] text-white/50">Escalate at (% of time left)</span>
						<input
							type="number"
							min={0}
							max={99}
							className={inputClass}
							value={escalatePct}
							disabled={!canConfigure}
							onChange={(e) => setEscalatePct(e.target.value)}
						/>
					</label>
				</div>
				<label className="block space-y-1">
					<span className="text-[11px] text-white/50">
						Escalate to role (empty = anyone who can reassign cases)
					</span>
					<input
						className={inputClass}
						value={escalationRole}
						maxLength={80}
						placeholder="e.g. lead"
						disabled={!canConfigure}
						onChange={(e) => setEscalationRole(e.target.value)}
					/>
				</label>
				{canConfigure && (
					<div className="flex items-center justify-end gap-3">
						{saved === "policy" && !policyDirty && (
							<span className="text-[11px] text-brand">Saved</span>
						)}
						<button type="submit" disabled={!policyDirty || busy} className="px-3 py-1.5 text-xs rounded-md bg-brand text-black font-semibold disabled:opacity-40">
							{busy ? "Saving…" : "Save policy"}
						</button>
					</div>
				)}
			</form>

			{isPlatformAdmin && (
				<div className="border border-red-400/20 rounded-lg px-4 py-4 flex items-center justify-between gap-4">
					<div>
						<div className="text-sm font-medium">
							{project.archived_at ? "Restore project" : "Archive project"}
						</div>
						<div className="text-xs text-white/45 mt-0.5 max-w-lg">
							{project.archived_at
								? "Lets its agents raise cases again and its members manage it."
								: "Stops new cases, new agent keys and permission changes. Existing cases, members and history are kept, and it can be restored."}
						</div>
					</div>
					<button
						type="button"
						disabled={busy}
						onClick={() => run({ archived: !project.archived_at })}
						className="px-3 py-1.5 text-xs rounded-md border border-red-400/30 text-red-400 hover:bg-red-400/10 disabled:opacity-40"
					>
						{project.archived_at ? "Restore" : "Archive"}
					</button>
				</div>
			)}
		</div>
	);
}
