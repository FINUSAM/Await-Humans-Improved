"use client";

import { Plus, RotateCcw, Webhook } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { CopyButton } from "@/components/copy-button";
import { Eyebrow } from "@/components/eyebrow";
import { DestructiveInlineButton } from "@/components/settings/inline-confirm";
import { TerminalSpinner } from "@/components/terminal-spinner";
import { WEBHOOK_DESCRIPTION_MAX_LENGTH, WEBHOOK_URL_MAX_LENGTH } from "@/lib/constants";
import {
	createWebhook,
	deleteWebhook,
	fetchCaseEventTypes,
	fetchWebhooks,
	retryFailedWebhook,
} from "@/lib/server";
import type { CreatedWebhook, Project, WebhookSubscription } from "@/lib/types";
import { cn, formatRelativeTime } from "@/lib/utils";

const INPUT =
	"bg-white/5 border border-white/10 rounded-md px-2.5 py-1.5 text-xs placeholder:text-white/25 focus:outline-none focus:border-brand/40";

/** The URL without its query string, which often carries a token. */
function shownUrl(url: string): string {
	try {
		const u = new URL(url);
		return `${u.protocol}//${u.host}${u.pathname}`;
	} catch {
		return url;
	}
}

function HealthBadge({ sub }: { sub: WebhookSubscription }) {
	const tone =
		sub.health === "failing"
			? "text-red-400 border-red-400/30"
			: sub.health === "healthy"
				? "text-brand border-brand/30"
				: "text-white/45 border-white/15";
	return (
		<span className={cn("text-[10px] uppercase tracking-wide border rounded px-1.5 py-px", tone)}>
			{sub.health === "new" ? "no deliveries yet" : sub.health}
		</span>
	);
}

/**
 * Where this project's decision records go. Every case event (created,
 * submitted for approval, approved, sent back, escalated, completed,
 * timed out, …) is POSTed to each webhook with the full record, signed
 * with that webhook's own secret.
 */
