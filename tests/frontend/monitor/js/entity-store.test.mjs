/** Canonical identities, relationship queries and transactional UI events. */
import assert from "node:assert/strict";
import test from "node:test";
import {EventBus} from "../../../../frontend/monitor/web/js/event-bus.js";
import {EntityStore} from "../../../../frontend/monitor/web/js/entity-store.js";
import {MonitorModel} from "../../../../frontend/monitor/web/js/monitor-model.js";

test("one batch reports every changed identity after the graph is coherent",()=>{
  const store=new EntityStore();const events=[];
  const stop=store.bus.subscribe("entities.changed",event=>{events.push(event);assert.ok(store.get({kind:"session",id:"demo-1"}));assert.ok(store.get({kind:"command",id:"cmd-1"}));});
  store.transaction(()=>{store.upsert({kind:"session",id:"demo-1",attributes:{name:"Session"}});store.upsert({kind:"command",id:"cmd-1",relations:{session:[{kind:"session",id:"demo-1"}]}});});
  assert.equal(events.length,1);
  const payload=/** @type {{references:{kind:string,id:string}[]}} */(events[0]);
  assert.deepEqual(payload.references.map(ref=>ref.kind),["session","command"]);
  assert.strictEqual(store.related({kind:"command",id:"cmd-1"},"session")[0],store.get({kind:"session",id:"demo-1"}));
  stop();
});

test("failed nested transactions restore data, references, view and queued notifications",()=>{
  const store=new EntityStore();const first=store.upsert({kind:"session",id:"demo-1",attributes:{name:"Original"}});const revision=store.revision;const events=[];store.bus.subscribe("entities.changed",event=>events.push(event));store.bus.subscribe("view.changed",event=>events.push(event));
  assert.throws(()=>store.transaction(()=>{store.upsert({kind:"session",id:"demo-1",attributes:{name:"Changed"}});store.setView({agent:"codex"});store.transaction(()=>{store.upsert({kind:"command",id:"cmd-1",relations:{session:[{kind:"session",id:"demo-1"}]}});throw new Error("rollback");});}),/rollback/u);
  assert.strictEqual(store.get({kind:"session",id:"demo-1"}),first);assert.equal(store.get({kind:"command",id:"cmd-1"}),null);assert.equal(store.view.agent,"");assert.equal(store.revision,revision);assert.deepEqual(events,[]);assert.deepEqual(store.related({kind:"session",id:"demo-1"}),[]);
});

test("attribute ownership is immutable and typed IDs cannot collide",()=>{
  const store=new EntityStore();const attributes={nested:{value:1}};const session=store.upsert({kind:"session",id:"x:y",attributes});attributes.nested.value=9;
  store.upsert({kind:"session:x",id:"y"});assert.equal(store.list("session").length,1);assert.equal(/** @type {{value:number}} */(session.attributes.nested).value,1);assert.ok(Object.isFrozen(session.attributes.nested));
  assert.throws(()=>store.upsert({kind:"session",id:""}),/nonempty/u);
});

test("relationship filtering cannot leak between sibling sessions through a shared agent",()=>{
  const model=new MonitorModel();model.ingest("session",[{id:"demo-1",agent:"codex",state:"EXECUTING"},{id:"demo-2",agent:"codex",state:"IDLE"}]);model.ingest("command",[{command_id:"cmd-1",session_id:"demo-1",exit_code:0},{command_id:"cmd-2",session_id:"demo-2",exit_code:1}]);
  assert.deepEqual(model.records("command",{session:"demo-1"}).map(row=>row.id),["cmd-1"]);assert.equal(model.records("command",{agent:"codex"}).length,2);assert.equal(model.records("command",{state:"success"})[0]?.id,"cmd-1");
  const uri=model.href("commands",{kind:"command",id:"cmd-1"});assert.ok(uri.includes("session=demo-1"));
});

test("aborted and failed listeners do not retain subscriptions or starve other widgets",()=>{
  const failures=[];const bus=new EventBus(error=>failures.push(error));const owner=new AbortController();let count=0;
  bus.subscribe("view",()=>{throw new Error("subscriber failure");});bus.subscribe("view",()=>{count++;},owner.signal);bus.publish("view",{});assert.equal(count,1);assert.equal(failures.length,1);owner.abort();bus.publish("view",{});assert.equal(count,1);bus.destroy();assert.throws(()=>bus.subscribe("view",()=>{}),/destroyed/u);
});
