"use strict";
import {registerPasskey} from "../passkeys.js";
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
const button = document.getElementById("enroll");
const status = document.getElementById("status");
const skip = document.getElementById("skip");
if (!(button instanceof HTMLButtonElement) || !(status instanceof HTMLElement) || !(skip instanceof HTMLAnchorElement)) throw new Error("Missing passkey enrollment controls.");
const registration = /** @type {import("../passkeys.js").PasskeyRegistration} */ (readData("passkey-registration"));
const destination = /** @type {string} */ (readData("passkey-destination"));
skip.setAttribute("href", destination);
button.addEventListener("click", async () => {
  button.disabled = true;
  status.textContent = "Waiting for device verification…";
  try {
    if (!await registerPasskey(registration)) throw new Error("Registration failed.");
    window.location.replace(destination);
  } catch {
    status.textContent = "Not saved. Try again or open the shell.";
    button.disabled = false;
  }
});
