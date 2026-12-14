"use client";

import { UserPlus } from "lucide-react";
import { useEffect, useState } from "react";

import { MEMBER_SEARCH_DEBOUNCE_MS, MEMBER_SEARCH_MIN_CHARS } from "@/lib/constants";
import { PRESET_LABELS, PRESET_ORDER } from "@/lib/permissions";
import { searchMemberCandidates, setMember } from "@/lib/server";
import type { MemberCandidate, Permission, Preset } from "@/lib/types";

/**
 * Search the user directory and add someone with a preset. Fine-tuning
 * individual permissions happens on their row afterwards.
 */
export function AddMemberForm({
	projectRef,
	existing,
	presets,
	grantable,
	onAdded,
	onError,
}: {
	projectRef: string;
	existing: ReadonlySet<string>;
	presets: Record<Preset, Permission[]> | null;
	/** `null` = may grant everything (platform admin). */
	grantable: ReadonlySet<Permission> | null;
	onAdded: () => Promise<void>;
	onError: (msg: string) => void;
}) {
	const [query, setQuery] = useState("");
	const [results, setResults] = useState<MemberCandidate[]>([]);
	const [picked, setPicked] = useState<MemberCandidate | null>(null);
	const [preset, setPreset] = useState<Preset>("reviewer");
	const [busy, setBusy] = useState(false);

	useEffect(() => {
		if (picked || query.trim().length < MEMBER_SEARCH_MIN_CHARS) {
			setResults([]);
			return;
		}
		const handle = setTimeout(() => {
			searchMemberCandidates(projectRef, query.trim())
				.then((r) => setResults(r.filter((c) => !existing.has(c.user_id))))
				.catch(() => setResults([]));
		}, MEMBER_SEARCH_DEBOUNCE_MS);
		return () => clearTimeout(handle);
	}, [query, picked, projectRef, existing]);

	// Presets the viewer can't fully grant would be refused by the server.
	const allowedPresets = PRESET_ORDER.filter(
		(p) => grantable === null || (presets?.[p] ?? []).every((perm) => grantable.has(perm)),
	);

	// Fall back to the first preset the viewer may grant.
	const chosen: Preset | undefined = allowedPresets.includes(preset)
		? preset
		: allowedPresets[0];

	const add = async () => {
		if (!picked || !chosen) return;
		setBusy(true);
		try {
			await setMember(projectRef, picked.user_id, { preset: chosen });
			setPicked(null);
			setQuery("");
			await onAdded();
		} catch (err) {
			onError(err instanceof Error ? err.message : "Couldn't add the member.");
		} finally {
			setBusy(false);
		}
	};

	return (
		<div className="px-4 py-3 border-b border-white/10 flex items-start gap-2">
			<div className="relative flex-1">
				<input
					value={picked ? (picked.display_name || picked.email || picked.user_id) : query}
					onChange={(e) => {
						setPicked(null);
						setQuery(e.target.value);
					}}
					placeholder="Add a person — search by name or email"
					className="w-full bg-white/5 border border-white/10 rounded-md px-2.5 py-1.5 text-xs placeholder:text-white/25 focus:outline-none focus:border-brand/40"
				/>
				{results.length > 0 && (
					<ul className="absolute z-10 mt-1 w-full rounded-md border border-white/10 bg-[#111] shadow-lg max-h-60 overflow-auto">
						{results.map((c) => (
							<li key={c.user_id}>
								<button
									type="button"
									onClick={() => {
										setPicked(c);
										setResults([]);
									}}
									className="w-full text-left px-3 py-1.5 text-xs hover:bg-white/5"
								>
									{c.display_name || c.email || c.user_id}
									{c.display_name && c.email && (
										<span className="text-white/35 font-mono ml-2">{c.email}</span>
									)}
								</button>
							</li>
						))}
					</ul>
				)}
				{query.trim().length >= MEMBER_SEARCH_MIN_CHARS && !picked && results.length === 0 && (
					<div className="text-[10px] text-white/30 mt-1">
						No match outside the project. People must exist as users first (Settings → Users).
					</div>
				)}
			</div>
			<select
				value={chosen ?? ""}
				onChange={(e) => setPreset(e.target.value as Preset)}
				className="bg-white/5 border border-white/10 rounded-md px-2 py-1.5 text-xs"
			>
				{allowedPresets.map((p) => (
					<option key={p} value={p}>
						{PRESET_LABELS[p]}
					</option>
				))}
			</select>
			<button
				type="button"
				onClick={add}
				disabled={!picked || busy || !chosen}
				className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-md bg-brand text-black font-semibold disabled:opacity-40"
			>
				<UserPlus size={13} />
				{busy ? "Adding…" : "Add"}
			</button>
		</div>
	);
}
