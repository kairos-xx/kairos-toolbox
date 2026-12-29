/** Verify local font registration and graceful failures in the shared monitor. */
import assert from "node:assert/strict";
import test from "node:test";
import {MonitorFonts} from "../../../../frontend/monitor/web/js/fonts.js";
/** Minimal browser face with deterministic local loading. */
class LocalFace {
	/** @param {string} family Typeface name. @param {string} source Local source. */
	constructor(family, source) {
		this.family = family;
		this.source = source;
	}
	/**
	 * Resolve a successfully loaded local face.
	 * @returns {Promise<FontFace>} Loaded face.
	 */
	load() {
		return Promise.resolve(/** @type {FontFace} */ (/** @type {unknown} */ (this)));
	}
}
/** A failed font request keeps the system fallback available. */
class MissingFace extends LocalFace {
	/**
	 * Reject a missing local font without a network dependency.
	 * @override
	 * @returns {Promise<FontFace>} Rejected local font request.
	 */
	load() {
		return Promise.reject(new Error(`Unavailable ${this.family}`));
	}
}
test("font loading uses the host's local asset root and reports failed faces", async context => {
	const previousFont = Object.getOwnPropertyDescriptor(globalThis, "FontFace");
	const previousDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
	/** @type {FontFace[]} */
	const loaded = [];
	const warning = context.mock.method(console, "warn", () => {});
	try {
		Object.defineProperty(globalThis, "FontFace", {configurable: true, value: LocalFace});
		Object.defineProperty(globalThis, "document", {configurable: true, value: {fonts: {add: /** @param {FontFace} face Loaded face. */ face => loaded.push(face)}}});
		MonitorFonts.install("/custom-monitor/fonts/");
		await new Promise(resolve => { setImmediate(resolve); });
		assert.deepEqual(loaded.map(face => face.family), ["Manrope", "JetBrains Mono"]);
		assert.equal(/** @type {LocalFace} */ (/** @type {unknown} */ (loaded[0])).source, 'url("/custom-monitor/fonts/manrope-latin.woff2")');
		Object.defineProperty(globalThis, "FontFace", {configurable: true, value: MissingFace});
		MonitorFonts.install();
		await new Promise(resolve => { setImmediate(resolve); });
		assert.equal(warning.mock.callCount(), 2);
		assert.equal(loaded.length, 2);
		Reflect.deleteProperty(globalThis, "FontFace");
		assert.equal(MonitorFonts.install(), undefined);
	} finally {
		if (previousFont) Object.defineProperty(globalThis, "FontFace", previousFont);
		else Reflect.deleteProperty(globalThis, "FontFace");
		if (previousDocument) Object.defineProperty(globalThis, "document", previousDocument);
		else Reflect.deleteProperty(globalThis, "document");
	}
});
