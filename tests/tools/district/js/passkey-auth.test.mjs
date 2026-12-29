/** Tests for the passkey authentication page on its canonical path. */
import assert from "node:assert/strict";
import test from "node:test";
import {
	attach,
	attachData,
	document,
	installBrowser,
	installGlobal
} from "./pages-harness.mjs";
test("the passkey authentication page binds the approval and button", async () => {
	document.body.replaceChildren();
	installBrowser();
	attach("button", "authenticate");
	attach("div", "status");
	const approval = /** @type {HTMLAnchorElement} */ (attach("a", "approval"));
	attachData("passkey-options", {
		challenge: "YQ",
		allowCredentials: []
	});
	attachData("passkey-request", "request-pages");
	attachData("passkey-session", "s-pages");
	installGlobal("navigator", {
		credentials: {}
	});
	const module = await import("../../../../tools/district/web/js/pages/passkey-auth.js");
	assert.equal(typeof module, "object");
	assert.equal(approval.getAttribute("href"), "/district/session/v1/s-pages?code=true");
});
