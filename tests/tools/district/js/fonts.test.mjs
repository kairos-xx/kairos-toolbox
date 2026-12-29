/** Tests for the bundled-typeface registration. */
import assert from "node:assert/strict";
import test from "node:test";
import {
	Fonts
} from "../../../../tools/district/web/js/fonts.js";
/**
 * Build a fake face that resolves to itself.
 * @param {string} family Family name.
 * @param {string} source Source URL expression.
 * @param {FontFaceDescriptors} descriptors Face descriptors.
 * @returns {FontFace} The fake face.
 */
const face = (family, source, descriptors) => /** @type {FontFace} */ ( /** @type {unknown} */ ({
	family,
	source,
	descriptors,
	load: async function() {
		return this;
	}
}));
test("Fonts registers every bundled face from the local font root", async () => {
	/** @type {unknown[]} */
	const added = [];
	await Fonts.register( /** @type {FontFaceSet} */ ( /** @type {unknown} */ ({
		add: /** @param {unknown} item Added face. */ item => added.push(item)
	})), face);
	assert.deepEqual(added.map(item => /** @type {{family:string}} */ (item).family), ["Manrope", "JetBrains Mono"]);
	assert.equal( /** @type {{source:string}} */ (added[0]).source, 'url("/assets/fonts/manrope-latin.woff2")');
	assert.deepEqual( /** @type {{descriptors:object}} */ (added[1]).descriptors, {
		style: "normal",
		weight: "400 700",
		display: "swap"
	});
});
test("Fonts rejects when a face cannot load", async () => {
	/**
	 * Build a face whose load always fails.
	 * @returns {FontFace} The failing face.
	 */
	const broken = () => /** @type {FontFace} */ ( /** @type {unknown} */ ({
		load: async () => {
			throw new Error("missing");
		}
	}));
	await assert.rejects(Fonts.register( /** @type {FontFaceSet} */ ( /** @type {unknown} */ ({
		add: () => {}
	})), broken), /missing/u);
});
test("Fonts.install is a no-op without FontFace support", () => {
	assert.equal(Fonts.install(), undefined);
});
