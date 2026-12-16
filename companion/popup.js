const get = id => document.getElementById(id);
const ask = (kind, details = {}) => chrome.runtime.sendMessage({kind, ...details});
const siteInput = get("site");
const notice = get("notice");
let renderedSites = [];
let refreshVersion = 0;
let acting = false;

function originOf(text) {
  try {
    const url = new URL(text);
    return /^https?:$/.test(url.protocol) && !url.username && !url.password ? url.origin : "";
  } catch {
    return "";
  }
}

function setText(id, text) {
  const element = get(id);
  if (element.textContent !== text) element.textContent = text;
}

function showSites(sites) {
  if (sites.length === renderedSites.length && sites.every((site, index) => site === renderedSites[index])) return;

  const list = get("sites");
  const existing = new Map(Array.from(list.children, item => [item.dataset.origin, item]));
  const items = sites.map(origin => {
    const previous = existing.get(origin);
    if (previous) return previous;
    const item = document.createElement("li");
    const button = document.createElement("button");
    item.dataset.origin = origin;
    button.textContent = origin;
    button.onclick = () => {
      siteInput.value = origin;
      clearSiteError();
      siteInput.focus();
    };
    item.append(button);
    return item;
  });
  const focus = list.contains(document.activeElement) ? document.activeElement : null;
  list.replaceChildren(...items);
  if (focus?.isConnected) focus.focus({preventScroll: true});
  else if (focus) siteInput.focus({preventScroll: true});
  renderedSites = sites;
}

async function refresh(afterAction = false) {
  if (acting && !afterAction) return;
  const version = ++refreshVersion;
  try {
    const [{connection, enabled, allSites, sites = []}, {visualOcr = false}] = await Promise.all([
      ask("status"),
      chrome.storage.local.get("visualOcr"),
    ]);
    if (version !== refreshVersion) return;
    setText("status", connection);
    get("status").classList.toggle("connected", connection === "Connected");
    get("disconnect").disabled = !enabled;
    setText("scope", allSites ? "Access: all HTTP and HTTPS websites" : "Access: individually granted sites");
    get("grant-all").disabled = !!allSites;
    get("revoke-all").disabled = !allSites;
    setText("ocr", visualOcr ? "Disable visual OCR" : "Enable visual OCR");
    get("ocr").dataset.enabled = String(visualOcr);
    get("ocr").disabled = false;
    showSites(sites);
  } catch {
    if (version !== refreshVersion) return;
    setText("status", "Extension unavailable");
    get("status").classList.remove("connected");
  }
}

async function act(callback) {
  if (acting) return;
  acting = true;
  refreshVersion++;
  notice.textContent = "";
  clearSiteError();
  try {
    const result = await callback();
    if (!result?.ok) notice.textContent = result?.error || "The request could not be completed.";
  } catch {
    notice.textContent = "Brave could not complete the request.";
  } finally {
    await refresh(true);
    acting = false;
  }
}

function clearSiteError() {
  if (!siteInput.hasAttribute("aria-invalid")) return;
  siteInput.removeAttribute("aria-invalid");
  setText("site-error", "");
}

function actOnSite(callback) {
  if (acting) return;
  const origin = originOf(siteInput.value);
  if (!origin) {
    setText("notice", "");
    siteInput.setAttribute("aria-invalid", "true");
    setText("site-error", "Enter an HTTP or HTTPS site.");
    siteInput.focus();
    return;
  }
  act(() => callback(origin));
}

get("connection-form").onsubmit = event => {
  event.preventDefault();
  act(async () => {
    const pairing = get("pairing");
    const submitted = pairing.value;
    const result = await ask("connect", {pairing: submitted});
    if (result.ok && pairing.value === submitted) pairing.value = "";
    return result;
  });
};
get("disconnect").onclick = () => act(() => ask("disconnect"));
get("ocr").onclick = () => act(async () => {
  await chrome.storage.local.set({visualOcr: get("ocr").dataset.enabled !== "true"});
  return {ok: true};
});
get("grant-all").onclick = () => act(async () => {
  if (!await chrome.permissions.request({origins: ["http://*/*", "https://*/*"]})) {
    return {ok: false, error: "All-site access was declined."};
  }
  return ask("grant_all");
});
get("revoke-all").onclick = () => act(() => ask("revoke_all"));
get("site-form").onsubmit = event => {
  event.preventDefault();
  actOnSite(async origin => {
    const url = new URL(origin);
    if (!await chrome.permissions.request({origins: [url.protocol + "//" + url.hostname + "/*"]})) {
      return {ok: false, error: "Site access was declined."};
    }
    return ask("grant", {origin});
  });
};
get("revoke").onclick = () => actOnSite(origin => ask("revoke", {origin}));
siteInput.addEventListener("input", clearSiteError);
chrome.tabs.query({active: true, currentWindow: true}).then(([tab]) => {
  if (!siteInput.value) siteInput.value = originOf(tab?.url || "");
}).catch(() => {});

refresh();
setInterval(refresh, 1000);
