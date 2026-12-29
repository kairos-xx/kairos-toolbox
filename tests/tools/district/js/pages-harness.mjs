/** Shared DOM sandbox helpers for the page entry-module tests. */
import {
	buildSandbox
} from "./sandbox-dom.mjs";
const sandbox = buildSandbox();
const document = /** @type {Document} */ ( /** @type {unknown} */ (sandbox.document));
/**
 * Install a browser-global test double.
 * @param {string} name Global property name.
 * @param {unknown} value Test-double value.
 * @returns {void}
 */
const installGlobal = (name, value) => {
	Object.defineProperty(globalThis, name, {
		configurable: true,
		writable: true,
		value
	});
};
/**
 * Look elements up by id inside the fake document tree.
 * @param {string} id Element id.
 * @returns {HTMLElement|null} The matching element.
 */
const byId = id => /** @type {HTMLElement|null} */ (document.querySelector(`#${id}`));
document.getElementById = byId;
/**
 * Create one element with an id inside the fake document body.
 * @param {string} tag Tag name.
 * @param {string} id Element id.
 * @returns {HTMLElement} The attached element.
 */
const attach = (tag, id) => {
	const node = document.createElement(tag);
	node.id = id;
	document.body.append(node);
	return node;
};
/**
 * Attach inert JSON data for a browser page module.
 * @param {string} id Template id.
 * @param {unknown} value JSON value.
 * @returns {HTMLElement} Attached template element.
 */
const attachData = (id, value) => {
	const node = document.createElement("template");
	node.id = id;
	const template = /** @type {HTMLTemplateElement} */ (node);
	template.content.textContent = JSON.stringify(value);
	document.body.append(template);
	return template;
};
/**
 * Install the browser doubles shared by the page entry modules.
 * @returns {void}
 */
const installBrowser = () => {
	installGlobal("window", {
		setInterval: () => 1,
		location: {
			replace: () => {},
			pathname: "/pair",
			search: "",
			protocol: "http:",
			host: "example.test"
		},
		PublicKeyCredential: class {}
	});
	installGlobal("fetch", async () => ({
		ok: true,
		json: async () => ({})
	}));
};
export {
	attach,
	attachData,
	document,
	installBrowser,
	installGlobal
};
