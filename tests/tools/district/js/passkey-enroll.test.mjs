/** Tests for the passkey enrollment page on its canonical path. */
import assert from "node:assert/strict";
import test from "node:test";
import {
	attach,
	attachData,
	document,
	installBrowser
} from "./pages-harness.mjs";
test("the passkey enrollment page wires the skip link and button", async () => {
	document.body.replaceChildren();
	installBrowser();
	attach("button", "enroll");
	attach("div", "status");
	const skip = /** @type {HTMLAnchorElement} */ (attach("a", "skip"));
	attachData("passkey-registration", {
		request_id: "request-pages",
		options: {
			challenge: "YQ",
			rp: {
				name: "District"
			},
			user: {
				id: "AQ",
				name: "u",
				displayName: "u"
			},
			pubKeyCredParams: [],
			excludeCredentials: []
		}
	});
	attachData("passkey-destination", "/district/session/v1/s-pages");
	const module = await import("../../../../tools/district/web/js/pages/passkey-enroll.js");
	assert.equal(typeof module, "object");
	assert.equal(skip.getAttribute("href"), "/district/session/v1/s-pages");
});
