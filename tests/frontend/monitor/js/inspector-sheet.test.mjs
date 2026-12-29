/** Verify responsive native-dialog ownership without a manual focus trap. */
import assert from "node:assert/strict";
import test from "node:test";
import {InspectorSheet} from "../../../../frontend/monitor/web/js/inspector-sheet.js";
import {FakeDocument, FakeElement} from "../../../tools/district/js/sandbox-dom.mjs";
/** Deterministic native-dialog surface; browser tests verify actual focus. */
class DialogDouble extends FakeElement {
	constructor() {
		super("dialog");
		this.open = false;
		this.returnValue = "";
	}
	/** Open the native modal surface. @returns {void} */
	showModal() { this.open = true; }
	/** Close and dispatch the native lifecycle event. @returns {void} */
	close() { this.open = false; this.dispatchEvent(new Event("close")); }
}
/** Mutable responsive query that emits native-style change notifications. */
class ViewportDouble extends EventTarget {
	constructor() { super(); this.matches = true; }
}
test("inspector moves into the modal, returns on close and exits modal on widening", () => {
	const previous = Object.getOwnPropertyDescriptor(globalThis, "HTMLDialogElement");
	try {
		Object.defineProperty(globalThis, "HTMLDialogElement", {configurable: true, value: DialogDouble});
		const raw = new FakeDocument();
		const media = new ViewportDouble();
		Object.defineProperty(raw, "defaultView", {value: {matchMedia: () => media}});
		const dialog = new DialogDouble(); dialog.id = "detail";
		const content = raw.createElement("div"); content.id = "content";
		const slot = raw.createElement("div"); slot.id = "slot";
		const host = raw.createElement("aside"); host.id = "host";
		slot.append(host); dialog.append(content); raw.body.append(slot, dialog);
		const sheet = new InspectorSheet(/** @type {Document} */ (/** @type {unknown} */ (raw)), {dialog: "detail", content: "content", slot: "slot", host: "host"});
		sheet.show();
		assert.equal(dialog.open, true);
		assert.equal(host.parentNode, content);
		sheet.show();
		dialog.returnValue = "close";
		dialog.close();
		assert.equal(host.parentNode, slot);
		assert.equal(dialog.returnValue, "");
		sheet.show(); media.matches = false; media.dispatchEvent(new Event("change"));
		assert.equal(dialog.open, false);
		assert.equal(host.parentNode, slot);
		sheet.show();
		assert.equal(dialog.open, false);
	} finally {
		if (previous) Object.defineProperty(globalThis, "HTMLDialogElement", previous);
		else Reflect.deleteProperty(globalThis, "HTMLDialogElement");
	}
});
test("a document without a sheet leaves the inline inspector alone", () => {
	const sheet = new InspectorSheet(/** @type {Document} */ (/** @type {unknown} */ (new FakeDocument())), {dialog: "missing", content: "missing", slot: "missing", host: "missing"});
	assert.equal(sheet.show(), undefined);
});
