/** Single status badge renderer backed by the shared status catalog. */
import {StateCatalog} from "./state-catalog.js";
class StateBadge {
  /**
   * Render one canonical label, state identity and tone.
   * @param {Document} doc Owner document.
   * @param {unknown} value Transport status or canonical identity.
   * @returns {HTMLElement} Consistent noninteractive status component.
   */
  static render=(doc,value)=>{const definition=StateCatalog.get(value);const badge=doc.createElement("span");badge.className="monitor-state-badge";badge.textContent=definition.label;badge.setAttribute("data-status",StateCatalog.id(value));badge.setAttribute("data-tone",definition.tone);return badge;};
}
export {StateBadge};
