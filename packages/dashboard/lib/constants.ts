/**
 * Dashboard constants — all magic values centralized here.
 */

import type { TaskStatus } from "./types";

/** Polling interval for task list auto-refresh (milliseconds). */
export const TASK_LIST_POLL_INTERVAL_MS = 5000;

/** Page size options for the tasks list. The server caps at 200. */
export const TASK_LIST_PAGE_SIZES: readonly number[] = [25, 50, 100] as const;
export const TASK_LIST_DEFAULT_PAGE_SIZE = 25;

/** Default limit for the audit page task fetch. */
export const AUDIT_PAGE_DEFAULT_LIMIT = 100;

/** How many characters of a task ID to show in list views. */
export const TASK_ID_TRUNCATE_LENGTH = 12;

/** How many characters of an idempotency key to show in the detail view. */
export const IDEMPOTENCY_KEY_DISPLAY_LENGTH = 16;

/** Seconds per minute — used when formatting timeouts for humans. */
export const SECONDS_PER_MINUTE = 60;

/**
 * Default API server URL when neither the env override nor the discovery
 * file can resolve one. Must match the Python server's default bind port
 * (see awaithumans/utils/constants.py).
 */
export const DEFAULT_API_URL = "http://localhost:3001";

/** Under this many options, single-select renders as radio buttons; over, a dropdown. */
export const SELECT_RADIO_THRESHOLD = 4;

/** Signature pad canvas dimensions (logical pixels before device scaling). */
export const SIGNATURE_CANVAS_WIDTH = 600;
export const SIGNATURE_CANVAS_HEIGHT = 160;

/** Terminal task statuses — tasks in these states are done. */
export const TERMINAL_STATUSES: readonly TaskStatus[] = [
	"completed",
	"timed_out",
	"cancelled",
	"verification_exhausted",
] as const;

/** Docs base URLs. */
export const DOCS_BASE_URL = "https://docs.awaithumans.dev";
export const DOCS_TROUBLESHOOTING_URL = `${DOCS_BASE_URL}/troubleshooting`;

/** Project links. */
export const GITHUB_URL = "https://github.com/awaithumans/awaithumans-human-in-the-loop-ai-agents";

/** Shown in the sidebar footer. Bump on each dashboard release. */
export const APP_VERSION = "v0.1.0 · alpha";

/** localStorage key + same-tab event for the sidebar's project switcher. */
export const SELECTED_PROJECT_STORAGE_KEY = "awaithumans.selectedProject";
export const SELECTED_PROJECT_EVENT = "awaithumans:selected-project";

/** Minimum characters before the add-member box searches the directory. */
export const MEMBER_SEARCH_MIN_CHARS = 2;
export const MEMBER_SEARCH_DEBOUNCE_MS = 250;

/** Access-log page size on the project page. */
export const ACCESS_LOG_PAGE_SIZE = 50;

/** Mirrors the server's project slug rule (lowercase, digits, single dashes). */
export const PROJECT_SLUG_PATTERN = /^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/;
export const PROJECT_SLUG_MAX_LENGTH = 64;
export const PROJECT_NAME_MAX_LENGTH = 120;
export const AGENT_KEY_MAX_NAME_LENGTH = 80;

// Project webhooks — mirror WEBHOOK_URL_MAX_LENGTH / WEBHOOK_DESCRIPTION_MAX_LENGTH on the server.
export const WEBHOOK_URL_MAX_LENGTH = 2000;
export const WEBHOOK_DESCRIPTION_MAX_LENGTH = 200;

/** Error detail the server returns when an embedded form tries to submit
 * while decisions are dashboard-only (AWAITHUMANS_DECISIONS_DASHBOARD_ONLY). */
export const EMBED_DECISIONS_DASHBOARD_ONLY = "decisions_dashboard_only";

/** Mirrors MAX_APPROVAL_COMMENT_LENGTH in the server constants. */
export const APPROVAL_COMMENT_MAX_LENGTH = 4000;

/** Mirror the server limits on approval policy (utils/constants.py). */
export const APPROVERS_PER_CASE_MAX = 10;
export const SEND_BACKS_MAX = 5;
