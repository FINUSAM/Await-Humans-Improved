/**
 * Task CRUD — list, fetch, complete, cancel.
 */

import type { AssigneeCandidate, CompleteTaskRequest, Task, TaskStatus } from "@/lib/types";
import { apiFetch } from "./client";

export async function fetchTasks(params?: {
	/** Project slug or id — only cases in that project. */
	project?: string;
	status?: TaskStatus;
	assigned_to?: string;
	unassigned?: boolean;
	terminal?: boolean;
	limit?: number;
	offset?: number;
}): Promise<Task[]> {
	const searchParams = new URLSearchParams();
	if (params?.project) searchParams.set("project", params.project);
	if (params?.status) searchParams.set("status", params.status);
	if (params?.assigned_to) searchParams.set("assigned_to", params.assigned_to);
	if (params?.unassigned) searchParams.set("unassigned", "true");
	if (params?.terminal) searchParams.set("terminal", "true");
	if (params?.limit) searchParams.set("limit", String(params.limit));
	if (params?.offset !== undefined) searchParams.set("offset", String(params.offset));

	const query = searchParams.toString();
	return apiFetch<Task[]>(`/api/tasks${query ? `?${query}` : ""}`);
}

export async function fetchTask(taskId: string): Promise<Task> {
	return apiFetch<Task>(`/api/tasks/${taskId}`);
}

export async function completeTask(
	taskId: string,
	body: CompleteTaskRequest,
): Promise<Task> {
	return apiFetch<Task>(`/api/tasks/${taskId}/complete`, {
		method: "POST",
		body: JSON.stringify(body),
	});
}

export async function cancelTask(taskId: string): Promise<Task> {
	return apiFetch<Task>(`/api/tasks/${taskId}/cancel`, {
		method: "POST",
	});
}

export async function claimTask(taskId: string): Promise<Task> {
	// First-writer-wins on the server (UPDATE…WHERE assignee IS NULL).
	// 409 surfaces as a thrown error from `apiFetch`; the caller's
	// loadTask() will then refresh and show the assignee that won.
	return apiFetch<Task>(`/api/tasks/${taskId}/claim`, {
		method: "POST",
	});
}

/** People this case can be reassigned to (needs `reassign_cases`). */
export async function fetchAssigneeCandidates(taskId: string): Promise<AssigneeCandidate[]> {
	return apiFetch<AssigneeCandidate[]>(
		`/api/tasks/${encodeURIComponent(taskId)}/assignee-candidates`,
	);
}

/** Move an open case to another decider in its project. Only the
 * assignee can decide a case, so this is how a lead hands it over. */
export async function reassignTask(taskId: string, userId: string): Promise<Task> {
	return apiFetch<Task>(`/api/tasks/${encodeURIComponent(taskId)}/reassign`, {
		method: "POST",
		body: JSON.stringify({ user_id: userId }),
	});
}

export async function deleteTask(taskId: string): Promise<void> {
	await apiFetch<void>(`/api/tasks/${encodeURIComponent(taskId)}`, {
		method: "DELETE",
	});
}