export function WebhooksPanel({ project }: { project: Project }) {
	const [subs, setSubs] = useState<WebhookSubscription[] | null>(null);
	const [types, setTypes] = useState<string[]>([]);
	const [error, setError] = useState<string | null>(null);
	const [url, setUrl] = useState("");
	const [description, setDescription] = useState("");
	const [onlySome, setOnlySome] = useState(false);
	const [chosen, setChosen] = useState<Set<string>>(new Set());
	const [creating, setCreating] = useState(false);
	const [fresh, setFresh] = useState<CreatedWebhook | null>(null);
	const [busyId, setBusyId] = useState<string | null>(null);
	const [notice, setNotice] = useState<string | null>(null);

	const load = useCallback(async () => {
		try {
			setSubs(await fetchWebhooks(project.slug));
			setError(null);
		} catch (err) {
			setError(err instanceof Error ? err.message : "Failed to load webhooks");
		}
	}, [project.slug]);

	useEffect(() => {
		load();
		fetchCaseEventTypes()
			.then(setTypes)
			.catch(() => setTypes([]));
	}, [load]);

	const toggle = (t: string) =>
		setChosen((prev) => {
			const next = new Set(prev);
			if (next.has(t)) next.delete(t);
			else next.add(t);
			return next;
		});

	const canCreate = !!url.trim() && (!onlySome || chosen.size > 0) && !creating;

	const create = async (e: React.FormEvent) => {
		e.preventDefault();
		if (!canCreate) return;
		setCreating(true);
		setNotice(null);
		try {
			setFresh(
				await createWebhook(project.slug, {
					url: url.trim(),
					description: description.trim() || null,
					event_types: onlySome ? [...chosen].sort() : null,
				}),
			);
			setUrl("");
			setDescription("");
			setOnlySome(false);
			setChosen(new Set());
			await load();
		} catch (err) {
			setError(err instanceof Error ? err.message : "Couldn't add the webhook.");
		} finally {
			setCreating(false);
		}
	};

	const remove = async (id: string) => {
		setBusyId(id);
		try {
			await deleteWebhook(project.slug, id);
			await load();
		} catch (err) {
			setError(err instanceof Error ? err.message : "Couldn't remove the webhook.");
		} finally {
			setBusyId(null);
		}
	};

	const retry = async (id: string) => {
		setBusyId(id);
		try {
			const n = await retryFailedWebhook(project.slug, id);
			setNotice(`${n} failed deliver${n === 1 ? "y" : "ies"} queued again.`);
			await load();
		} catch (err) {
			setError(err instanceof Error ? err.message : "Couldn't retry.");
		} finally {
			setBusyId(null);
		}
	};

	return (
		<div className="space-y-4">
			<p className="text-xs text-white/50 max-w-2xl leading-relaxed">
				Every case event in this project — created, submitted for approval, approved, sent back,
				escalated, completed, timed out and more — is sent to these URLs with the full decision
				record, signed with the webhook&apos;s own secret. Receivers can also catch up with{" "}
				<span className="font-mono">GET /api/projects/{project.slug}/events</span>.
			</p>

			<div className="border border-white/10 rounded-lg bg-white/[0.015]">
				{!project.archived_at && (
					<form onSubmit={create} className="px-4 py-3 border-b border-white/10 space-y-2">
						<div className="flex gap-2">
							<input
								value={url}
								maxLength={WEBHOOK_URL_MAX_LENGTH}
								onChange={(e) => setUrl(e.target.value)}
								placeholder="https://records.internal/awaithumans"
								aria-label="Webhook URL"
								className={cn(INPUT, "flex-1 font-mono")}
							/>
							<input
								value={description}
								maxLength={WEBHOOK_DESCRIPTION_MAX_LENGTH}
								onChange={(e) => setDescription(e.target.value)}
								placeholder="What receives it, e.g. Fraud case management"
								aria-label="Description"
								className={cn(INPUT, "flex-1")}
							/>
						</div>
						<div className="flex items-center gap-4 text-xs text-white/70">
							<label className="inline-flex items-center gap-1.5">
								<input type="radio" checked={!onlySome} onChange={() => setOnlySome(false)} />
								All events
							</label>
							<label className="inline-flex items-center gap-1.5">
								<input type="radio" checked={onlySome} onChange={() => setOnlySome(true)} />
								Only these
							</label>
							<button
								type="submit"
								disabled={!canCreate}
								className="ml-auto inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-md bg-brand text-black font-semibold disabled:opacity-40"
							>
								<Plus size={13} />
								{creating ? "Adding…" : "Add webhook"}
							</button>
						</div>
						{onlySome && (
							<div className="flex flex-wrap gap-x-4 gap-y-1.5 pt-1">
								{types.map((t) => (
									<label key={t} className="inline-flex items-center gap-1.5 text-[11px] font-mono text-white/60">
										<input type="checkbox" checked={chosen.has(t)} onChange={() => toggle(t)} />
										{t}
									</label>
								))}
							</div>
						)}
					</form>
				)}

				{fresh && (
					<div className="px-4 py-3 border-b border-brand/20 bg-brand/[0.04] space-y-2">
						<div className="text-xs text-brand font-medium">
							Copy this signing secret now — it won&apos;t be shown again.
						</div>
						<div className="flex items-center gap-2">
							<code className="flex-1 text-xs font-mono bg-black/40 rounded px-2 py-1.5 break-all">
								{fresh.secret}
							</code>
							<CopyButton code={fresh.secret} />
						</div>
						<div className="text-[11px] text-white/45">
							The receiver checks <span className="font-mono">X-Awaithumans-Signature</span> with it
							(<span className="font-mono">verify_event_signature</span> in Python,{" "}
							<span className="font-mono">verifyEventSignature</span> in TypeScript) and drops
							repeats by <span className="font-mono">X-Awaithumans-Event-Id</span>.
						</div>
						<button
							type="button"
							onClick={() => setFresh(null)}
							className="text-[11px] text-white/50 hover:text-white"
						>
							I&apos;ve stored it — dismiss
						</button>
					</div>
				)}

				{error && (
					<div className="px-4 py-2.5 text-red-400 text-xs border-b border-red-400/20 bg-red-400/5">
						{error}
					</div>
				)}
				{notice && (
					<div className="px-4 py-2.5 text-brand text-xs border-b border-brand/20">{notice}</div>
				)}

				{subs === null ? (
					error ? null : (
						<div className="px-4 py-4">
							<TerminalSpinner label="listing webhooks" />
						</div>
					)
				) : subs.length === 0 ? (
					<div className="px-4 py-6 text-center text-white/35 text-sm">
						No webhooks yet. Add one for each system that should keep this project&apos;s
						decision records.
					</div>
				) : (
					<ul className="divide-y divide-white/5">
						{subs.map((s) => (
							<li key={s.id} className="px-4 py-3 flex items-start justify-between gap-4">
								<div className="min-w-0 space-y-1">
									<div className="flex items-center gap-2 flex-wrap">
										<Webhook size={13} className="text-white/40" />
										<span className="text-sm font-mono break-all">{shownUrl(s.url)}</span>
										<HealthBadge sub={s} />
									</div>
									{s.description && <div className="text-xs text-white/60">{s.description}</div>}
									<div className="text-[11px] text-white/35">
										{s.event_types ? s.event_types.join(", ") : "All events"}
										{" · "}added {formatRelativeTime(s.created_at)}
										{s.last_success_at && ` · last delivered ${formatRelativeTime(s.last_success_at)}`}
									</div>
									{s.health === "failing" && (
										<div className="text-[11px] text-red-400/90">
											{s.consecutive_failures} failed attempts in a row
											{s.failing_since && ` since ${formatRelativeTime(s.failing_since)}`}
											{s.last_error && ` — ${s.last_error}`}
										</div>
									)}
									{s.failed_deliveries > 0 && (
										<div className="flex items-center gap-2">
											<Eyebrow size="micro" tone="muted" mono>
												{s.failed_deliveries} gave up
											</Eyebrow>
											<button
												type="button"
												disabled={busyId === s.id}
												onClick={() => retry(s.id)}
												className="inline-flex items-center gap-1 text-[11px] text-white/60 hover:text-white disabled:opacity-40"
											>
												<RotateCcw size={11} />
												Retry failed
											</button>
										</div>
									)}
								</div>
								<DestructiveInlineButton
									label="Remove"
									armedLabel="Yes, remove"
									busyLabel="Removing…"
									busy={busyId === s.id}
									onConfirm={() => remove(s.id)}
								/>
							</li>
						))}
					</ul>
				)}
			</div>
		</div>
	);
}
