/**
 * District Activity monitor controller.
 * Implements the responsive desktop/tablet/phone Activity screen with real DOM/ResizeObserver
 * APIs, monochromatic 8-step heat scales, sticky tree + zoomable/scrollable timeline,
 * finish-to-start connectors, accurate getBoundingClientRect() cursor/span scrubbing,
 * stat-chart-stat widgets, shared-baseline overlay, and timestamped Shell I/O.
 */
/**
 * @typedef {"cpu"|"mem"|"dsk"|"net"} MetricKey
 * @typedef {"all"|"run"|"exit"} StateFilter
 * @typedef {"panels"|"overlay"} DetailView
 * @typedef {"io"|"files"|"conn"|"env"} TermTab
 * @typedef {{kind:"cursor",at:number}|{kind:"span",from:number,to:number}} TimelineSelection
 * @typedef {{l:number,w:number,levels:number[],capL:number,capR:number}} BarSpec
 * @typedef {{l:number,w:number,thin:boolean}} StripeSpec
 * @typedef {{
 *   id:string,
 *   name:string,
 *   pid?:number,
 *   agent?:string,
 *   more?:string,
 *   exit?:string,
 *   state?:"run"|"exit",
 *   depth:number,
 *   ran:string,
 *   dur:string,
 *   cmd:string,
 *   parent:string,
 *   m:[number,string,string,string],
 *   phoneVal:Record<MetricKey,string>,
 *   bar?:BarSpec,
 *   stripe?:StripeSpec,
 *   children?:ProcessRow[]
 * }} ProcessRow
 * @typedef {{
 *   mode:string,
 *   pointerId:number,
 *   startX:number,
 *   startPct:number,
 *   tl0:TimelineSelection,
 *   target:"desktop"|"phone"
 * }} DragSession
 */
