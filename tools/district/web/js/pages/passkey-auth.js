"use strict";
import {authenticatePasskey} from "../passkeys.js";
/**
 * Read and parse JSON data from an inert template element.
 *
 * @param {string} id Template identity.
 * @returns {unknown} Parsed JSON value.
 * @throws {Error} If the template element does not exist.
 */
const readData = id => {
  const element = document.getElementById(id);
  if (!(element instanceof HTMLTemplateElement)) throw new Error(`Missing template #${id}`);
  return JSON.parse(element.content.textContent ?? "null");
};
const button = document.getElementById("authenticate");
const status = document.getElementById("status");
const approval = document.getElementById("approval");
if (!(button instanceof HTMLButtonElement) || !(status instanceof HTMLElement) || !(approval instanceof HTMLAnchorElement)) throw new Error("Missing passkey authentication controls.");
const options = /** @type {import("../passkeys.js").RequestOptionsJson} */ (readData("passkey-options"));
const requestId = /** @type {string} */ (readData("passkey-request"));
const sessionId = /** @type {string} */ (readData("passkey-session"));
approval.setAttribute("href", `/district/session/v1/${encodeURIComponent(sessionId)}?code=true`);
button.addEventListener("click", async () => {
  button.disabled = true;
  status.textContent = "Waiting for device verification…";
  try {
    const result = await authenticatePasskey(requestId, options);
    if (result?.authenticated !== true || typeof result.url !== "string") throw new Error("Verification failed.");
    window.location.replace(result.url);
  } catch {
    status.textContent = "Not verified. Try again or use a host code.";
    button.disabled = false;
  }
});
