/** Align selected Activity series on a shared baseline. */
class OverlayChart {
	/** @param {readonly {t:number,min:number,max:number}[]} points @returns {string} */
	static path = points => {
		if (points.length === 0) return "";
		const maximum = Math.max(1, ...points.map(point => point.max));
		return points.map((point, index) => `${index === 0 ? "M" : "L"}${index},${100 - point.max / maximum * 100}`).join(" ");
	};
}
export {OverlayChart};
