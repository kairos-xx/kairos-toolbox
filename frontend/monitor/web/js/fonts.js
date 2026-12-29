/** Register the shared monitor's bundled typefaces. */
class MonitorFonts {
	/** Bundled typefaces relative to this module, independent of host routes. */
	static faces = [{family: "Manrope", file: "manrope-latin.woff2"}, {family: "JetBrains Mono", file: "jetbrains-mono-latin.woff2"}];
	/**
	 * Load local faces, retaining system fallbacks on failure.
	 * @param {string} root Host-provided path to the bundled font directory.
	 * @returns {void} Starts bounded browser font requests.
	 */
	static install = (root = "fonts/") => {
		if (typeof FontFace === "undefined" || typeof document === "undefined" || !document.fonts) return;
		for (const spec of MonitorFonts.faces) {
			const url = `${root}${spec.file}`;
			const face = new FontFace(spec.family, `url("${url}")`, {weight: "400 700", display: "swap"});
			face.load().then(loaded => document.fonts.add(loaded)).catch(error => console.warn("Monitor font unavailable", error));
		}
	};
}
export {MonitorFonts};
