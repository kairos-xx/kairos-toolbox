/** Timestamped selections adapted to the single shared resource component. */
import {HistoryModel} from "./history-model.js";
import {ResourceWidget} from "./resource-widget.js";
/** @typedef {import("./history-model.js").HistoryPoint} HistoryPoint */
/** @typedef {import("./history-model.js").HistorySelection} HistorySelection */
class HistoryResources {
  /**
   * Format a recorded resource measurement without manufacturing unavailable data.
   * @param {string} metric Sensor identifier.
   * @param {number|null} value Actual measured value.
   * @returns {string} Short display value.
   */
  static format=(metric,value)=>value===null?"—":metric==="cpu"?`${value.toFixed(1)}%`:`${(value/1048576).toFixed(0)} MiB`;
  /**
   * Mount a timestamped data adapter through the shared widget API.
   * @param {Document} doc Host document.
   * @param {HTMLElement} host Mount point.
   * @param {{metric:string,title:string,points:HistoryPoint[],plot:SVGSVGElement,active:boolean,choose:()=>void}} options Recorded metric and behavior.
   * @returns {ResourceWidget} Owned component instance.
   */
  static render=(doc,host,options)=>{
    const {metric,title,points,plot,active,choose}=options;const all=HistoryModel.summary(points);const first=points[0]?.max;const last=points.at(-1)?.max;
    return new ResourceWidget(doc,host,{title,metric,selectedLabel:"At cursor",summaryLabel:"Loaded window",selectedStats:[["Value","—"],["Minimum","—"],["Maximum","—"],["Buckets","0"]],summaryStats:[["Peak",HistoryResources.format(metric,all.peak)],["Average",HistoryResources.format(metric,all.average)],["Change",HistoryResources.format(metric,typeof first==="number"&&typeof last==="number"?last-first:null)],["Buckets",String(all.count)]],plot,active,choose});
  };
  /**
   * Patch selected values through widget APIs; never rebuild feature-specific DOM.
   * @param {Map<string,ResourceWidget>} widgets Mounted instrument instances.
   * @param {Map<string,HistoryPoint[]>} series Recorded buckets by metric.
   * @param {HistorySelection} selection Shared cursor or span.
   * @returns {void} Updates selected values in place.
   */
  static update=(widgets,series,selection)=>{for(const [metric,widget]of widgets){const selected=HistoryModel.summary(HistoryModel.selected(series.get(metric)??[],selection));widget.setSelection(selection.kind==="span"?"Span average":"At cursor",[["Value",HistoryResources.format(metric,selected.average)],["Minimum",HistoryResources.format(metric,selected.low)],["Maximum",HistoryResources.format(metric,selected.peak)],["Buckets",String(selected.count)]]);widget.root.setAttribute("title",selection.kind==="span"?"Averages use retained bucket maxima; min/max retain the bucket envelope.":"Cursor values use the nearest measured bucket; no interpolation.");}};
}
export {HistoryResources};
