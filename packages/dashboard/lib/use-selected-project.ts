"use client";

/**
 * The project the case views are filtered to — "" means all projects
 * the user can see. Persisted in localStorage so it survives reloads,
 * and broadcast so the sidebar switcher and open pages stay in step.
 */

import { useCallback, useEffect, useState } from "react";

import { SELECTED_PROJECT_EVENT, SELECTED_PROJECT_STORAGE_KEY } from "@/lib/constants";

function read(): string {
	if (typeof window === "undefined") return "";
	try {
		return window.localStorage.getItem(SELECTED_PROJECT_STORAGE_KEY) ?? "";
	} catch {
		return "";
	}
}

export function useSelectedProject(): [string, (slug: string) => void] {
	const [selected, setSelected] = useState<string>("");

	useEffect(() => {
		setSelected(read());
		const sync = () => setSelected(read());
		window.addEventListener(SELECTED_PROJECT_EVENT, sync);
		window.addEventListener("storage", sync);
		return () => {
			window.removeEventListener(SELECTED_PROJECT_EVENT, sync);
			window.removeEventListener("storage", sync);
		};
	}, []);

	const update = useCallback((slug: string) => {
		try {
			if (slug) window.localStorage.setItem(SELECTED_PROJECT_STORAGE_KEY, slug);
			else window.localStorage.removeItem(SELECTED_PROJECT_STORAGE_KEY);
		} catch {
			// Storage blocked (private mode) — the in-memory value still works.
		}
		setSelected(slug);
		window.dispatchEvent(new Event(SELECTED_PROJECT_EVENT));
	}, []);

	return [selected, update];
}
