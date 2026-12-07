'use strict';
// Runs the page script from site/index.template.html against a minimal
// stand-in DOM, then one scenario inside the same context, and prints what
// happened as JSON. Invoked by tests/unit/test_site_script.py:
//
//   node site_script_runner.js <page-script.js> <scenario.js> <ok|blocked> [seed-json] [static-ids-json]
//
// The stand-in implements only what the page script touches: getElementById
// (created on first request), querySelector(All) over the children of a
// test-built tree, classList, innerHTML as a plain string, events, and stubs
// for Audio, fetch and localStorage ("blocked" makes every storage access
// throw, as a sandboxed or cross-origin frame does). Markup the page builds
// with innerHTML stays a string; a scenario that needs to drive a control
// builds its own element tree with test.element() and mounts it.
//
// The scenario is the body of an async function. It runs in the page's
// context, so it can read the page's own state (PERSONAS, chatHistory, the
// `audio` binding, ...) and call its functions. Whatever it returns is
// reported, along with the Audio and fetch call logs.

const fs = require('fs');
const vm = require('vm');

const [pageScriptPath, scenarioPath, storageMode, seedJson, staticIdsJson] = process.argv.slice(2);

// ── elements ──

function matchesSimple(el, selector) {
  // One compound selector: a tag, #id, .class and [attr="value"] parts, in any
  // order and combination.
  const part = /([a-z]+)|(#[\w-]+)|(\.[\w-]+)|\[([\w-]+)="([^"]*)"\]/iy;
  let position = 0;
  while (position < selector.length) {
    part.lastIndex = position;
    const m = part.exec(selector);
    if (!m) throw new Error('unsupported selector: ' + selector);
    if (m[1] && el.tagName !== m[1].toUpperCase()) return false;
    if (m[2] && el.id !== m[2].slice(1)) return false;
    if (m[3] && !el.classList.contains(m[3].slice(1))) return false;
    if (m[4]) {
      const actual = m[4].startsWith('data-')
        ? el.dataset[m[4].slice(5).replace(/-([a-z])/g, (_match, letter) => letter.toUpperCase())]
        : el.attrs[m[4]];
      if (actual !== m[5]) return false;
    }
    position = part.lastIndex;
  }
  return true;
}

function matches(el, selector) {
  const parts = selector.trim().split(/\s+/);
  if (!matchesSimple(el, parts.pop())) return false;
  let node = el.parentNode;
  for (const part of parts.reverse()) {
    while (node && !matchesSimple(node, part)) node = node.parentNode;
    if (!node) return false;
    node = node.parentNode;
  }
  return true;
}

class Element {
  constructor(tag, classes, id) {
    this.tagName = String(tag).toUpperCase();
    this.id = id || '';
    this.dataset = {};
    this.attrs = {};
    this.style = {};
    this.value = '';
    this.disabled = false;
    this.title = '';
    this.hidden = false;
    this.scrollTop = 0;
    this.scrollHeight = 0;
    this._text = '';
    this._html = '';
    this.children = [];
    this.parentNode = null;
    this.listeners = {};
    const set = new Set(String(classes || '').split('.').filter(Boolean));
    this.classList = {
      add: (...c) => c.forEach((x) => set.add(x)),
      remove: (...c) => c.forEach((x) => set.delete(x)),
      toggle: (x, force) => {
        const on = force === undefined ? !set.has(x) : !!force;
        if (on) set.add(x);
        else set.delete(x);
        return on;
      },
      contains: (x) => set.has(x),
      _values: () => [...set].sort(),
    };
  }
  get innerHTML() {
    return this._html;
  }
  set innerHTML(value) {
    this._html = String(value);
    this.children = []; // children born from innerHTML are opaque to tests
  }
  get textContent() {
    return this._text;
  }
  set textContent(value) {
    this._text = String(value);
  }
  setAttribute(name, value) {
    this.attrs[name] = String(value);
    if (name === 'id') this.id = String(value);
    if (name.startsWith('data-')) this.dataset[name.slice(5)] = String(value);
  }
  getAttribute(name) {
    return name in this.attrs ? this.attrs[name] : null;
  }
  removeAttribute(name) {
    delete this.attrs[name];
  }
  appendChild(child) {
    child.parentNode = this;
    this.children.push(child);
    return child;
  }
  remove() {
    if (!this.parentNode) return;
    this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
    this.parentNode = null;
  }
  get nextElementSibling() {
    const siblings = this.parentNode ? this.parentNode.children : [];
    return siblings[siblings.indexOf(this) + 1] || null;
  }
  querySelectorAll(selector) {
    const found = [];
    const walk = (el) => {
      for (const child of el.children) {
        if (matches(child, selector)) found.push(child);
        walk(child);
      }
    };
    walk(this);
    return found;
  }
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }
  closest(selector) {
    let node = this;
    while (node) {
      if (matchesSimple(node, selector)) return node;
      node = node.parentNode;
    }
    return null;
  }
  addEventListener(type, fn) {
    (this.listeners[type] = this.listeners[type] || []).push(fn);
  }
  removeEventListener(type, fn) {
    this.listeners[type] = (this.listeners[type] || []).filter((f) => f !== fn);
  }
  listenerCount(type) {
    return (this.listeners[type] || []).length;
  }
  emit(type) {
    (this.listeners[type] || []).slice().forEach((fn) => fn({ type }));
  }
  focus() {
    this.focused = true;
  }
  scrollIntoView() {}
}

