import { describe, expect, it } from "vitest";

import { signEvent, verifyEventSignature } from "../src/event-signing";

// Same vector as the Python server's utils/event_signing.py.
const SECRET = "whsec_test";
const BODY = '{"id":"evt_1","type":"case.completed"}';
const EXPECTED = "sha256=e7baebb704d3d0c466b659be0eb65f4b6b6124d94cb19e21b1120207919ad529";

describe("decision-record webhook signatures", () => {
	it("matches the Python server's signature", async () => {
		expect(await signEvent(SECRET, BODY)).toBe(EXPECTED);
	});

	it("verifies with or without the prefix and rejects tampering", async () => {
		const ok = (signature: string | null, body = BODY, secret = SECRET) =>
			verifyEventSignature({ secret, body, signature });
		expect(await ok(EXPECTED)).toBe(true);
		expect(await ok(EXPECTED.replace("sha256=", ""))).toBe(true);
		expect(await ok(EXPECTED, `${BODY} `)).toBe(false);
		expect(await ok(EXPECTED, BODY, "whsec_other")).toBe(false);
		expect(await ok(null)).toBe(false);
	});
});
