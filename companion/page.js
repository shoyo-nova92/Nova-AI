// This function is serialized by scripting.executeScript. It runs only in the
// extension's isolated world; no DOM attributes, window messaging or page code.
function pageOperation(args) {
  const store = globalThis.__novaCompanionPage ??= {elements: new Map(), draft: null};
  const secretPattern = /(?:password|passcode|one.time.code|verification code|security code|otp|credit card|card number|cvv|secret|token|api.key|recovery code|seed phrase)/i;
  function clean(value, limit = 160) {
    return String(value ?? "").replace(/https?:\/\/[^\s<>"']+/gi, url => {
      try { return new URL(url).origin; } catch { return "[link]"; }
    }).replace(/\b(?:bearer\s+)?[a-z0-9_-]{24,}(?:\.[a-z0-9_-]{8,})*/gi, "[redacted]")
      .replace(/\b(?:\d[ -]?){13,19}\b/g, "[redacted]")
      .replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, " ")
      .replace(/\s+/g, " ").trim().slice(0, limit);
  }
  const visible = el => {
    if (!el?.isConnected || !el.getClientRects().length || el.closest('[hidden],[aria-hidden="true"],[inert]')) return false;
    const style = getComputedStyle(el);
    if (style.visibility !== "visible" || style.display === "none") return false;
    for (let parent=el; parent; parent=parent.parentElement || parent.getRootNode().host) {
      if (getComputedStyle(parent).opacity==="0") return false;
    }
    return true;
  };
  const editable = el => el.isContentEditable || el instanceof HTMLTextAreaElement ||
    el instanceof HTMLInputElement && /^(text|search|tel|url|email|number)$/.test(el.type);
  const buttonLabel = el => {
    if (!(el instanceof HTMLInputElement)) return "";
    if (el.type==="image") return el.alt;
    if (el.type==="submit") return el.getAttribute("value") || "Submit";
    if (el.type==="reset") return el.getAttribute("value") || "Reset";
    return el.type==="button" ? el.getAttribute("value") : "";
  };
  const name = el => clean(el.getAttribute("aria-label") ||
    el.getAttribute("aria-labelledby")?.split(/\s+/).map(id => el.getRootNode().getElementById(id)?.innerText || "").join(" ") ||
    Array.from(el.labels || [], x => x.innerText).join(" ") || el.getAttribute("title") ||
    el.getAttribute("placeholder") || (!editable(el) ? el.innerText : "") || buttonLabel(el) ||
    (el.matches('button,[role=button]') && el.querySelector('[data-icon="send"]') ? "Send" : ""));
  const sensitive = el => el instanceof HTMLInputElement && /^(password|hidden|file)$/.test(el.type) ||
    secretPattern.test([el.getAttribute("autocomplete"), el.getAttribute("name"), el.getAttribute("aria-label"),
      el.getAttribute("title"), el.getAttribute("placeholder"), Array.from(el.labels || [], x => x.innerText).join(" "),
      el.getAttribute("aria-labelledby")?.split(/\s+/).map(id => el.getRootNode().getElementById(id)?.innerText).join(" ")].join(" ")) ||
    /^(?:current-password|new-password|one-time-code|cc-)/i.test(el.getAttribute("autocomplete") || "");
  const role = el => el.getAttribute("role")?.split(/\s+/)[0] ||
    ({BUTTON:"button", A: el.hasAttribute("href") ? "link" : "text", SELECT:"combobox",
      INPUT: ({search:"searchbox",checkbox:"checkbox",radio:"radio",button:"button",submit:"button",reset:"button",image:"button"})[el.type] || "textbox",
      TEXTAREA:"textbox", SUMMARY:"button", LABEL:"text"})[el.tagName] ||
    (editable(el) ? "textbox" : el.hasAttribute("tabindex") ? "generic" : "text");
  const enabled = el => !el.matches(":disabled,[aria-disabled=true]") &&
    !el.closest('[aria-disabled=true],[inert]');
  const searchField = el => editable(el) && (store.searchInput===el || role(el)==="searchbox" ||
    el.closest('[role="search"],search') !== null || /^search(?:\b|$)/i.test(name(el)));
  const isSubmit = el => el && (el.type==="submit" || el.type==="image") &&
    (el instanceof HTMLButtonElement || el instanceof HTMLInputElement);
  const hasSearchField = form => !!form && Array.from(form.elements)
    .some(field=>visible(field) && !sensitive(field) && searchField(field));
  function searchSubmission(el, action, hasManualInput) {
    const form = el?.form;
    if (!form || hasManualInput) return null;
    const isSearchEnter = action.command==="press" && action.key==="Enter" && searchField(el) &&
      el instanceof HTMLInputElement && /^(text|search)$/.test(el.type);
    const isSearchClick = action.command==="click" && isSubmit(el) && hasSearchField(form);
    if (!isSearchEnter && !isSearchClick) return null;
    const submitters = isSearchClick ? [el] : Array.from(el.getRootNode()
      .querySelectorAll("button,input[type=submit],input[type=image]")).filter(control=>isSubmit(control) && control.form===form);
    const routing = [null,...submitters].map(control=>[
      control?.hasAttribute("formaction") ? control.formAction : form.action,
      control?.hasAttribute("formmethod") ? control.formMethod : form.method,
      (control?.hasAttribute("formtarget") ? control.formTarget : form.target) ||
        document.querySelector("base[target]")?.target || ""
    ]);
    return routing.every(([url,method,target])=>originOnly(url)===location.origin && method==="get" &&
      (!target || target.toLowerCase()==="_self")) ? routing : null;
  }
  const independentControl = 'a[href],button,input,textarea,select,summary,[contenteditable]:not([contenteditable=false]),[role=button],[role=link],[role=menuitem],[role=checkbox],[role=switch]';
  function clickTarget(el) {
    if (!el || role(el)!=="row" || el.matches(independentControl)) return el;
    // A row is often only a container. A real click lands in its primary
    // cell and bubbles through the row, unlike HTMLElement.click on the row.
    // Never redirect to an embedded button, link, or other separate action.
    const cell = Array.from(el.querySelectorAll('[role=rowheader],[role=gridcell],[role=cell],td,th'))
      .find(node=>node.closest('[role=row],tr')===el && visible(node) && enabled(node) &&
        !sensitive(node) && !node.closest(independentControl) && node.innerText?.trim());
    return cell || el;
  }
  function rowPointer(cell, row) {
    cell.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});
    const leaf = Array.from(cell.querySelectorAll("*")).slice(0,100)
      .find(node=>!node.childElementCount && node.textContent?.trim() && visible(node) &&
        !node.closest(independentControl) && !sensitive(node));
    for (const candidate of [leaf,cell]) {
      if (!candidate) continue;
      const box=candidate.getBoundingClientRect();
      const x=(Math.max(0,box.left)+Math.min(innerWidth,box.right))/2;
      const y=(Math.max(0,box.top)+Math.min(innerHeight,box.bottom))/2;
      const hit=candidate.getRootNode().elementFromPoint(x,y);
      if (!hit || !candidate.contains(hit) || !cell.contains(hit) || hit.closest(independentControl) ||
          !visible(hit) || !enabled(hit) || sensitive(hit)) continue;
      return {hit,x,y,valid:()=>row.isConnected && cell.contains(hit) && hit.isConnected};
    }
    return null;
  }
  function originOnly(link) {
    try { const url = new URL(link, location.href); return /^https?:$/.test(url.protocol) ? url.origin : ""; }
    catch { return ""; }
  }
  function context(el) {
    const region = el.closest('form, [role=dialog], [role=region], section, article, main, [role=main]') || document;
    const heading = Array.from(region.querySelectorAll('h1,h2,h3,[role=heading],header,[role=banner]'))
      .filter(visible).slice(-5).map(name).filter(Boolean);
    return clean([region.getAttribute?.("aria-label"), ...heading].filter(Boolean).join(" / "), 300);
  }
  function identity(el) {
    return JSON.stringify([location.href, el.tagName, el.type || "", role(el), name(el), context(el),
      el.getAttribute("aria-pressed"), el.getAttribute("aria-selected"), el.checked ?? null,
      el.closest("a")?.href || "", el.form?.action || "", enabled(el)]);
  }
  const value = el => el.isContentEditable ? el.innerText.replace(/\r/g, "").replace(/\n$/, "") : el.value;
  const draft = () => store.draft && store.draft.href === location.href &&
    visible(store.draft.el) && !sensitive(store.draft.el) && value(store.draft.el) === store.draft.content
    ? store.draft : null;
  const auth = () => !!Array.from(document.querySelectorAll(
    'input[type=password],input[autocomplete=one-time-code],input[autocomplete=current-password]')).find(visible) ||
    Array.from(document.querySelectorAll('h1,h2,[role=heading]')).slice(0, 120)
      .some(el => visible(el) && /^(sign in|log in|log into .+|link (a|your) (phone|device)|scan (the |a )?qr code|verify your identity)$/i.test(name(el)));
  function formState(el, explicitScope) {
    if (!el) return [];
    const scope = explicitScope || el.form || el.closest("form,[role=dialog],[role=region],main,[role=main]") || el.getRootNode();
    const fields = Array.from(scope.querySelectorAll('input,textarea,select,[contenteditable=true],[contenteditable=plaintext-only]'))
      .filter(field => visible(field) && !sensitive(field) &&
        (!(field instanceof HTMLInputElement) || !/^(button|submit|reset|image)$/.test(field.type))).slice(0,75);
    // Keep search text in the private stale-action signature, but distinguish
    // it from form data that could be submitted by the next click.
    return fields.map(field => [name(field), /^(checkbox|radio)$/.test(field.type) ? field.checked : null,
      value(field),searchField(field), field instanceof HTMLSelectElement]);
  }
  const guard = () => (args.origins ?
    (args.allSites && /^https?:$/.test(location.protocol) || args.origins.includes(location.origin)) :
    location.origin === args.origin) && Date.now() < args.deadline;
  const fail = (category, error) => ({success:false, failure_category:category, error});
  function publicText(needle = "", scope = document.body || document.documentElement) {
    const lines = [];
    const raw = [];
    const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
    let node, scanned = 0;
    while ((node = walker.nextNode()) && scanned++ < 14000) {
      const el = node.parentElement;
      if (!el || !node.nodeValue.trim() || el.isContentEditable ||
          el.closest('script,style,noscript,template,textarea,input,select,[role=textbox],[contenteditable=true]') ||
          el.closest('form')?.querySelector('input[type=password],input[autocomplete=one-time-code]') ||
          sensitive(el) || !visible(el)) continue;
      const line = clean(node.nodeValue, 260);
      if (line && !secretPattern.test(line)) {
        lines.push(line);
        if (needle) raw.push(node.nodeValue);
      }
    }
    const count = raw.filter(text => text.trim() === needle.trim() || text.trimEnd().endsWith(": " + needle)).length;
    return {lines:lines.slice(-220), count};
  }
  if (!guard()) return fail("stale_element", "The page changed or the command expired before it could run.");
  if (args.command === "observe") {
    store.elements.clear();
    const roots = [document];
    const elements = [];
    const exact = args.exactTarget;
    const normalizeLabel = value => value.trim().replace(/\s+/g," ").toLowerCase();
    let scanLimited = false;
    const terms = (args.query || "").toLowerCase().split(/\s+/).filter(Boolean);
    for (let i=0; i<roots.length && i<40; i++) {
      const nodes = roots[i].querySelectorAll('*');
      if (nodes.length > 18000) scanLimited = true;
      for (let n=0; n<nodes.length && n<18000; n++) {
        const el = nodes[n];
        if (el.shadowRoot) roots.push(el.shadowRoot);
        if (!(el instanceof HTMLElement) || !visible(el) || sensitive(el)) continue;
        if (!el.matches('a[href],button,input,textarea,select,summary,[role],[tabindex],[contenteditable=true],[contenteditable=plaintext-only]') &&
            !(terms.length && !el.childElementCount && el.innerText?.length < 150 && el.innerText?.trim())) continue;
        const label = name(el);
        if (!label && !editable(el)) continue;
        const kind = role(el);
        const href = el.matches("a[href]") ? originOnly(el.href) : "";
        if (exact && (kind !== exact.role || normalizeLabel(label) !== normalizeLabel(exact.text))) continue;
        const searchControl = isSubmit(el) && hasSearchField(el.form) ? "Search submit" : "";
        if (terms.length && !terms.every(term => (label+" "+kind+" "+searchControl+" "+href).toLowerCase().includes(term))) continue;
        if (elements.length >= 900) break;
        const bytes = crypto.getRandomValues(new Uint8Array(18));
        const id = Array.from(bytes,byte=>byte.toString(16).padStart(2,"0")).join("");
        const item = {id, role:kind, text:label, tag:el.tagName.toLowerCase(), editable:editable(el),
          enabled:enabled(el), visible:true, focused:el.getRootNode().activeElement === el,
          context:[searchControl,context(el)].filter(Boolean).join(" / ")};
        if (window === window.top && visualViewport) {
          const rect = el.getBoundingClientRect();
          const {offsetLeft,offsetTop,width,height} = visualViewport;
          const bounds = [(rect.left-offsetLeft)/width,(rect.top-offsetTop)/height,
            (rect.right-offsetLeft)/width,(rect.bottom-offsetTop)/height];
          if (bounds[2]>0 && bounds[3]>0 && bounds[0]<1 && bounds[1]<1)
            item.viewport_bounds=bounds.map(n=>Math.round(Math.max(0,Math.min(1,n))*1000)/1000);
        }
        if (href) item.href = href;
        if (typeof el.checked === "boolean") item.checked = el.checked;
        for (const attr of ["aria-selected","aria-pressed","aria-expanded"]) {
          if (el.hasAttribute(attr)) item[attr.slice(5)] = el.getAttribute(attr) === "true";
        }
        store.elements.set(id, {el, identity:identity(el)});
        elements.push(item);
      }
    }
    const {lines:text} = publicText();
    const statusNotices = Array.from(document.querySelectorAll(
      '[role="alert"],[role="status"],[aria-live]:not([aria-live="off"]),button:disabled,[role="button"][aria-disabled="true"]'))
      .filter(el=>visible(el) && !sensitive(el) && !editable(el))
      .map(el=>name(el)).filter(Boolean);
    const state = document.readyState;
    let selectorReady = false;
    if (args.selector) {
      try { selectorReady = visible(document.querySelector(args.selector)); } catch { /* invalid selector */ }
    }
    const authRequired = auth();
    return {success:true, title:clean(document.title), frame_origin:location.origin, elements,
      scan_limited:scanLimited || roots.length>40 || elements.length>=900,
      status_notices:[...new Set(statusNotices)].slice(0,12),page_text:text.join("\n").slice(-11000),
      ready_state:state, selector_ready:selectorReady, has_body:!!document.body, auth_required:authRequired,
      frame_count:document.querySelectorAll("iframe,frame").length,
      auth_evidence:authRequired ? ["Visible sign-in or verification control"] : [],
      scroll:{x:scrollX,y:scrollY,height:document.documentElement.scrollHeight,viewport_height:innerHeight}};
  }
  if (args.command === "verify_type") {
    const pending = store.pendingType;
    if (!pending || pending.id !== args.element_id || pending.href !== location.href ||
        !visible(pending.el) || !editable(pending.el) || sensitive(pending.el) ||
        context(pending.el) !== pending.context) {
      return {success:true, exact:false, target_changed:true};
    }
    const currentValue = value(pending.el);
    const exact = currentValue === pending.content;
    if (exact && !pending.search && pending.content) {
      const scope = pending.el.closest('section,article,main,[role=main],[role=region],[role=dialog]') || document.body;
      const heading = context(scope);
      store.draft = {el:pending.el, content:pending.content, href:pending.href, scope, heading};
    }
    return {success:true, exact, unchanged:currentValue === pending.original};
  }
  if (args.command === "probe") {
    const needle = args.draft || "";
    const tracked = needle && store.draft?.content === needle && store.draft.href === location.href ? store.draft : null;
    const {lines} = publicText();
    const sameScope = !!tracked?.scope.isConnected && context(tracked.scope) === tracked.heading;
    const count = sameScope ? publicText(needle,tracked.scope).count : 0;
    const controls = Array.from(document.querySelectorAll(
      'input[type=checkbox],input[type=radio],input[type=search],[aria-pressed],[aria-expanded],[aria-selected],[role=dialog],dialog,[role=searchbox],[role=listbox],[role=grid]'))
      .filter(el=>visible(el) && !sensitive(el)).slice(0,100)
      .map(el=>[role(el),name(el),el.checked,el.getAttribute("aria-pressed"),el.getAttribute("aria-expanded"),el.getAttribute("aria-selected")]);
    return {success:true, lines, controls, draft_count:count, draft_scope_current:sameScope,
      draft_present:!!draft(), draft_target_removed:!!tracked && !visible(tracked.el), scroll:{x:scrollX,y:scrollY}};
  }
  const action = args.action;
  if (args.command === "prepare" || args.command === "preview_pointer" || args.command === "commit") {
    if (auth()) return fail("auth_required", "This page appears to require sign-in. Sign in directly in Brave.");
    const entry = store.elements.get(action.element_id);
    const el = entry?.el;
    if (action.command !== "scroll" && (!entry || !visible(el) || !enabled(el) || sensitive(el) ||
        entry.identity !== identity(el))) return fail("stale_element", "The observed control changed. Observe and select it again.");
    const currentDraft = draft();
    const target = action.command==="click" ? clickTarget(el) : el;
    const fields = formState(el);
    const hasInput = (values, queryFilters = false) => values.some(([,checked,text,search,select])=>
      !search && !(queryFilters && select) &&
      (checked ?? (typeof text==="string" && text.length>0 && text!==currentDraft?.content)));
    const rowFields = target!==el ? formState(el,el.closest("form") || el) : fields;
    const searchRouting = values => !draft() && searchSubmission(el,action,hasInput(values,true));
    const searchRoute = searchRouting(rowFields);
    const manualInput = hasInput(rowFields,!!searchRoute);
    const actionSignature = (state, route) => JSON.stringify([location.href, el ? identity(el) : null,
      draft()?.content,target && target!==el ? identity(target) : null,state,route]);
    const signature = actionSignature(fields,searchRoute);
    if (args.command === "prepare") {
      if (action.command === "type" && (!editable(el) || el.readOnly || el.getAttribute("aria-readonly") === "true"))
        return fail("invalid_plan", "This control is not editable.");
      if(entry)entry.preparedTarget=target;
      return {success:true, signature, label:el ? name(el) : "Page scroll", context:el ? context(el) : "",
        draft:currentDraft?.content || "", role:el ? role(el) : "",
        search_input:action.command==="press" && searchField(el) && (!el.form || el.form.method==="get"),
        navigation_origin:action.command==="click" && el.matches("a[href]:not([download])") &&
          !el.closest("form") && !currentDraft ? originOnly(el.href) : "",
        submission_control:!!el?.form && isSubmit(el),
        search_submission:!!searchRoute,
        has_manual_input:manualInput};
    }
    if (signature !== args.signature || (entry && target!==entry.preparedTarget))
      return fail("stale_element", "The confirmed context or draft changed; the action was not dispatched.");
    if (!guard()) return fail("stale_element", "The approval expired before dispatch.");
    // Do not let a confirmed web action launch a file download, native protocol or credential entry.
    const anchor = el?.closest("a[href]");
    if (anchor && (!originOnly(anchor.href) || anchor.hasAttribute("download")))
      return fail("unsupported_action", "Use Brave directly for downloads and native-protocol links.");
    const mark = (x,y,clicked) => {
      try {
        store.pointer?.remove();
        const marker=document.createElement("div");
        marker.setAttribute("aria-hidden","true");
        marker.style.cssText="position:fixed;pointer-events:none;z-index:2147483647;width:19px;height:25px;background:white;filter:drop-shadow(0 1px 2px black);clip-path:polygon(0 0,100% 59%,56% 62%,75% 94%,57% 100%,37% 68%,0 98%);";
        const arrow=document.createElement("span");
        arrow.style.cssText=marker.style.cssText.replace("position:fixed","position:absolute");
        marker.style.cssText="position:fixed;pointer-events:none!important;z-index:2147483647;width:1px;height:1px;";
        const badge=document.createElement("span");
        badge.style.cssText="position:absolute;left:17px;top:13px;white-space:nowrap;font:13px system-ui;color:#171717;background:white;padding:5px 9px;border:1px solid #aaa;border-radius:5px;box-shadow:0 2px 6px #0004;pointer-events:none;";
        badge.textContent=typeof clicked==="string"?clicked:clicked?"Click sent":"Agent moving…";
        marker.attachShadow({mode:"closed"}).append(arrow,badge);
        marker.style.left=x+"px"; marker.style.top=y+"px";
        document.documentElement.append(marker);
        const last=store.pointerPoint || [Math.max(0,x-35),Math.max(0,y-25)];
        marker.animate([{transform:`translate(${last[0]-x}px,${last[1]-y}px)`},{transform:"none",offset:.55},{transform:clicked?"scale(.75)":"none"},{transform:"none"}],{duration:240});
        store.pointer=marker; store.pointerPoint=[x,y];
        setTimeout(()=>marker.remove(),950);
      }catch{} // Decoration must never interrupt dispatch.
    };
    if (args.command === "preview_pointer") {
      const box=target.getBoundingClientRect();
      mark(box.x+box.width/2,box.y+box.height/2,"Agent moving…");
      return {success:true};
    }
    if (action.command === "click") {
      if (target!==el && !currentDraft && !hasInput(rowFields)) {
        const pointer=rowPointer(target,el);
        if (!pointer || !guard() || entry.identity!==identity(el))
          return fail("stale_element","The row was covered or changed before it could be clicked.");
        const {hit,x,y,valid}=pointer;
        const base={bubbles:true,cancelable:true,composed:true,clientX:x,clientY:y,button:0};
        const mouse={...base,pointerId:1,pointerType:"mouse",isPrimary:true};
        const interaction={method:"row_pointer",observed_role:role(el),hit_tag:hit.tagName.toLowerCase(),hit_role:role(hit)};
        const down=hit.dispatchEvent(new PointerEvent("pointerdown",{...mouse,buttons:1}));
        if(down && valid())hit.dispatchEvent(new MouseEvent("mousedown",{...base,buttons:1,detail:1}));
        if(valid())hit.dispatchEvent(new PointerEvent("pointerup",{...mouse,buttons:0}));
        if(down && valid())hit.dispatchEvent(new MouseEvent("mouseup",{...base,buttons:0,detail:1}));
        if(valid()){hit.dispatchEvent(new PointerEvent("click",{...mouse,buttons:0,detail:1}));mark(x,y,true);}
        return {success:true,interaction};
      }
      const bounds=target.getBoundingClientRect();
      target.click();
      mark(bounds.x+bounds.width/2,bounds.y+bounds.height/2,true);
      return {success:true,interaction:{method:"element_click",observed_role:role(el),hit_tag:target.tagName.toLowerCase(),hit_role:role(target),
        ...(target!==el ? {fallback_reason:currentDraft?"tracked_draft":"populated_row_or_form"} : {})}};
    }
    else if (action.command === "hover") {const r=el.getBoundingClientRect();mark(r.x+r.width/2,r.y+r.height/2,false);el.dispatchEvent(new MouseEvent("mouseover",{bubbles:true,composed:true}));}
    else if (action.command === "scroll") window.scrollBy({left:action.x,top:action.y,behavior:"instant"});
    else if (action.command === "type") {
      if (!editable(el) || el.readOnly || el.getAttribute("aria-readonly") === "true")
        return fail("stale_element", "The confirmed field is no longer editable.");
      // A reactive search box can lose its label as soon as typing begins.
      // Classify the observed element before input handlers mutate its markup.
      const wasSearch = searchField(el);
      if(wasSearch)store.searchInput=el;
      if(store.draft?.el===el)store.draft=null;
      store.pendingType = {id:action.element_id, el, content:action.content, search:wasSearch,
        href:location.href, context:context(el), original:value(el)};
      el.focus();
      const r=el.getBoundingClientRect();
      mark(r.x+r.width/2,r.y+r.height/2,"Agent typing…");
      if (el.isContentEditable) {
        const selection = el.getRootNode().getSelection?.() || document.getSelection();
        const range = document.createRange();
        range.selectNodeContents(el);
        selection.removeAllRanges();
        selection.addRange(range);
        const active = el.getRootNode().activeElement;
        if (!guard() || !visible(el) || active !== el && !el.contains(active))
          return fail("stale_element", "The edit control did not retain focus; no text was entered.");
        if (args.nativeText && action.content)
          return {success:true,native_text_ready:true};
        // Chromium supplies editing/input events needed by JS frameworks.
        if (!document.execCommand(action.content ? "insertText" : "delete", false, action.content))
          return fail("action_unverified", "The site did not confirm text entry. Inspect the field before retrying.");
      } else {
        const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
        Object.getOwnPropertyDescriptor(proto,"value").set.call(el,action.content);
        el.dispatchEvent(new InputEvent("input",{bubbles:true,composed:true,inputType:"insertReplacementText",data:action.content}));
        el.dispatchEvent(new Event("change",{bubbles:true}));
      }
      return {success:true};
    } else if (action.command === "press") {
      el.focus();
      if (searchRoute) {
        if (!args.nativeSearch)
          return fail("unsupported_action", "Use the observed search button to submit this form.");
        const currentFields = formState(el);
        if (!guard() || el.getRootNode().activeElement!==el || !visible(el) || !enabled(el) ||
            signature!==actionSignature(currentFields,searchRouting(currentFields)))
          return fail("stale_element", "The search field changed before Enter could be sent.");
        return {success:true,native_search_ready:true};
      }
      // Unrelated page keys are synthetic; browser shortcuts and OS input are excluded.
      el.dispatchEvent(new KeyboardEvent("keydown",{key:action.key,bubbles:true,cancelable:true,composed:true}));
      el.dispatchEvent(new KeyboardEvent("keyup",{key:action.key,bubbles:true,cancelable:true,composed:true}));
    } else return fail("unsupported_action", "This page action is not supported.");
    return {success:true};
  }
  return fail("unsupported_action", "Unknown page command.");
}
