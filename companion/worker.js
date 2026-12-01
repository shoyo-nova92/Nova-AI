importScripts("page.js");

const ENDPOINT = "ws://127.0.0.1:47622/nova";
const WEB_HOSTS = ["http://*/*","https://*/*"];
const ALARM = "nova-companion-reconnect";
const HEX = /^[0-9a-f]{64}$/;
const MUTATIONS = new Set(["navigate","click","type","press","hover","scroll"]);
const fail = (failure_category,error) => ({success:false,failure_category,error});
const stale = () => fail("stale_element","The tab, observation or approval changed. Observe and confirm again.");
const connectionError = () => fail("tab_selection_required","Select a granted tab with browser.tabs and browser.select_tab.");
let socket, connection = "Disconnected", authenticated = false, reconnect, connecting = false, connectionRevision = 0;
let epoch = crypto.randomUUID(), selected = null, knownTabs = new Map(), nodes = new Map();
const tickets = new Map(), inflight = new Map();
const capturingTabs = new Set();
const noEffectClicks = new Set();
let lastTraffic = 0, reconnectDelay = 2000;

function resetSelection() { selected = null; nodes.clear(); tickets.clear(); noEffectClicks.clear(); }
function resetSession() {
  epoch = crypto.randomUUID(); knownTabs.clear(); resetSelection();
  for (const request of inflight.values()) {
    request.cancelled = true;
    request.cancelCapture?.();
  }
  inflight.clear();
}
function status(value) {
  connection = value;
  chrome.action.setBadgeText({text:value === "Connected" ? "ON" : ""}).catch(() => {});
  chrome.action.setBadgeBackgroundColor({color:"#19734b"}).catch(() => {});
}
function siteOf(value) {
  try {
    const url = new URL(value);
    if (/^https?:$/.test(url.protocol) && !url.username && !url.password) return url.origin;
  } catch { /* Unsupported URL. */ }
  return "";
}
function permission(origin) {
  const url = new URL(origin);
  return url.protocol + "//" + url.hostname + "/*";
}
async function allowedSites() {
  const {sites = [], allSites = false} = await chrome.storage.local.get(["sites","allSites"]);
  const all = allSites && await chrome.permissions.contains({origins:WEB_HOSTS});
  const checks = await Promise.all(sites.map(async origin => [origin,
    await chrome.permissions.contains({origins:[permission(origin)]})]));
  const exact = new Set(checks.filter(([, allowed]) => allowed).map(([origin]) => origin));
  return {all,exact,has:origin=>!!origin && (exact.has(origin) || all && siteOf(origin)===origin)};
}
const clipped = value => String(value ?? "").replace(/https?:\/\/[^\s<>"']+/gi,x => siteOf(x) || "[link]")
  .replace(/\b[a-z0-9_-]{24,}(?:\.[a-z0-9_-]{8,})*/gi,"[redacted]")
  .replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g," ").slice(0,160);
const safeTab = tab => ({id:epoch+":"+tab.id,origin:siteOf(tab.url),url:siteOf(tab.url),
  title:clipped(tab.title),active:!!tab.active});
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const current = req => !req.cancelled && Date.now() < req.deadline && authenticated && req.epoch === epoch;
const selectedTab = async sites => {
  if (!selected) return null;
  try {
    const tab = await chrome.tabs.get(selected.id);
    if (tab.incognito || siteOf(tab.url) !== selected.origin || !sites.has(selected.origin)) return null;
    return tab;
  } catch { return null; }
};
async function inject(tabId, target, args) {
  return chrome.scripting.executeScript({target:{tabId,...target},world:"ISOLATED",func:pageOperation,args:[args]});
}
async function inDocument(tab, target, args, req) {
  if (!current(req)) return stale();
  try {
    const result = await inject(tab.id, {documentIds:[target.document]}, {
      ...args,origin:target.origin,deadline:req.deadline
    });
    return result[0]?.result || stale();
  } catch {
    return args.command === "commit" ?
      fail("action_unverified","The document closed during the action. Check the page before retrying.") : stale();
  }
}
async function observe(tab, options, req, sites) {
  if (!current(req)) return stale();
  const origin = siteOf(tab.url);
  const args = {command:"observe",origins:[...sites.exact],allSites:sites.all,origin,deadline:req.deadline,
    exactTarget:options.exactTarget,
    query:typeof options.query === "string" ? options.query.slice(0,350) : "",
    selector:typeof options.selector === "string" ? options.selector.slice(0,500) : ""};
  // Chromium may refuse all-frame injection if a child is inaccessible. The
  // top document remains usable, and the observation states that limitation.
  let results, limited = false;
  try {
    const scope = options.exactTarget ? {frameIds:[0]} : {allFrames:true};
    results = await inject(tab.id,scope,args);
  }
  catch {
    limited = true;
    try { results = await inject(tab.id,{frameIds:[0]},args); }
    catch { return fail("site_permission_required","Brave could not read this page. Grant the site in the popup or reload the tab."); }
  }
  const top = results.find(item => item.frameId === 0);
  if (!top?.result?.success || !current(req) || selected?.id !== tab.id) return stale();
  nodes = new Map();
  const items = [], frames = [];
  for (const row of results) {
    const page = row.result;
    if (!page?.success || !sites.has(page.frame_origin)) continue;
    const target = {document:row.documentId, origin:page.frame_origin, frame:row.frameId};
    frames.push({id:String(row.frameId),origin:target.origin,title:page.title});
    for (const item of page.elements) {
      nodes.set(item.id,target);
      const {context,...fields} = item;
      items.push({...fields,region_context:context,frame:String(row.frameId)});
    }
  }
  const wantedRole = typeof options.role === "string" ? options.role.trim().toLowerCase() : "";
  const matchedRoleCount = items.filter(item => item.role === wantedRole).length;
  const linkDestinationCount = items.filter(item => item.role === "link" && item.href).length;
  if (wantedRole) {
    const rank = item => item.role === wantedRole ? (wantedRole === "link" && item.href ? 2 : 1) : 0;
    items.sort((a,b) => rank(b) - rank(a));
  }
  if (options.preferSend) {
    const isSend = item => item.role==="button" && item.enabled && /^send(?: message)?$/i.test(item.text);
    items.sort((a,b) => Number(isSend(b)) - Number(isSend(a)));
  }
  const offset = Number.isSafeInteger(options.offset) ? Math.max(0,options.offset) : 0;
  const limit = Number.isSafeInteger(options.max_results) ? Math.min(150,Math.max(1,options.max_results)) : 80;
  const page = top.result;
  limited ||= frames.length-1 < results.reduce((n,row)=>n+(row.result?.frame_count || 0),0);
  selected.document = top.documentId;
  return {success:true,session_mode:"companion",browser_ready:true,active_tab_id:safeTab(tab).id,url:origin,origin,
    title:page.title,ready_state:page.ready_state,selector_ready:results.some(x => x.result?.selector_ready),
    has_body:page.has_body,auth_required:results.some(x => x.result?.auth_required),
    page_kind:page.auth_required?"authentication":"web",auth_evidence:page.auth_evidence,
    frames,frames_limited:limited,observation_truncated:true,scroll:page.scroll,
    scan_limited:results.some(row=>row.result?.scan_limited),
    status_notices:[...new Set(results.flatMap(row=>row.result?.status_notices || []))].slice(0,12),
    document_id:top.documentId,
    visible_text:results.filter(x => x.result?.success).map(x => x.result.page_text).join("\n").slice(-22000),
    elements:items.slice(offset,offset+limit),matched_count:items.length,offset,
    has_more:offset+limit<items.length,next_offset:offset+limit<items.length?offset+limit:null,
    observation_query:args.query,observation_role:wantedRole,
    ...(wantedRole ? {matched_role_count:matchedRoleCount} : {}),
    ...(wantedRole === "link" ? {link_destination_count:linkDestinationCount} : {}),
    focus:{present:items.some(e => e.focused),focused:items.some(e => e.focused),
      editable:items.some(e => e.focused && e.editable)},
    message:"Observed bounded visible page evidence from the granted tab."};
}
async function waitPage(tab, options, req, sites, navigation = false) {
  const requested = options.ready_condition || "domcontentloaded";
  const condition = requested==="networkidle" && navigation ? "load" : requested;
  if (!["load","domcontentloaded","selector"].includes(condition))
    return fail("unsupported_action","Companion supports DOM loaded, load and visible selector waits.");
  let view;
  do {
    const fresh = await selectedTab(sites);
    if (!fresh || fresh.id !== tab.id || navigation && fresh.status==="loading") {
      if (!navigation) return stale();
      await sleep(160);
      continue;
    }
    view = await observe(fresh,options,req,sites);
    if (view.success && (condition === "selector" ? view.selector_ready :
        condition === "load" ? view.ready_state === "complete" : view.ready_state !== "loading")) {
      return {success:true,session_mode:"companion",url:view.url,title:view.title,
        readiness_observed:condition,
        dom:{readyState:view.ready_state,hasDocumentElement:true,bodyVisible:view.has_body,hasBody:view.has_body},
        post_action_observation:view,message:condition===requested?"Observed the requested browser readiness condition.":
          "Observed page load. Network-idle measurement is unavailable in Companion."};
    }
    await sleep(160);
  } while (current(req) && req.deadline-Date.now()>250);
  return fail("browser_timeout","The requested page readiness condition was not observed.");
}
function validateAction(action) {
  if (!action || !MUTATIONS.has(action.command)) return false;
  if (action.command === "navigate") return typeof action.url === "string" && action.url.length < 8192 && !!siteOf(action.url)
    && !/[\u0000-\u0020]/.test(action.url);
  if (action.command === "scroll") return [action.x,action.y].every(n => Number.isSafeInteger(n) && Math.abs(n) <= 20000);
  if (action.element_id ? !/^[a-f\d]{36}$/.test(action.element_id) :
      !(typeof action.role === "string" && action.role.trim() && action.role.length <= 64 &&
        typeof action.text === "string" && action.text.trim() && action.text.length <= 500)) return false;
  if (action.command === "type") return typeof action.content === "string" && action.content.length <= 10000;
  if (action.command === "press") return ["Enter","Escape","ArrowUp","ArrowDown","ArrowLeft","ArrowRight","Backspace","Delete","Tab"," "].includes(action.key);
  return true;
}
function issue(action, tab, target, signature, preview, noEffectKey) {
  tickets.clear(); // One pending approval, tied to this connection.
  const ticket = crypto.randomUUID();
  tickets.set(ticket,{action,tabId:tab?.id,target,signature,preview,noEffectKey,expires:Date.now()+180000});
  return {success:true,ticket,preview};
}
async function prepare(action, req, sites) {
  if (!validateAction(action)) return fail("invalid_plan","Use a supported action with a fresh element ID or an exact role and label in the main document.");
  const tab = await selectedTab(sites);
  if (!current(req)) return stale();
  if (action.command === "navigate") {
    const origin = siteOf(action.url);
    if (!["load","domcontentloaded","selector","networkidle"].includes(action.ready_condition || "domcontentloaded"))
      return fail("invalid_plan","Choose a supported browser readiness condition.");
    if (!sites.has(origin)) return fail("site_permission_required","Grant the destination in the Brave popup before navigation.");
    const exact = (await chrome.tabs.query({})).filter(t => !t.incognito && t.url === action.url);
    const matching = exact.length ? exact : (await chrome.tabs.query({})).filter(t => !t.incognito && siteOf(t.url) === origin);
    const reuse = matching.find(t => t.id === tab?.id) || (matching.length===1 ? matching[0] : null);
    if (matching.length>1 && !reuse) return fail("invalid_plan","Several granted tabs match. Select the intended tab first.");
    return issue(action,reuse,null,reuse?.url,{origin,label:reuse?"Navigate existing tab":"Open tab in this Brave profile",
      context:clipped(reuse?.title)});
  }
  if (!tab) return connectionError();
  if (action.command !== "scroll" && !action.element_id) {
    const view = await observe(tab,{exactTarget:{role:action.role.trim().toLowerCase(),text:action.text},max_results:2},req,sites);
    if (!view.success) return view;
    if (view.matched_count !== 1 || view.scan_limited)
      return fail("invalid_plan","Could not establish a unique exact role and label in the main document. Observe the intended control and use its fresh element ID.");
    action = {...action,element_id:view.elements[0].id};
  }
  const target = action.command === "scroll" ? {document:selected.document,origin:selected.origin} : nodes.get(action.element_id);
  if (!target?.document || !sites.has(target.origin)) return stale();
  const check = await inDocument(tab,target,{command:"prepare",action},req);
  if (!check.success) return check;
  if (!current(req)) return stale();
  const preview = {origin:target.origin,label:check.label,context:check.context,role:check.role};
  let noEffectKey;
  if (action.command === "click" && !check.draft && !check.has_manual_input && !check.submission_control) {
    // Observation IDs are refreshed on every read. Use the bound document and
    // the same interaction signature as the one-use ticket.
    const key = JSON.stringify([target.document, check.signature]);
    if (noEffectClicks.has(key))
      return fail("browser_no_effect","The same control was already clicked without an observed effect. Check for a new tab or find a different control.");
    noEffectKey = key;
  }
  if (check.navigation_origin) preview.navigation_origin = check.navigation_origin;
  if (check.has_manual_input) preview.has_manual_input = true;
  if (check.search_input) preview.search_input = true;
  if (check.search_submission) preview.search_submission = true;
  if (check.submission_control) preview.submission_control = true;
  if (["click","press"].includes(action.command) && check.draft) preview.draft = check.draft;
  return issue(action,tab,target,check.signature,preview,noEffectKey);
}
async function dispatchAction(tab, target, action, signature, req, nativeSearch) {
  const command = {command:"commit",action,signature};
  const nativeText = action.command==="type" && !!action.content;
  if ((!nativeText && !nativeSearch) || target.frame!==0)
    return inDocument(tab,target,command,req);
  const debuggerTarget = {tabId:tab.id};
  try {
    await chrome.debugger.attach(debuggerTarget,"1.3");
  } catch {
    // A synthetic key cannot submit a native form. Leave it for an observed button.
    return inDocument(tab,target,command,req);
  }
  try {
    const result = await inDocument(tab,target,{...command,nativeText,nativeSearch},req);
    if (!result.native_text_ready && !result.native_search_ready) return result;
    if (!current(req) || selected?.id!==tab.id || selected?.document!==target.document) return stale();
    if (result.native_search_ready) {
      const key = {key:"Enter",code:"Enter",windowsVirtualKeyCode:13,nativeVirtualKeyCode:13};
      await chrome.debugger.sendCommand(debuggerTarget,"Input.dispatchKeyEvent",
        {...key,type:"keyDown",text:"\r",unmodifiedText:"\r"});
      await chrome.debugger.sendCommand(debuggerTarget,"Input.dispatchKeyEvent",{...key,type:"keyUp"});
      return {success:true,interaction:{method:"browser_native_enter"}};
    }
    await chrome.debugger.sendCommand(debuggerTarget,"Input.insertText",{text:action.content});
    return {success:true,interaction:{method:"browser_native_text"}};
  } catch {
    return fail("action_unverified",nativeSearch ?
      "Brave could not verify Enter. Inspect the current search page before trying again." :
      "Brave could not confirm native text input. Inspect the field before retrying.");
  } finally {
    await chrome.debugger.detach(debuggerTarget).catch(()=>{});
  }
}
async function commit(ticket, req, sites) {
  const approved = tickets.get(ticket);
  tickets.delete(ticket);
  if (!approved || Date.now() >= approved.expires || !current(req)) return stale();
  const {action,target,signature,preview,tabId,noEffectKey} = approved;
  if (!sites.has(preview.origin)) return fail("site_permission_required","The site grant was removed; no action was dispatched.");
  if (action.command === "navigate") {
    let tab;
    try {
      if (tabId !== undefined) {
        tab = await chrome.tabs.get(tabId);
        if (tab.url !== signature || tab.incognito || !current(req)) return stale();
        if (tab.url !== action.url) tab = await chrome.tabs.update(tabId,{url:action.url});
      } else {
        if (!current(req)) return stale();
        tab = await chrome.tabs.create({url:action.url,active:false});
      }
      resetSelection();
      selected = {id:tab.id,origin:preview.origin};
      const end = await waitPage(tab,action,req,sites,true);
      return end.success ? {...end,action_outcome:"navigation_observed"} :
        fail("navigation_unverified","Navigation was requested but readiness was not verified. Inspect the selected tab before retrying.");
    } catch { return fail("navigation_unverified","Brave did not confirm navigation. Inspect the tabs before retrying."); }
  }
  const tab = await selectedTab(sites);
  if (!tab || tab.id !== tabId || !current(req)) return stale();
  const searchSubmission = !!preview.search_submission;
  if (["click","type","hover"].includes(action.command)) {
    const previewed=await inDocument(tab,target,{command:"preview_pointer",action,signature},req);
    if (!previewed.success) return previewed;
    await new Promise(resolve=>setTimeout(resolve,360));
    if (!current(req) || selected?.id!==tabId) return stale();
  }
  const initialDocument = selected.document;
  const typing = action.command==="type";
  const before = typing ? {success:true} : await inDocument(tab,target,{command:"probe",draft:preview.draft},req);
  if (!before.success || !current(req)) return stale();
  const result = await dispatchAction(tab,target,action,signature,req,searchSubmission && action.command==="press");
  if (!result.success) return result;
  let outcome = "no_observed_change";
  let fresh;
  let formClosed = false;
  const interactionChanged = after => JSON.stringify(after.lines)!==JSON.stringify(before.lines) ||
    JSON.stringify(after.controls)!==JSON.stringify(before.controls) ||
    (action.command==="scroll" && JSON.stringify(after.scroll)!==JSON.stringify(before.scroll));
  const isDraftAction = !!preview.draft && ["click","press"].includes(action.command);
  const unreadable = () => preview.navigation_origin ?
    fail("navigation_unverified","The link was clicked. Inspect browser.tabs and select the destination before continuing.") :
    fail("action_unverified","The action was dispatched but fresh page evidence is unavailable.");
  // Contact pickers and results can render after a click's initial event turn.
  // Stop as soon as there is evidence, but allow a delayed click to settle.
  for (let i=0; i<(isDraftAction?22:searchSubmission || action.command==="click"?19:typing?14:9) && current(req) && req.deadline-Date.now()>450; i++) {
    await sleep(i===0?120:230);
    fresh = await selectedTab(sites);
    if (!fresh && preview.navigation_origin && current(req)) {
      const destination = await chrome.tabs.get(tabId).catch(()=>null);
      if (!destination || !current(req)) break;
      if (siteOf(destination.url)===preview.navigation_origin && sites.has(preview.navigation_origin)) {
        selected.origin=preview.navigation_origin;
        fresh=destination;
        outcome="navigation_observed";
      } else if (destination.status==="loading") continue;
    }
    if (!fresh || fresh.id !== tabId) break;
    if (typing) {
      if (fresh.url !== tab.url) break;
      const check = await inDocument(fresh,target,{command:"verify_type",element_id:action.element_id},req);
      if (!check.success || check.target_changed) break;
      if (check.exact) {
        outcome = "draft_updated";
        break;
      }
      continue;
    }
    if (fresh.url !== tab.url) {
      if (!preview.draft) outcome = "navigation_observed";
      break;
    }
    const after = await inDocument(fresh,target,{command:"probe",draft:preview.draft},req);
    if (!after.success) {
      if (searchSubmission) continue;
      break;
    }
    if (isDraftAction) {
      formClosed = after.draft_target_removed && interactionChanged(after);
      if (before.draft_scope_current && after.draft_scope_current && after.draft_count > before.draft_count &&
          !after.draft_present) outcome = "draft_text_observed";
    } else if (outcome === "no_observed_change" && interactionChanged(after)) outcome = "dom_changed";
    // Changes to suggestions are not evidence that a search submitted.
    if (outcome !== "no_observed_change" && !searchSubmission) break;
  }
  if (!fresh || !current(req)) return unreadable();
  const view = outcome==="navigation_observed" && (preview.navigation_origin || searchSubmission)
    ? (await waitPage(fresh,{},req,sites,true)).post_action_observation
    : await observe(fresh,{preferSend:typing},req,sites);
  if (!view?.success) return unreadable();
  if (outcome==="no_observed_change" && formClosed) outcome = "edited_form_closed";
  let editEffect;
  if (typing) {
    const check = await inDocument(fresh,target,{command:"verify_type",element_id:action.element_id},req);
    editEffect = !check.success || check.target_changed ? "unknown" :
      check.exact ? "replacement_verified" : check.unchanged ? "unchanged" : "different_value";
    outcome = editEffect==="replacement_verified" ? "draft_updated" : "no_observed_change";
  }
  if (!typing && (outcome==="no_observed_change" || searchSubmission) && !preview.draft &&
      selected.document!==initialDocument)
    outcome="navigation_observed";
  if (!typing && outcome==="no_observed_change" && !isDraftAction && !preview.has_manual_input && !preview.submission_control) {
    const finalProbe = await inDocument(fresh,target,{command:"probe"},req);
    if (finalProbe.success && interactionChanged(finalProbe)) outcome = "dom_changed";
  }
  if (outcome === "no_observed_change" && noEffectKey) {
    if (noEffectClicks.size >= 64) noEffectClicks.delete(noEffectClicks.values().next().value);
    noEffectClicks.add(noEffectKey);
  } else if (outcome !== "no_observed_change" && action.command !== "scroll") {
    noEffectClicks.clear();
  }
  return {success:true,session_mode:"companion",action_outcome:outcome,post_action_observation:view,
    ...(result.interaction ? {interaction:result.interaction} : {}),
    ...(editEffect ? {edit_effect:editEffect} : {}),
    message:outcome==="draft_text_observed" ? "The exact prepared text appeared newly in visible page text and the draft cleared. Delivery is not independently verified." :
      outcome==="draft_updated" ? "The exact requested text was verified in the target field. Use the fresh page controls for the next action." :
      outcome==="edited_form_closed" ? "The edited form closed after the action. Verify the saved value in the updated page before claiming completion." :
      editEffect==="unchanged" ? "The target field still contains its original value. The replacement was not applied." :
      typing ? "Typing was dispatched, but the exact requested text could not be verified in the target field. Inspect the field before continuing." :
      outcome==="no_observed_change" ? "Action dispatched, but no matching effect was observed. Inspect the page before attempting it again." :
      "Action dispatched; captured fresh page evidence."};
}
async function captureSelectedTab(req, sites) {
  const tab = await selectedTab(sites);
  if (!tab) return connectionError();
  const {visualOcr=false} = await chrome.storage.local.get("visualOcr");
  if (!visualOcr)
    return fail("ocr_permission_required","Enable visual OCR in the Nova Companion popup.");
  if (!current(req)) return stale();
  if (capturingTabs.has(tab.id))
    return fail("ocr_capture_failed","Brave is still releasing the last screenshot. Use the tab's DOM evidence.");

  capturingTabs.add(tab.id);
  const target = {tabId:tab.id};
  let attachment, timer, closed = false;
  const captureIsCurrent = () => !closed && current(req);
  const capture = async () => {
    attachment = chrome.debugger.attach(target,"1.3");
    await attachment;
    if (!captureIsCurrent()) return stale();
    await chrome.scripting.executeScript({target:{tabId:tab.id,allFrames:true},
      func:()=>globalThis.__novaCompanionPage?.pointer?.remove()});
    if (!captureIsCurrent()) return stale();
    const {cssVisualViewport:viewport} = await chrome.debugger.sendCommand(target,"Page.getLayoutMetrics");
    if (!captureIsCurrent()) return stale();
    const scale = Math.min(1,1600 / Math.max(viewport.clientWidth,viewport.clientHeight));
    const {data} = await chrome.debugger.sendCommand(target,"Page.captureScreenshot",{
      format:"jpeg",quality:90,fromSurface:true,captureBeyondViewport:false,
      clip:{x:viewport.pageX,y:viewport.pageY,width:viewport.clientWidth,height:viewport.clientHeight,scale}
    });
    if (!captureIsCurrent()) return stale();
    const after = await selectedTab(sites);
    if (!captureIsCurrent() || after?.id !== tab.id || after.url !== tab.url) return stale();
    if (typeof data !== "string" || data.length > 4*1024*1024)
      return fail("ocr_capture_failed","The selected tab's screenshot exceeded the capture limit.");
    return {success:true,image:data,origin:siteOf(tab.url),tab:safeTab(tab).id};
  };
  const interrupted = new Promise(resolve => {
    req.cancelCapture = () => resolve(stale());
    const timeout = fail("ocr_timeout","Brave did not finish the screenshot. Continue with the tab's DOM evidence.");
    timer = setTimeout(() => resolve(timeout), Math.max(0, req.deadline-Date.now()-200));
  });
  try {
    return await Promise.race([capture(), interrupted]);
  } catch {
    return fail("ocr_capture_failed","Brave could not capture the selected tab. Close DevTools for that tab if it is attached.");
  } finally {
    closed = true;
    clearTimeout(timer);
    delete req.cancelCapture;
    // Detach even if Chrome never resolves the screenshot. The per-tab lease
    // stays held until detach settles, but DOM work can continue immediately.
    const cleanup = (attachment ? attachment.then(() => chrome.debugger.detach(target)) : Promise.resolve())
      .catch(()=>{}).finally(() => capturingTabs.delete(tab.id));
    await Promise.race([cleanup, sleep(150)]);
  }
}
async function execute(request, req) {
  const sites = await allowedSites();
  if (!current(req)) return stale();
  switch (request.command) {
    case "tabs": {
      const filter = typeof request.target === "string" ? request.target.toLowerCase().slice(0,350) : "";
      const tabs = (await chrome.tabs.query({})).filter(tab => !tab.incognito && sites.has(siteOf(tab.url)))
        .filter(tab => !filter || (siteOf(tab.url)+" "+clipped(tab.title)).toLowerCase().includes(filter)).slice(0,150);
      for (const tab of tabs) knownTabs.set(safeTab(tab).id,{id:tab.id,origin:siteOf(tab.url)});
      return {success:true,session_mode:"companion",tabs:tabs.map(safeTab),
        message:"Listed open tabs on sites granted in the Brave popup."};
    }
    case "read_tab_url": {
      let tab;
      if (request.target) {
        const known = knownTabs.get(request.target);
        if (!known) return stale();
        tab = await chrome.tabs.get(known.id).catch(() => null);
        if (siteOf(tab?.url) !== known.origin) return stale();
      } else {
        tab = await selectedTab(sites);
      }
      if (!current(req) || !tab || tab.incognito || !sites.has(siteOf(tab.url))) return stale();
      const address = new URL(tab.url);
      // Exclude session parameters and opaque/private-looking path segments.
      const path = decodeURIComponent(address.pathname);
      if (address.pathname.length > 512 || /[\x00-\x20\x7f]/.test(path) ||
          /(?:^|\/)[a-z0-9_-]{24,}(?:\.|\/|$)/i.test(path))
        return fail("unsupported_action","This tab address may contain a private token. Copy it directly in Brave.");
      return {success:true,session_mode:"companion",tab_id:safeTab(tab).id,
        url:address.origin+address.pathname,parameters_omitted:!!(address.search || address.hash),
        message:"Read the granted tab address without query or fragment."};
    }
    case "select_tab": {
      const candidate = knownTabs.get(request.target);
      if (!candidate || !sites.has(candidate.origin)) return stale();
      let tab;
      try { tab = await chrome.tabs.get(candidate.id); } catch { return stale(); }
      if (tab.incognito || candidate.origin!==siteOf(tab.url) || !current(req)) return stale();
      resetSelection();
      selected = {...candidate};
      return observe(tab,request,req,sites);
    }
    case "observe": {
      const tab = await selectedTab(sites);
      return tab ? observe(tab,request,req,sites) : connectionError();
    }
    case "ocr": return captureSelectedTab(req,sites);
    case "wait_for": {
      const tab = await selectedTab(sites);
      return tab ? waitPage(tab,request,req,sites) : connectionError();
    }
    case "prepare": return prepare(request.action,req,sites);
    case "commit": return commit(request.ticket,req,sites);
    default: return fail("unsupported_action","Unknown companion command.");
  }
}

async function proof(key,...parts) {
  const bytes = await crypto.subtle.sign("HMAC",key,new TextEncoder().encode(parts.join(":")));
  return Array.from(new Uint8Array(bytes),n=>n.toString(16).padStart(2,"0")).join("");
}
async function connect() {
  if (socket || connecting) return;
  connecting = true;
  const revision = connectionRevision;
  try {
    const {pairing, enabled} = await chrome.storage.local.get(["pairing","enabled"]);
    if (!enabled || !HEX.test(pairing || "")) return;
    const key = await crypto.subtle.importKey("raw",Uint8Array.from(pairing.match(/../g),x=>parseInt(x,16)),
      {name:"HMAC",hash:"SHA-256"},false,["sign"]);
    if (revision !== connectionRevision) return;
    const ws = socket = new WebSocket(ENDPOINT);
    status("Waiting for Nova");
    let nonces;
    let processing = Promise.resolve();
    const handshake = setTimeout(()=>ws.close(),4500);
    ws.onmessage = ({data}) => {
      // Only handshake messages need sequential processing. Cancellation must
      // be handled immediately, while an observation or commit is settling.
      if (!authenticated) {
        processing = processing.then(async () => {
          if (socket !== ws) return;
          const msg = JSON.parse(data);
          if (!nonces && msg.kind==="challenge" && msg.version===1 && HEX.test(msg.nonce)) {
            const nonce = Array.from(crypto.getRandomValues(new Uint8Array(32)),x=>x.toString(16).padStart(2,"0")).join("");
            nonces = [msg.nonce,nonce];
            ws.send(JSON.stringify({kind:"authenticate",nonce,proof:await proof(key,"extension",...nonces)}));
          } else if (nonces && msg.kind==="authenticated" && msg.proof===await proof(key,"nova",...nonces)) {
            if (socket !== ws) return;
            clearTimeout(handshake);
            authenticated = true; lastTraffic=Date.now(); reconnectDelay=2000; status("Connected");
          } else ws.close(1008);
        }).catch(()=>ws.close());
        return;
      }
      if (socket !== ws) return;
      try {
        const msg = JSON.parse(data);
        lastTraffic=Date.now();
        if (msg.kind==="ping") { ws.send(JSON.stringify({kind:"pong"})); return; }
        if (msg.kind==="cancel") {
          const req = inflight.get(msg.id);
          if (req) {
            req.cancelled = true;
            req.cancelCapture?.();
          }
          tickets.clear();
          return;
        }
        if (msg.kind!=="request" || !Number.isSafeInteger(msg.id) || !msg.request || !Number.isSafeInteger(msg.timeout)) return;
        if (inflight.size) {
          ws.send(JSON.stringify({kind:"result",id:msg.id,result:fail("browser_busy","The previous browser operation is still settling.")}));
          return;
        }
        const req = {epoch,deadline:Date.now()+Math.max(100,Math.min(20000,msg.timeout)),cancelled:false};
        inflight.set(msg.id,req);
        execute(msg.request,req).catch(()=>fail(msg.request.command==="commit"?"action_unverified":"browser_unavailable",
          "Brave could not complete the operation. Inspect the page before retrying.")).then(result => {
          if (socket===ws && ws.readyState===WebSocket.OPEN && !req.cancelled)
            ws.send(JSON.stringify({kind:"result",id:msg.id,result}));
        }).finally(()=>{if (inflight.get(msg.id)===req) inflight.delete(msg.id);});
      } catch { ws.close(1008); }
    };
    ws.onerror = () => ws.close();
    ws.onclose = event => {
      clearTimeout(handshake);
      if (socket !== ws) return;
      socket = null; authenticated = false;
      resetSession(); status(event.code===1008 ? "Pairing rejected" : "Waiting for Nova");
      clearTimeout(reconnect);
      reconnect = setTimeout(()=>connect().catch(()=>{}),reconnectDelay);
      reconnectDelay=Math.min(reconnectDelay*2,12000);
    };
  } finally {
    connecting = false;
    if (revision !== connectionRevision) connect().catch(()=>{});
  }
}
function disconnect() {
  connectionRevision++;
  reconnectDelay=2000;
  const ws = socket;
  socket = null; authenticated = false; resetSession();
  clearTimeout(reconnect); ws?.close(); status("Disconnected");
}
async function popup(message) {
  switch (message.kind) {
    case "status": {
      const {enabled} = await chrome.storage.local.get("enabled");
      const sites = await allowedSites();
      return {ok:true,connection:enabled?connection:"Disconnected",enabled:!!enabled,allSites:sites.all,sites:[...sites.exact]};
    }
    case "connect": {
      const pairing = String(message.pairing || "").trim().toLowerCase();
      const saved = await chrome.storage.local.get("pairing");
      if (!HEX.test(pairing || saved.pairing || "")) return {ok:false,error:"Enter the 64-character pairing code from Nova setup."};
      await chrome.storage.local.set(pairing ? {pairing,enabled:true}:{enabled:true});
      disconnect();
      status("Waiting for Nova");
      await connect();
      return {ok:true};
    }
    case "disconnect":
      await chrome.storage.local.set({enabled:false});
      disconnect();
      return {ok:true};
    case "grant_all":
      if (!await chrome.permissions.contains({origins:WEB_HOSTS})) return {ok:false,error:"Brave did not grant all-site access."};
      await chrome.storage.local.set({allSites:true});
      resetSession();
      return {ok:true};
    case "revoke_all":
      await chrome.storage.local.set({allSites:false});
      resetSession();
      await chrome.permissions.remove({origins:WEB_HOSTS});
      return {ok:true};
    case "grant": {
      const origin = siteOf(message.origin);
      if (!origin || !(await chrome.permissions.contains({origins:[permission(origin)]}))) return {ok:false,error:"Site permission was not granted."};
      const {sites=[]} = await chrome.storage.local.get("sites");
      await chrome.storage.local.set({sites:[...new Set([...sites,origin])]});
      return {ok:true};
    }
    case "revoke": {
      const origin = siteOf(message.origin);
      if (!origin) return {ok:false,error:"Invalid site."};
      const {sites=[]} = await chrome.storage.local.get("sites");
      const remaining = sites.filter(s=>s!==origin);
      await chrome.storage.local.set({sites:remaining});
      if (!remaining.some(s=>permission(s)===permission(origin))) await chrome.permissions.remove({origins:[permission(origin)]});
      resetSession();
      return {ok:true};
    }
    default: return {ok:false,error:"Unknown popup request."};
  }
}
chrome.runtime.onMessage.addListener((message,sender,reply) => {
  if (sender.id!==chrome.runtime.id || sender.url!==chrome.runtime.getURL("popup.html")) return false;
  popup(message).then(reply,()=>reply({ok:false,error:"Brave could not update the companion settings."}));
  return true;
});
chrome.tabs.onRemoved.addListener(id=>{
  if (selected?.id===id) resetSelection();
  for (const [key,tab] of knownTabs) if (tab.id===id) knownTabs.delete(key);
});
chrome.tabs.onReplaced.addListener((_,old)=>{if(selected?.id===old) resetSelection();});
chrome.permissions.onRemoved.addListener(resetSession);
chrome.alarms.onAlarm.addListener(alarm=>{
  if (alarm.name!==ALARM) return;
  if (authenticated && Date.now()-lastTraffic>55000) socket?.close();
  connect().catch(()=>{});
});
async function start() {
  await chrome.storage.local.setAccessLevel({accessLevel:"TRUSTED_CONTEXTS"});
  await chrome.alarms.create(ALARM,{periodInMinutes:0.5});
  await connect();
}
chrome.runtime.onStartup.addListener(()=>start().catch(()=>{}));
chrome.runtime.onInstalled.addListener(()=>start().catch(()=>{}));
start().catch(()=>{});
