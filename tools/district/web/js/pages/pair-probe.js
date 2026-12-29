"use strict";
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
const requestId = /** @type {string} */ (readData("pair-request"));
const sessionId = /** @type {string} */ (readData("pair-session"));
const invitationId = /** @type {string|null} */ (readData("pair-invitation"));
window.setInterval(async () => {
  const query = new URLSearchParams({request_id: requestId, session: sessionId});
  if (invitationId) query.set("invitation", invitationId);
  const response = await fetch(`/pair-approval?${query}`, {cache: "no-store"});
  const result = await response.json();
  if (result.approved === true) window.location.replace(result.url);
}, 1000);