const root = new Element('body');

function findInTree(el, id) {
  if (el.id === id) return el;
  for (const child of el.children) {
    const found = findInTree(child, id);
    if (found) return found;
  }
  return null;
}

// Every id the page's markup declares is registered up front (the test passes
// them, read from the template), as children of the document root. Anything
// else is null until it is put in the tree, as in a browser — the page relies
// on that to ask whether the typing indicator already exists.
for (const id of JSON.parse(staticIdsJson || '[]')) root.appendChild(new Element('div', '', id));

const document = {
  documentElement: new Element('html'),
  getElementById: (id) => findInTree(root, id),
  querySelectorAll: (selector) => root.querySelectorAll(selector),
  querySelector: (selector) => root.querySelector(selector),
  createElement: (tag) => new Element(tag),
};

// ── storage ──

function makeStorage(mode, seed) {
  const map = new Map(Object.entries(seed || {}));
  const log = [];
  if (mode === 'blocked') {
    const blocked = () => {
      const err = new Error('Access to storage is not allowed from this context');
      err.name = 'SecurityError';
      throw err;
    };
    return {
      getItem: blocked,
      setItem: blocked,
      log,
    };
  }
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => {
      map.set(key, String(value));
      log.push([key, String(value)]);
    },
    log,
    entries: () => Object.fromEntries(map),
  };
}

// ── Audio / fetch stubs ──

const audioLog = [];
const fetchLog = [];

class AudioStub {
  constructor(src) {
    this.src = src;
    this.currentTime = 0;
    this.duration = 180;
    this.paused = true;
    this.calls = [];
    this.listeners = {};
    AudioStub.instances.push(this);
    audioLog.push(['new', src]);
  }
  play() {
    this.calls.push('play');
    this.paused = false;
    audioLog.push(['play', this.src]);
    return AudioStub.playResult ? AudioStub.playResult() : Promise.resolve();
  }
  pause() {
    this.calls.push('pause');
    this.paused = true;
    audioLog.push(['pause', this.src]);
  }
  load() {
    this.calls.push('load');
    audioLog.push(['load', this.src]);
  }
  removeAttribute(name) {
    if (name === 'src') this.src = '';
  }
  addEventListener(type, fn) {
    (this.listeners[type] = this.listeners[type] || []).push(fn);
  }
  emit(type) {
    (this.listeners[type] || []).slice().forEach((fn) => fn({ type }));
  }
}
AudioStub.instances = [];
AudioStub.playResult = null;

let fetchResponder = null;
const fetchStub = (url, init) => {
  const call = { url, method: init.method, headers: init.headers, body: JSON.parse(init.body) };
  fetchLog.push(call);
  return fetchResponder ? fetchResponder(call) : Promise.resolve({ ok: true, status: 200, json: async () => ({}) });
};

// ── run ──

const storage = makeStorage(storageMode, JSON.parse(seedJson || '{}'));
const sandbox = {
  console,
  document,
  window: {
    scrollTo() {},
    matchMedia: () => ({ matches: false }),
    // Page-level listeners, kept so a scenario can fire them (a resize).
    addEventListener(type, fn) {
      (this.listeners[type] = this.listeners[type] || []).push(fn);
    },
    listeners: {},
  },
  localStorage: storage,
  Audio: AudioStub,
  fetch: fetchStub,
  // The demo-mode pause is 0.8-1.6 s of real time; fire it at once.
  setTimeout: (fn) => setImmediate(fn),
  test: {
    element: (tag, classes, id) => new Element(tag, classes, id),
    mount: (el) => root.appendChild(el),
    byId: (id) => document.getElementById(id),
    audioInstances: AudioStub.instances,
    setPlayResult: (fn) => {
      AudioStub.playResult = fn;
    },
    setFetchResponder: (fn) => {
      fetchResponder = fn;
    },
    storageEntries: () => (storage.entries ? storage.entries() : null),
    storageLog: () => storage.log,
    // The live call logs, for a scenario that needs to inspect them mid-flight.
    fetchLog,
    audioLog,
  },
};
vm.createContext(sandbox);

vm.runInContext(fs.readFileSync(pageScriptPath, 'utf8'), sandbox, { filename: 'page.js' });
const scenario = fs.readFileSync(scenarioPath, 'utf8');
vm.runInContext(`(async () => { ${scenario}\n})()`, sandbox, { filename: 'scenario.js' }).then(
  (result) => {
    process.stdout.write(JSON.stringify({ result, audio: audioLog, fetch: fetchLog }));
  },
  (error) => {
    process.stdout.write(JSON.stringify({ error: { name: error.name, message: error.message } }));
    process.exitCode = 3;
  }
);
