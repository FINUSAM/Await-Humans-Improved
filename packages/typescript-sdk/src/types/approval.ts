/**
 * Approval chains — who must sign off after the first decision.
 * Mirrors `awaithumans/types/approval.py`.
 *
 * The case is first decided by its assignee (the analyst). Each stage
 * here then needs `required` distinct approvers matching the stage's
 * routing labels. Nobody acts in two stages of the same case, and a
 * later stage can send the case back to the analyst with a comment.
 */
export interface ApprovalStage {
	/** Shown to reviewers. */
	name?: string;
	/** Distinct approvers needed (1–3). Defaults to 1. */
	required?: number;
	role?: string;
	accessLevel?: string;
	pool?: string;
	/** Restrict the stage to these people. */
	emails?: string[];
}

/**
 * Per-case reminder / escalation override. Percentages are of the time a
 * holder has left when the case reaches them; 0 turns a step off.
 * Mirrors `awaithumans/types/escalation.py`.
 */
export interface EscalationPolicy {
	remindAtPercent?: number;
	escalateAtPercent?: number;
	/** Project role escalations go to. */
	role?: string;
}
