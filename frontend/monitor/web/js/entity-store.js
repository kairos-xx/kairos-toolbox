/** One normalized identity and relationship graph for every monitor screen. */
import {EventBus} from "./event-bus.js";
/** @typedef {{kind:string,id:string}} EntityRef */
/** @typedef {{kind:string,id:string,attributes:Readonly<Record<string,unknown>>,relations:Readonly<Record<string,readonly EntityRef[]>>}} MonitorEntity */
class EntityStore {
  /**
   * Own a canonical graph and publish batched changes through one event bus.
   * @param {EventBus} bus Application event bus.
   */
  constructor(bus=new EventBus()) {
    this.bus=bus;
    /** @type {Map<string,MonitorEntity>} */ this.entities=new Map();
    /** @type {Map<string,Set<string>>} */ this.reverse=new Map();
    this.revision=0;
    /** @type {Readonly<{session:string,process:string,from:number,to:number,selection:import("./history-model.js").HistorySelection}>|null} */ this.timeline=null;
    /** @type {EntityRef|null} */ this.selection=null;
    /** @type {Readonly<Record<string,string>>} */ this.view=Object.freeze({route:"home",tab:"",query:"",agent:"",session:"",command:"",trace:"",state:"",sort:"cpu"});
  }
  /**
   * Build a collision-safe identity without assuming anything about external IDs.
   * @param {EntityRef} reference Typed entity reference.
   * @returns {string} Internal map key.
   */
  static key=reference=>JSON.stringify([reference.kind,reference.id]);
  /**
   * Freeze a cloned JSON-safe graph so view code cannot mutate canonical data.
   * @template T
   * @param {T} value Cloned value.
   * @param {number} depth Current nesting level.
   * @returns {T} Immutable value.
   */
  static freeze=(value,depth=0)=>{if(depth>32)throw new TypeError("Entity attributes exceed 32 nesting levels");if(value&&typeof value==="object"){for(const child of Object.values(value))EntityStore.freeze(child,depth+1);Object.freeze(value);}return value;};
  /**
   * Restore the entire graph and withhold events if a synchronous update fails.
   * @template T
   * @param {()=>T} action Synchronous graph mutation.
   * @returns {T} Committed result.
   */
  transaction(action) {const entities=new Map(this.entities);const reverse=new Map([...this.reverse].map(([key,sources])=>[key,new Set(sources)]));const revision=this.revision;const selection=this.selection;const view=this.view;const timeline=this.timeline;return this.bus.transaction(()=>{try{return action();}catch(error){this.entities=entities;this.reverse=reverse;this.revision=revision;this.selection=selection;this.view=view;this.timeline=timeline;throw error;}});}
  /**
   * Store one canonical record and maintain forward and reverse references.
   * @param {{kind:string,id:string,attributes?:Record<string,unknown>,relations?:Record<string,EntityRef[]>}} record Normalized entity.
   * @returns {MonitorEntity} The canonical stored record.
   */
  upsert(record) {
    if(!record.kind||!record.id)throw new TypeError("Entities require nonempty kind and ID");
    const attributes=EntityStore.freeze(structuredClone(record.attributes??{}));const relations=EntityStore.freeze(structuredClone(record.relations??{}));
    for(const refs of Object.values(relations))for(const ref of refs)if(!ref.kind||!ref.id)throw new TypeError("Relationships require typed nonempty IDs");
    const key=EntityStore.key(record);const previous=this.entities.get(key);const entity=Object.freeze({kind:record.kind,id:record.id,attributes,relations});
    if(previous&&JSON.stringify(previous)===JSON.stringify(entity))return previous;
    if(previous)this.unlink(key,previous);
    this.entities.set(key,entity);for(const refs of Object.values(relations))for(const ref of refs){const target=EntityStore.key(ref);const sources=this.reverse.get(target)??new Set();sources.add(key);this.reverse.set(target,sources);}
    this.revision++;this.changed({kind:entity.kind,id:entity.id});return entity;
  }
  /**
   * Release reverse edges belonging to one replaced or removed record.
   * @param {string} key Canonical source key.
   * @param {MonitorEntity} entity Previous record.
   * @returns {void} Removes the old edges.
   */
  unlink(key,entity) {for(const refs of Object.values(entity.relations))for(const ref of refs){const target=EntityStore.key(ref);const sources=this.reverse.get(target);sources?.delete(key);if(!sources?.size)this.reverse.delete(target);}}
  /** Publish all changed identities once per batch. @param {EntityRef} reference Changed entity. @returns {void} Queues a coherent change set. */
  changed(reference) {this.bus.publish("entities.changed",Object.freeze({revision:this.revision,references:Object.freeze([Object.freeze({...reference})])}),(previous,next)=>{const a=/** @type {{revision:number,references:EntityRef[]}} */(previous);const b=/** @type {{revision:number,references:EntityRef[]}} */(next);return Object.freeze({revision:b.revision,references:Object.freeze([...new Map([...a.references,...b.references].map(ref=>[EntityStore.key(ref),ref])).values()])});});}
  /**
   * Share one historical time context across all interested widgets.
   * @param {{session:string,process:string,from:number,to:number,selection:import("./history-model.js").HistorySelection}} context Selected identity, window and time.
   * @returns {boolean} Whether a new context was published.
   */
  setTimeline(context) {if(JSON.stringify(context)===JSON.stringify(this.timeline))return false;this.timeline=EntityStore.freeze(structuredClone(context));this.bus.publish("timeline.changed",this.timeline);return true;}
  /**
   * Resolve one reference to the same canonical entity in every view.
   * @param {EntityRef} reference Stable identity.
   * @returns {MonitorEntity|null} Canonical record or an unresolved reference.
   */
  get(reference) {return this.entities.get(EntityStore.key(reference))??null;}
  /**
   * Select entities of one kind in insertion order.
   * @param {string} kind Entity namespace.
   * @returns {MonitorEntity[]} Canonical references, never copied records.
   */
  list(kind) {return [...this.entities.values()].filter(entity=>entity.kind===kind);}
  /**
   * Follow explicit outgoing and incoming graph edges.
   * @param {EntityRef} reference Canonical starting identity.
   * @param {string} kind Optional target kind.
   * @returns {MonitorEntity[]} Unique related canonical entities.
   */
  related(reference,kind="") {const own=this.get(reference);const keys=new Set(this.reverse.get(EntityStore.key(reference))??[]);if(own)for(const refs of Object.values(own.relations))for(const ref of refs)keys.add(EntityStore.key(ref));return [...keys].flatMap(key=>{const entity=this.entities.get(key);return entity&&(!kind||entity.kind===kind)?[entity]:[];});}
  /**
   * Remove stale snapshot members while keeping references explicit, not cascading data loss.
   * @param {string} kind Namespace being refreshed.
   * @param {ReadonlySet<string>} retained IDs still present in that snapshot.
   * @returns {void} Prunes only this snapshot namespace.
   */
  retain(kind,retained) {for(const entity of this.list(kind))if(!retained.has(entity.id)){const key=EntityStore.key(entity);this.unlink(key,entity);this.entities.delete(key);this.revision++;this.changed({kind,id:entity.id});}}
  /**
   * Update the one application selection and publish only real changes.
   * @param {EntityRef|null} reference Selected entity, including an unresolved URL reference.
   * @returns {void} Publishes selection changes.
   */
  select(reference) {if(JSON.stringify(reference)===JSON.stringify(this.selection))return;this.selection=reference?Object.freeze({...reference}):null;this.bus.publish("selection.changed",this.selection);}
  /**
   * Update shared URL-addressable view state in one notification.
   * @param {Record<string,string>} change Route and filter changes.
   * @returns {void} Publishes the coherent next view.
   */
  setView(change) {const next=Object.freeze({...this.view,...change});if(JSON.stringify(next)===JSON.stringify(this.view))return;this.view=next;this.bus.publish("view.changed",next);}
}
export {EntityStore};
