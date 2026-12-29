/**
 * Minimal DOM/browser stand-ins so monitor.js mount() + renderers run under
 * node:test. Every element is a permissive stub: property gets return usable
 * defaults and method calls are recorded for later dispatch.
 */
"use strict";
/** @typedef {Record<string, unknown>} LooseRecord */
/** @typedef {(event?: LooseRecord) => void} Listener */
/** @typedef {Record<string, unknown> & {listeners: Record<string, Listener[]>, dispatch: (type: string, event?: LooseRecord) => void}} StubEl */
/**
 * Build a classList stub backed by a class-name set.
 * @param {Set<string>} set Backing class-name set.
 * @returns {LooseRecord} ClassList stub.
 */
const makeClassList = set => ({
	/** @param {...string} cs Classes to add. */
	add: (...cs) => cs.forEach(c => {
		set.add(c);
	}),
	/** @param {...string} cs Classes to remove. */
	remove: (...cs) => cs.forEach(c => {
		set.delete(c);
	}),
	/**
	 * @param {string} c Class to toggle.
	 * @param {boolean | undefined} force Forced state.
	 * @returns {boolean} New state.
	 */
	toggle: (c, force) => {
		const on = force === undefined ? !set.has(c) : Boolean(force);
		if (on) set.add(c);
		else set.delete(c);
		return on;
	},
	/** @param {string} c Class to check. @returns {boolean} Present. */
	contains: c => set.has(c)
});
/**
 * Build a CSSStyleDeclaration stub.
 * @returns {LooseRecord} Style stub with setProperty/removeProperty.
 */
const makeStyle = () => {
	/** @type {Record<string, string>} */
	const props = {};
	return /** @type {LooseRecord} */ ({
		/** @param {string} k Property. @param {string} v Value. */
		setProperty: (k, v) => {
			props[k] = v;
		},
		/** @param {string} k Property. */
		removeProperty: k => {
			delete props[k];
		},
		/** @param {string} k Property. @returns {string} Value. */
		getPropertyValue: k => props[k] ?? ""
	});
};
let uid = 0;
/**
 * Build a permissive element stub.
 * @param {string} [tag] Element tag.
 * @returns {StubEl} Element stub.
 */
export const makeEl = (tag = "div") => {
	/** @type {Set<string>} */
	const classes = new Set();
	/** @type {Record<string, Listener[]>} */
	const listeners = {};
	/** @type {StubEl[]} */
	const children = [];
	/** @type {StubEl} */
	const el = /** @type {StubEl} */ ({
		tagName: tag.toUpperCase(),
		id: `auto-${++uid}`,
		children,
		childNodes: children,
		listeners,
		innerHTML: "",
		textContent: "",
		value: "",
		checked: false,
		className: "",
		classList: makeClassList(classes),
		style: makeStyle(),
		dataset: /** @type {Record<string, string>} */ ({}),
		clientWidth: 1000,
		clientHeight: 600,
		clientLeft: 0,
		clientTop: 0,
		offsetWidth: 1000,
		offsetHeight: 600,
		scrollLeft: 0,
		scrollTop: 0,
		parentElement: null,
		hidden: false,
		disabled: false,
		/** @param {StubEl} c Child to append. @returns {StubEl} Child. */
		appendChild: c => {
			children.push(c);
			return c;
		},
		/** @param {...StubEl} cs Children to append. */
		append: (...cs) => {
			cs.forEach(c => {
				children.push(c);
			});
		},
		/** @param {StubEl} c Child to prepend. */
		prepend: c => {
			children.unshift(c);
		},
		/** @param {StubEl} c Child to remove. @returns {StubEl} Child. */
		removeChild: c => {
			children.splice(children.indexOf(c), 1);
			return c;
		},
		remove: () => {},
		/** @param {string} t Event type. @param {Listener} fn Handler. */
		addEventListener: (t, fn) => {
			(listeners[t] ||= []).push(fn);
		},
		/** @param {string} t Event type. @param {Listener} fn Handler. */
		removeEventListener: (t, fn) => {
			listeners[t] = (listeners[t] || []).filter(f => f !== fn);
		},
		/** @param {string} t Event type. @param {LooseRecord} [e] Event extras. */
		dispatch: (t, e = {}) => {
			(listeners[t] || []).forEach(fn => {
				fn({
					target: el,
					preventDefault: () => {},
					stopPropagation: () => {},
					...e
				});
			});
		},
		/** @param {string} k Name. @param {string} v Value. */
		setAttribute: (k, v) => {
			/** @type {Record<string, string>} */
			(Reflect.get(el, "dataset"))[k] = v;
		},
		/** @param {string} k Name. @returns {string | null} Value. */
		getAttribute: k => /** @type {Record<string, string>} */ (Reflect.get(el, "dataset"))[k] ?? null,
		/** @param {string} k Name. @returns {boolean} Present. */
		hasAttribute: k => k in /** @type {Record<string, string>} */ (Reflect.get(el, "dataset")),
		/** @param {string} k Name. */
		removeAttribute: k => {
			delete /** @type {Record<string, string>} */(Reflect.get(el, "dataset"))[k];
		},
		querySelector: () => makeEl(),
		querySelectorAll: () => [],
		getElementsByTagName: () => [],
		getElementsByClassName: () => [],
		closest: () => null,
		contains: () => false,
		focus: () => {},
		blur: () => {},
		click: () => {
			el.dispatch("click");
		},
		getBoundingClientRect: () => ({
			left: 0,
			top: 0,
			right: 100,
			bottom: 20,
			width: 100,
			height: 20,
			x: 0,
			y: 0
		}),
		scrollIntoView: () => {},
		/** @param {string} _pos Position. @param {string} html Markup. */
		insertAdjacentHTML: (_pos, html) => {
			Reflect.set(el, "innerHTML", String(Reflect.get(el, "innerHTML")) + html);
		},
		get firstChild() {
			return children[0] ?? null;
		},
		get lastChild() {
			return children[children.length - 1] ?? null;
		},
		get nextSibling() {
			return null;
		},
		get previousSibling() {
			return null;
		},
		/** @param {...StubEl} cs Replacement children. */
		replaceChildren: (...cs) => {
			children.length = 0;
			cs.forEach(c => {
				children.push(c);
			});
		}
	});
	return el;
};
/** @type {Map<string, StubEl>} */
export const byIdMap = new Map();
/**
 * Build a document stub with auto-vivifying getElementById.
 * @returns {LooseRecord} Document stub.
 */
