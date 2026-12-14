"use client";

import { useEffect, useState } from "react";

import {
	PROJECT_NAME_MAX_LENGTH,
	PROJECT_SLUG_MAX_LENGTH,
	PROJECT_SLUG_PATTERN,
} from "@/lib/constants";
import { createProject, fetchUsers, type Project, type User } from "@/lib/server";

const inputClass =
	"w-full bg-white/5 border border-white/10 rounded-md px-2.5 py-1.5 text-xs placeholder:text-white/20 focus:outline-none focus:border-brand/40";

/** Turn a display name into a slug suggestion ("Fraud Ops" → "fraud-ops"). */
function slugify(name: string): string {
	return name
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, "-")
		.replace(/^[^a-z]+/, "")
		.replace(/-+$/, "")
		.slice(0, PROJECT_SLUG_MAX_LENGTH);
}

/**
 * Platform-admin form to create a project and, optionally, appoint its
 * first project admin. Without one, only a platform admin can add
 * members until someone is appointed.
 */
export function CreateProjectForm({
	onCancel,
	onCreated,
}: {
	onCancel: () => void;
	onCreated: (project: Project) => void;
}) {
	const [name, setName] = useState("");
	const [slug, setSlug] = useState("");
	const [slugTouched, setSlugTouched] = useState(false);
	const [description, setDescription] = useState("");
	const [adminUserId, setAdminUserId] = useState("");
	const [users, setUsers] = useState<User[]>([]);
	const [submitting, setSubmitting] = useState(false);
	const [error, setError] = useState<string | null>(null);

	useEffect(() => {
		fetchUsers({ active: true })
			.then(setUsers)
			.catch(() => setUsers([]));
	}, []);

	const effectiveSlug = slugTouched ? slug : slugify(name);
	const slugValid = PROJECT_SLUG_PATTERN.test(effectiveSlug);
	const canSubmit = name.trim().length > 0 && slugValid && !submitting;

	const submit = async (e: React.FormEvent) => {
		e.preventDefault();
		if (!canSubmit) return;
		setSubmitting(true);
		setError(null);
		try {
			const project = await createProject({
				slug: effectiveSlug,
				name: name.trim(),
				description: description.trim() || null,
				admin_user_id: adminUserId || null,
			});
			onCreated(project);
		} catch (err) {
			setError(err instanceof Error ? err.message : "Couldn't create the project.");
		} finally {
			setSubmitting(false);
		}
	};

	return (
		<form onSubmit={submit} className="px-5 py-4 space-y-3 border-b border-white/10">
			<div className="grid grid-cols-2 gap-3">
				<label className="space-y-1 block">
					<span className="text-[11px] text-white/50">Name</span>
					<input
						className={inputClass}
						value={name}
						maxLength={PROJECT_NAME_MAX_LENGTH}
						onChange={(e) => setName(e.target.value)}
						placeholder="Fraud Operations"
						autoFocus
					/>
				</label>
				<label className="space-y-1 block">
					<span className="text-[11px] text-white/50">Slug (used by agents and in URLs)</span>
					<input
						className={`${inputClass} font-mono`}
						value={effectiveSlug}
						maxLength={PROJECT_SLUG_MAX_LENGTH}
						onChange={(e) => {
							setSlugTouched(true);
							setSlug(e.target.value.toLowerCase());
						}}
						placeholder="fraud-ops"
					/>
					{effectiveSlug && !slugValid && (
						<span className="text-[10px] text-red-400">
							Lowercase letters, digits and single dashes; must start with a letter.
						</span>
					)}
				</label>
			</div>
			<label className="space-y-1 block">
				<span className="text-[11px] text-white/50">Description (optional)</span>
				<input
					className={inputClass}
					value={description}
					onChange={(e) => setDescription(e.target.value)}
					placeholder="Account blocks and transaction reversals flagged by the fraud service"
				/>
			</label>
			<label className="space-y-1 block">
				<span className="text-[11px] text-white/50">First project admin (optional)</span>
				<select
					className={inputClass}
					value={adminUserId}
					onChange={(e) => setAdminUserId(e.target.value)}
				>
					<option value="">— none yet —</option>
					{users.map((u) => (
						<option key={u.id} value={u.id}>
							{u.display_name ? `${u.display_name} · ${u.email ?? u.id}` : (u.email ?? u.id)}
						</option>
					))}
				</select>
				<span className="text-[10px] text-white/35 block">
					Gets every permission in the project and can add the rest of the team.
				</span>
			</label>
			{error && <div className="text-xs text-red-400">{error}</div>}
			<div className="flex items-center justify-end gap-2">
				<button
					type="button"
					onClick={onCancel}
					className="px-3 py-1.5 text-xs text-white/55 hover:text-white rounded-md"
				>
					Cancel
				</button>
				<button
					type="submit"
					disabled={!canSubmit}
					className="px-3 py-1.5 text-xs rounded-md bg-brand text-black font-semibold disabled:opacity-40"
				>
					{submitting ? "Creating…" : "Create project"}
				</button>
			</div>
		</form>
	);
}
