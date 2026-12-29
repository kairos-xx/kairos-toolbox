/** Convert normalized sensor values to the shared eight-level heat scale. */
class HeatScale {
	/** @param {number|null} value @param {number} maximum @returns {number} */
	static level = (value, maximum) => value === null || maximum <= 0 ? 0 : Math.max(0, Math.min(7, Math.floor(value / maximum * 8)));
	/** @param {HTMLElement} element @param {number|null} value @param {number} maximum */
	static apply = (element, value, maximum) => {
		element.setAttribute("data-level", String(HeatScale.level(value, maximum)));
	};
}
export {HeatScale};
