"use client";

import { useEffect, useRef, useState } from "react";
import {
	fetchAssigneeCandidates,
	reassignTask,
	type AssigneeCandidate,
} from "@/lib/server";

/**
 * "Reassign" for people with `reassign_cases` in the case's project.
 *
 * Only the assignee can decide a case, so a lead who wants someone
 * else to decide it hands the case over here instead of submitting on
 * their behalf. Candidates are the project's active deciders.
 *
 * `loadCandidates` / `assign` override the case-level calls — the
 * approval panel uses them to reassign one review slot.
 */
export function ReassignControl({
	taskId,
	currentAssigneeId,
	onReassigned,
	onError,
	loadCandidates,
	assign,
}: {
	taskId: string;
	currentAssigneeId: string | null;
	onReassigned: () => Promise<void> | void;
	onError: (message: string) => void;
	loadCandidates?: () => Promise<AssigneeCandidate[]>;
	assign?: (userId: string) => Promise<unknown>;
}) {
	const [open, setOpen] = useState(false);
	const [candidates, setCandidates] = useState<AssigneeCandidate[] | null>(null);
	const [selected, setSelected] = useState("");
	const [saving, setSaving] = useState(false);
	// Held in a ref so an inline `onError` from the parent doesn't
	// re-run the fetch effect on every render.
	const onErrorRef = useRef(onError);
	onErrorRef.current = onError;
	const loadRef = useRef(loadCandidates);
	loadRef.current = loadCandidates;

	useEffect(() => {
		if (!open || candidates !== null) return;
		(loadRef.current ? loadRef.current() : fetchAssigneeCandidates(taskId))
			.then((list) => setCandidates(list))
			.catch((err) => {
				setCandidates([]);
				onErrorRef.current(
					err instanceof Error ? err.message : "Couldn't load reviewers",
				);
			});
	}, [open, candidates, taskId]);

	const choices = (candidates ?? []).filter((c) => c.user_id !== currentAssigneeId);

	const submit = async () => {
		if (!selected) return;
		setSaving(true);
		try {
			await (assign ? assign(selected) : reassignTask(taskId, selected));
			setOpen(false);
			setSelected("");
			setCandidates(null);
			await onReassigned();
		} catch (err) {
			onError(err instanceof Error ? err.message : "Couldn't reassign");
		} finally {
			setSaving(false);
		}
	};

	if (!open) {
		return (
			<button
				type="button"
				onClick={() => setOpen(true)}
				className="text-brand/80 hover:text-brand underline-offset-2 hover:underline"
			>
				{currentAssigneeId ? "Reassign" : "Assign"}
			</button>
		);
	}

	return (
		<div className="mt-2 space-y-2">
			{candidates === null ? (
				<div className="text-white/40">Loading reviewers…</div>
			) : choices.length === 0 ? (
				<div className="text-white/40">
					No one else in this project can decide cases.
				</div>
			) : (
				<select
					aria-label="New assignee"
					value={selected}
					onChange={(e) => setSelected(e.target.value)}
					className="w-full bg-black border border-white/15 rounded px-2 py-1.5 text-xs text-white/80"
				>
					<option value="">Choose a reviewer…</option>
					{choices.map((c) => (
						<option key={c.user_id} value={c.user_id}>
							{c.display_name || c.email || c.user_id}
							{c.display_name && c.email ? ` (${c.email})` : ""}
						</option>
					))}
				</select>
			)}
			<div className="flex gap-2">
				<button
					type="button"
					onClick={submit}
					disabled={!selected || saving}
					className="px-2.5 py-1 rounded bg-brand text-black font-semibold disabled:opacity-40"
				>
					{saving ? "Saving…" : "Save"}
				</button>
				<button
					type="button"
					onClick={() => {
						setOpen(false);
						setSelected("");
					}}
					className="px-2.5 py-1 rounded border border-white/15 text-white/60 hover:text-white/80"
				>
					Cancel
				</button>
			</div>
		</div>
	);
}
