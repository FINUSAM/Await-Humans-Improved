/**
 * Project webhooks: where a project's decision records (case events)
 * are sent. Managing them needs `configure_project`.
 */

import type { CreatedWebhook, WebhookSubscription } from "@/lib/types";
import { apiFetch } from "./client";

const w = (ref: string) => `/api/projects/${encodeURIComponent(ref)}/webhooks`;

export async function fetchCaseEventTypes(): Promise<string[]> {
	const res = await apiFetch<{ event_types: string[] }>("/api/case-event-types");
	return res.event_types;
}

export async function fetchWebhooks(ref: string): Promise<WebhookSubscription[]> {
	return apiFetch<WebhookSubscription[]>(w(ref));
}

export async function createWebhook(
	ref: string,
	body: { url: string; description?: string | null; event_types?: string[] | null },
): Promise<CreatedWebhook> {
	return apiFetch<CreatedWebhook>(w(ref), { method: "POST", body: JSON.stringify(body) });
}

export async function deleteWebhook(ref: string, id: string): Promise<void> {
	await apiFetch<void>(`${w(ref)}/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export async function retryFailedWebhook(ref: string, id: string): Promise<number> {
	const res = await apiFetch<{ requeued: number }>(
		`${w(ref)}/${encodeURIComponent(id)}/retry-failed`,
		{ method: "POST" },
	);
	return res.requeued;
}
