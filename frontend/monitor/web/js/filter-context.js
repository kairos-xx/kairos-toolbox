/** Visible, navigable relationship filters backed by the shared query model. */
import {MonitorIcons} from "./icons.js";
class FilterContext {
  /**
   * Own one contextual filter region and its controls.
   * @param {Document} doc Host document.
   * @param {HTMLElement} host Region owned by this component.
   * @param {(key:string)=>void} remove Remove one query relationship.
   * @param {(kind:string,id:string)=>string} href Resolve a canonical entity link.
   */
  constructor(doc,host,remove,href) {this.doc=doc;this.host=host;this.remove=remove;this.href=href;}
  /**
   * Render only active relationship constraints, with explicit remove actions.
   * @param {Readonly<Record<string,string>>} filters Shared URL query.
   * @returns {void} Updates the bounded context region.
   */
  update(filters) {
    const fragments=[];
    for(const [key,label,icon]of [["session","Shell","terminal"],["command","Command","code"],["trace","Trace","external"]]){const id=filters[key??""];if(!id||!key||!label||!icon)continue;const chip=this.doc.createElement("span");chip.className="monitor-filter-context-chip";const link=this.doc.createElement("a");link.setAttribute("href",this.href(key,id));link.append(MonitorIcons.create(this.doc,icon),this.doc.createTextNode(`${label} ${id}`));const clear=this.doc.createElement("button");clear.setAttribute("type","button");clear.setAttribute("aria-label",`Remove ${label.toLowerCase()} filter ${id}`);clear.append(MonitorIcons.create(this.doc,"close"));clear.addEventListener("click",()=>this.remove(key));chip.append(link,clear);fragments.push(chip);}
    this.host.replaceChildren(...fragments);this.host.hidden=fragments.length===0;
  }
  /** Release the controls owned by this region. @returns {void} */
  destroy() {this.host.replaceChildren();}
}
export {FilterContext};
