/** Gap-aware sample summaries adapted to the single shared resource widget. */
import {MonitorIcons} from "./icons.js";
import {ResourceWidget} from "./resource-widget.js";
class ResourceSamples {
  /**
   * Summarize bounded reported values, preserving missing endpoints and zero.
   * @param {unknown} input Reported sample array.
   * @returns {{points:(number|null)[],count:number,peak:number|null,average:number|null,change:number|null,current:number|null}} Bounded summary.
   */
  static summarize=input=>{const points=(Array.isArray(input)?input.slice(-120):[]).map(value=>typeof value==="number"&&Number.isFinite(value)&&value>=0?value:null);const values=points.flatMap(value=>value===null?[]:[value]);const first=points[0];const current=points.at(-1)??null;return {points,count:values.length,peak:values.length?Math.max(...values):null,average:values.length?values.reduce((sum,value)=>sum+value,0)/values.length:null,change:first!==undefined&&first!==null&&current!==null?current-first:null,current};};
  /**
   * Adapt untimed observations without inventing timestamps or an alternate UI.
   * @param {Document} doc Host document.
   * @param {HTMLElement} host Widget parent.
   * @param {string} title Metric name.
   * @param {unknown} input Reported sample history.
   * @param {(value:number)=>string} format Adapter-owned unit formatter.
   * @param {string} icon Metric identifier.
   * @param {string} historyHref Optional historical drill-down.
   * @returns {ResourceWidget} Mounted component instance.
   */
  static render=(doc,host,title,input,format,icon="cpu",historyHref="")=>{
    const stats=ResourceSamples.summarize(input);const metric=title.toLowerCase().includes("memory")?"memory":icon;
    /** Format only actual measurements. @param {number|null} value Observed value. @returns {string} Display label. */
    const label=value=>value===null?"—":format(value);
    const svg=doc.createElementNS(MonitorIcons.namespace,"svg");svg.setAttribute("viewBox","0 0 100 40");svg.setAttribute("preserveAspectRatio","none");svg.setAttribute("role","img");svg.setAttribute("aria-label",`${title}: ${stats.count} measured samples; ${stats.points.length-stats.count} gaps. Sample timing unavailable.`);
    const peak=Math.max(1,stats.peak??0);
    /** @type {string[]} */ let segment=[];
    /** Draw only one contiguous measured segment. @returns {void} Appends observed geometry. */
    const flush=()=>{if(!segment.length)return;const line=doc.createElementNS(MonitorIcons.namespace,"polyline");line.setAttribute("points",segment.join(" "));line.setAttribute("vector-effect","non-scaling-stroke");if(segment.length>1){const area=doc.createElementNS(MonitorIcons.namespace,"polygon");area.setAttribute("points",`${segment[0]?.split(",")[0]},40 ${segment.join(" ")} ${segment.at(-1)?.split(",")[0]},40`);svg.append(area);}svg.append(line);segment=[];};
    stats.points.forEach((value,index)=>{if(value===null){flush();return;}segment.push(`${stats.points.length<=1?50:index/(stats.points.length-1)*100},${38-value/peak*34}`);});flush();
    return new ResourceWidget(doc,host,{title,metric,selectedLabel:"Current",summaryLabel:"Loaded samples",selectedStats:[["Latest",label(stats.current)],["Samples",String(stats.count)],["Gaps",String(stats.points.length-stats.count)]],summaryStats:[["Peak",label(stats.peak)],["Average",label(stats.average)],["Change",label(stats.change)]],plot:svg,href:historyHref});
  };
}
export {ResourceSamples};
