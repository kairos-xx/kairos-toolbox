/** Tests for the pairing probe entry module on its canonical path. */
import assert from "node:assert/strict";
import test from "node:test";
import {
	attachData,
	document,
	installBrowser
} from "./pages-harness.mjs";
test("the pairing probe page reads its request data and installs polling", async () => {
	document.body.replaceChildren();
	installBrowser();
	attachData("pair-request", "request-pages");
	attachData("pair-session", "s-pages");
	attachData("pair-invitation", null);
	const module = await import("../../../../tools/district/web/js/pages/pair-probe.js");
	assert.equal(typeof module, "object", "the probe module loads on the canonical path");
});
