/** Shared status identities, labels and visual meaning for every entity view. */
/** @type {Readonly<Record<string,Readonly<{label:string,tone:string}>>>} */
const states=Object.freeze({executing:Object.freeze({label:"Executing",tone:"positive"}),idle:Object.freeze({label:"Idle",tone:"warning"}),dead:Object.freeze({label:"Dead",tone:"negative"}),success:Object.freeze({label:"Success",tone:"positive"}),failed:Object.freeze({label:"Failed",tone:"negative"}),error:Object.freeze({label:"Error",tone:"negative"}),blocked:Object.freeze({label:"Blocked",tone:"negative"}),allowed:Object.freeze({label:"Allowed",tone:"positive"}),enabled:Object.freeze({label:"Enabled",tone:"positive"}),exited:Object.freeze({label:"Exited",tone:"neutral"}),unknown:Object.freeze({label:"Unknown",tone:"neutral"})});
class StateCatalog {
  /**
   * Normalize transport spellings to one stable status identity.
   * @param {unknown} value Wire status.
   * @returns {string} Canonical status ID.
   */
  static id=value=>{const key=String(value??"unknown").toLowerCase();return key==="tool_error"?"error":key==="running"?"executing":key==="ok"||key==="succeeded"?"success":states[key]?key:"unknown";};
  /**
   * Resolve one immutable status definition.
   * @param {unknown} value Status identity or transport spelling.
   * @returns {Readonly<{label:string,tone:string}>} Shared label and meaning.
   */
  static get=value=>states[StateCatalog.id(value)]??states.unknown;
  /**
   * Enumerate the application status catalog.
   * @returns {typeof states} Immutable catalog.
   */
  static all=()=>states;
}
export {StateCatalog};
