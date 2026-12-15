"use client";

import { useCallback, useEffect, useState } from "react";

import { Eyebrow } from "@/components/eyebrow";
import { ReassignControl } from "@/components/tasks/reassign-control";
import {
	fetchApprovalCandidates,
	fetchApprovals,
	fetchProject,
	reassignApproval,
	reviewTask,
	type Approval,
	type Task,
} from "@/lib/server";
import { APPROVAL_COMMENT_MAX_LENGTH } from "@/lib/constants";

const VERDICT_TEXT: Record<Approval["verdict"], string> = {
	pending: "Waiting",
	submitted: "Decided",
	approved: "Approved",
	sent_back: "Sent back",
	rejected: "Rejected (final)",
	superseded: "Not needed",
};

const VERDICT_TONE: Record<Approval["verdict"], string> = {
	pending: "text-amber-200/80",
	submitted: "text-white/70",
	approved: "text-brand",
	sent_back: "text-amber-300",
	rejected: "text-red-400",
	superseded: "text-white/30",
};

function formatValue(value: unknown): string {
	if (value === null || value === undefined) return "—";
	if (typeof value === "object") return JSON.stringify(value);
	return String(value);
}

function KeyValues({ data }: { data: Record<string, unknown> }) {
	return (
		<div className="space-y-1.5">
			{Object.entries(data).map(([key, value]) => (
				<div key={key} className="flex items-start gap-3 text-sm">
					<span className="text-white/40 min-w-[120px] font-mono">{key}</span>
					<span className="break-all">{formatValue(value)}</span>
				</div>
			))}
		</div>
	);
}

/**
 * The approval chain of a case: the action the agent will take, the
 * analyst's proposed decision, every stage and who holds it, and — for
 * the reviewer whose turn it is — Approve / Send back.
 */
