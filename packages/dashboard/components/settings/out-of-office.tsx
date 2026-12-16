"use client";

import { Plane } from "lucide-react";
import { useEffect, useState } from "react";

import {
	clearAway,
	fetchAway,
	fetchDelegateCandidates,
	setAway,
	type AssigneeCandidate,
	type AwayStatus,
} from "@/lib/server";
import { SettingsSection } from "./section";

const inputClass =
	"bg-white/5 border border-white/10 rounded-md px-2.5 py-1.5 text-xs focus:outline-none focus:border-brand/40";

/** "YYYY-MM-DD" for a date input, `days` from today. */
function dateInDays(days: number): string {
	const d = new Date();
	d.setDate(d.getDate() + days);
	return d.toISOString().slice(0, 10);
}

/**
 * The signed-in person's out of office. While away, new cases skip
 * them, cases addressed to them go to their delegate, and the cases
 * they hold move to the delegate when they set it.
 */
export function OutOfOffice() {
	const [status, setStatus] = useState<AwayStatus | null>(null);
	const [candidates, setCandidates] = useState<AssigneeCandidate[]>([]);
	const [until, setUntil] = useState(dateInDays(7));
	const [delegate, setDelegate] = useState("");
	const [busy, setBusy] = useState(false);
	const [error, setError] = useState<string | null>(null);
	const [note, setNote] = useState<string | null>(null);

	useEffect(() => {
		fetchAway()
			.then(setStatus)
			.catch(() => setStatus(null));
		fetchDelegateCandidates()
			.then(setCandidates)
			.catch(() => setCandidates([]));
	}, []);

	const run = async (action: () => Promise<AwayStatus>, done: (s: AwayStatus) => string) => {
		setBusy(true);
		setError(null);
		setNote(null);
		try {
			const s = await action();
			setStatus(s);
			setNote(done(s));
		} catch (err) {
			setError(err instanceof Error ? err.message : "Couldn't save.");
		} finally {
			setBusy(false);
		}
	};

	const away = !!status?.away_until;

	return (
		<SettingsSection
			icon={Plane}
			title="Out of office"
			description="While you're away, new cases skip you and cases addressed to you go to your delegate."
		>
			{away ? (
				<div className="flex items-center justify-between gap-4 text-sm">
					<div>
						Away until{" "}
						<span className="font-mono">
							{new Date(status!.away_until!).toLocaleDateString()}
						</span>
						{status!.delegate_label ? (
							<>
								{" "}
								· covered by <span className="font-mono">{status!.delegate_label}</span>
							</>
						) : (
							" · no delegate (your cases escalate before their deadlines)"
						)}
					</div>
					<button
						type="button"
						disabled={busy}
						onClick={() => run(clearAway, () => "Welcome back. New cases can reach you again.")}
						className="px-3 py-1.5 text-xs rounded-md border border-white/15 hover:bg-white/5 disabled:opacity-40"
					>
						I'm back
					</button>
				</div>
			) : (
				<form
					className="flex flex-wrap items-end gap-3"
					onSubmit={(e) => {
						e.preventDefault();
						// End of the chosen day, local time.
						const end = new Date(`${until}T23:59:59`);
						run(
							() => setAway(end.toISOString(), delegate || null),
							(s) =>
								s.handed_over > 0
									? `You're away. ${s.handed_over} open case(s) moved to your delegate.`
									: "You're away.",
						);
					}}
				>
					<label className="space-y-1">
						<span className="block text-[11px] text-white/50">Away until (inclusive)</span>
						<input
							type="date"
							className={inputClass}
							value={until}
							min={dateInDays(0)}
							onChange={(e) => setUntil(e.target.value)}
						/>
					</label>
					<label className="space-y-1 grow">
						<span className="block text-[11px] text-white/50">Delegate</span>
						<select
							aria-label="Delegate"
							className={`${inputClass} w-full`}
							value={delegate}
							onChange={(e) => setDelegate(e.target.value)}
						>
							<option value="">No delegate</option>
							{candidates.map((c) => (
								<option key={c.user_id} value={c.user_id}>
									{c.display_name || c.email || c.user_id}
								</option>
							))}
						</select>
					</label>
					<button
						type="submit"
						disabled={busy || !until}
						className="px-3 py-1.5 text-xs rounded-md bg-brand text-black font-semibold disabled:opacity-40"
					>
						{busy ? "Saving…" : "Go out of office"}
					</button>
				</form>
			)}
			{note && <div className="text-[11px] text-brand mt-2">{note}</div>}
			{error && <div className="text-xs text-red-400 mt-2">{error}</div>}
		</SettingsSection>
	);
}
