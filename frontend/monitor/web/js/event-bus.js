/** Central, batched publish/subscribe with explicit subscription ownership. */
class EventBus {
  /**
   * Create an isolated event channel for one application instance.
   * @param {(error:unknown)=>void} onError Reports subscriber failures without interrupting other listeners.
   */
  constructor(onError=error=>{console.error(error);}) {
    /** @type {Map<string,Set<(value:unknown)=>void>>} */ this.listeners=new Map();
    /** @type {Map<string,unknown>} */ this.pending=new Map();
    /** @type {Set<()=>void>} */ this.bindings=new Set();
    this.depth=0;this.delivering=false;this.disposed=false;this.onError=onError;
  }
  /**
   * Subscribe until explicitly released or the owner's abort signal fires.
   * @param {string} topic Exact event name.
   * @param {(value:unknown)=>void} listener Event consumer.
   * @param {AbortSignal|null} signal Optional lifecycle owner.
   * @returns {()=>void} Idempotent unsubscribe function.
   */
  subscribe(topic,listener,signal=null) {
    if(this.disposed)throw new Error("Event bus is destroyed");
    if(signal?.aborted)return ()=>{};
    const listeners=this.listeners.get(topic)??new Set();listeners.add(listener);this.listeners.set(topic,listeners);
    const unsubscribe=()=>{listeners.delete(listener);if(!listeners.size)this.listeners.delete(topic);signal?.removeEventListener("abort",unsubscribe);this.bindings.delete(unsubscribe);};
    this.bindings.add(unsubscribe);signal?.addEventListener("abort",unsubscribe,{once:true});return unsubscribe;
  }
  /**
   * Publish the latest value for a topic, coalescing events inside a batch.
   * @param {string} topic Exact event name.
   * @param {unknown} value Event payload, owned by its producer.
   * @param {((previous:unknown,next:unknown)=>unknown)|null} merge Optional producer-owned batch reducer.
   * @returns {void} Notifies interested listeners.
   */
  publish(topic,value,merge=null) {if(this.disposed)return;const next=merge&&this.pending.has(topic)?merge(this.pending.get(topic),value):value;this.pending.set(topic,next);if(!this.depth)this.flush();}
  /**
   * Coalesce notifications while an owner updates related state.
   * @template T
   * @param {()=>T} action Synchronous state update.
   * @returns {T} Action result; this batches notifications rather than rolling back mutations.
   */
  batch(action) {this.depth++;try{return action();}finally{this.depth--;if(!this.depth)this.flush();}}
  /**
   * Publish queued notifications only when a synchronous transaction commits.
   * @template T
   * @param {()=>T} action Transaction body; its owner restores domain state on failure.
   * @returns {T} Committed action result.
   */
  transaction(action) {const previous=new Map(this.pending);this.depth++;try{return action();}catch(error){this.pending=previous;throw error;}finally{this.depth--;if(!this.depth)this.flush();}}
  /** Deliver queued topics with listener isolation and a bounded feedback guard. @returns {void} */
  flush() {
    if(this.delivering||this.disposed)return;this.delivering=true;
    try {let delivered=0;while(this.pending.size){if(++delivered>1024){this.pending.clear();this.onError(new Error("Event feedback exceeded 1024 deliveries"));break;}const item=this.pending.entries().next().value;if(!item)break;const [topic,value]=item;this.pending.delete(topic);const listeners=this.listeners.get(topic);for(const listener of [...listeners??[]]){if(!listeners?.has(listener))continue;try{listener(value);}catch(error){this.onError(error);}}}}finally{this.delivering=false;}
  }
  /** Release every subscription and queued event. @returns {void} */
  destroy() {if(this.disposed)return;this.disposed=true;for(const unsubscribe of [...this.bindings])unsubscribe();this.listeners.clear();this.pending.clear();}
}
export {EventBus};
