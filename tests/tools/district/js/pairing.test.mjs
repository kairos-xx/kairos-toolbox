/** Tests for the pairing probe and passkey ceremony pages. */
import assert from "node:assert/strict";
import test from "node:test";
import {
	authenticatePasskey,
	registerPasskey
} from "../../../../tools/district/web/js/passkeys.js";
import {
	buildSandbox
} from "./sandbox-dom.mjs";
const sandbox = buildSandbox();
const document = /** @type {Document} */ ( /** @type {unknown} */ (sandbox.document));
/**
 * Install one browser-global test double without assigning a partial DOM type.
 * @param {string} name Global property name.
 * @param {unknown} value Test-double value.
 * @returns {void}
 */
/** Import a cache-busted module path.
 * @param {string} specifier Module specifier.
 * @returns {Promise<unknown>} Imported module namespace.
 */
const importFresh = specifier => import(specifier);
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
/** A credential shaped like a PublicKeyCredential for the ceremonies. */
class FakeCredential {
	/** @param {object} fields Credential fields to expose. */
	constructor(fields) {
		Object.assign(this, {
			id: "credential-1",
			rawId: new Uint8Array([1, 2, 3]).buffer,
			type: "public-key",
			authenticatorAttachment: "platform",
			getClientExtensionResults: () => ({}),
			response: {}
		}, fields);
	}
}
/**
 * Build a passkey-friendly window and record what it was asked to do.
 * @returns {{window:object,replaced:string[]}} The fake and its log.
 */