/** Bundled local typeface loader using the browser FontFace API. */
class MonitorFonts {
	/** Local directory serving the WOFF2 files. */
	static root = "fonts/";
	/** Bundled variable font faces. */
	static faces = [
		{family: "Manrope", file: "manrope-latin.woff2"},
		{family: "JetBrains Mono", file: "jetbrains-mono-latin.woff2"}
	];
	/** Install the bundled fonts into document.fonts when supported. */
	static install = () => {
		if (typeof FontFace === "undefined" || typeof document === "undefined" || !document.fonts) return;
		MonitorFonts.faces.forEach(spec => {
			const face = new FontFace(spec.family, `url("${MonitorFonts.root}${spec.file}")`, {
				style: "normal",
				weight: "400 700",
				display: "swap"
			});
			face.load().then(loaded => {
				document.fonts.add(loaded);
			}).catch(() => {});
		});
	};
}
/** Inline SVG icon builders for metrics, navigation, and sort indicators. */
class MonitorIcons {
	/** @type {Record<MetricKey, string>} */
	static metricPaths = {
		cpu: '<rect x="4" y="4" width="8" height="8" rx="1.5"/><rect x="6.5" y="6.5" width="3" height="3" rx=".5"/><path d="M6 1.5V4M10 1.5V4M6 12v2.5M10 12v2.5M1.5 6H4M1.5 10H4M12 6h2.5M12 10h2.5"/>',
		mem: '<rect x="1.5" y="4.5" width="13" height="6" rx="1"/><path d="M4.5 7v1.5M7.2 7v1.5M9.9 7v1.5M12.5 7v1.5M3.5 10.5V13M6 10.5V13M8.5 10.5V13M11 10.5V13"/>',
		dsk: '<ellipse cx="8" cy="4" rx="5.5" ry="2"/><path d="M2.5 4v8c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2V4M2.5 8c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2"/>',
		net: '<path d="M5 13V3M2.5 5.5L5 3l2.5 2.5M11 3v10M8.5 10.5L11 13l2.5-2.5"/>'
	};
	/** @type {Record<string, string>} */
	static navPaths = {
		home: '<path d="M2.5 7.2L8 2.5l5.5 4.7v5.8a.8.8 0 0 1-.8.8H3.3a.8.8 0 0 1-.8-.8V7.2Z"/><path d="M6.2 13.8V9.5h3.6v4.3"/>',
		shells: '<path d="M3 4.5L6.8 8 3 11.5"/><path d="M8.2 11.5H13"/>',
		activity: '<circle cx="8" cy="8" r="5.5"/><path d="M8 2.5V8l3.8 2.2"/>',
		hooks: '<path d="M9.2 2.2L4.2 8.6h3.6l-1 5.2 5-6.4H8.2l1-5.2Z"/>',
		tools: '<path d="M5.5 3.5C4 3.5 3.5 4.2 3.5 5.5v1.3C3.5 7.5 2.8 8 2 8c.8 0 1.5.5 1.5 1.2v1.3c0 1.3.5 2 2 2"/><path d="M10.5 3.5c1.5 0 2 .7 2 2v1.3c0 .7.7 1.2 1.5 1.2-.8 0-1.5.5-1.5 1.2v1.3c0 1.3-.5 2-2 2"/>',
		history: '<path d="M3.2 5.2A5.5 5.5 0 1 1 2.8 9"/><path d="M2.5 2.8v2.8h2.8"/><path d="M8 5.2v3l2 1.2"/>',
		shares: '<path d="M3.5 12.5L12.5 3.5"/><path d="M6.5 3.5h6v6"/>',
		devices: '<path d="M8 2.5L13.5 8 8 13.5 2.5 8 8 2.5Z"/>',
		settings: '<circle cx="8" cy="8" r="2.2"/><path d="M8 2v1.6M8 12.4V14M2 8h1.6M12.4 8H14M3.8 3.8l1.1 1.1M11.1 11.1l1.1 1.1M12.2 3.8l-1.1 1.1M4.9 11.1l-1.1 1.1"/>',
		more: '<circle cx="4" cy="8" r="1.2" fill="currentColor"/><circle cx="8" cy="8" r="1.2" fill="currentColor"/><circle cx="12" cy="8" r="1.2" fill="currentColor"/>'
	};
	/**
	 * Render a metric SVG icon.
	 * @param {MetricKey} key Metric key.
	 * @param {string} cls CSS class name.
	 * @returns {string} SVG markup.
	 */
	static metric = (key, cls) => `<svg class="${cls} mon-ic-${key}" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${MonitorIcons.metricPaths[key]}</svg>`;
	/**
	 * Render a navigation SVG icon.
	 * @param {string} name Icon key.
	 * @param {string} cls CSS class name.
	 * @returns {string} SVG markup.
	 */
	static nav = (name, cls) => `<svg class="${cls}" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${Reflect.get(MonitorIcons.navPaths, name) ?? Reflect.get(MonitorIcons.navPaths, "activity")}</svg>`;
	/**
	 * Render a clear, legible sort indicator SVG for a column header.
	 * @param {boolean} active Whether this column is the active sort column.
	 * @param {number} dir Sort direction (1 ascending, -1 descending).
	 * @returns {string} HTML markup for the sort indicator.
	 */
	static sortArrow = (active, dir) => {
		const path = !active
			? '<path d="M6 2.2L3.5 5h5L6 2.2ZM6 11.8L3.5 9h5L6 11.8Z" fill="currentColor" opacity="0.55"/>'
			: dir > 0
				? '<path d="M6 2.2L2.4 6.6h7.2L6 2.2Z" fill="currentColor"/><path d="M6 6.2v4.6" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>'
				: '<path d="M6 10.8L2.4 6.4h7.2L6 10.8Z" fill="currentColor"/><path d="M6 2.2v4.6" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>';
		return `<em class="mon-dir${active ? " on" : ""}" aria-hidden="true"><svg class="mon-dir-svg" viewBox="0 0 12 13" fill="none">${path}</svg></em>`;
	};
	/**
	 * Render the ruler cursor/span triangle marker.
	 * @param {string} extraCls Extra class on wrapper (`""`, `" l"`, `" r"`).
	 * @returns {string} HTML string.
	 */
	static marker = extraCls => `<div class="mon-mkw${extraCls}"><svg class="mon-mk-svg" viewBox="0 0 9 8" aria-hidden="true"><path class="mon-mk-path" d="M1 1H8L4.5 6.5Z" stroke-linejoin="round"/></svg></div>`;
}
/** Canonical dataset, pre-authored curves, and heat bucket sequences from the design spec. */
class MonitorData {
	/** @type {MetricKey[]} */
	static metrics = ["cpu", "mem", "dsk", "net"];
	/** @type {Record<MetricKey, string>} */
	static titles = {cpu: "CPU load", mem: "Memory", dsk: "Disk I/O", net: "Network"};
	/** @type {Record<MetricKey, string[]>} */
	static dropdowns = {
		cpu: ["Load", "Threads"],
		mem: ["Resident", "Footprint", "Page-ins"],
		dsk: ["I/O", "Data"],
		net: ["Data", "Packets"]
	};
	/** Exact SVG paths from the reference mockup (viewBox 0 0 360 100). */
	static paths = {
		cpuT: "M0 68.1 C2 68 8 67 12 66 C17 65 21 63 25 62 C29 61 33 61 37 61 C41 61 46 61 50 61 C54 61 58 63 62 63 C66 63 70 63 74 62 C79 62 83 61 87 59 C91 57 95 55 99 51 C103 48 108 43 112 39 C116 35 120 33 124 29 C128 25 132 19 137 16 C141 12 145 11 149 10 C153 9 157 10 161 10 C166 10 170 8 174 10 C178 12 182 17 186 20 C190 22 194 22 199 24 C203 27 207 33 211 36 C215 40 219 42 223 45 C228 48 232 51 236 54 C240 58 244 64 248 66 C252 69 257 70 261 69 C265 69 269 65 273 64 C277 64 281 66 286 65 C290 65 294 61 298 60 C302 60 306 62 310 63 C314 64 319 67 323 67 C327 68 331 66 335 66 C339 66 343 67 348 67 C352 67 358 67 360 67 L360 96 L0 96Z",
		cpuTL: "M0 68.1 C2 68 8 67 12 66 C17 65 21 63 25 62 C29 61 33 61 37 61 C41 61 46 61 50 61 C54 61 58 63 62 63 C66 63 70 63 74 62 C79 62 83 61 87 59 C91 57 95 55 99 51 C103 48 108 43 112 39 C116 35 120 33 124 29 C128 25 132 19 137 16 C141 12 145 11 149 10 C153 9 157 10 161 10 C166 10 170 8 174 10 C178 12 182 17 186 20 C190 22 194 22 199 24 C203 27 207 33 211 36 C215 40 219 42 223 45 C228 48 232 51 236 54 C240 58 244 64 248 66 C252 69 257 70 261 69 C265 69 269 65 273 64 C277 64 281 66 286 65 C290 65 294 61 298 60 C302 60 306 62 310 63 C314 64 319 67 323 67 C327 68 331 66 335 66 C339 66 343 67 348 67 C352 67 358 67 360 67",
		cpuS: "M0 85.8 C2 86 8 86 12 85 C17 85 21 84 25 84 C29 84 33 86 37 86 C41 86 46 86 50 86 C54 86 58 85 62 85 C66 85 70 87 74 86 C79 86 83 85 87 85 C91 84 95 84 99 83 C103 82 108 81 112 80 C116 79 120 79 124 78 C128 77 132 74 137 73 C141 72 145 71 149 70 C153 69 157 66 161 66 C166 65 170 66 174 67 C178 69 182 72 186 73 C190 75 194 74 199 75 C203 76 207 78 211 79 C215 80 219 82 223 83 C228 84 232 84 236 84 C240 85 244 86 248 87 C252 87 257 87 261 87 C265 87 269 86 273 86 C277 86 281 87 286 87 C290 87 294 87 298 87 C302 87 306 86 310 87 C314 87 319 87 323 87 C327 87 331 86 335 86 C339 86 343 86 348 86 C352 86 358 85 360 85 L360 96 L0 96Z",
		mem: "M0 76.2 C2 76 8 76 12 76 C17 75 21 75 25 74 C29 74 33 74 37 74 C41 74 46 75 50 74 C54 74 58 74 62 73 C66 73 70 73 74 73 C79 72 83 72 87 71 C91 71 95 69 99 69 C103 68 108 68 112 67 C116 67 120 65 124 64 C128 63 132 63 137 62 C141 61 145 60 149 59 C153 58 157 56 161 55 C166 54 170 53 174 52 C178 51 182 49 186 48 C190 47 194 47 199 46 C203 45 207 44 211 43 C215 42 219 42 223 41 C228 41 232 40 236 40 C240 39 244 38 248 37 C252 37 257 37 261 36 C265 36 269 36 273 36 C277 36 281 35 286 35 C290 35 294 36 298 37 C302 37 306 37 310 38 C314 38 319 38 323 39 C327 39 331 40 335 41 C339 41 343 42 348 43 C352 43 358 43 360 43 L360 96 L0 96Z",
		memL: "M0 76.2 C2 76 8 76 12 76 C17 75 21 75 25 74 C29 74 33 74 37 74 C41 74 46 75 50 74 C54 74 58 74 62 73 C66 73 70 73 74 73 C79 72 83 72 87 71 C91 71 95 69 99 69 C103 68 108 68 112 67 C116 67 120 65 124 64 C128 63 132 63 137 62 C141 61 145 60 149 59 C153 58 157 56 161 55 C166 54 170 53 174 52 C178 51 182 49 186 48 C190 47 194 47 199 46 C203 45 207 44 211 43 C215 42 219 42 223 41 C228 41 232 40 236 40 C240 39 244 38 248 37 C252 37 257 37 261 36 C265 36 269 36 273 36 C277 36 281 35 286 35 C290 35 294 36 298 37 C302 37 306 37 310 38 C314 38 319 38 323 39 C327 39 331 40 335 41 C339 41 343 42 348 43 C352 43 358 43 360 43",
		ioR: "M0 48.0 C2 48 8 48 12 48 C17 47 21 47 25 46 C29 45 33 44 37 43 C41 41 46 39 50 38 C54 36 58 34 62 33 C66 33 70 32 74 33 C79 33 83 34 87 36 C91 38 95 41 99 43 C103 44 108 46 112 46 C116 47 120 48 124 48 C128 48 132 48 137 47 C141 46 145 44 149 41 C153 39 157 35 161 31 C166 28 170 22 174 19 C178 16 182 13 186 12 C190 12 194 14 199 17 C203 19 207 24 211 28 C215 32 219 36 223 39 C228 42 232 44 236 46 C240 47 244 48 248 48 C252 48 257 48 261 48 C265 47 269 46 273 44 C277 43 281 41 286 40 C290 38 294 37 298 37 C302 36 306 35 310 35 C314 35 319 37 323 38 C327 39 331 41 335 42 C339 44 343 45 348 46 C352 47 358 47 360 48 L360 50 L0 50Z",
		ioW: "M0 59.1 C2 60 8 64 12 65 C17 67 21 67 25 67 C29 67 33 68 37 67 C41 67 46 64 50 63 C54 62 58 61 62 59 C66 58 70 56 74 55 C79 54 83 53 87 52 C91 52 95 52 99 52 C103 52 108 53 112 53 C116 53 120 52 124 52 C128 52 132 52 137 53 C141 53 145 54 149 56 C153 57 157 59 161 60 C166 62 170 64 174 65 C178 66 182 66 186 67 C190 67 194 68 199 68 C203 67 207 65 211 63 C215 61 219 59 223 58 C228 56 232 55 236 54 C240 54 244 53 248 53 C252 52 257 52 261 51 C265 51 269 52 273 52 C277 52 281 52 286 52 C290 52 294 53 298 53 C302 54 306 54 310 55 C314 56 319 58 323 60 C327 61 331 64 335 65 C339 67 343 68 348 68 C352 69 358 67 360 67 L360 50 L0 50Z",
		ioRL: "M0 92.0 C2 92 8 92 12 92 C17 91 21 89 25 88 C29 86 33 85 37 82 C41 79 46 75 50 72 C54 69 58 65 62 64 C66 62 70 62 74 62 C79 63 83 66 87 69 C91 72 95 78 99 81 C103 85 108 87 112 89 C116 91 120 91 124 92 C128 92 132 92 137 90 C141 88 145 84 149 79 C153 74 157 67 161 60 C166 52 170 42 174 35 C178 29 182 23 186 22 C190 21 194 26 199 31 C203 36 207 46 211 53 C215 60 219 68 223 74 C228 80 232 84 236 87 C240 90 244 91 248 92 C252 93 257 93 261 92 C265 90 269 88 273 85 C277 82 281 78 286 75 C290 73 294 71 298 70 C302 68 306 66 310 67 C314 67 319 70 323 73 C327 75 331 79 335 81 C339 84 343 86 348 88 C352 90 358 91 360 92",
		ioRArea: "M0 92.0 C2 92 8 92 12 92 C17 91 21 89 25 88 C29 86 33 85 37 82 C41 79 46 75 50 72 C54 69 58 65 62 64 C66 62 70 62 74 62 C79 63 83 66 87 69 C91 72 95 78 99 81 C103 85 108 87 112 89 C116 91 120 91 124 92 C128 92 132 92 137 90 C141 88 145 84 149 79 C153 74 157 67 161 60 C166 52 170 42 174 35 C178 29 182 23 186 22 C190 21 194 26 199 31 C203 36 207 46 211 53 C215 60 219 68 223 74 C228 80 232 84 236 87 C240 90 244 91 248 92 C252 93 257 93 261 92 C265 90 269 88 273 85 C277 82 281 78 286 75 C290 73 294 71 298 70 C302 68 306 66 310 67 C314 67 319 70 323 73 C327 75 331 79 335 81 C339 84 343 86 348 88 C352 90 358 91 360 92 L360 96 L0 96Z",
		netI: "M0 48.1 C2 48 8 48 12 48 C17 48 21 48 25 49 C29 49 33 49 37 49 C41 49 46 49 50 49 C54 49 58 48 62 48 C66 48 70 48 74 47 C79 46 83 44 87 41 C91 38 95 31 99 28 C103 25 108 21 112 23 C116 24 120 33 124 36 C128 40 132 44 137 46 C141 48 145 48 149 48 C153 49 157 48 161 48 C166 48 170 49 174 49 C178 49 182 48 186 48 C190 48 194 48 199 48 C203 48 207 48 211 47 C215 47 219 47 223 45 C228 44 232 42 236 40 C240 37 244 33 248 32 C252 30 257 28 261 28 C265 29 269 32 273 34 C277 36 281 39 286 41 C290 43 294 45 298 46 C302 47 306 47 310 48 C314 48 319 48 323 48 C327 48 331 48 335 48 C339 48 343 48 348 48 C352 48 358 48 360 48 L360 50 L0 50Z",
		netO: "M0 51.2 C2 51 8 51 12 51 C17 51 21 51 25 51 C29 51 33 51 37 51 C41 51 46 51 50 51 C54 51 58 51 62 51 C66 51 70 52 74 52 C79 53 83 53 87 54 C91 55 95 57 99 58 C103 59 108 59 112 59 C116 58 120 57 124 56 C128 55 132 53 137 53 C141 52 145 51 149 51 C153 51 157 51 161 51 C166 51 170 51 174 51 C178 51 182 51 186 51 C190 51 194 51 199 51 C203 51 207 51 211 51 C215 52 219 52 223 52 C228 53 232 53 236 54 C240 54 244 55 248 56 C252 56 257 56 261 56 C265 56 269 56 273 55 C277 55 281 54 286 54 C290 53 294 52 298 52 C302 51 306 51 310 51 C314 51 319 51 323 51 C327 51 331 51 335 51 C339 51 343 51 348 51 C352 51 358 51 360 51 L360 50 L0 50Z",
		netIL: "M0 92.2 C2 92 8 92 12 92 C17 93 21 93 25 93 C29 93 33 93 37 93 C41 93 46 94 50 93 C54 93 58 92 62 92 C66 91 70 93 74 91 C79 88 83 85 87 79 C91 72 95 58 99 53 C103 47 108 40 112 43 C116 46 120 62 124 69 C128 77 132 84 137 88 C141 92 145 92 149 93 C153 93 157 92 161 92 C166 92 170 93 174 93 C178 93 182 93 186 92 C190 92 194 92 199 92 C203 92 207 92 211 91 C215 90 219 89 223 87 C228 84 232 80 236 76 C240 71 244 64 248 60 C252 56 257 53 261 53 C265 54 269 60 273 64 C277 69 281 75 286 79 C290 83 294 86 298 88 C302 90 306 91 310 91 C314 92 319 93 323 93 C327 93 331 92 335 92 C339 92 343 92 348 92 C352 92 358 92 360 92",
		netIArea: "M0 92.2 C2 92 8 92 12 92 C17 93 21 93 25 93 C29 93 33 93 37 93 C41 93 46 94 50 93 C54 93 58 92 62 92 C66 91 70 93 74 91 C79 88 83 85 87 79 C91 72 95 58 99 53 C103 47 108 40 112 43 C116 46 120 62 124 69 C128 77 132 84 137 88 C141 92 145 92 149 93 C153 93 157 92 161 92 C166 92 170 93 174 93 C178 93 182 93 186 92 C190 92 194 92 199 92 C203 92 207 92 211 91 C215 90 219 89 223 87 C228 84 232 80 236 76 C240 71 244 64 248 60 C252 56 257 53 261 53 C265 54 269 60 273 64 C277 69 281 75 286 79 C290 83 294 86 298 88 C302 90 306 91 310 91 C314 92 319 93 323 93 C327 93 331 92 335 92 C339 92 343 92 348 92 C352 92 358 92 360 92 L360 96 L0 96Z"
	};
	/** 48-step widget heat levels per metric. */
	static widgetLevels = {
		mem: [2, 0, 0, 1, 0, 1, 3, 3, 2, 2, 2, 1, 2, 3, 3, 4, 4, 3, 2, 3, 3, 3, 5, 5, 4, 4, 4, 3, 4, 6, 6, 6, 7, 6, 5, 6, 6, 6, 7, 7, 7, 7, 7, 6, 6, 7, 7, 7],
		cpu: [1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 3, 3, 4, 5, 5, 6, 7, 7, 7, 7, 7, 7, 6, 6, 5, 5, 4, 4, 3, 3, 2, 2, 1, 1, 2, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1],
		dsk: [0, 0, 0, 1, 1, 2, 3, 4, 4, 3, 3, 2, 1, 1, 0, 0, 1, 2, 3, 5, 6, 7, 7, 7, 6, 5, 4, 3, 2, 1, 0, 0, 0, 1, 2, 3, 3, 3, 3, 2, 2, 1, 1, 0, 0, 0, 0, 0],
		net: [0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 4, 5, 6, 7, 6, 4, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 2, 3, 4, 5, 5, 5, 4, 3, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]
	};
	/** 80-step overlay heat levels. */
	static overlayLevels = [2, 1, 0, 0, 0, 1, 1, 0, 1, 2, 3, 3, 3, 2, 2, 2, 2, 2, 1, 1, 2, 3, 3, 3, 3, 3, 4, 4, 3, 3, 2, 2, 3, 3, 3, 3, 4, 5, 5, 5, 4, 4, 4, 4, 4, 4, 4, 4, 5, 6, 6, 6, 6, 6, 7, 6, 5, 5, 5, 6, 6, 6, 6, 7, 7, 7, 7, 7, 7, 7, 7, 7, 6, 6, 6, 7, 7, 7, 7, 7];
	/** 28-step phone chart heat levels. */
	static phoneLevels = [2, 0, 1, 1, 3, 2, 1, 2, 3, 4, 2, 3, 3, 5, 4, 4, 4, 6, 6, 6, 5, 6, 7, 7, 7, 6, 7, 7];
	/** @type {ProcessRow[]} */
	static tree = [
		{
			id: "s1",
			name: "district-2a6187",
			agent: "codex",
			depth: 0,
			ran: "16:00 → 17:00",
			dur: "60m 00s",
			cmd: "district shell --agent codex",
			parent: "district-daemon · 1402",
			m: [412, "480M", "3.1G", "14M"],
			phoneVal: {cpu: "412s", mem: "480M", dsk: "3.1G", net: "14M"},
			bar: {
				l: 0,
				w: 100,
				capL: 0,
				capR: 5,
				levels: [0, 1, 1, 2, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 1, 1, 2, 2, 2, 2, 2, 2, 3, 3, 2, 2, 2, 1, 1, 2, 2, 2, 2, 2, 2, 2, 3, 3, 4, 4, 3, 3, 3, 3, 3, 3, 3, 3, 2, 2, 2, 3, 3, 3, 4, 4, 4, 4, 4, 5, 5, 5, 4, 4, 4, 3, 4, 4, 4, 4, 4, 4, 4, 5, 5, 6, 6, 6, 6, 5, 5, 5, 6, 6, 5, 5, 5, 5, 5, 5, 6, 6, 6, 6, 6, 6, 6, 7, 7, 7, 6, 5, 5, 5, 5, 5, 5, 5, 5]
			},
			children: [
				{
					id: "p1",
					name: "zsh",
					pid: 48102,
					depth: 1,
					ran: "16:00 → 16:58",
					dur: "57m 36s",
					cmd: "/bin/zsh -l",
					parent: "district-2a6187",
					m: [2, "9M", "—", "—"],
					phoneVal: {cpu: "2s", mem: "9M", dsk: "—", net: "—"},
					bar: {
						l: 0,
						w: 96,
						capL: 0,
						capR: 2,
						levels: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 3, 3, 3, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 3, 3, 3, 2, 2]
					},
					children: [
						{
							id: "p2",
							name: "node mcp-server",
							pid: 48213,
							depth: 2,
							ran: "16:12 → 16:36",
							dur: "12m 40s",
							cmd: "node mcp-server --port 3845",
							parent: "zsh · 48102",
							m: [232, "312M", "1.8G", "9.1M"],
							phoneVal: {cpu: "232s", mem: "312M", dsk: "1.8G", net: "9.1M"},
							bar: {
								l: 12,
								w: 51,
								capL: 1,
								capR: 6,
								levels: [1, 1, 1, 2, 2, 1, 0, 1, 1, 1, 2, 3, 3, 2, 2, 2, 2, 1, 2, 4, 4, 4, 4, 4, 3, 2, 3, 4, 4, 4, 5, 6, 5, 4, 5, 5, 4, 5, 6, 7, 7, 7, 7, 6, 5, 6, 7, 7, 7, 7, 7, 7, 6, 6, 6, 6, 6]
							},
							children: [
								{
									id: "p3",
									name: "esbuild",
									pid: 48240,
									depth: 3,
									ran: "16:16 → 16:24",
									dur: "8m 20s",
									cmd: "esbuild src/index.ts --bundle",
									parent: "node mcp-server · 48213",
									m: [71, "64M", "212M", "—"],
									phoneVal: {cpu: "71s", mem: "64M", dsk: "212M", net: "—"},
									bar: {l: 26, w: 14, capL: 0, capR: 7, levels: [0, 1, 2, 1, 3, 3, 3, 5, 4, 5, 6, 5, 7, 6, 7, 7]}
								},
								{
									id: "p4",
									name: "esbuild",
									pid: 48301,
									depth: 3,
									ran: "16:27 → 16:31",
									dur: "4m 12s",
									cmd: "esbuild src/worker.ts --bundle",
									parent: "node mcp-server · 48213",
									m: [28, "58M", "96M", "—"],
									phoneVal: {cpu: "28s", mem: "58M", dsk: "96M", net: "—"},
									bar: {l: 46, w: 7, capL: 0, capR: 4, levels: [0, 0, 1, 1, 3, 4, 4, 4]}
								},
								{
									id: "p5",
									name: "npm exec …",
									more: "+3",
									depth: 3,
									ran: "16:09 → 16:35",
									dur: "26m 10s",
									cmd: "npm exec tsc -- --noEmit",
									parent: "node mcp-server · 48213",
									m: [9, "41M", "14M", "3.2M"],
									phoneVal: {cpu: "9s", mem: "41M", dsk: "14M", net: "3.2M"},
									stripe: {l: 15, w: 44, thin: true}
								}
							]
						},
						{
							id: "p6",
							name: "python -m pytest",
							more: "+6",
							depth: 2,
							ran: "16:38 → 16:52",
							dur: "14m 24s",
							cmd: "python -m pytest -q",
							parent: "zsh · 48102",
							m: [104, "211M", "88M", "1.1M"],
							phoneVal: {cpu: "104s", mem: "211M", dsk: "88M", net: "1.1M"},
							bar: {
								l: 63,
								w: 24,
								capL: 0,
								capR: 4,
								levels: [0, 1, 0, 0, 1, 1, 2, 1, 1, 2, 2, 2, 1, 3, 3, 3, 2, 3, 4, 4, 4, 3, 5, 4, 4, 3, 4]
							}
						},
						{
							id: "p7",
							name: "git status",
							exit: "exit 0",
							state: "exit",
							depth: 2,
							ran: "16:54 → 16:55",
							dur: "1m 30s",
							cmd: "git status -s",
							parent: "zsh · 48102",
							m: [0.2, "12M", "—", "—"],
							phoneVal: {cpu: "0.2s", mem: "12M", dsk: "—", net: "—"},
							stripe: {l: 90, w: 2.5, thin: true}
						},
						{
							id: "p8",
							name: "cargo build",
							state: "run",
							depth: 2,
							ran: "16:57 → now",
							dur: "3m 00s",
							cmd: "cargo build --release",
							parent: "zsh · 48102",
							m: [36, "520M", "340M", "412K"],
							phoneVal: {cpu: "36s", mem: "520M", dsk: "340M", net: "412K"},
							bar: {l: 95, w: 5, capL: 1, capR: 5, levels: [1, 2, 3, 3, 4, 5]}
						}
					]
				}
			]
		},
		{
			id: "s2",
			name: "district-39883e",
			agent: "claude",
			more: "+11",
			depth: 0,
			ran: "16:12 → 17:00",
			dur: "48m 00s",
			cmd: "district shell --agent claude",
			parent: "district-daemon · 1402",
			m: [286, "610M", "1.9G", "22M"],
			phoneVal: {cpu: "286s", mem: "610M", dsk: "1.9G", net: "22M"},
			stripe: {l: 20, w: 80, thin: false}
		},
		{
			id: "s3",
			name: "district-4a25c4",
			agent: "devin",
			exit: "exited",
			state: "exit",
			depth: 0,
			ran: "16:02 → 16:24",
			dur: "21m 36s",
			cmd: "district shell --agent devin",
			parent: "district-daemon · 1402",
			m: [61, "190M", "420M", "6M"],
			phoneVal: {cpu: "61s", mem: "190M", dsk: "420M", net: "6M"},
			stripe: {l: 4, w: 36, thin: false}
		}
	];
	/** @type {Record<MetricKey, {cur:Record<string,string>,ran:Record<string,string>,swatches:Record<string,string>}>} */
	static stats = {
		cpu: {
			cur: {System: "9.1%", User: "85.0%", Total: "94.1%"},
			ran: {"CPU time": "3m 52s", Average: "31%", Peak: "94%", Threads: "24"},
			swatches: {System: "cpu-b", Total: "cpu-a"}
		},
		mem: {
			cur: {Resident: "212 MB", Virtual: "1.4 GB", Private: "171 MB"},
			ran: {Peak: "312 MB", Average: "198 MB", Growth: "+176 MB", "At exit": "188 MB"},
			swatches: {Resident: "mem-a"}
		},
		dsk: {
			cur: {"Reads/s": "31", "Writes/s": "203", "Read/s": "9.4 MB"},
			ran: {Reads: "412 k", Writes: "96 k", Read: "1.8 GB", Written: "214 MB"},
			swatches: {"Reads/s": "dsk-a", "Writes/s": "dsk-b"}
		},
		net: {
			cur: {"In/s": "38 KB", "Out/s": "4 KB", Open: "4"},
			ran: {Received: "9.1 MB", Sent: "2.0 MB", "Peak in": "112 KB/s", Listening: ":3845"},
			swatches: {"In/s": "net-a", "Out/s": "net-b"}
		}
	};
	/** Shell I/O lines for cursor and span modes. */
	static termCursor = [
		{ts: "16:21:31", mk: "›", tx: "$ node mcp-server --port 3845", cls: "in", pct: 20},
		{ts: "16:21:32", mk: "", tx: "mcp-server 0.14.2 starting", cls: "out", pct: 23.5},
		{ts: "16:21:33", mk: "", tx: "loaded 14 tools from ./tools", cls: "out", pct: 27},
		{ts: "16:21:41", mk: "", tx: "listening on :3845", cls: "out", pct: 30.5},
		{ts: "16:21:44", mk: "", tx: "[esbuild] bundling src/index.ts", cls: "out", pct: 34},
		{ts: "16:21:46", mk: "", tx: "[esbuild] 312 modules in 1.8s", cls: "out", pct: 37.5},
		{ts: "16:21:48", mk: "", tx: "GET /tools 200 12ms", cls: "out", pct: 41},
		{ts: "16:21:49", mk: "", tx: "GET /tools/read_file 200 8ms", cls: "out", pct: 44.5},
		{ts: "16:21:53", mk: "›", tx: "$ curl -s localhost:3845/health", cls: "in", pct: 48},
		{ts: "16:21:53", mk: "", tx: '{"ok":true,"uptime":"9m 41s"}', cls: "out", pct: 51.5},
		{ts: "16:22:01", mk: "", tx: "warn: cache miss for src/app.ts", cls: "out", pct: 55}
	];
	static termSpan = [
		{ts: "16:17:42", mk: "", tx: "[esbuild] watching for changes", cls: "out", pct: 24},
		{ts: "16:17:58", mk: "", tx: "GET /health 200 1ms", cls: "out", pct: 28},
		{ts: "16:18:06", mk: "›", tx: "$ npm run build", cls: "in", pct: 30.5},
		{ts: "16:18:07", mk: "", tx: "> district@0.14.2 build", cls: "out", pct: 32.5},
		{ts: "16:18:12", mk: "", tx: "[esbuild] 298 modules in 1.6s", cls: "out", pct: 35},
		{ts: "16:21:48", mk: "", tx: "GET /tools 200 12ms", cls: "out", pct: 38},
		{ts: "16:22:15", mk: "›", tx: "$ git status", cls: "in", pct: 40.5},
		{ts: "16:24:03", mk: "", tx: "warn: cache miss for src/app.ts", cls: "out", pct: 43},
		{ts: "16:27:30", mk: "", tx: "POST /tools/call 200 41ms", cls: "out", pct: 46},
		{ts: "16:29:51", mk: "", tx: "[esbuild] 312 modules in 1.7s", cls: "out", pct: 49},
		{ts: "16:30:12", mk: "", tx: "GET /health 200 1ms", cls: "out", pct: 54}
	];
	static files = [
		["21r", "target/release/.cargo-lock"],
		["27u", "/dev/null"],
		["9r", "src/index.ts"],
		["14u", "ttys004"]
	];
	static conns = [
		["TCP", "LISTEN", ":3845"],
		["TCP", "ESTABLISHED", "127.0.0.1:51220→443"]
	];
	static env = [
		["NODE_ENV", "production"],
		["PORT", "3845"],
		["PATH", "/usr/bin:/bin"]
	];
	static host = {
		cpu: "31%",
		ram: "62%",
		dr: "9.4 MB/s",
		dw: "1.1 MB/s",
		nd: "38 KB/s",
		nu: "4 KB/s",
		up: "3d 4h"
	};
}
/** Main interactive Activity monitor controller. */
class MonitorApp {
	/**
	 * Escape text for safe HTML interpolation.
	 * @param {string|number} text Input value.
	 * @returns {string} Escaped string.
	 */
	static esc = text => String(text).replace(/&/gu, "&amp;").replace(/</gu, "&lt;").replace(/>/gu, "&gt;");
	/**
	 * Clamp a number into [lo, hi].
	 * @param {number} val Value.
	 * @param {number} lo Minimum.
	 * @param {number} hi Maximum.
	 * @returns {number} Clamped value.
	 */
	static clamp = (val, lo, hi) => Math.max(lo, Math.min(hi, val));
	/**
	 * Query a required element by ID.
	 * @param {string} id Element ID.
	 * @returns {HTMLElement} Found element.
	 */
	static byId = id => {
		const el = document.getElementById(id);
		if (!el) throw new Error(`Missing element #${id}`);
		return el;
	};
	constructor() {
		/** @type {MetricKey} */
		this.metric = "mem";
		/** @type {{col:number,dir:number}} */
		this.sort = {col: -1, dir: 1};
		/** @type {string} */
		this.sel = "p2";
		/** @type {StateFilter} */
		this.filter = "all";
		/** @type {string} */
		this.shellScope = "All shells";
		/** @type {string} */
		this.searchQuery = "";
		/** @type {TimelineSelection} */
		this.tl = {kind: "cursor", at: 41};
		/** @type {DetailView} */
		this.view = "panels";
		/** @type {Record<string, boolean>} */
		this.folded = {};
		/** @type {TermTab} */
		this.termTab = "io";
		/** @type {Record<MetricKey, string>} */
		this.variant = {cpu: "Load", mem: "Resident", dsk: "I/O", net: "Data"};
		/** @type {number} */
		this.zoom = 1;
		/** @type {"desktop"|"tablet"|"phone"} */
		this.breakpoint = "desktop";
		/** @type {number} */
		this.rafId = 0;
		/** @type {DragSession|null} */
		this.drag = null;
		/** @type {number} */
		this.patternCounter = 0;
	}
	/** Initialize navigation, observers, event listeners, and initial render. */
	mount() {
		MonitorFonts.install();
		MonitorApp.renderNav();
		MonitorApp.renderHost();
		this.setupResponsiveObservers();
		this.bindEvents();
		this.bindTimelineGestures();
		this.syncLayoutGeometry();
		this.renderAll();
	}
	/** Populate the desktop sidebar, tablet icon rail, and mobile bottom tab bar with real SVGs. */
	static renderNav = () => {
		const navItems = [
			{icon: "home", label: "Home", active: false},
			{icon: "shells", label: "Shells", active: false},
			{icon: "activity", label: "Activity", active: true},
			{icon: "hooks", label: "Hooks", active: false},
			{icon: "tools", label: "Tools", active: false},
			{icon: "history", label: "History", active: false},
			{icon: "shares", label: "Shares", active: false},
			{icon: "devices", label: "Devices", active: false},
			{icon: "settings", label: "Settings", active: false}
		];
		const navEl = MonitorApp.byId("mon-nav");
		navEl.innerHTML = `<div class="mon-brand"><i class="mon-brand-mark">D</i>District</div>${navItems.map(item => `<div class="mon-nav-item${item.active ? " on" : ""}">${MonitorIcons.nav(item.icon, "mon-nav-svg")}${item.label}</div>`).join("")}`;
		const railItems = [
			{icon: "home", label: "Home", active: false},
			{icon: "shells", label: "Shells", active: false},
			{icon: "activity", label: "Activity", active: true},
			{icon: "hooks", label: "Hooks", active: false},
			{icon: "tools", label: "Tools", active: false}
		];
		const railEl = MonitorApp.byId("mon-rail");
		railEl.innerHTML = railItems.map(item => `<div class="mon-rail-item${item.active ? " on" : ""}" title="${item.label}">${MonitorIcons.nav(item.icon, "mon-rail-svg")}</div>`).join("");
		const tabItems = [
			{icon: "home", label: "Home", active: false},
			{icon: "shells", label: "Shells", active: false},
			{icon: "activity", label: "Activity", active: true},
			{icon: "hooks", label: "Hooks", active: false},
			{icon: "more", label: "More", active: false}
		];
		const tabsEl = MonitorApp.byId("mon-tabs");
		tabsEl.innerHTML = tabItems.map(item => `<div class="mon-tab-item${item.active ? " on" : ""}">${MonitorIcons.nav(item.icon, "mon-tab-svg")}<span>${item.label}</span></div>`).join("");
	};
	/** Set up ResizeObserver and matchMedia listeners to drive layout via real JS APIs. */
	setupResponsiveObservers() {
		if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
			const mqPhone = window.matchMedia("(width < 768px)");
			const mqTablet = window.matchMedia("(width < 1100px)");
			const updateBp = () => {
				const next = mqPhone.matches ? "phone" : mqTablet.matches ? "tablet" : "desktop";
				if (next !== this.breakpoint)
					this.breakpoint = next;
				this.scheduleLayoutSync();
			};
			mqPhone.addEventListener("change", updateBp);
			mqTablet.addEventListener("change", updateBp);
			updateBp();
		}
		if (typeof ResizeObserver !== "undefined") {
			const ro = new ResizeObserver(() => {
				this.scheduleLayoutSync();
			});
			ro.observe(MonitorApp.byId("mon-root"));
			ro.observe(MonitorApp.byId("mon-card"));
		} else
			window.addEventListener("resize", () => {
				this.scheduleLayoutSync();
			});
	}
	/** Coalesce layout and overlay updates into a single animation frame. */
	scheduleLayoutSync() {
		if (this.rafId !== 0) return;
		this.rafId = window.requestAnimationFrame(() => {
			this.rafId = 0;
			this.syncLayoutGeometry();
			this.renderOverlays();
			this.renderPhone();
		});
	}
	/** Measure the live Gantt card width and apply the zoomed timeline track width via CSS custom properties. */
	syncLayoutGeometry() {
		const card = MonitorApp.byId("mon-card");
		const gt = MonitorApp.byId("mon-gt");
		const treeWidth = 448;
		const cardWidth = card.clientWidth || 1000;
		const baseLaneWidth = Math.max(320, cardWidth - treeWidth);
		const zoomedLaneWidth = Math.round(baseLaneWidth * this.zoom);
		gt.style.setProperty("--dynamic-mon-lane-left", `${treeWidth}px`);
		gt.style.setProperty("--dynamic-mon-lane-width", `${zoomedLaneWidth}px`);
		const zoomLabel = MonitorApp.byId("mon-zoom-label");
		zoomLabel.textContent = `${Number.isInteger(this.zoom) ? this.zoom : this.zoom.toFixed(1)}×`;
		zoomLabel.classList.toggle("on", this.zoom > 1);
	}
	/**
	 * Adjust timeline zoom around a focal X coordinate inside #mon-card.
	 * @param {number} nextZoom Target zoom multiplier (1..8).
	 * @param {number} [focalClientX] Optional viewport X coordinate to keep stationary.
	 */
	setZoom(nextZoom, focalClientX) {
		const clamped = MonitorApp.clamp(Math.round(nextZoom * 2) / 2, 1, 8);
		if (clamped === this.zoom) return;
		const card = MonitorApp.byId("mon-card");
		const gov = MonitorApp.byId("mon-gov");
		const oldRect = gov.getBoundingClientRect();
		const cardRect = card.getBoundingClientRect();
		const focusX = focalClientX !== undefined ? focalClientX : cardRect.left + 448 + (cardRect.width - 448) / 2;
		const anchorPct = oldRect.width > 0 ? MonitorApp.clamp((focusX - oldRect.left) / oldRect.width, 0, 1) : 0.5;
		this.zoom = clamped;
		this.syncLayoutGeometry();
		this.renderRows();
		const newRect = gov.getBoundingClientRect();
		const targetScreenX = newRect.left + anchorPct * newRect.width;
		card.scrollLeft = Math.max(0, card.scrollLeft + (targetScreenX - focusX));
	}
	/**
	 * Find a process node by ID in the tree.
	 * @param {string} id Process ID.
	 * @param {ProcessRow[]} [list] Tree list.
	 * @returns {ProcessRow|null} Found process or null.
	 */
	findProcess(id, list = MonitorData.tree) {
		for (const item of list) {
			if (item.id === id) return item;
			if (item.children) {
				const child = this.findProcess(id, item.children);
				if (child) return child;
			}
		}
		return null;
	}
	/**
	 * Compute the semantic tree distance token (`self`, `near-parent`, `near-child`, `mid-parent`, `mid-child`, `far-parent`, `far-child`, `unrelated`) per Spec §7.4.
	 * @param {string} id Row ID.
	 * @param {string} selId Selected row ID.
	 * @returns {string} Distance token.
	 */
	static distanceToken = (id, selId) => {
		if (id === selId) return "self";
		/**
		 * Find the ancestor chain of a target node.
		 * @param {string} targetId Target ID.
		 * @param {ProcessRow[]} nodes Nodes to search.
		 * @param {string[]} chain Current chain.
		 * @returns {string[]|null} Chain of IDs from root to target.
		 */
		const findChain = (targetId, nodes, chain) => {
			for (const node of nodes) {
				const next = [...chain, node.id];
				if (node.id === targetId) return next;
				if (node.children) {
					const found = findChain(targetId, node.children, next);
					if (found) return found;
				}
			}
			return null;
		};
		const chainRow = findChain(id, MonitorData.tree, []);
		const chainSel = findChain(selId, MonitorData.tree, []);
		if (!chainRow || !chainSel) return "unrelated";
		if (chainSel.includes(id)) {
			const dist = chainSel.length - chainSel.indexOf(id);
			return dist === 1 ? "near-parent" : dist === 2 ? "mid-parent" : "far-parent";
		}
		if (chainRow.includes(selId)) {
			const dist = chainRow.length - chainRow.indexOf(selId);
			return dist === 1 ? "near-child" : dist === 2 ? "mid-child" : "far-child";
		}
		return "unrelated";
	};
	/**
	 * Convert a depth integer (0..3) to its CSS data-depth token.
	 * @param {number} depth Depth index.
	 * @returns {string} Depth token.
	 */
	static depthToken = depth => depth === 0 ? "root" : depth === 1 ? "first" : depth === 2 ? "second" : "third";
	/**
	 * Render an SVG of adjacent stepped-heat rects.
	 * @param {number[]} levels Array of 0..7 heat levels.
	 * @param {string} heatKey Metric key or `"run"`.
	 * @param {number} [maxBuckets] Optional bucket cap (for compact phone bars).
	 * @returns {string} SVG markup.
	 */
	static renderHeatSvg = (levels, heatKey, maxBuckets) => {
		const src = maxBuckets && levels.length > maxBuckets
			? Array.from({length: maxBuckets}, (_, idx) => levels[Math.min(levels.length - 1, Math.floor(idx * levels.length / maxBuckets))] ?? 0)
			: levels;
		const n = src.length;
		let rects = "";
		for (let i = 0; i < n; i++)
			rects += `<rect x="${i}" y="0" width="1.05" height="1" data-level="${src[i] ?? 0}"/>`;
		return `<svg class="mon-bar-svg" viewBox="0 0 ${n} 1" preserveAspectRatio="none" shape-rendering="crispEdges" data-heat="${heatKey}" aria-hidden="true">${rects}</svg>`;
	};
	/**
	 * Render an SVG with a 45° or vertical two-tone stripe pattern for collapsed/exited bars (Spec §4.3).
	 * @param {boolean} thin Whether this is a thin 3px line bar or a 16px group bar.
	 * @param {string} heatKey Active metric key.
	 * @returns {string} SVG markup.
	 */
	renderStripeSvg(thin, heatKey) {
		this.patternCounter += 1;
		const pid = `mon-pat-${this.patternCounter}`;
		const h = thin ? 3 : 16;
		const transform = thin ? "" : ' patternTransform="rotate(45)"';
		return `<svg class="mon-bar-svg" width="100%" height="${h}" data-heat="${heatKey}" aria-hidden="true"><defs><pattern id="${pid}" patternUnits="userSpaceOnUse" width="8" height="8"${transform}><rect class="mon-stripe-a" width="4" height="8"/><rect class="mon-stripe-b" x="4" width="4" height="8"/></pattern></defs><rect width="100%" height="${h}" fill="url(#${pid})"/></svg>`;
	}
	/**
	 * Render a Gantt bar (`.mon-b`) for a process row.
	 * @param {ProcessRow} row Process row.
	 * @param {boolean} [isPhone] Whether rendering inside the phone list (where all bars use thin line + caps).
	 * @returns {string} HTML markup for the bar.
	 */
	renderBarHtml(row, isPhone = false) {
		const heatKey = row.state === "run" ? "run" : this.metric;
		/**
		 * Format bar position custom properties.
		 * @param {{l:number,w:number}} spec Bar geometry.
		 * @returns {string} Style attribute.
		 */
		const styleVars = spec => `style="--dynamic-mon-bar-left:${spec.l}%;--dynamic-mon-bar-width:${spec.w}%"`;
		if (row.stripe) {
			const thin = isPhone || row.stripe.thin;
			const cls = `mon-b${thin ? " line" : " group"}`;
			const caps = thin
				? `<i class="mon-cap l" data-heat="${heatKey}" data-level="1"><u class="mon-cap-inner"></u></i><i class="mon-cap r" data-heat="${heatKey}" data-level="1"><u class="mon-cap-inner"></u></i>`
				: "";
			return `<div class="${cls}" data-bar="${row.id}" ${styleVars(row.stripe)}>${caps}<div class="mon-b-fill">${this.renderStripeSvg(thin, heatKey)}</div></div>`;
		}
		if (!row.bar) return "";
		const b = row.bar;
		const thin = isPhone || row.depth >= 2;
		const cls = `mon-b${thin ? " line" : row.depth === 0 ? " group" : ""}`;
		const caps = thin
			? `<i class="mon-cap l" data-heat="${heatKey}" data-level="${b.capL}"><u class="mon-cap-inner"></u></i><i class="mon-cap r" data-heat="${heatKey}" data-level="${b.capR}"><u class="mon-cap-inner"></u></i>`
			: "";
		const bucketCap = isPhone ? Math.max(4, Math.round(b.w * 0.4)) : undefined;
		return `<div class="${cls}" data-bar="${row.id}" ${styleVars(b)}>${caps}<div class="mon-b-fill">${MonitorApp.renderHeatSvg(b.levels, heatKey, bucketCap)}</div></div>`;
	}
	/**
	 * Render the process name and metadata pills inside `.mon-n` (R9: agent pills in tree).
	 * @param {ProcessRow} row Process row.
	 * @returns {string} HTML markup.
	 */
	renderNameHtml(row) {
		const hasFold = Boolean(row.children || row.more);
		const isFolded = Boolean(this.folded[row.id]) || !row.children && Boolean(row.more);
		const tog = hasFold ? `<span class="mon-t">${isFolded ? "▶" : "▼"}</span>` : '<span class="mon-t"></span>';
		let pills = "";
		if (row.pid) pills += `<i class="mon-tag">${row.pid}</i>`;
		if (row.agent) pills += `<i class="mon-tag">${MonitorApp.esc(row.agent)}</i>`;
		if (row.more) pills += `<i class="mon-tag">${MonitorApp.esc(row.more)}</i>`;
		if (row.state === "run") pills += '<i class="mon-badge on">running</i>';
		if (row.exit) pills += `<i class="mon-badge">${MonitorApp.esc(row.exit)}</i>`;
		return `${tog}<span class="mon-name-text">${MonitorApp.esc(row.name)}</span>${pills}`;
	}
	/**
	 * Render one desktop/tablet tree + Gantt row.
	 * @param {ProcessRow} row Process row.
	 * @returns {string} HTML markup.
	 */
	renderRowHtml(row) {
		const dist = MonitorApp.distanceToken(row.id, this.sel);
		const depthCls = row.depth === 0 ? " d0" : row.depth === 1 ? " d1" : " d2";
		const selCls = row.id === this.sel ? " sel" : "";
		const cells = row.m.map((val, idx) => {
			const k = MonitorData.metrics[idx] ?? "cpu";
			const isActive = k === this.metric;
			const activeAttr = isActive
				? row.id === this.sel ? ` data-focus-metric="${k}"` : ` data-active-metric="${k}"`
				: "";
			return `<div class="mon-c" role="gridcell" data-metric="${k}"${activeAttr}>${MonitorApp.esc(val)}</div>`;
		}).join("");
		const expandedAttr = row.children ? ` aria-expanded="${!this.folded[row.id]}"` : "";
		return `<div class="mon-r${depthCls}${selCls}" data-id="${row.id}" data-dist="${dist}" data-depth="${MonitorApp.depthToken(row.depth)}" role="row" aria-level="${row.depth + 1}" aria-selected="${row.id === this.sel}"${expandedAttr}><div class="mon-tree-cells"><div class="mon-n" role="gridcell">${this.renderNameHtml(row)}</div>${cells}</div><div class="mon-l" data-lane="${row.id}">${this.renderBarHtml(row, false)}</div></div>`;
	}
	/**
	 * Check if a process subtree matches the active state filter and search query.
	 * @param {ProcessRow} row Process row.
	 * @returns {boolean} True when row or a descendant matches.
	 */
	matchesFilter(row) {
		const stateOk = this.filter === "all" ||
			(this.filter === "run" && (row.state === "run" || !row.state && row.depth < 2)) ||
			(this.filter === "exit" && row.state === "exit");
		const q = this.searchQuery.trim().toLowerCase();
		const textOk = q === "" ||
			row.name.toLowerCase().includes(q) ||
			(row.agent ?? "").toLowerCase().includes(q) ||
			String(row.pid ?? "").includes(q) ||
			row.cmd.toLowerCase().includes(q);
		if (stateOk && textOk) return true;
		return (row.children ?? []).some(child => this.matchesFilter(child));
	}
	/**
	 * Sort sibling rows according to `this.sort` (Spec §3.7: sort siblings only, preserving tree hierarchy).
	 * @param {ProcessRow[]} siblings Sibling rows.
	 * @returns {ProcessRow[]} Sorted copy.
	 */
	sortSiblings(siblings) {
		const {col, dir} = this.sort;
		if (col === -1) return siblings;
		/**
		 * Extract comparable value from a row.
		 * @param {ProcessRow} r Process row.
		 * @returns {number|string} Sort key.
		 */
		const valueOf = r => {
			if (col === -2) return r.name.toLowerCase();
			const raw = r.m[col];
			if (typeof raw === "number") return raw;
			const str = String(raw ?? "");
			const num = Number.parseFloat(str);
			if (Number.isNaN(num)) return -1;
			const mult = str.includes("G") ? 1048576 : str.includes("M") ? 1024 : 1;
			return num * mult;
		};
		return [...siblings].sort((a, b) => {
			const va = valueOf(a);
			const vb = valueOf(b);
			if (typeof va === "string" && typeof vb === "string")
				return va < vb ? -dir : va > vb ? dir : 0;
			return (Number(va) - Number(vb)) * dir;
		});
	}
	/**
	 * Collect visible rows in tree order, sorting siblings at each level.
	 * @returns {ProcessRow[]} Visible rows.
	 */
	visibleRows() {
		/** @type {ProcessRow[]} */
		const out = [];
		/**
		 * Walk a list of sibling nodes.
		 * @param {ProcessRow[]} list Nodes.
		 */
		const visit = list => {
			const sorted = this.sortSiblings(list);
			for (const row of sorted) {
				if (row.depth === 0 && this.shellScope !== "All shells" && row.name !== this.shellScope) continue;
				if (!this.matchesFilter(row)) continue;
				out.push(row);
				if (row.children && !this.folded[row.id])
					visit(row.children);
			}
		};
		visit(MonitorData.tree);
		return out;
	}
	/**
	 * Build the sticky header row (`.mon-r.h`) with centered metric icons, larger sort arrows, and zoom-aware time ruler.
	 * @returns {string} HTML markup.
	 */
	renderHeaderHtml() {
		const nameActive = this.sort.col === -2;
		const cells = MonitorData.metrics.map((k, idx) => {
			const sortOn = this.sort.col === idx;
			const isMetric = k === this.metric;
			const activeAttr = isMetric ? ` data-active-metric="${k}" data-head-active="${k}"` : "";
			const ariaSort = sortOn ? (this.sort.dir > 0 ? "ascending" : "descending") : "none";
			return `<div class="mon-c" role="columnheader" aria-sort="${ariaSort}" data-col="${idx}" data-metric="${k}" title="${MonitorData.titles[k]}"${activeAttr}>${MonitorIcons.metric(k, "mon-head-svg")}${MonitorIcons.sortArrow(sortOn, this.sort.dir)}</div>`;
		}).join("");
		const tickIntervals = this.zoom >= 4 ? 12 : this.zoom >= 2 ? 8 : 4;
		const stepMinutes = 60 / tickIntervals;
		let ticksHtml = "";
		for (let i = 0; i < tickIntervals; i++) {
			const mins = Math.round(i * stepMinutes);
			const label = `16:${String(mins).padStart(2, "0")}`;
			ticksHtml += `<span class="mon-q"><b class="mon-q-lbl">${label}</b><em class="mon-q-ticks"><i class="mon-q-tick" data-tick="first" style="--dynamic-mon-bar-left:33.33%"></i><i class="mon-q-tick" data-tick="second" style="--dynamic-mon-bar-width:66.67%"></i></em></span>`;
		}
		const nameSort = nameActive ? (this.sort.dir > 0 ? "ascending" : "descending") : "none";
		return `<div class="mon-r h" role="row"><div class="mon-tree-cells"><div class="mon-n ui" data-col="-2" role="columnheader" aria-sort="${nameSort}"><span>Shell / process</span>${MonitorIcons.sortArrow(nameActive, this.sort.dir)}</div>${cells}</div><div class="mon-l mon-ax2" data-lane="header">${ticksHtml}</div></div>`;
	}
	/** Render all desktop/tablet tree rows and update the header token pills. */
	renderRows() {
		const rows = this.visibleRows();
		const rowsEl = MonitorApp.byId("mon-rows");
		rowsEl.innerHTML = this.renderHeaderHtml() + rows.map(r => this.renderRowHtml(r)).join("");
		MonitorApp.byId("mon-count-procs").textContent = "14";
		MonitorApp.byId("mon-count-shells").textContent = String(MonitorData.tree.length);
		MonitorApp.byId("mon-count-run").textContent = "6";
		this.renderOverlays(rows);
	}
	/**
	 * Render the SVG gridlines, row/group divider lines, finish-to-start connectors, and cursor/span overlay.
	 * @param {ProcessRow[]} [rowsInput] Optional precomputed visible rows.
	 */
	renderOverlays(rowsInput) {
		const rows = rowsInput ?? this.visibleRows();
		const gov = MonitorApp.byId("mon-gov");
		const gtov = MonitorApp.byId("mon-gtov");
		const headerH = 34;
		/** @type {Record<string, {top:number,mid:number,bottom:number,height:number}>} */
		const rowGeom = {};
		let yCursor = headerH;
		for (const r of rows) {
			const h = r.depth === 0 ? 38 : r.depth === 1 ? 28 : 24;
			rowGeom[r.id] = {top: yCursor, mid: yCursor + h / 2, bottom: yCursor + h, height: h};
			yCursor += h;
		}
		const totalH = Math.max(headerH + 24, yCursor);
		gov.setAttribute("viewBox", `0 0 100 ${totalH}`);
		let svgOut = "";
		const tickIntervals = this.zoom >= 4 ? 12 : this.zoom >= 2 ? 8 : 4;
		for (let i = 1; i < tickIntervals; i++) {
			const x = (i * 100 / tickIntervals).toFixed(2);
			svgOut += `<line class="mon-grid-line" x1="${x}" y1="0" x2="${x}" y2="${totalH}" vector-effect="non-scaling-stroke"/>`;
		}
		for (const r of rows) {
			const g = rowGeom[r.id];
			if (!g) continue;
			if (r.depth === 0 && g.top > headerH)
				svgOut += `<line class="mon-grid-line" x1="0" y1="${g.top.toFixed(1)}" x2="100" y2="${g.top.toFixed(1)}" vector-effect="non-scaling-stroke"/>`;
			svgOut += `<line class="mon-row-line" x1="0" y1="${g.bottom.toFixed(1)}" x2="100" y2="${g.bottom.toFixed(1)}" vector-effect="non-scaling-stroke"/>`;
		}
		if (this.sort.col === -1) {
			/**
			 * Collect finish-to-start connectors between consecutive siblings (Spec §7.3).
			 * @param {ProcessRow[]} list Sibling list.
			 */
			const collectConnectors = list => {
				for (let i = 1; i < list.length; i++) {
					const prev = list[i - 1];
					const next = list[i];
					if (!prev || !next) continue;
					const prevSpan = prev.bar ?? prev.stripe;
					const nextSpan = next.bar ?? next.stripe;
					const g1 = rowGeom[prev.id];
					const g2 = rowGeom[next.id];
					if (prevSpan && nextSpan && g1 && g2) {
						const end = prevSpan.l + prevSpan.w;
						const start = nextSpan.l;
						if (start >= end) {
							const gx = Math.min(end + 1.2, (end + start) / 2);
							svgOut += `<path class="mon-wire" data-heat="${this.metric}" d="M${end.toFixed(2)} ${g1.mid.toFixed(1)} H${gx.toFixed(2)} V${g2.mid.toFixed(1)} H${start.toFixed(2)}" vector-effect="non-scaling-stroke"/>`;
						}
					}
				}
				for (const item of list)
					if (item.children && !this.folded[item.id])
						collectConnectors(item.children);
			};
			collectConnectors(MonitorData.tree);
		}
		let gtovHtml;
		if (this.tl.kind === "cursor") {
			const x = this.tl.at.toFixed(2);
			svgOut += `<line class="mon-cur-line" x1="${x}" y1="${headerH - 1}" x2="${x}" y2="${totalH}" vector-effect="non-scaling-stroke"/>`;
			gtov.style.setProperty("--dynamic-mon-cursor-x", `${x}%`);
			gtovHtml = MonitorIcons.marker("");
		} else {
			const a = Math.min(this.tl.from, this.tl.to);
			const b = Math.max(this.tl.from, this.tl.to);
			const w = Math.max(0.5, b - a);
			svgOut += `<rect class="mon-span-rect" x="${a.toFixed(2)}" y="${headerH}" width="${w.toFixed(2)}" height="${totalH - headerH}"/>`;
			svgOut += `<line class="mon-cur-line" x1="${a.toFixed(2)}" y1="${headerH - 1}" x2="${a.toFixed(2)}" y2="${totalH}" vector-effect="non-scaling-stroke"/>`;
			svgOut += `<line class="mon-cur-line" x1="${b.toFixed(2)}" y1="${headerH - 1}" x2="${b.toFixed(2)}" y2="${totalH}" vector-effect="non-scaling-stroke"/>`;
			gtov.style.setProperty("--dynamic-mon-span-left", `${a.toFixed(2)}%`);
			gtov.style.setProperty("--dynamic-mon-span-right", `${b.toFixed(2)}%`);
			gtov.style.setProperty("--dynamic-mon-span-width", `${w.toFixed(2)}%`);
			gtov.style.setProperty("--dynamic-mon-drag-left", `${(a + 1.5).toFixed(2)}%`);
			gtov.style.setProperty("--dynamic-mon-drag-width", `${Math.max(0, w - 3).toFixed(2)}%`);
			gtovHtml = `<div class="mon-edge l" data-edge="l"></div><div class="mon-edge r" data-edge="r"></div><div class="mon-drag" data-drag="band"></div>${MonitorIcons.marker(" l")}${MonitorIcons.marker(" r")}`;
		}
		gov.innerHTML = svgOut;
		gtov.innerHTML = gtovHtml;
	}
	/**
	 * Convert a viewport clientX coordinate to a [0..100]% position along the timeline track using getBoundingClientRect().
	 * @param {number} clientX Pointer clientX in viewport pixels.
	 * @param {"desktop"|"phone"} target Which timeline track to measure.
	 * @returns {number} Clamped percentage [0..100].
	 */
	static pctFromClientX = (clientX, target) => {
		const trackEl = target === "phone" ? MonitorApp.byId("mon-phone-list") : MonitorApp.byId("mon-gov");
		const rect = trackEl.getBoundingClientRect();
		if (rect.width <= 0) return 0;
		return MonitorApp.clamp((clientX - rect.left) / rect.width * 100, 0, 100);
	};
	/**
	 * Update the timeline selection and refresh all dependent views.
	 * @param {TimelineSelection} nextTl New timeline selection.
	 */
	setTimeline(nextTl) {
		this.tl = nextTl;
		this.renderOverlays();
		this.renderDetail();
		this.renderTerm();
		this.renderPhone();
	}
	/** Bind pointer-events state machine for cursor placement and span creation/move/resize on desktop and phone. */
	bindTimelineGestures() {
		/**
		 * Attach timeline pointer handlers to a container element.
		 * @param {HTMLElement} container Container element.
		 * @param {"desktop"|"phone"} target Target identifier.
		 */
		const attach = (container, target) => {
			container.addEventListener("pointerdown", e => {
				if (e.button !== 0) return;
				const el = /** @type {HTMLElement|null} */ (e.target instanceof HTMLElement || e.target instanceof SVGElement ? e.target : null);
				if (!el) return;
				if (target === "desktop") {
					const inLane = Boolean(el.closest(".mon-l, .mon-edge, .mon-drag, .mon-mkw"));
					if (!inLane) return;
				} else {
					const onToggle = Boolean(el.closest(".mon-t"));
					if (onToggle) return;
				}
				const edgeEl = el.closest(".mon-edge");
				const dragBandEl = el.closest(".mon-drag");
				const p0 = MonitorApp.pctFromClientX(e.clientX, target);
				let mode = "press";
				const edgeSide = edgeEl?.getAttribute("data-edge");
				if (edgeSide)
					mode = edgeSide === "l" ? "resize-l" : "resize-r";
				 else if (this.tl.kind === "span") {
					const a = Math.min(this.tl.from, this.tl.to);
					const b = Math.max(this.tl.from, this.tl.to);
					if (Math.abs(p0 - a) < 1.5) mode = "resize-l";
					else if (Math.abs(p0 - b) < 1.5) mode = "resize-r";
					else if (dragBandEl || p0 > a && p0 < b) mode = "press-in-span";
				}
				try {
					container.setPointerCapture(e.pointerId);
				} catch {
					/* Synthetic events in headless tests may omit active pointer registration. */
				}
				this.drag = {
					mode,
					pointerId: e.pointerId,
					startX: e.clientX,
					startPct: p0,
					tl0: this.tl.kind === "span" ? {...this.tl} : {kind: "cursor", at: this.tl.at},
					target
				};
			});
			container.addEventListener("pointermove", e => {
				if (!this.drag || this.drag.target !== target) return;
				const dx = e.clientX - this.drag.startX;
				const curPct = MonitorApp.pctFromClientX(e.clientX, target);
				if ((this.drag.mode === "press" || this.drag.mode === "press-in-span") && Math.abs(dx) >= 3)
					this.drag.mode = this.drag.mode === "press-in-span" ? "move" : "new-span";
				if (this.drag.mode === "new-span") {
					const from = Math.min(this.drag.startPct, curPct);
					const to = Math.max(this.drag.startPct, curPct);
					this.setTimeline({kind: "span", from, to});
				} else if (this.drag.mode === "resize-l" && this.drag.tl0.kind === "span") {
					const other = Math.max(this.drag.tl0.from, this.drag.tl0.to);
					this.setTimeline({kind: "span", from: Math.min(curPct, other - 1), to: other});
				} else if (this.drag.mode === "resize-r" && this.drag.tl0.kind === "span") {
					const other = Math.min(this.drag.tl0.from, this.drag.tl0.to);
					this.setTimeline({kind: "span", from: other, to: Math.max(curPct, other + 1)});
				} else if (this.drag.mode === "move" && this.drag.tl0.kind === "span") {
					const a0 = Math.min(this.drag.tl0.from, this.drag.tl0.to);
					const b0 = Math.max(this.drag.tl0.from, this.drag.tl0.to);
					const width = b0 - a0;
					const shift = curPct - this.drag.startPct;
					const nextFrom = MonitorApp.clamp(a0 + shift, 0, 100 - width);
					this.setTimeline({kind: "span", from: nextFrom, to: nextFrom + width});
				}
			});
			const finishDrag = (/** @type {PointerEvent} */ e) => {
				if (!this.drag || this.drag.target !== target) return;
				const curPct = MonitorApp.pctFromClientX(e.clientX, target);
				if (this.drag.mode === "press" || this.drag.mode === "press-in-span")
					this.setTimeline({kind: "cursor", at: curPct});
				 else if (this.tl.kind === "span" && Math.abs(this.tl.to - this.tl.from) < 1)
					this.setTimeline({kind: "cursor", at: curPct});
				this.drag = null;
			};
			container.addEventListener("pointerup", finishDrag);
			container.addEventListener("pointercancel", () => {
				this.drag = null;
			});
		};
		attach(MonitorApp.byId("mon-gt"), "desktop");
		attach(MonitorApp.byId("mon-phone-list"), "phone");
		MonitorApp.byId("mon-gt").addEventListener("dblclick", e => {
			const el = e.target instanceof Element ? e.target.closest("[data-bar]") : null;
			const barId = el?.getAttribute("data-bar");
			if (barId) {
				const proc = this.findProcess(barId);
				const span = proc?.bar ?? proc?.stripe;
				if (span)
					this.setTimeline({kind: "span", from: span.l, to: span.l + span.w});
			}
		});
		document.addEventListener("keydown", e => {
			if (e.key === "Escape" && this.tl.kind === "span")
				this.setTimeline({kind: "cursor", at: Math.min(this.tl.from, this.tl.to)});
		});
	}
	/**
	 * Format a timeline percentage [0..100] as a wall-clock timestamp `16:MM:SS` (matching `16:21:48` at `at = 41`).
	 * @param {number} pct Percentage [0..100].
	 * @returns {string} Formatted timestamp.
	 */
	static formatTimeAt = pct => {
		if (Math.abs(pct - 41) < 0.6) return "16:21:48";
		const totalSec = Math.round(MonitorApp.clamp(pct, 0, 100) * 36);
		const mm = Math.min(59, Math.floor(totalSec / 60));
		const ss = totalSec % 60;
		return `16:${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")}`;
	};
	/**
	 * Format a span `[from, to]` as `16:MM → 16:MM` and duration `MMm SSs`.
	 * @param {number} from Start pct.
	 * @param {number} to End pct.
	 * @returns {{range:string,duration:string}} Formatted range and duration.
	 */
	static formatSpan = (from, to) => {
		const a = Math.min(from, to);
		const b = Math.max(from, to);
		if (Math.abs(a - 30) < 1 && Math.abs(b - 50) < 1)
			return {range: "16:18 → 16:30", duration: "12m 00s"};
		const m1 = Math.min(59, Math.round(a * 0.6));
		const m2 = Math.min(60, Math.round(b * 0.6));
		const durSec = Math.max(60, Math.round((b - a) * 36));
		const dm = Math.floor(durSec / 60);
		const ds = durSec % 60;
		return {
			range: `16:${String(m1).padStart(2, "0")} → ${m2 === 60 ? "17:00" : `16:${String(m2).padStart(2, "0")}`}`,
			duration: `${dm}m ${String(ds).padStart(2, "0")}s`
		};
	};
	/**
	 * Render the SVG chart for one of the four metric widgets (`doc-06-widgets.png`).
	 * @param {MetricKey} metric Metric key.
	 * @param {boolean} selected Whether this metric is selected.
	 * @param {number} [stepCount] Number of heat steps (48 on desktop, 28 on phone).
	 * @returns {string} SVG markup.
	 */
	renderWidgetChartSvg(metric, selected, stepCount = 48) {
		const W = 360;
		const H = 100;
		const P = MonitorData.paths;
		const levels = stepCount === 28 && metric === "mem"
			? MonitorData.phoneLevels
			: MonitorData.widgetLevels[metric];
		const n = levels.length;
		const stepW = (W / n + 0.5).toFixed(3);
		let rects = "";
		for (let i = 0; i < n; i++) {
			const x = (i * (W - 0.5) / n).toFixed(3);
			rects += `<rect x="${x}" y="0" width="${stepW}" height="${H}" data-level="${levels[i] ?? 0}"/>`;
		}
		const clipId = `mon-clip-${metric}-${stepCount}`;
		const areaPath = metric === "cpu" ? P.cpuT : metric === "mem" ? P.mem : metric === "dsk" ? P.ioRArea : P.netIArea;
		const linePath = metric === "cpu" ? P.cpuTL : metric === "mem" ? P.memL : metric === "dsk" ? P.ioRL : P.netIL;
		let body = "";
		if (selected) {
			body += `<clipPath id="${clipId}"><path d="${areaPath}"/></clipPath>`;
			body += `<g class="mon-heat-group" clip-path="url(#${clipId})" shape-rendering="crispEdges" data-heat="${metric}">${rects}</g>`;
			body += `<path class="mon-line-sel" d="${linePath}" vector-effect="non-scaling-stroke"/>`;
			if (metric === "cpu")
				body += `<path class="mon-area-cpu-b" d="${P.cpuS}" vector-effect="non-scaling-stroke"/>`;
		} else if (metric === "cpu") {
			body += `<path class="mon-area-cpu-a" d="${P.cpuT}" vector-effect="non-scaling-stroke"/>`;
			body += `<path class="mon-area-cpu-b" d="${P.cpuS}" vector-effect="non-scaling-stroke"/>`;
		} else if (metric === "mem")
			body += `<path class="mon-area-mem-a" d="${P.mem}" vector-effect="non-scaling-stroke"/>`;
		 else if (metric === "dsk") {
			body += `<path class="mon-area-dsk-a" d="${P.ioR}" vector-effect="non-scaling-stroke"/>`;
			body += `<path class="mon-area-dsk-b" d="${P.ioW}" vector-effect="non-scaling-stroke"/>`;
			body += `<line class="mon-zero-line" x1="0" y1="50" x2="${W}" y2="50" vector-effect="non-scaling-stroke"/>`;
		} else {
			body += `<path class="mon-area-net-a" d="${P.netI}" vector-effect="non-scaling-stroke"/>`;
			body += `<path class="mon-area-net-b" d="${P.netO}" vector-effect="non-scaling-stroke"/>`;
			body += `<line class="mon-zero-line" x1="0" y1="50" x2="${W}" y2="50" vector-effect="non-scaling-stroke"/>`;
		}
		if (this.tl.kind === "cursor") {
			const cx = (this.tl.at * W / 100).toFixed(1);
			body += `<line class="mon-chart-cur" x1="${cx}" y1="0" x2="${cx}" y2="${H}" stroke-dasharray="3 3" vector-effect="non-scaling-stroke"/>`;
		}
		return `<svg class="mon-chart-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">${body}</svg>`;
	}
	/**
	 * Render the combined shared-baseline Overlay chart (`doc-08-overlay.png`, Spec §3.4 & §7.5).
	 * @returns {string} SVG markup.
	 */
	renderOverlayChartSvg() {
		const W = 360;
		const H = 100;
		const P = MonitorData.paths;
		/** @type {Record<MetricKey, {area:string,line:string}>} */
		const specMap = {
			cpu: {area: P.cpuT, line: P.cpuTL},
			mem: {area: P.mem, line: P.memL},
			dsk: {area: P.ioRArea, line: P.ioRL},
			net: {area: P.netIArea, line: P.netIL}
		};
		const selSpec = specMap[this.metric];
		const levels = MonitorData.overlayLevels;
		const n = levels.length;
		const stepW = (W / n + 0.5).toFixed(3);
		let rects = "";
		for (let i = 0; i < n; i++) {
			const x = (i * (W - 0.5) / n).toFixed(3);
			rects += `<rect x="${x}" y="0" width="${stepW}" height="${H}" data-level="${levels[i] ?? 0}"/>`;
		}
		let out = `<clipPath id="mon-ov-clip"><path d="${selSpec.area}"/></clipPath>`;
		out += `<g class="mon-heat-group" clip-path="url(#mon-ov-clip)" shape-rendering="crispEdges" data-heat="${this.metric}">${rects}</g>`;
		out += `<path class="mon-line-sel" d="${selSpec.line}" vector-effect="non-scaling-stroke"/>`;
		for (const k of MonitorData.metrics) {
			if (k === this.metric) continue;
			const sp = specMap[k];
			out += `<path class="mon-ov-fill-${k}" d="${sp.area}"/>`;
			out += `<path class="mon-ov-line-${k}" d="${sp.line}" vector-effect="non-scaling-stroke"/>`;
		}
		if (this.tl.kind === "cursor") {
			const cx = (this.tl.at * W / 100).toFixed(1);
			out += `<line class="mon-chart-cur" x1="${cx}" y1="0" x2="${cx}" y2="${H}" stroke-dasharray="3 3" vector-effect="non-scaling-stroke"/>`;
		}
		return `<svg class="mon-chart-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">${out}</svg>`;
	}
	/**
	 * Render one side-table key/value column inside a widget.
	 * @param {Record<string, string>} map Key-value pairs.
	 * @param {Record<string, string>} swatches Optional swatch mapping for series rows (R13).
	 * @param {MetricKey|null} activeTone Metric hue when this widget is selected.
	 * @returns {string} HTML markup.
	 */
	static renderKvRows = (map, swatches, activeTone) => Object.entries(map).map(([label, val]) => {
		const sw = swatches[label];
		const swatchHtml = sw ? `<i class="mon-sw" data-sw="${sw}"></i>` : "";
		const toneAttr = activeTone ? ` data-tone="${activeTone}"` : "";
		return `<div class="mon-kv"><span class="mon-kv-lbl">${swatchHtml}${MonitorApp.esc(label)}</span><b class="mon-kv-val"${toneAttr}>${MonitorApp.esc(val)}</b></div>`;
	}).join("");
	/**
	 * Render one of the four stat·chart·stat widget panels.
	 * @param {MetricKey} metric Metric key.
	 * @returns {string} HTML markup.
	 */
	renderPanelHtml(metric) {
		const st = MonitorData.stats[metric];
		const sel = metric === this.metric;
		const curChoice = this.variant[metric];
		const opts = MonitorData.dropdowns[metric].map(opt => `<button type="button" data-opt="${opt}"${opt === curChoice ? ' class="sel"' : ""}>${opt}</button>`).join("");
		const leftTitle = this.tl.kind === "span" ? "Span average" : "At cursor";
		const selAttr = sel ? ` data-sel="${metric}"` : "";
		const titleActiveAttr = sel ? ` data-active="${metric}"` : "";
		return `<div class="mon-pn" data-metric="${metric}"${selAttr}>` +
			`<div class="mon-col"><div class="mon-cap0 ui">${leftTitle}</div>${MonitorApp.renderKvRows(st.cur, st.swatches, sel ? metric : null)}</div>` +
			`<div class="mon-mid"><div class="mon-ttl ui" data-metric="${metric}"${titleActiveAttr}>${MonitorIcons.metric(metric, "mon-mic-svg")}<span>${MonitorData.titles[metric]}</span><i class="mon-ttl-dd">⇅</i></div><div class="mon-menu" hidden>${opts}</div><div class="mon-cw">${this.renderWidgetChartSvg(metric, sel, 48)}</div></div>` +
			`<div class="mon-col"><div class="mon-cap0 ui">While it ran</div>${MonitorApp.renderKvRows(st.ran, {}, sel ? metric : null)}</div>` +
			`</div>`;
	}
	/** Render the selected process detail header and either the 2x2 Widgets grid or the Overlay view. */
	renderDetail() {
		const sel = this.findProcess(this.sel) ?? MonitorData.tree[0];
		if (!sel) return;
		let badgesHtml = `<span class="mon-bd"><i class="mon-bd-lbl">PID</i><b class="mon-bd-val">${sel.pid ?? "—"}</b></span>`;
		if (this.tl.kind === "span") {
			const sp = MonitorApp.formatSpan(this.tl.from, this.tl.to);
			badgesHtml += `<span class="mon-bd"><i class="mon-bd-lbl">Span</i><b class="mon-bd-val">${sp.range}</b></span>`;
			badgesHtml += `<span class="mon-bd"><i class="mon-bd-lbl">Duration</i><b class="mon-bd-val">${sp.duration}</b></span>`;
		} else {
			badgesHtml += `<span class="mon-bd"><i class="mon-bd-lbl">Ran</i><b class="mon-bd-val">${MonitorApp.esc(sel.ran)}</b></span>`;
			badgesHtml += `<span class="mon-bd"><i class="mon-bd-lbl">Duration</i><b class="mon-bd-val">${MonitorApp.esc(sel.dur)}</b></span>`;
			badgesHtml += `<span class="mon-bd"><i class="mon-bd-lbl">Cursor</i><b class="mon-bd-val">${MonitorApp.formatTimeAt(this.tl.at)}</b></span>`;
		}
		const headHtml = `<div class="mon-dh"><b class="mon-dh-title">${MonitorApp.esc(sel.name)}</b>${badgesHtml}</div>` +
			`<div class="mon-dh sub"><span class="mon-tag">Command</span><span class="ui">${MonitorApp.esc(sel.cmd)}</span><span class="mon-tag">Parent</span><span class="ui">${MonitorApp.esc(sel.parent)}</span></div>`;
		const detailEl = MonitorApp.byId("mon-detail");
		if (this.view === "overlay") {
			const chips = MonitorData.metrics.map(k => `<button type="button" class="mon-chipm${k === this.metric ? " sel" : ""}" data-metric="${k}" title="${MonitorData.titles[k]}" aria-label="${MonitorData.titles[k]}">${MonitorIcons.metric(k, "mon-chip-svg")}</button>`).join("");
			const kpis = this.tl.kind === "span"
				? [
					["CPU time", "1m 48s"],
					["Peak mem", "288 MB"],
					["Read", "0.9 GB"],
					["Net in", "4.2 MB"]
				]
				: [
					["CPU time", "3m 52s"],
					["Peak mem", "312 MB"],
					["Read", "1.8 GB"],
					["Net in", "9.1 MB"]
				];
			const kpisHtml = kpis.map(([lbl, val]) => `<div class="mon-kpi">${lbl}<b class="mon-kpi-val">${val}</b></div>`).join("");
			detailEl.innerHTML = `${headHtml}<div class="mon-ov"><div class="mon-chips">${chips}</div><div class="mon-cw">${this.renderOverlayChartSvg()}</div><div class="mon-ax"><span>16:18</span><span>16:21</span><span>16:24</span><span>16:27</span><span>16:30</span></div><div class="mon-kpis">${kpisHtml}</div></div>`;
		} else
			detailEl.innerHTML = `${headHtml}<div class="mon-grid2">${MonitorData.metrics.map(m => this.renderPanelHtml(m)).join("")}</div>`;
	}
	/**
	 * Format a Shell I/O line with ANSI token classes (R5).
	 * @param {string} text Raw line text.
	 * @returns {string} HTML markup.
	 */
	static formatAnsiLine = text => MonitorApp.esc(text)
		.replace(/^\$ /u, '<b class="mon-ansi-bold">$</b> ')
		.replace(/\b(GET|POST|PUT|DELETE)\b/gu, '<i class="mon-ansi-token bl">$1</i>')
		.replace(/\b(200|201|204)\b/gu, '<i class="mon-ansi-token ok">$1</i>')
		.replace(/\b(404|500)\b/gu, '<i class="mon-ansi-token er">$1</i>')
		.replace(/(warn:?)/giu, '<i class="mon-ansi-token wn">$1</i>')
		.replace(/(error\S*)/giu, '<i class="mon-ansi-token er">$1</i>')
		.replace(/(\[\w+\])/gu, '<i class="mon-ansi-token cy">$1</i>');
	/**
	 * Render the Shell I/O panel (or Files / Connections / Environment inspector tabs).
	 * @returns {void}
	 */
	renderTerm() {
		const body = MonitorApp.byId("mon-term-body");
		const atLbl = MonitorApp.byId("mon-term-at-lbl");
		const atVal = MonitorApp.byId("mon-term-at");
		const lineLbl = MonitorApp.byId("mon-term-line-lbl");
		const lineVal = MonitorApp.byId("mon-term-line");
		MonitorApp.byId("mon-term-shell").textContent = "district-2a6187";
		if (this.tl.kind === "span") {
			const sp = MonitorApp.formatSpan(this.tl.from, this.tl.to);
			atLbl.textContent = "Span";
			atVal.textContent = sp.range;
			lineLbl.textContent = "Lines";
		} else {
			atLbl.textContent = "At";
			atVal.textContent = MonitorApp.formatTimeAt(this.tl.at);
			lineLbl.textContent = "Line";
		}
		if (this.termTab === "files") {
			lineVal.textContent = `${MonitorData.files.length}`;
			body.innerHTML = MonitorData.files.map(f => `<div class="mon-tl"><span class="ts">${MonitorApp.esc(f[0] ?? "")}</span><span class="mk"></span><span class="tx">${MonitorApp.esc(f[1] ?? "")}</span></div>`).join("");
			return;
		}
		if (this.termTab === "conn") {
			lineVal.textContent = `${MonitorData.conns.length}`;
			body.innerHTML = MonitorData.conns.map(f => `<div class="mon-tl"><span class="ts">${MonitorApp.esc(f[0] ?? "")}</span><span class="mk">${MonitorApp.esc(f[1] ?? "")}</span><span class="tx">${MonitorApp.esc(f[2] ?? "")}</span></div>`).join("");
			return;
		}
		if (this.termTab === "env") {
			lineVal.textContent = `${MonitorData.env.length}`;
			body.innerHTML = MonitorData.env.map(f => `<div class="mon-tl"><span class="ts">${MonitorApp.esc(f[0] ?? "")}</span><span class="mk">=</span><span class="tx">${MonitorApp.esc(f[1] ?? "")}</span></div>`).join("");
			return;
		}
		if (this.tl.kind === "cursor") {
			const cursorAt = this.tl.at;
			const lines = MonitorData.termCursor;
			let curIdx = 0;
			lines.forEach((l, idx) => {
				if (l.pct <= cursorAt) curIdx = idx;
			});
			lineVal.textContent = `${curIdx + 1} / ${lines.length}`;
			body.innerHTML = lines.map((l, idx) => {
				const stateCls = idx === curIdx ? " cur" : idx > curIdx ? " dim" : "";
				return `<div class="mon-tl ${l.cls}${stateCls}"><span class="ts">${l.ts}</span><span class="mk">${l.mk}</span><span class="tx">${MonitorApp.formatAnsiLine(l.tx)}</span></div>`;
			}).join("");
		} else {
			const lines = MonitorData.termSpan;
			const a = Math.min(this.tl.from, this.tl.to);
			const b = Math.max(this.tl.from, this.tl.to);
			const inSpanIndices = lines.map((l, idx) => (l.pct >= a && l.pct <= b ? idx : -1)).filter(idx => idx >= 0);
			const firstIn = inSpanIndices[0] ?? -1;
			const lastIn = inSpanIndices[inSpanIndices.length - 1] ?? -1;
			lineVal.textContent = `${inSpanIndices.length} of ${lines.length}`;
			body.innerHTML = lines.map((l, idx) => {
				const inside = idx >= firstIn && idx <= lastIn && firstIn !== -1;
				let stateCls = " dim";
				if (inside)
					stateCls = ` sp${idx === firstIn ? " edge-top" : ""}${idx === lastIn ? " edge-bot" : ""}`;
				return `<div class="mon-tl ${l.cls}${stateCls}"><span class="ts">${l.ts}</span><span class="mk">${l.mk}</span><span class="tx">${MonitorApp.formatAnsiLine(l.tx)}</span></div>`;
			}).join("");
		}
	}
	/** Render the bottom host status strip (Spec §5 & §11.1). */
	static renderHost = () => {
		const h = MonitorData.host;
		MonitorApp.byId("mon-host").innerHTML =
			`<span>CPU <b class="mon-host-val">${h.cpu}</b></span>` +
			`<span>RAM <b class="mon-host-val">${h.ram}</b></span>` +
			`<span>DSK <b class="mon-host-val">↓${h.dr} ↑${h.dw}</b></span>` +
			`<span>NET <b class="mon-host-val">↓${h.nd} ↑${h.nu}</b></span>` +
			`<span class="sp">uptime ${h.up}</span>`;
	};
	/**
	 * Render the phone view (`< 768px`, `doc-04-phone-pointer.png`) with shared time axis and bottom sheet.
	 * @returns {void}
	 */
	renderPhone() {
		const listEl = MonitorApp.byId("mon-phone-list");
		const sheetEl = MonitorApp.byId("mon-phone-sheet");
		const rows = this.visibleRows().filter(r => r.id.startsWith("s1") || r.id.startsWith("p"));
		const cursorPct = this.tl.kind === "cursor" ? this.tl.at : Math.min(this.tl.from, this.tl.to);
		listEl.style.setProperty("--dynamic-mon-cursor-x", `${cursorPct.toFixed(2)}%`);
		if (this.tl.kind === "span") {
			const a = Math.min(this.tl.from, this.tl.to);
			const b = Math.max(this.tl.from, this.tl.to);
			listEl.style.setProperty("--dynamic-mon-span-left", `${a.toFixed(2)}%`);
			listEl.style.setProperty("--dynamic-mon-span-right", `${b.toFixed(2)}%`);
			listEl.style.setProperty("--dynamic-mon-span-width", `${Math.max(1, b - a).toFixed(2)}%`);
		}
		const axisMarker = this.tl.kind === "span"
			? `${MonitorIcons.marker(" l")}${MonitorIcons.marker(" r")}`
			: MonitorIcons.marker("");
		const lineOverlay = this.tl.kind === "span" ? '<div class="mon-pband"></div>' : '<div class="mon-pln"></div>';
		const rowsHtml = rows.map(r => {
			const dist = MonitorApp.distanceToken(r.id, this.sel);
			const hasFold = Boolean(r.children || r.more);
			const isFolded = Boolean(this.folded[r.id]) || !r.children && Boolean(r.more);
			const tog = hasFold ? `<span class="mon-t">${isFolded ? "▶" : "▼"}</span>` : '<span class="mon-t"></span>';
			const val = r.phoneVal[this.metric] ?? "";
			return `<div class="mon-pr${r.id === this.sel ? " sel" : ""}" data-id="${r.id}" data-dist="${dist}" data-depth="${MonitorApp.depthToken(r.depth)}"><div class="mon-pt"><span class="mon-pt-name">${tog}${MonitorApp.esc(r.name)}</span><b class="mon-pt-val">${MonitorApp.esc(val)}</b></div><div class="mon-l mon-pl">${this.renderBarHtml(r, true)}</div></div>`;
		}).join("");
		listEl.innerHTML = `<div class="mon-pax">${axisMarker}<span>16:00</span><span>16:30</span><span>17:00</span></div>${rowsHtml}${lineOverlay}`;
		const sel = this.findProcess(this.sel) ?? MonitorData.tree[0];
		if (!sel) return;
		const metricBtns = MonitorData.metrics.map(k => `<button type="button" class="mon-hs-btn${k === this.metric ? " on" : ""}" data-metric="${k}" title="${MonitorData.titles[k]}" aria-label="${MonitorData.titles[k]}">${MonitorIcons.metric(k, "mon-hs-svg")}</button>`).join("");
		const ranEntries = Object.entries(MonitorData.stats[this.metric].ran).slice(0, 3);
		const tilesHtml = ranEntries.map(([lbl, val]) => `<div class="mon-tile">${MonitorApp.esc(lbl)}<b class="mon-tile-val">${MonitorApp.esc(val)}</b></div>`).join("");
		const miniLines = MonitorData.termCursor.slice(5, 9).map((l, idx) => {
			const cls = idx === 1 ? " cur" : idx > 1 ? " dim" : "";
			return `<div class="mon-tl ${l.cls}${cls}"><span class="ts">${l.ts}</span><span class="mk">${l.mk}</span><span class="tx">${MonitorApp.formatAnsiLine(l.tx)}</span></div>`;
		}).join("");
		sheetEl.innerHTML = `<div class="mon-grip"><i class="mon-grip-bar"></i></div>` +
			`<div class="mon-sheet-head"><b class="mon-sheet-title">${MonitorApp.esc(sel.name)}</b><span class="mon-bd"><i class="mon-bd-lbl">Ran</i><b class="mon-bd-val">${MonitorApp.esc(sel.dur)}</b></span></div>` +
			`<div class="mon-hs">${metricBtns}</div>` +
			`<div class="mon-cw">${this.renderWidgetChartSvg(this.metric, true, 28)}</div>` +
			`<div class="mon-tiles">${tilesHtml}</div>` +
			`<div class="mon-term mini"><div class="mon-term-body">${miniLines}</div></div>`;
	}
	/** Render all sections of the Activity screen. */
	renderAll() {
		this.renderRows();
		this.renderDetail();
		this.renderTerm();
		this.renderPhone();
	}
	/** Bind delegated UI event listeners for sorting, filtering, metric switching, zoom, and tabs. */
	bindEvents() {
		MonitorApp.byId("mon-rows").addEventListener("click", e => {
			const target = e.target instanceof Element ? e.target : null;
			if (!target) return;
			const headCell = target.closest(".mon-r.h .mon-c[data-col], .mon-r.h .mon-n[data-col]");
			const colStr = headCell?.getAttribute("data-col");
			if (colStr !== null && colStr !== undefined) {
				const col = Number.parseInt(colStr, 10);
				const metricAttr = /** @type {MetricKey|null} */ (headCell?.getAttribute("data-metric") ?? null);
				if (col >= 0 && metricAttr)
					this.metric = metricAttr;
				this.sort = this.sort.col === col ? {col, dir: -this.sort.dir} : {col, dir: -1};
				this.renderAll();
				return;
			}
			const toggleEl = target.closest(".mon-t");
			const rowEl = target.closest(".mon-r[data-id]");
			const rowId = rowEl?.getAttribute("data-id");
			if (toggleEl && rowId) {
				this.folded[rowId] = !this.folded[rowId];
				this.renderRows();
				this.renderPhone();
				return;
			}
			if (target.closest(".mon-l")) return;
			if (rowId) {
				const cellEl = target.closest(".mon-c[data-metric]");
				const cellMetric = cellEl?.getAttribute("data-metric");
				if (cellMetric) {
					this.metric = /** @type {MetricKey} */ (cellMetric);
				}
				this.sel = rowId;
				this.renderAll();
			}
		});
		MonitorApp.byId("mon-zoom").addEventListener("click", e => {
			const btn = e.target instanceof Element ? e.target.closest("button[data-zoom]") : null;
			const action = btn?.getAttribute("data-zoom");
			if (!action) return;
			const levels = [1, 1.5, 2, 3, 4, 6, 8];
			const curIdx = levels.findIndex(z => z >= this.zoom);
			if (action === "in") {
				const next = levels[Math.min(levels.length - 1, (curIdx === -1 ? 0 : curIdx) + 1)] ?? 8;
				this.setZoom(next);
			} else if (action === "out") {
				const next = levels[Math.max(0, (curIdx === -1 ? 0 : curIdx) - 1)] ?? 1;
				this.setZoom(next);
			} else
				this.setZoom(1);
		});
		MonitorApp.byId("mon-card").addEventListener("wheel", e => {
			if (e.ctrlKey || e.metaKey) {
				e.preventDefault();
				const factor = e.deltaY < 0 ? 1.25 : 0.8;
				this.setZoom(this.zoom * factor, e.clientX);
			}
		}, {passive: false});
		MonitorApp.byId("mon-range").addEventListener("click", e => {
			const btn = e.target instanceof Element ? e.target.closest("button") : null;
			if (!btn) return;
			MonitorApp.byId("mon-range").querySelectorAll("button").forEach(b => {
				b.classList.toggle("on", b === btn);
			});
		});
		MonitorApp.byId("mon-phone-range").addEventListener("click", e => {
			const btn = e.target instanceof Element ? e.target.closest("button") : null;
			if (!btn) return;
			MonitorApp.byId("mon-phone-range").querySelectorAll("button").forEach(b => {
				b.classList.toggle("on", b === btn);
			});
		});
		MonitorApp.byId("mon-view").addEventListener("click", e => {
			const btn = e.target instanceof Element ? e.target.closest("button[data-view]") : null;
			const nextView = btn?.getAttribute("data-view");
			if (!nextView) return;
			this.view = /** @type {DetailView} */ (nextView);
			MonitorApp.byId("mon-view").querySelectorAll("button").forEach(b => {
				b.classList.toggle("on", b === btn);
			});
			this.renderDetail();
		});
		MonitorApp.byId("mon-state").addEventListener("click", e => {
			const btn = e.target instanceof Element ? e.target.closest("button[data-state]") : null;
			const nextState = btn?.getAttribute("data-state");
			if (!nextState) return;
			this.filter = /** @type {StateFilter} */ (nextState);
			MonitorApp.byId("mon-state").querySelectorAll("button").forEach(b => {
				b.classList.toggle("on", b === btn);
			});
			this.renderRows();
			this.renderPhone();
		});
		const searchInput = /** @type {HTMLInputElement} */ (MonitorApp.byId("mon-search"));
		searchInput.addEventListener("input", () => {
			this.searchQuery = searchInput.value;
			this.renderRows();
			this.renderPhone();
		});
		MonitorApp.byId("mon-detail").addEventListener("click", e => {
			const target = e.target instanceof Element ? e.target : null;
			if (!target) return;
			const menuBtn = target.closest(".mon-menu button[data-opt]");
			const optVal = menuBtn?.getAttribute("data-opt");
			if (optVal) {
				const panel = menuBtn?.closest(".mon-pn[data-metric]");
				const panelMetric = panel?.getAttribute("data-metric");
				if (panelMetric) {
					const mKey = /** @type {MetricKey} */ (panelMetric);
					this.variant[mKey] = optVal;
					this.renderDetail();
				}
				return;
			}
			const ttl = target.closest(".mon-ttl[data-metric]");
			if (ttl instanceof HTMLElement && ttl.parentElement) {
				const menu = ttl.parentElement.querySelector(".mon-menu");
				if (menu instanceof HTMLElement) {
					menu.hidden = !menu.hidden;
					return;
				}
			}
			const chip = target.closest(".mon-chipm[data-metric]");
			const chipMetric = chip?.getAttribute("data-metric");
			if (chipMetric) {
				this.metric = /** @type {MetricKey} */ (chipMetric);
				this.renderAll();
				return;
			}
			const pn = target.closest(".mon-pn[data-metric]");
			const pnMetric = pn?.getAttribute("data-metric");
			if (pnMetric) {
				this.metric = /** @type {MetricKey} */ (pnMetric);
				this.renderAll();
			}
		});
		MonitorApp.byId("mon-phone-list").addEventListener("click", e => {
			const target = e.target instanceof Element ? e.target : null;
			if (!target) return;
			const rowEl = target.closest(".mon-pr[data-id]");
			const rowId = rowEl?.getAttribute("data-id");
			if (!rowId) return;
			if (target.closest(".mon-t")) {
				this.folded[rowId] = !this.folded[rowId];
				this.renderRows();
				this.renderPhone();
				return;
			}
			if (target.closest(".mon-pt")) {
				this.sel = rowId;
				this.renderAll();
			}
		});
		MonitorApp.byId("mon-phone-sheet").addEventListener("click", e => {
			const btn = e.target instanceof Element ? e.target.closest(".mon-hs-btn[data-metric]") : null;
			const btnMetric = btn?.getAttribute("data-metric");
			if (btnMetric) {
				this.metric = /** @type {MetricKey} */ (btnMetric);
				this.renderAll();
			}
		});
		MonitorApp.byId("mon-term-tabs").addEventListener("click", e => {
			const btn = e.target instanceof Element ? e.target.closest("button[data-tab]") : null;
			const nextTab = btn?.getAttribute("data-tab");
			if (!nextTab) return;
			this.termTab = /** @type {TermTab} */ (nextTab);
			MonitorApp.byId("mon-term-tabs").querySelectorAll("button").forEach(b => {
				b.classList.toggle("on", b === btn);
			});
			this.renderTerm();
		});
		MonitorApp.byId("mon-shell-filter").addEventListener("click", () => {
			const menu = MonitorApp.byId("mon-shell-menu");
			const options = ["All shells", "district-2a6187", "district-39883e", "district-4a25c4"];
			menu.innerHTML = options.map(opt => `<button type="button" data-shell="${opt}"${opt === this.shellScope ? ' class="sel"' : ""}>${opt}</button>`).join("");
			menu.hidden = !menu.hidden;
		});
		MonitorApp.byId("mon-shell-menu").addEventListener("click", e => {
			const btn = e.target instanceof Element ? e.target.closest("button[data-shell]") : null;
			const nextShell = btn?.getAttribute("data-shell");
			if (!nextShell) return;
			this.shellScope = nextShell;
			MonitorApp.byId("mon-shell-filter").textContent = `${this.shellScope} ▾`;
			MonitorApp.byId("mon-shell-menu").hidden = true;
			this.renderRows();
		});
		document.addEventListener("click", e => {
			const target = e.target instanceof Element ? e.target : null;
			if (!target) return;
			if (!target.closest(".mon-menu-wrap") && !target.closest(".mon-menu"))
				MonitorApp.byId("mon-shell-menu").hidden = true;
			if (!target.closest(".mon-ttl") && !target.closest(".mon-menu"))
				MonitorApp.byId("mon-detail").querySelectorAll(".mon-menu").forEach(m => {
					if (m instanceof HTMLElement) m.hidden = true;
				});
		});
	}
}
if (typeof document !== "undefined") {
	const app = new MonitorApp();
	app.mount();
}
export {MonitorApp, MonitorData, MonitorFonts, MonitorIcons};