export function ApprovalPanel({
	task,
	myUserId,
	canReassign,
	onChanged,
	onError,
}: {
	task: Task;
	myUserId: string | null;
	canReassign: boolean;
	onChanged: () => Promise<void> | void;
	onError: (message: string) => void;
}) {
	const [approvals, setApprovals] = useState<Approval[] | null>(null);
	const [sendBacksLeft, setSendBacksLeft] = useState<number | null>(null);
	const [comment, setComment] = useState("");
	const [busy, setBusy] = useState(false);

	const load = useCallback(async () => {
		try {
			setApprovals(await fetchApprovals(task.id));
		} catch (err) {
			setApprovals([]);
			onError(err instanceof Error ? err.message : "Couldn't load approvals");
		}
	}, [task.id, onError]);

	useEffect(() => {
		load();
	}, [load, task.updated_at]);

	useEffect(() => {
		// Reviewers may not be able to read project settings; the panel
		// then just says "Send back" without counting.
		fetchProject(task.project_id)
			.then((p) => setSendBacksLeft(Math.max(0, p.max_send_backs - task.approval_round)))
			.catch(() => setSendBacksLeft(null));
	}, [task.project_id, task.approval_round]);

	const chain = task.approval_chain ?? [];
	const round = (approvals ?? []).filter((a) => a.round === task.approval_round);
	const earlier = (approvals ?? []).filter((a) => a.round < task.approval_round);
	const open = !["completed", "cancelled", "timed_out", "verification_exhausted"].includes(
		task.status,
	);
	const mySlot = round.find(
		(a) =>
			open &&
			a.verdict === "pending" &&
			a.stage === task.approval_stage &&
			a.user_id !== null &&
			a.user_id === myUserId,
	);
	const finalSendBack = sendBacksLeft === 0;

	const act = async (verdict: "approve" | "send_back") => {
		setBusy(true);
		try {
			await reviewTask(task.id, verdict, comment.trim() || null);
			setComment("");
			await onChanged();
		} catch (err) {
			onError(err instanceof Error ? err.message : "Couldn't record your verdict");
		} finally {
			setBusy(false);
		}
	};

	const stages = [
		{ stage: 0, name: "Decision", required: 1 },
		...chain.map((s, i) => ({
			stage: i + 1,
			name: s.name || `Approval ${i + 1}`,
			required: s.required ?? 1,
		})),
	];

	return (
		<div className="border border-white/10 rounded-lg p-5 space-y-5">
			<div className="flex items-baseline justify-between">
				<Eyebrow as="h2" size="md" tone="bright" weight="semibold">
					Approvals
				</Eyebrow>
				{task.approval_round > 0 && (
					<span className="text-[11px] text-white/40">
						Round {task.approval_round + 1}
					</span>
				)}
			</div>

			{task.action && (
				<div className="space-y-2">
					<div className="text-[11px] uppercase tracking-wide text-white/40">
						Action if approved
					</div>
					<KeyValues data={task.action} />
					{task.action_fingerprint && (
						<div className="text-[10px] font-mono text-white/25 break-all">
							fingerprint {task.action_fingerprint}
						</div>
					)}
				</div>
			)}

			{task.proposed_response && task.approval_stage > 0 && open && (
				<div className="space-y-2">
					<div className="text-[11px] uppercase tracking-wide text-white/40">
						Analyst's decision under review
					</div>
					<KeyValues data={task.proposed_response} />
				</div>
			)}

			<ol className="space-y-3">
				{stages.map((s) => {
					const rows = round.filter((a) => a.stage === s.stage);
					const current = open && s.stage === task.approval_stage;
					return (
						<li
							key={s.stage}
							className={`rounded-md border px-3 py-2.5 ${current ? "border-brand/30 bg-brand/[0.04]" : "border-white/10"}`}
						>
							<div className="flex items-baseline justify-between text-xs">
								<span className="font-medium text-white/80">
									{s.stage}. {s.name}
								</span>
								{s.stage > 0 && (
									<span className="text-white/35">
										{s.required} {s.required === 1 ? "approver" : "approvers"}
									</span>
								)}
							</div>
							{s.stage === 0 && rows.length === 0 && (
								<div className="text-xs text-white/40 mt-1">
									{task.assigned_to_display_name || task.assigned_to_email || "Unassigned"}{" "}
									— {current ? "deciding" : "—"}
								</div>
							)}
							{rows.length === 0 && s.stage > 0 && (
								<div className="text-xs text-white/30 mt-1">Not reached yet</div>
							)}
							{rows.map((a) => (
								<div key={a.id} className="mt-1.5 text-xs">
									<div className="flex items-center gap-2 flex-wrap">
										<span className="font-mono text-white/70">
											{a.user_label || (a.stage === 0 ? "Analyst" : "Unfilled")}
										</span>
										<span className={VERDICT_TONE[a.verdict]}>
											{VERDICT_TEXT[a.verdict]}
										</span>
										{canReassign && a.verdict === "pending" && current && (
											<ReassignControl
												taskId={task.id}
												currentAssigneeId={a.user_id}
												loadCandidates={() => fetchApprovalCandidates(task.id, a.id)}
												assign={(userId) => reassignApproval(task.id, a.id, userId)}
												onReassigned={async () => {
													await load();
													await onChanged();
												}}
												onError={onError}
											/>
										)}
									</div>
									{a.comment && (
										<div className="mt-1 text-white/55 whitespace-pre-wrap">“{a.comment}”</div>
									)}
								</div>
							))}
						</li>
					);
				})}
			</ol>

			{mySlot && (
				<div className="border border-brand/20 rounded-md p-4 bg-brand/5 space-y-3">
					<div className="text-sm">
						Your approval is needed. You're approving the action and decision above.
					</div>
					<textarea
						value={comment}
						onChange={(e) => setComment(e.target.value)}
						maxLength={APPROVAL_COMMENT_MAX_LENGTH}
						rows={3}
						placeholder="Comment (required to send back)"
						className="w-full bg-white/5 border border-white/10 rounded-md px-2.5 py-1.5 text-xs placeholder:text-white/25 focus:outline-none focus:border-brand/40"
					/>
					<div className="flex items-center gap-3">
						<button
							type="button"
							disabled={busy}
							onClick={() => act("approve")}
							className="px-4 py-2 text-xs rounded-md bg-brand text-black font-semibold disabled:opacity-40"
						>
							Approve
						</button>
						<button
							type="button"
							disabled={busy || !comment.trim()}
							onClick={() => act("send_back")}
							className={`px-4 py-2 text-xs rounded-md border disabled:opacity-40 ${finalSendBack ? "border-red-400/40 text-red-400 hover:bg-red-400/10" : "border-amber-300/40 text-amber-200 hover:bg-amber-300/10"}`}
						>
							{finalSendBack ? "Reject (final)" : "Send back to analyst"}
						</button>
					</div>
					<div className="text-[11px] text-white/40">
						{finalSendBack
							? "The send-back limit is reached: rejecting closes the case and nothing is executed."
							: sendBacksLeft !== null
								? `Sending back returns the case to the analyst with your comment (${sendBacksLeft} left).`
								: "Sending back returns the case to the analyst with your comment."}
					</div>
				</div>
			)}

			{earlier.length > 0 && (
				<details className="text-xs">
					<summary className="cursor-pointer text-white/45 hover:text-white/70">
						Earlier rounds ({earlier.filter((a) => a.verdict === "sent_back").length} sent back)
					</summary>
					<ul className="mt-2 space-y-1.5">
						{earlier
							.filter((a) => a.verdict !== "superseded" && a.verdict !== "pending")
							.map((a) => (
								<li key={a.id} className="text-white/55">
									Round {a.round + 1} · {a.stage_name} ·{" "}
									<span className="font-mono">{a.user_label || "—"}</span> ·{" "}
									<span className={VERDICT_TONE[a.verdict]}>{VERDICT_TEXT[a.verdict]}</span>
									{a.comment ? ` — “${a.comment}”` : ""}
								</li>
							))}
					</ul>
				</details>
			)}
		</div>
	);
}
