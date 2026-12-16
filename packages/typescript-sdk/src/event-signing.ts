/**
 * Verify decision-record webhooks from a project subscription.
 *
 * Each subscription has its own secret (`whsec_...`, shown once when the
 * webhook is added). The `X-Awaithumans-Signature` header is
 * `sha256=<hex>` of HMAC-SHA256(secret, raw body) — no key derivation.
 * Mirrors `awaithumans/utils/event_signing.py`.
 *
 * Web Crypto only, so it runs in Node, Bun, Deno and edge runtimes.
 */

const encoder = new TextEncoder();

function toBytes(body: string | Uint8Array): Uint8Array {
	return typeof body === "string" ? encoder.encode(body) : body;
}

function bytesToHex(bytes: Uint8Array): string {
	return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

function constantTimeEqual(a: string, b: string): boolean {
	if (a.length !== b.length) return false;
	let result = 0;
	for (let i = 0; i < a.length; i++) {
		result |= a.charCodeAt(i) ^ b.charCodeAt(i);
	}
	return result === 0;
}

/** The `sha256=<hex>` header value for `body` under `secret`. */
export async function signEvent(
	secret: string,
	body: string | Uint8Array,
): Promise<string> {
	const key = await crypto.subtle.importKey(
		"raw",
		encoder.encode(secret) as unknown as BufferSource,
		{ name: "HMAC", hash: "SHA-256" },
		false,
		["sign"],
	);
	const sig = await crypto.subtle.sign(
		"HMAC",
		key,
		toBytes(body) as unknown as BufferSource,
	);
	return `sha256=${bytesToHex(new Uint8Array(sig))}`;
}

/**
 * Check a decision-record webhook. Pass the raw request body (before
 * JSON parsing). Accepts the header with or without `sha256=`; a missing
 * signature or secret fails closed.
 */
export async function verifyEventSignature(options: {
	secret: string;
	body: string | Uint8Array;
	signature: string | null | undefined;
}): Promise<boolean> {
	const { secret, body, signature } = options;
	if (!signature || !secret) return false;
	const supplied = signature.startsWith("sha256=")
		? signature
		: `sha256=${signature}`;
	return constantTimeEqual(supplied, await signEvent(secret, body));
}
