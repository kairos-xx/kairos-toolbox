/**
 * The typefaces District ships, registered from script so that no stylesheet
 * has to carry `@font-face` descriptors. Those descriptors cannot read the
 * design-token graph (`var()` is invalid inside `@font-face`), so the faces
 * live here and the stylesheets only name families through tokens.
 */
/**
 * @typedef {{family:string,file:string}} Face
 * @typedef {(family:string,source:string,descriptors:FontFaceDescriptors) => FontFace} FaceFactory
 */
/** Register the bundled, locally served typefaces. */
class Fonts {
	/** URL prefix under which the server publishes the font files. */
	static root = "/assets/fonts/";
	/** Typefaces to register, one variable-weight file each. */
	static faces = [{
		family: "Manrope",
		file: "manrope-latin.woff2"
	}, {
		family: "JetBrains Mono",
		file: "jetbrains-mono-latin.woff2"
	}];
	/**
	 * Shared face descriptors: upright, the full variable weight range, swap while loading.
	 * @type {FontFaceDescriptors}
	 */
	static descriptors = {
		style: "normal",
		weight: "400 700",
		display: "swap"
	};
	/**
	 * Load every bundled face and add it to a font set.
	 * @param {FontFaceSet} set Font set that receives the loaded faces.
	 * @param {FaceFactory} create Build a face from a family, a source and descriptors.
	 * @returns {Promise<void>} Settles once every face is registered.
	 * @throws {Error} When a font file cannot be fetched or decoded.
	 */
	static register = async (set, create) => {
		await Promise.all(Fonts.faces.map(async face => {
			const loaded = await create(face.family, `url("${Fonts.root}${face.file}")`, Fonts.descriptors).load();
			set.add(loaded);
		}));
	};
	/**
	 * Register the faces on the live page when the browser supports it.
	 * A failure is reported and the stylesheet's system fallbacks take over.
	 * @returns {void}
	 */
	static install = () => {
		if (typeof FontFace === "undefined" || document.fonts === undefined) return;
		Fonts.register(document.fonts, (family, source, descriptors) => new FontFace(family, source, descriptors)).catch(error => console.warn("District fonts unavailable; using system fonts.", error));
	};
}
export {
	Fonts
};
