/** Build decorative SVG icons from the monitor's local outline sprite. */
class MonitorIcons {
	/**
	 * Reuse locally bundled provider marks alongside their visible agent names.
	 * @param {Document} doc Owning document.
	 * @param {string} name Agent identifier.
	 * @returns {SVGSVGElement} Decorative provider icon.
	 */
	static agent = (doc, name) => {
		if (!["codex", "claude-code", "cursor", "devin"].includes(name)) return MonitorIcons.create(doc, "server");
		const icon = MonitorIcons.create(doc, `agent-${name}`);
		icon.setAttribute("viewBox", name === "devin" ? "0 0 40 45" : "0 0 24 24");
		icon.classList.add("monitor-agent-icon");
		icon.setAttribute("data-agent", name);
		return icon;
	};
	/** XML namespace used by SVG elements. @type {"http://www.w3.org/2000/svg"} */
	static namespace = "http://www.w3.org/2000/svg";
	/**
	 * Create a decorative icon without parsing markup or loading dependencies.
	 * @param {Document} doc Document that owns the icon.
	 * @param {string} name Adapter-owned symbol identifier.
	 * @param {string} source Host path to the local SVG sprite.
	 * @returns {SVGSVGElement} Icon whose appearance is owned by scoped CSS.
	 */
	static create = (doc, name, source = "/monitor-assets/resources/icons.svg") => {
		const icon = doc.createElementNS(MonitorIcons.namespace, "svg");
		icon.setAttribute("class", "monitor-icon");
		icon.setAttribute("aria-hidden", "true");
		icon.setAttribute("focusable", "false");
		icon.setAttribute("viewBox", "0 0 16 16");
		const artwork = doc.createElementNS(MonitorIcons.namespace, "use");
		artwork.setAttribute("href", `${source}#${name}`);
		icon.append(artwork);
		return icon;
	};
}
export {MonitorIcons};
