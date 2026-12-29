/** The single DOM and styling owner for every monitor resource instrument. */
import {MonitorIcons} from "./icons.js";
/** @typedef {[string,string]} ResourceStat */
/** @typedef {{title:string,metric:string,selectedLabel:string,summaryLabel:string,selectedStats:ResourceStat[],summaryStats:ResourceStat[],plot:SVGSVGElement,active?:boolean,href?:string,choose?:(()=>void)|null}} ResourceWidgetData */
class ResourceWidget {
  /**
   * Mount a resource instrument and own its subsequent updates.
   * @param {Document} doc Host document.
   * @param {HTMLElement} host Mount point owned by the caller.
   * @param {ResourceWidgetData} data Explicit display model; no transport dependency.
   */
  constructor(doc,host,data) {
    this.doc=doc;this.root=doc.createElement("section");this.root.className="monitor-resource-widget";this.disposed=false;
    ResourceWidget.install(doc);host.append(this.root);this.update(data);
  }
  /**
   * Install the component's local stylesheet once per document.
   * @param {Document} doc Host document.
   * @returns {void} Registers the shared styles.
   */
  static install=doc=>{if(doc.getElementById("monitor-resource-widget-styles"))return;const link=doc.createElement("link");link.id="monitor-resource-widget-styles";link.setAttribute("rel","stylesheet");link.setAttribute("href","/monitor-assets/css/resource-widget.css");(doc.head??doc.body).append(link);};
  /**
   * Create an inert text element.
   * @param {string} tag Element name.
   * @param {string} text Literal label.
   * @param {string} kind Component-owned CSS class.
   * @returns {HTMLElement} Safe element.
   */
  node(tag,text="",kind="") {const element=this.doc.createElement(tag);element.textContent=text;element.className=kind;return element;}
  /**
   * Replace the display model atomically, retaining one markup contract.
   * @param {ResourceWidgetData} data Explicit resource instrument model.
   * @returns {void} Updates the mounted instrument.
   */
  update(data) {
    if(this.disposed)throw new Error("Cannot update a destroyed resource widget");
    if(!data.title||!Array.isArray(data.selectedStats)||!Array.isArray(data.summaryStats))throw new TypeError("Resource widgets require a title and two stat tables");
    if(data.href&&!(data.href.startsWith("#/")||data.href.startsWith("/")&&!data.href.startsWith("//")))throw new TypeError("Resource history links must be same-origin routes");
    this.root.setAttribute("data-metric",data.metric);this.root.setAttribute("data-tone",data.metric);this.root.setAttribute("data-active",String(data.active===true));this.root.setAttribute("aria-label",`${data.title} resource observations`);
    this.root.style.setProperty("--dynamic-resource-rows",String(Math.max(1,data.selectedStats.length,data.summaryStats.length)));
    const header=this.node("header","","monitor-resource-heading");const leading=this.node("span",data.selectedLabel,"monitor-resource-selection-title");const title=this.node("h3");
    const caption=this.node(data.href?"a":data.choose?"button":"span",data.title,"monitor-resource-title");caption.prepend(MonitorIcons.create(this.doc,data.metric));if(data.href)caption.setAttribute("href",data.href);if(data.choose){caption.setAttribute("aria-pressed",String(data.active===true));caption.addEventListener("click",data.choose);}title.append(caption);header.append(leading,title,this.node("span",data.summaryLabel,"monitor-resource-window-title"));
    const body=this.node("div","","monitor-resource-body");
    /** Build one aligned definition list. @param {ResourceStat[]} fields Formatted rows. @param {string} scope Measurement scope. @returns {HTMLElement} Table. */
    const table=(fields,scope)=>{const list=this.node("dl","","monitor-resource-stats");list.setAttribute("data-scope",scope);for(const [label,value]of fields){const row=this.node("div");const output=this.node("dd",value);output.setAttribute("data-field",label);row.append(this.node("dt",label),output);list.append(row);}return list;};
    const chart=this.node("div","","monitor-resource-chart");if(data.href){const link=this.node("a","","monitor-resource-open");link.setAttribute("href",data.href);link.setAttribute("aria-label",`Open ${data.title} history`);link.append(data.plot);chart.append(link);}else chart.append(data.plot);
    body.append(table(data.selectedStats,"selected"),chart,table(data.summaryStats,"window"));this.root.replaceChildren(header,body);
  }
  /**
   * Update only the selected-time fields; window statistics and plot stay mounted.
   * @param {string} label Measurement-scope label.
   * @param {ResourceStat[]} stats Formatted selected values.
   * @returns {void} Patches the existing instrument.
   */
  setSelection(label,stats) {if(this.disposed)return;const title=this.root.querySelector(".monitor-resource-selection-title");if(title)title.textContent=label;const values=new Map(stats);for(const output of this.root.querySelectorAll('[data-scope="selected"] dd'))output.textContent=values.get(output.getAttribute("data-field")??"")??"—";}
  /** Remove owned DOM and make subsequent updates fail explicitly. @returns {void} */
  destroy() {this.root.remove();this.disposed=true;}
}
export {ResourceWidget};
