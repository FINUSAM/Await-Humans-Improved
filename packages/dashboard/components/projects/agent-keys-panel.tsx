"use client";

import { KeyRound, Plus } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { CopyButton } from "@/components/copy-button";
import { Eyebrow } from "@/components/eyebrow";
import { DestructiveInlineButton } from "@/components/settings/inline-confirm";
import { TerminalSpinner } from "@/components/terminal-spinner";
import { AGENT_KEY_MAX_NAME_LENGTH } from "@/lib/constants";
import { createAgentKey, fetchAgentKeys, revokeAgentKey } from "@/lib/server";
import type { AgentKey, CreatedAgentKey, Project } from "@/lib/types";
import { formatRelativeTime } from "@/lib/utils";

/**
 * Per-project agent keys. A key can raise cases in this project and
 * track the ones it created — never decide them. The secret is shown
 * exactly once, right after creation.
 */
export function AgentKeysPanel({ project }: { project: Project }) {
	const [keys, setKeys] = useState<AgentKey[] | null>(null);
	const [error, setError] = useState<string | null>(null);
	const [name, setName] = useState("");
	const [creating, setCreating] = useState(false);
	const [fresh, setFresh] = useState<CreatedAgentKey | null>(null);
	const [revokingId, setRevokingId] = useState<string | null>(null);

	const load = useCallback(async () => {
		try {
			setKeys(await fetchAgentKeys(project.slug));
			setError(null);
		} catch (err) {
			setError(err instanceof Error ? err.message : "Failed to load agent keys");
		}
	}, [project.slug]);

	useEffect(() => {
		load();
	}, [load]);

	const create = async (e: React.FormEvent) => {
		e.preventDefault();
		if (!name.trim()) return;
		setCreating(true);
		try {
			setFresh(await createAgentKey(project.slug, name.trim()));
			setName("");
			await load();
		} catch (err) {
			setError(err instanceof Error ? err.message : "Couldn't create the key.");
		} finally {
			setCreating(false);
		}
	};

	const revoke = async (id: string) => {
		setRevokingId(id);
		try {
			await revokeAgentKey(project.slug, id);
			await load();
		} catch (err) {
			setError(err instanceof Error ? err.message : "Couldn't revoke the key.");
		} finally {
			setRevokingId(null);
		}
	};

	return (
		<div className="border border-white/10 rounded-lg bg-white/[0.015]">
			{!project.archived_at && (
				<form onSubmit={create} className="px-4 py-3 border-b border-white/10 flex gap-2">
					<input
						value={name}
						maxLength={AGENT_KEY_MAX_NAME_LENGTH}
						onChange={(e) => setName(e.target.value)}
						placeholder="Agent name, e.g. fraud-detector-prod"
						className="flex-1 bg-white/5 border border-white/10 rounded-md px-2.5 py-1.5 text-xs placeholder:text-white/25 focus:outline-none focus:border-brand/40"
					/>
					<button
						type="submit"
						disabled={!name.trim() || creating}
						className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-md bg-brand text-black font-semibold disabled:opacity-40"
					>
						<Plus size={13} />
						{creating ? "Creating…" : "Create key"}
					</button>
				</form>
			)}

			{fresh && (
				<div className="px-4 py-3 border-b border-brand/20 bg-brand/[0.04] space-y-2">
					<div className="text-xs text-brand font-medium">
						Copy this key now — it won't be shown again.
					</div>
					<div className="flex items-center gap-2">
						<code className="flex-1 text-xs font-mono bg-black/40 rounded px-2 py-1.5 break-all">
							{fresh.key}
						</code>
						<CopyButton code={fresh.key} />
					</div>
					<div className="text-[11px] text-white/45">
						Give it to the <span className="font-mono">{fresh.name}</span> agent as{" "}
						<span className="font-mono">AWAITHUMANS_ADMIN_API_TOKEN</span> (Python) or{" "}
						<span className="font-mono">apiKey</span> (TypeScript). Its cases land in{" "}
						<span className="font-mono">{project.slug}</span>.
					</div>
					<button type="button" onClick={() => setFresh(null)} className="text-[11px] text-white/50 hover:text-white">
						I've stored it — dismiss
					</button>
				</div>
			)}

			{error && (
				<div className="px-4 py-2.5 text-red-400 text-xs border-b border-red-400/20 bg-red-400/5">
					{error}
				</div>
			)}

			{keys === null ? (
				error ? null : (
					<div className="px-4 py-4">
						<TerminalSpinner label="listing keys" />
					</div>
				)
			) : keys.length === 0 ? (
				<div className="px-4 py-6 text-center text-white/35 text-sm">
					No agent keys yet. Create one per agent so each can be revoked on its own.
				</div>
			) : (
				<ul className="divide-y divide-white/5">
					{keys.map((k) => (
						<li key={k.id} className="px-4 py-2.5 flex items-center justify-between gap-4">
							<div className="min-w-0">
								<div className="flex items-center gap-2">
									<KeyRound size={13} className="text-white/40" />
									<span className="text-sm">{k.name}</span>
									<span className="text-[11px] font-mono text-white/35">{k.key_prefix}…</span>
									{k.revoked_at && (
										<Eyebrow size="micro" tone="muted" mono>
											revoked
										</Eyebrow>
									)}
								</div>
								<div className="text-[11px] text-white/35 mt-0.5">
									created {formatRelativeTime(k.created_at)}
									{" · "}
									{k.last_used_at ? `last used ${formatRelativeTime(k.last_used_at)}` : "never used"}
									{k.revoked_at && ` · revoked ${formatRelativeTime(k.revoked_at)}`}
								</div>
							</div>
							{!k.revoked_at && (
								<DestructiveInlineButton
									label="Revoke"
									armedLabel="Yes, revoke"
									busyLabel="Revoking…"
									busy={revokingId === k.id}
									onConfirm={() => revoke(k.id)}
								/>
							)}
						</li>
					))}
				</ul>
			)}
		</div>
	);
}
