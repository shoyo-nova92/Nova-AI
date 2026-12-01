const get = id => document.getElementById(id);
const ask = (kind,details={}) => chrome.runtime.sendMessage({kind,...details});
function originOf(text) {
  try {
    const url = new URL(text);
    return /^https?:$/.test(url.protocol) && !url.username && !url.password ? url.origin : "";
  } catch { return ""; }
}
async function refresh() {
  try {
    const {connection,enabled,allSites,sites=[]} = await ask("status");
    get("status").textContent=connection;
    get("status").classList.toggle("connected",connection==="Connected");
    get("disconnect").disabled=!enabled;
    get("scope").textContent=allSites?"Access: all HTTP and HTTPS websites":"Access: individually granted sites";
    get("grant-all").disabled=!!allSites;
    get("revoke-all").disabled=!allSites;
    const {visualOcr:ocrEnabled=false} = await chrome.storage.local.get("visualOcr");
    get("ocr").textContent=ocrEnabled?"Disable visual OCR":"Enable visual OCR";
    get("ocr").dataset.enabled=String(ocrEnabled);
    const items = sites.map(origin=>{
      const li = document.createElement("li"), button=document.createElement("button");
      button.textContent=origin;
      button.onclick=()=>{get("site").value=origin;};
      li.append(button);
      return li;
    });
    get("sites").replaceChildren(...items);
  } catch { get("status").textContent="Extension unavailable"; }
}
async function act(callback) {
  get("notice").textContent="";
  try {
    const result=await callback();
    if (!result?.ok) get("notice").textContent=result?.error || "The request could not be completed.";
  } catch { get("notice").textContent="Brave could not complete the request."; }
  await refresh();
}
get("connect").onclick=()=>act(async()=>{
  const result=await ask("connect",{pairing:get("pairing").value});
  if (result.ok) get("pairing").value="";
  return result;
});
get("disconnect").onclick=()=>act(()=>ask("disconnect"));
get("ocr").onclick=()=>act(async()=>{
  await chrome.storage.local.set({visualOcr:get("ocr").dataset.enabled!=="true"});
  return {ok:true};
});
get("grant-all").onclick=()=>act(async()=>{
  if (!await chrome.permissions.request({origins:["http://*/*","https://*/*"]}))
    return {ok:false,error:"All-site access was declined."};
  return ask("grant_all");
});
get("revoke-all").onclick=()=>act(()=>ask("revoke_all"));
get("grant").onclick=()=>act(async()=>{
  const origin=originOf(get("site").value);
  if (!origin) return {ok:false,error:"Enter an HTTP or HTTPS site."};
  const url=new URL(origin);
  if (!await chrome.permissions.request({origins:[url.protocol+"//"+url.hostname+"/*"]}))
    return {ok:false,error:"Site access was declined."};
  return ask("grant",{origin});
});
get("revoke").onclick=()=>act(()=>ask("revoke",{origin:originOf(get("site").value)}));
chrome.tabs.query({active:true,currentWindow:true}).then(([tab])=>{
  if (!get("site").value) get("site").value=originOf(tab?.url || "");
});
refresh();
setInterval(refresh,1000);