const fakeWindow = () => {
	/** @type {string[]} */
	const replaced = [];
	/** @type {((...args: unknown[]) => unknown)|null} */
	let intervalCallback = null;
	const window = {
		intervalCallback: () => intervalCallback,
		setInterval: ( /** @type {() => Promise<void>} */ callback) => {
			intervalCallback = callback;
			return 1;
		},
		location: {
			replace: ( /** @type {string} */ url) => {
				replaced.push(url);
			},
			pathname: "/pair",
			search: "",
			protocol: "http:",
			host: "example.test"
		},
		history: {
			replaceState: () => {}
		},
		PublicKeyCredential: FakeCredential
	};
	installGlobal("window", window);
	return {
		window,
		replaced
	};
};
test("the pairing probe polls until the host approves and then redirects", async () => {
	document.body.replaceChildren();
	const {
		replaced
	} = fakeWindow();
	/** @type {string[]} */
	const urls = [];
	installGlobal("fetch", async ( /** @type {string} */ url) => {
		urls.push(String(url));
		return {
			json: async () => ({
				approved: true,
				url: "/approved"
			})
		};
	});
	attachData("pair-request", "request-1");
	attachData("pair-session", "s1");
	attachData("pair-invitation", "inv-1");
	await importFresh("../../../../tools/district/web/js/pages/pair-probe.js?with-invitation");
	const poll = /** @type {{intervalCallback: () => (() => Promise<void>) | null}} */ ( /** @type {unknown} */ (globalThis.window)).intervalCallback();
	assert.equal(typeof poll, "function", "an approval poll is scheduled");
	await /** @type {() => Promise<void>} */ (poll)();
	assert.match(urls[0] ?? "", /request_id=request-1/u, "the poll names the pending request");
	assert.match(urls[0] ?? "", /session=s1/u, "the poll names the session");
	assert.match(urls[0] ?? "", /invitation=inv-1/u, "the invitation is forwarded");
	assert.deepEqual(replaced, ["/approved"]);
});
test("the pairing probe waits without an invitation and ignores declines", async () => {
	document.body.replaceChildren();
	fakeWindow();
	/** @type {string[]} */
	const urls = [];
	installGlobal("fetch", async ( /** @type {string} */ url) => {
		urls.push(String(url));
		return {
			json: async () => ({
				approved: false,
				url: "/never"
			})
		};
	});
	attachData("pair-request", "request-2");
	attachData("pair-session", "s2");
	attachData("pair-invitation", null);
	await importFresh("../../../../tools/district/web/js/pages/pair-probe.js?without-invitation");
	const poll = /** @type {{intervalCallback: () => (() => Promise<void>) | null}} */ ( /** @type {unknown} */ (globalThis.window)).intervalCallback();
	assert.equal(typeof poll, "function");
	await /** @type {() => Promise<void>} */ (poll)();
	assert.match(urls[0] ?? "", /session=s2/u);
	assert.ok(!(urls[0] ?? "").includes("invitation"), "no invitation is sent when it is absent");
});
test("a blank pairing request is never polled", async () => {
	document.body.replaceChildren();
	fakeWindow();
	await assert.rejects(importFresh("../../../../tools/district/web/js/pages/pair-probe.js?blank"), /Missing template/u);
});
test("passkey authentication verifies the device and sends the phone onward", async () => {
	document.body.replaceChildren();
	const {
		replaced
	} = fakeWindow();
	attachData("passkey-request", "request-9");
	attachData("passkey-session", "s9");
	attachData("passkey-options", {
		challenge: "YQ",
		rpId: "district.example",
		allowCredentials: [],
		timeout: 60000,
		userVerification: "required",
		extensions: {}
	});
	const button = /** @type {HTMLButtonElement} */ (attach("button", "authenticate"));
	const status = attach("div", "status");
	const approval = /** @type {HTMLAnchorElement} */ (attach("a", "approval"));
	installGlobal("navigator", {
		credentials: {
			get: async () => new FakeCredential({
				response: {
					authenticatorData: new Uint8Array([1]).buffer,
					clientDataJSON: new Uint8Array([2]).buffer,
					signature: new Uint8Array([3]).buffer,
					userHandle: new Uint8Array([4]).buffer
				}
			})
		}
	});
	installGlobal("fetch", async () => ({
		ok: true,
		json: async () => ({
			authenticated: true,
			url: "/district/session/v1/s9"
		})
	}));
	await importFresh("../../../../tools/district/web/js/pages/passkey-auth.js?success");
	assert.equal(approval.getAttribute("href"), "/district/session/v1/s9?code=true", "the code fallback is offered");
	button.dispatchEvent(new Event("click"));
	await new Promise(resolve => {
		setImmediate(resolve);
	});
	assert.equal(status.textContent, "Waiting for device verification…");
	assert.deepEqual(replaced, ["/district/session/v1/s9"]);
	assert.equal(button.disabled, true, "a verified click stays disabled");
});
test("passkey authentication explains a failed ceremony", async () => {
	document.body.replaceChildren();
	fakeWindow();
	attachData("passkey-request", "request-10");
	attachData("passkey-session", "s10");
	attachData("passkey-options", {
		challenge: "YQ",
		allowCredentials: []
	});
	const button = /** @type {HTMLButtonElement} */ (attach("button", "authenticate"));
	const status = attach("div", "status");
	attach("a", "approval");
	installGlobal("navigator", {
		credentials: {
			get: async () => {
				throw new Error("cancelled");
			}
		}
	});
	await importFresh("../../../../tools/district/web/js/pages/passkey-auth.js?failure");
	button.dispatchEvent(new Event("click"));
	await new Promise(resolve => {
		setImmediate(resolve);
	});
	assert.equal(status.textContent, "Not verified. Try again or use a host code.");
	assert.equal(button.disabled, false, "the button is restored for another try");
});
test("passkey enrollment registers the device and opens the shell", async () => {
	document.body.replaceChildren();
	const {
		replaced
	} = fakeWindow();
	attachData("passkey-registration", {
		request_id: "request-11",
		options: {
			challenge: "YQ",
			rp: {
				name: "District"
			},
			user: {
				id: "AQ",
				name: "u",
				displayName: "u"
			},
			pubKeyCredParams: [],
			excludeCredentials: [{
				id: "Ag",
				type: "public-key"
			}],
			timeout: 60000,
			authenticatorSelection: {},
			attestation: "none",
			extensions: {}
		}
	});
	attachData("passkey-destination", "/district/session/v1/s11");
	const button = /** @type {HTMLButtonElement} */ (attach("button", "enroll"));
	const status = attach("div", "status");
	const skip = /** @type {HTMLAnchorElement} */ (attach("a", "skip"));
	installGlobal("navigator", {
		credentials: {
			create: async () => new FakeCredential({
				response: {
					attestationObject: new Uint8Array([5]).buffer,
					clientDataJSON: new Uint8Array([6]).buffer,
					getTransports: () => ["internal"]
				}
			})
		}
	});
	installGlobal("fetch", async () => ({
		ok: true,
		status: 200
	}));
	await importFresh("../../../../tools/district/web/js/pages/passkey-enroll.js?success");
	assert.equal(skip.getAttribute("href"), "/district/session/v1/s11", "skipping still opens the shell");
	button.dispatchEvent(new Event("click"));
	await new Promise(resolve => {
		setImmediate(resolve);
	});
	assert.equal(status.textContent, "Waiting for device verification…");
	assert.deepEqual(replaced, ["/district/session/v1/s11"]);
});
test("passkey enrollment leaves the button usable after a failure", async () => {
	document.body.replaceChildren();
	fakeWindow();
	attachData("passkey-registration", {
		request_id: "request-12",
		options: {
			challenge: "YQ",
			rp: {
				name: "District"
			},
			user: {
				id: "AQ",
				name: "u",
				displayName: "u"
			},
			pubKeyCredParams: [],
			excludeCredentials: []
		}
	});
	attachData("passkey-destination", "/district/session/v1/s12");
	const button = /** @type {HTMLButtonElement} */ (attach("button", "enroll"));
	const status = attach("div", "status");
	attach("a", "skip");
	installGlobal("navigator", {
		credentials: {
			create: async () => "not-a-credential"
		}
	});
	await importFresh("../../../../tools/district/web/js/pages/passkey-enroll.js?failure");
	button.dispatchEvent(new Event("click"));
	await new Promise(resolve => {
		setImmediate(resolve);
	});
	assert.equal(status.textContent, "Not saved. Try again or open the shell.");
	assert.equal(button.disabled, false);
});
test("registration submits decoded options and encoded attestation", async () => {
	fakeWindow();
	/** @type {{url:string,body:object}[]} */
	const posts = [];
	installGlobal("fetch", async ( /** @type {string} */ url, /** @type {RequestInit} */ init) => {
		posts.push({
			url: String(url),
			body: JSON.parse(String(init.body))
		});
		return {
			ok: true,
			status: 200
		};
	});
	/** @type {object|undefined} */
	let options;
	installGlobal("navigator", {
		credentials: {
			create: async ( /** @type {{publicKey:object}} */ request) => {
				options = request.publicKey;
				return new FakeCredential({
					rawId: new Uint8Array([9, 8, 7]),
					response: {
						attestationObject: new Uint8Array([1]).buffer,
						clientDataJSON: new Uint8Array([2]).buffer
					}
				});
			}
		}
	});
	const registered = await registerPasskey({
		request_id: "request-13",
		options: {
			challenge: "YQ",
			rp: {
				name: "District"
			},
			user: {
				id: "Ag",
				name: "u",
				displayName: "u"
			},
			pubKeyCredParams: [],
			excludeCredentials: [{
				id: "Aw",
				type: "public-key"
			}]
		}
	});
	assert.equal(registered, true);
	const key = /** @type {{challenge:ArrayBuffer,user:{id:ArrayBuffer},excludeCredentials:{id:ArrayBuffer}[]}} */ ( /** @type {unknown} */ (options));
	assert.deepEqual([...new Uint8Array(key.challenge)], [97], "the challenge is decoded from base64url");
	assert.deepEqual([...new Uint8Array(key.user.id)], [2]);
	const [excluded] = key.excludeCredentials;
	assert.ok(excluded);
	assert.deepEqual([...new Uint8Array(excluded.id)], [3]);
	assert.equal(posts[0]?.url, "/passkey/register");
	const body = /** @type {{request_id:string,credential:{rawId:string,response:{transports:unknown[]}}}} */ (posts[0]?.body);
	assert.equal(body.request_id, "request-13");
	assert.equal(body.credential.rawId, "CQgH");
	assert.deepEqual(body.credential.response.transports, [], "missing transports become an empty list");
});
test("authentication submits the assertion and returns the session", async () => {
	fakeWindow();
	/** @type {{url:string,body:object}[]} */
	const posts = [];
	installGlobal("fetch", async ( /** @type {string} */ url, /** @type {RequestInit} */ init) => {
		posts.push({
			url: String(url),
			body: JSON.parse(String(init.body))
		});
		return {
			ok: true,
			status: 200,
			json: async () => ({
				authenticated: true,
				url: "/district/session/v1/s14"
			})
		};
	});
	installGlobal("navigator", {
		credentials: {
			get: async () => new FakeCredential({
				response: {
					authenticatorData: new Uint8Array([1]).buffer,
					clientDataJSON: new Uint8Array([2]).buffer,
					signature: new Uint8Array([3]).buffer,
					userHandle: null
				}
			})
		}
	});
	const session = await authenticatePasskey("request-14", {
		challenge: "YQ",
		rpId: "district.example",
		allowCredentials: [{
			id: "Ag",
			type: "public-key"
		}],
		timeout: 1,
		userVerification: "required",
		extensions: {}
	});
	assert.deepEqual(session, {
		authenticated: true,
		url: "/district/session/v1/s14"
	});
	const body = /** @type {{request_id:string,credential:{response:{userHandle:unknown}}}} */ (posts[0]?.body);
	assert.equal(body.request_id, "request-14");
	assert.equal(body.credential.response.userHandle, null, "a missing user handle stays null");
});
test("unsupported or unusual answers fail closed", async () => {
	const {
		window
	} = fakeWindow();
	delete /** @type {{PublicKeyCredential?: unknown}} */(window).PublicKeyCredential;
	assert.equal(await authenticatePasskey("request-15", {
		challenge: "YQ",
		allowCredentials: []
	}), null, "without WebAuthn there is nothing to verify");
	assert.equal(await registerPasskey({
		request_id: "request-15",
		options: {
			challenge: "YQ",
			rp: {
				name: "District"
			},
			user: {
				id: "AQ",
				name: "u",
				displayName: "u"
			},
			pubKeyCredParams: [],
			excludeCredentials: []
		}
	}), false, "without WebAuthn nothing is registered");
	/** @type {{PublicKeyCredential?: unknown}} */
	(window).PublicKeyCredential = FakeCredential;
	installGlobal("navigator", {
		credentials: {
			get: async () => "not-a-credential",
			create: async () => "not-a-credential"
		}
	});
	assert.equal(await authenticatePasskey("request-15", {
		challenge: "YQ",
		allowCredentials: []
	}), null, "a non-credential answer is rejected");
	assert.equal(await registerPasskey({
		request_id: "request-15",
		options: {
			challenge: "YQ",
			rp: {
				name: "District"
			},
			user: {
				id: "AQ",
				name: "u",
				displayName: "u"
			},
			pubKeyCredParams: [],
			excludeCredentials: []
		}
	}), false);
	installGlobal("navigator", {
		credentials: {
			get: async () => new FakeCredential({
				response: {
					authenticatorData: new Uint8Array([1]).buffer,
					clientDataJSON: new Uint8Array([2]).buffer,
					signature: new Uint8Array([3]).buffer,
					userHandle: null
				}
			})
		}
	});
	installGlobal("fetch", async () => ({
		ok: false,
		status: 403
	}));
	assert.equal(await authenticatePasskey("request-15", {
		challenge: "YQ",
		allowCredentials: []
	}), null, "a refused verification posts nothing useful");
});
