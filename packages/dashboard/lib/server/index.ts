/**
 * API client for the awaithumans server — per-domain modules.
 *
 * Pages import from "@/lib/server" and get the full surface.
 * Types are re-exported for convenience (canonical home is lib/types.ts).
 */

export type {
	AccessLogEntry,
	Approval,
	AgentKey,
	AssigneeCandidate,
	AuditEntry,
	AwayStatus,
	CompleteTaskRequest,
	CreatedAgentKey,
	HealthResponse,
	MemberCandidate,
	Permission,
	PermissionCatalog,
	Preset,
	Project,
	ProjectAccess,
	ProjectMember,
	Task,
	TaskStatus,
} from "@/lib/types";

export { fetchAuditTrail } from "./audit";
export { clearAway, fetchAway, fetchDelegateCandidates, setAway } from "./away";
export {
	createFirstOperator,
	fetchMe,
	fetchSetupStatus,
	login,
	logout,
	type MeResponse,
	type SetupStatusResponse,
} from "./auth";
export { ApiError, apiFetch, UnauthorizedError } from "./client";
export {
	createEmailIdentity,
	deleteEmailIdentity,
	fetchEmailIdentities,
	type CreateEmailIdentityRequest,
	type EmailIdentity,
	type EmailTransport,
} from "./email-identities";
export { fetchHealth } from "./health";
export {
	fetchSlackInstallations,
	fetchSlackWorkspaceMembers,
	fetchStaticSlackWorkspace,
	uninstallSlackWorkspace,
	type SlackInstallation,
	type SlackMember,
	type SlackStaticWorkspace,
} from "./slack";
export {
	fetchTaskStats,
	type TaskStats,
	type TaskStatsByDay,
} from "./stats";
export {
	createAgentKey,
	createProject,
	fetchAccessLog,
	fetchAgentKeys,
	fetchMembers,
	fetchPermissionCatalog,
	fetchProject,
	fetchProjects,
	removeMember,
	revokeAgentKey,
	searchMemberCandidates,
	setMember,
	updateProject,
	type SetMemberBody,
} from "./projects";
export { fetchSystemStatus, type SystemStatus } from "./status";
export {
	cancelTask,
	claimTask,
	completeTask,
	deleteTask,
	fetchApprovalCandidates,
	fetchApprovals,
	fetchAssigneeCandidates,
	fetchTask,
	fetchTasks,
	reassignApproval,
	reassignTask,
	reviewTask,
} from "./tasks";
export {
	clearUserPassword,
	createUser,
	deleteUser,
	fetchUsers,
	setUserPassword,
	updateUser,
	type CreateUserRequest,
	type UpdateUserRequest,
	type User,
	type UserListFilters,
} from "./users";
export {
	createWebhook,
	deleteWebhook,
	fetchCaseEventTypes,
	fetchWebhooks,
	retryFailedWebhook,
} from "./webhooks";
