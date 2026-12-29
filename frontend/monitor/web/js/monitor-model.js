/** Wire adapters and relational selectors over the application entity graph. */
import {EntityStore} from "./entity-store.js";
import {StateCatalog} from "./state-catalog.js";
/** @typedef {import("./entity-store.js").EntityRef} EntityRef */
/** @typedef {import("./entity-store.js").MonitorEntity} MonitorEntity */
class MonitorModel extends EntityStore {
  constructor() {
    super();
    this.bus.batch(()=>{for(const [id,definition]of Object.entries(StateCatalog.all()))this.upsert({kind:"state",id,attributes:{...definition}});});
  }
  /**
   * Normalize source DTOs once, registering explicit relationships by typed ID.
   * @param {string} kind Entity namespace.
   * @param {Record<string,unknown>[]} rows Source records with stable IDs.
   * @returns {void} Publishes one coherent graph change.
   */
  ingest(kind,rows) {
    const prepared=rows.map(row=>{const id=String(kind==="command"?row.command_id??row.id??"":kind==="request"?row.request_id??row.id??"":kind==="process"?row.key??row.id??"":row.id??"");if(!id)throw new TypeError(`${kind} record is missing its stable ID`);
      /** @type {Record<string,EntityRef[]>} */ const relations={};
      /** Attach only an explicitly supplied identity. @param {string} relation Edge name. @param {string} target Entity kind. @param {unknown} value Target ID. @returns {void} Adds a typed reference. */
      const ref=(relation,target,value)=>{if(typeof value==="string"&&value)relations[relation]=[{kind:target,id:value}];};
      ref("agent","agent",row.agent??row.provider??row.client);ref("session","session",row.session_id??row.sessionId??row.session);ref("command","command",row.command_id&&kind!=="command"?row.command_id:null);ref("registration","hook",row.registration_id);ref("trace","trace",row.trace_id);ref("conversation","conversation",row.agentSession);ref("state","state",StateCatalog.id(row.state??row.result??row.outcome??(kind==="command"?(row.exit_code===null?"executing":row.exit_code===0?"success":typeof row.exit_code==="number"?"failed":"unknown"):"unknown")));
      const omit=new Set(["id","key","command_id","request_id","session_id","sessionId","session","agent","provider","client","trace_id","registration_id","agentSession","state"]);
      const attributes=Object.fromEntries(Object.entries(row).filter(([key])=>!omit.has(key)));return {kind,id,attributes,relations};});
    this.transaction(()=>{for(const entity of prepared){for(const refs of Object.values(entity.relations))for(const ref of refs)if(["agent","trace","conversation"].includes(ref.kind)&&!this.get(ref))this.upsert({...ref,attributes:{label:ref.id}});this.upsert(entity);}});
  }
  /**
   * Derive a compatibility projection from the graph, never a second state store.
   * @param {MonitorEntity} entity Canonical record.
   * @returns {Record<string,unknown>} Display projection with source field aliases.
   */
  project(entity) {
    /** Resolve an explicit outgoing reference. @param {string} name Edge name. @returns {string} Target ID or empty value. */
    const id=name=>entity.relations[name]?.[0]?.id??"";
    const session=id("session");const ownAgent=id("agent");const agent=ownAgent||this.get({kind:"session",id:session})?.relations.agent?.[0]?.id||"";
    const row={...entity.attributes,id:entity.id,agent,provider:agent,client:agent,state:id("state").toUpperCase(),agentSession:id("conversation"),trace_id:id("trace"),registration_id:id("registration"),session_id:session,sessionId:session,session};
    if(entity.kind==="command")return {...row,command_id:entity.id};
    if(entity.kind==="request")return {...row,request_id:entity.id};
    if(entity.kind==="process")return {...row,key:entity.id};
    return row;
  }
  /**
   * Follow only forward relationships when matching a filter, preventing sibling leakage.
   * @param {MonitorEntity} entity Candidate record.
   * @param {EntityRef} target Filter identity.
   * @returns {boolean} Whether an explicit relationship path reaches the target.
   */
  reaches(entity,target) {
    const wanted=EntityStore.key(target);const queue=[entity];const visited=new Set();while(queue.length){const current=queue.shift();if(!current)break;const key=EntityStore.key(current);if(key===wanted)return true;if(visited.has(key))continue;visited.add(key);for(const refs of Object.values(current.relations))for(const ref of refs){if(EntityStore.key(ref)===wanted)return true;const next=this.get(ref);if(next&&!visited.has(EntityStore.key(next)))queue.push(next);}}return false;
  }
  /**
   * Apply shared text and relationship filters to one entity kind.
   * @param {string} kind Target entity namespace.
   * @param {Readonly<Record<string,string>>} filters URL-addressable shared filters.
   * @returns {Record<string,unknown>[]} Projections of matching canonical entities.
   */
  records(kind,filters={}) {
    const targets=Object.entries(filters).filter(([name,value])=>Boolean(value)&&["agent","session","command","trace","state"].includes(name)).map(([name,id])=>({kind:name,id:name==="state"?StateCatalog.id(id):id}));
    return this.list(kind).filter(entity=>targets.every(target=>this.reaches(entity,target))).map(entity=>this.project(entity)).filter(row=>!filters.query||JSON.stringify(row).toLowerCase().includes(filters.query.toLowerCase()));
  }
  /**
   * Build links that retain a typed entity's actual relationship context.
   * @param {string} route Destination panel.
   * @param {EntityRef} reference Destination identity.
   * @returns {string} Same-origin hash route with canonical query IDs.
   */
  href(route,reference) {const query=new URLSearchParams({id:reference.id});const entity=this.get(reference);for(const name of ["agent","session","command","trace"]){const id=entity?.relations[name]?.[0]?.id;if(id&&!(name==="command"&&reference.kind==="command"))query.set(name,id);}return `#/${route}?${query}`;}
}
export {MonitorModel};