export const makeDocument = () => ({
	documentElement: makeEl("html"),
	body: makeEl("body"),
	head: makeEl("head"),
	fonts: {
		add: () => {},
		check: () => true
	},
	/** @param {string} id Element id. @returns {StubEl} Element stub. */
	getElementById: id => {
		if (!byIdMap.has(id)) {
			const el = makeEl();
			Reflect.set(el, "id", id);
			byIdMap.set(id, el);
		}
		return /** @type {StubEl} */ (byIdMap.get(id));
	},
	/** @param {string} t Tag. @returns {StubEl} Element stub. */
	createElement: t => makeEl(t),
	/** @param {string} _ns Namespace. @param {string} t Tag. @returns {StubEl} Element stub. */
	createElementNS: (_ns, t) => makeEl(t),
	/** @param {string} t Text. @returns {LooseRecord} Text node. */
	createTextNode: t => ({
		textContent: String(t)
	}),
	createDocumentFragment: () => makeEl("fragment"),
	querySelector: () => makeEl(),
	querySelectorAll: () => [],
	getElementsByTagName: () => [makeEl("head")],
	addEventListener: () => {},
	removeEventListener: () => {},
	hidden: false,
	visibilityState: "visible",
	readyState: "complete"
});
/**
 * Build a MediaQueryList stub.
 * @param {boolean} matches Whether the query matches.
 * @returns {LooseRecord} MediaQueryList stub.
 */
const mq = matches => ({
	matches,
	media: "",
	onchange: null,
	addEventListener: () => {},
	removeEventListener: () => {},
	addListener: () => {},
	removeListener: () => {},
	dispatchEvent: () => true
});
/**
 * Install all stubs onto globalThis.
 * @returns {void}
 */
export const install = () => {
	const win = {
		innerWidth: 1440,
		innerHeight: 900,
		devicePixelRatio: 1,
		matchMedia: mq,
		addEventListener: () => {},
		removeEventListener: () => {},
		getComputedStyle: () => new Proxy({}, {
			get: () => ""
		}),
		requestAnimationFrame: /** @param {Listener} fn */ fn => setTimeout(fn, 0),
		cancelAnimationFrame: /** @param {number} id */ id => clearTimeout(id),
		location: {
			href: "http://localhost/",
			hash: ""
		},
		history: {
			replaceState: () => {}
		},
		localStorage: {
			length: 0,
			getItem: () => null,
			setItem: () => {},
			removeItem: () => {},
			clear: () => {},
			key: () => null
		}
	};
	Object.defineProperty(globalThis, "document", {
		value: makeDocument(),
		configurable: true
	});
	Object.defineProperty(globalThis, "window", {
		value: win,
		configurable: true
	});
	Object.defineProperty(globalThis, "HTMLElement", {
		value: class HTMLElement {},
		configurable: true
	});
	Object.defineProperty(globalThis, "Element", {
		value: class Element {},
		configurable: true
	});
	Object.defineProperty(globalThis, "Node", {
		value: {
			ELEMENT_NODE: 1
		},
		configurable: true
	});
	Object.defineProperty(globalThis, "ResizeObserver", {
		value: class {
			observe() {}
			unobserve() {}
			disconnect() {}
		},
		configurable: true
	});
	Object.defineProperty(globalThis, "MutationObserver", {
		value: class {
			observe() {}
			disconnect() {}
			takeRecords() {
				return [];
			}
		},
		configurable: true
	});
	Object.defineProperty(globalThis, "matchMedia", {
		value: mq,
		configurable: true
	});
	Object.defineProperty(globalThis, "requestAnimationFrame", {
		value: win.requestAnimationFrame,
		configurable: true
	});
	Object.defineProperty(globalThis, "cancelAnimationFrame", {
		value: win.cancelAnimationFrame,
		configurable: true
	});
	Object.defineProperty(globalThis, "getComputedStyle", {
		value: win.getComputedStyle,
		configurable: true
	});
	Object.defineProperty(globalThis, "localStorage", {
		value: win.localStorage,
		configurable: true
	});
	Object.defineProperty(globalThis, "navigator", {
		value: {
			clipboard: {
				writeText: () => Promise.resolve()
			}
		},
		configurable: true
	});
	Object.defineProperty(globalThis, "FontFace", {
		value: class FontFace {
			load() {
				return Promise.resolve({});
			}
		},
		configurable: true
	});
};
