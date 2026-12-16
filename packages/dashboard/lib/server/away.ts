/**
 * Out of office — the signed-in person's own away status.
 */

import type { AssigneeCandidate, AwayStatus } from "@/lib/types";
import { apiFetch } from "./client";

export async function fetchAway(): Promise<AwayStatus> {
	return apiFetch<AwayStatus>("/api/me/away");
}

/** Go away until `awayUntil` (ISO). Open cases move to the delegate. */
export async function setAway(
	awayUntil: string,
	delegateUserId: string | null,
): Promise<AwayStatus> {
	return apiFetch<AwayStatus>("/api/me/away", {
		method: "PUT",
		body: JSON.stringify({ away_until: awayUntil, delegate_user_id: delegateUserId }),
	});
}

export async function clearAway(): Promise<AwayStatus> {
	return apiFetch<AwayStatus>("/api/me/away", { method: "DELETE" });
}

/** People who can decide cases in at least one of your projects. */
export async function fetchDelegateCandidates(): Promise<AssigneeCandidate[]> {
	return apiFetch<AssigneeCandidate[]>("/api/me/delegate-candidates");
}
