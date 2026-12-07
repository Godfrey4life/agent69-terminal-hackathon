"use strict";
const refresh = document.querySelector("#refresh");
const statusText = document.querySelector("#status");
const results = document.querySelector("#pools");
const dollars = new Intl.NumberFormat(undefined, {style: "currency", currency: "USD", maximumFractionDigits: 0});
const details = document.querySelector(".workspace-details");
const search = document.querySelector("#pool-search");
const globalSearch = document.querySelector("#global-search");
const isHosted = /^\/hackathon(?:\/|$)/.test(location.pathname);
if (isHosted) document.querySelector("#hosted-sign-out")?.removeAttribute("hidden");
for (const link of document.querySelectorAll('nav a[href="#research"]')) {
  link.addEventListener("click", () => { document.querySelector("#research").open = true; });
}
if (location.hash === "#research") document.querySelector("#research").open = true;
const screenFilters = document.querySelector("#screen-filters");
const quickScreens = document.querySelector("#screen-quick");
const activeScreens = new Set();
let markets = [];
let selectedPool = null;

function append(parent, tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  parent.append(node);
  return node;
}

function marketFigure(value) {
  return value === null || value === undefined || value === "" || !Number.isFinite(Number(value)) ?
    "Unavailable" : dollars.format(Number(value));
}

function displayName(row) {
  return row.token?.ticker || row.name?.split(/\s+\/\s+/)[0]?.trim() || "Unknown token";
}
function priceText(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return "Unavailable";
  return "$" + (n < 1e-8 ? n.toExponential(3) : n.toLocaleString(undefined,{maximumSignificantDigits:5}));
}
function changeText(value) {
  if (value === null || value === undefined || value === "" || !Number.isFinite(Number(value))) return "No 24h change";
  const n = Number(value);
  return (n > 0 ? "+" : "") + n.toLocaleString(undefined,{maximumFractionDigits:2}) + "%";
}
function changeTone(value) {
  return Number(value)>0 ? "positive" : Number(value)<0 ? "negative" : "";
}
function badge(parent, row) {
  const mark = append(parent,"span",displayName(row)==="Unknown token"?"?":displayName(row).slice(0,2).toUpperCase());
  mark.className = "token-badge";
  mark.setAttribute("aria-hidden","true");
  const url = row.token?.logo_url;
  if (url) {
    const icon = document.createElement("img");
    icon.alt = "";
    icon.referrerPolicy = "no-referrer";
    icon.loading = "lazy";
    icon.addEventListener("load",()=>mark.classList.add("has-logo"),{once:true});
    icon.addEventListener("error",()=>{icon.remove();mark.classList.remove("has-logo");},{once:true});
    mark.append(icon);
    icon.src = url;
  }
  return mark;
}
function shortId(value) {
  return value.length > 17 ? value.slice(0,7) + "..." + value.slice(-5) : value;
}
function identity(pool) {
  const row = markets.find(row => row.pool === pool);
  return row ? displayName(row) : shortId(pool);
}

function card(row) {
  const element = document.createElement("article");
  element.className = "pool-row";
  element.dataset.selected = String(selectedPool === row.pool);
  const evidence = row.evidence;
  const select = append(element, "button", "");
  select.type = "button";
  select.className = "pool-pick";
  select.setAttribute("aria-pressed", String(selectedPool === row.pool));
  select.setAttribute("aria-label", "Select " + displayName(row) + " on Solana");
  badge(select,row);
  const name = append(select,"span","");
  append(name,"strong",displayName(row));
  append(name,"small","Solana");
  const values = append(select,"span","");
  values.className = "pool-values";
  append(values,"strong",priceText(row.price));
  append(values,"small",changeText(row.change_24h)).className = changeTone(row.change_24h);
  select.addEventListener("click", () => {
    selectedPool = row.pool;
    drawSelection();
    for (const button of results.querySelectorAll("button")) {
      button.setAttribute("aria-pressed", String(button === select));
      button.closest("article").dataset.selected = String(button === select);
    }
  });
  const mint = append(element,"details","");
  mint.className = "mint-details";
  append(mint,"summary", evidence.status === "verified" ? "Verified mint" : "Mint evidence");
  const link = append(mint, "a", "View mint " + shortId(row.mint));
  link.href = "https://explorer.solana.com/address/" + encodeURIComponent(row.mint);
  link.title = row.mint;
  append(mint, "p", "Liquidity " + marketFigure(row.liquidity) + " | 24h volume " + marketFigure(row.volume_24h));
  if (evidence.status === "verified") {
    append(mint, "p", "Confirmed at slot " + evidence.slot.toLocaleString());
    append(mint, "p", "Mint authority " + (evidence.mintAuthority ? "active" : "revoked") +
      " | Freeze authority " + (evidence.freezeAuthority ? "active" : "revoked"));
  } else append(mint,"p","Mint evidence " + evidence.status);
  return element;
}

function renderPools() {
  const query = search.value.toLowerCase().trim();
  const filters = new FormData(screenFilters);
  const now = Date.now();
  const matches = screenPools(markets, filters, activeScreens, now).filter(row => [row.name,row.pool,row.mint]
    .some(text => text.toLowerCase().includes(query)));
  results.replaceChildren(...matches.map(card));
  document.querySelector("#screen-count").textContent = matches.length+" of "+markets.length+" pools";
  if (markets.length && !matches.length) append(results,"p","No pools match these filters.");
}

function screenPools(rows, filters, shortcuts, now) {
  const number = value => typeof value==="number" || typeof value==="string"&&value.trim() ?
    Number.isFinite(Number(value))?Number(value):null : null;
  const metric = (row,key) => {
    if(key!=="age")return number(row[key]);
    const hours = (now-Date.parse(row.created_at))/3600000;
    return Number.isFinite(hours)&&hours>=0 ? hours:null;
  };
  const qualifies=(value,min,max=Infinity)=>value!=null&&value>=min&&value<=max;
  const matches=rows.filter(row=>{
    for(const [key,minimum] of [["liquidity",true],["volume_24h",true],["change_24h",true],
      ["market_cap",false],["fdv",false],["age",false]]){
      const bound=number(filters.get(key));
      if(bound==null)continue;
      const value=metric(row,key);
      if(value==null||(minimum?value<bound:value>bound))return false;
    }
    const buys=number(row.buys),sells=number(row.sells);
    const pressure=buys!=null&&sells!=null&&buys+sells>0?buys/(buys+sells):null;
    const age=metric(row,"age");
    return (!shortcuts.has("new")||age!=null&&age<=24)&&
      (!shortcuts.has("liquid")||(metric(row,"liquidity")??-1)>=100000)&&
      (!shortcuts.has("buy")||pressure!=null&&pressure>=.6)&&
      (!shortcuts.has("sell")||pressure!=null&&pressure<=.4)&&
      (!shortcuts.has("verified")||row.evidence?.status==="verified")&&
      (!shortcuts.has("gems")||qualifies(metric(row,"market_cap"),.01,1000000)&&qualifies(metric(row,"liquidity"),25000))&&
      (!shortcuts.has("trending")||qualifies(metric(row,"change_24h"),10)&&qualifies(metric(row,"volume_24h"),100000));
  });
  const sort=filters.get("sort"),ascending=filters.get("direction")==="asc";
  if(sort)matches.sort((left,right)=>{
    const a=metric(left,sort),b=metric(right,sort);
    if(a==null||b==null)return Number(a==null)-Number(b==null);
    return ascending?a-b:b-a;
  });
  return matches;
}

function updateQuickScreens(){
  for(const button of quickScreens.querySelectorAll("[data-screen]")){
    button.setAttribute("aria-pressed",String(button.dataset.screen==="all"?!activeScreens.size:activeScreens.has(button.dataset.screen)));
  }
  renderPools();
}
quickScreens.addEventListener("click",event=>{
  const key=event.target.closest("[data-screen]")?.dataset.screen;
  if(!key)return;
  if(key==="all"){activeScreens.clear();screenFilters.reset();}
  else if(activeScreens.has(key))activeScreens.delete(key);
  else{
    if(key==="buy")activeScreens.delete("sell");
    if(key==="sell")activeScreens.delete("buy");
    activeScreens.add(key);
  }
  updateQuickScreens();
});
screenFilters.addEventListener("submit",event=>event.preventDefault());
screenFilters.addEventListener("input",renderPools);
screenFilters.addEventListener("reset",()=>{
  activeScreens.clear();
  setTimeout(updateQuickScreens,0);
});

function drawSelection() {
  syncAnalysisSelection();
  const row = markets.find(item => item.pool === selectedPool);
  const summary = document.querySelector("#market-summary");
  const label = document.querySelector("#chart-status");
  if (!row) {
    summary.replaceChildren();
    append(summary,"h2","Selected pool");
    label.textContent = "No pool selected";
    window.Agent69PreviewChart?.select(null);
    return;
  }
  summary.replaceChildren();
  const coin = append(summary,"div","");
  coin.className="market-coin";
  badge(coin,row);
  const title = append(coin,"div","");
  append(title,"h2",displayName(row));
  append(title,"small","Solana");
  const metrics=append(summary,"div","");
  metrics.className="market-metrics";
  for (const [label,value,tone] of [["Last price",priceText(row.price),""],["24h change",changeText(row.change_24h),changeTone(row.change_24h)],["24h volume",marketFigure(row.volume_24h),""],
      ["Market cap",capDisplay(row),""],["Pool liquidity",marketFigure(row.liquidity),""],
      ["Token age",tokenAgeText(row),""]]) {
    const field=append(metrics,"span","");
    append(field,"small",label);
    append(field,"strong",value).className=tone;
    if(label==="Market cap") field.title=capExplanation(row);
    if(label==="Token age") field.title=row.token_creation_source==="Solana mint initialization" ?
      "Verified from the Solana mint-initialization transaction" :
      "Minimum age based on the selected pool's creation. The mint can be older.";
  }
  window.Agent69PreviewChart?.select(row.pool,displayName(row));
}


function capDisplay(row) {
  if(Number(row.market_cap)>0) return marketFigure(row.market_cap);
  if(Number(row.estimated_market_cap)>0) return "Est. "+marketFigure(row.estimated_market_cap);
  if(Number(row.fdv)>0) return "FDV "+marketFigure(row.fdv);
  return "Unavailable";
}
function capExplanation(row) {
  if(Number(row.market_cap)>0) return "Provider-reported circulating market cap.";
  if(Number(row.estimated_market_cap)>0) return "Estimated from total on-chain mint supply × selected-pool price. Circulating supply is not verified.";
  if(Number(row.fdv)>0) return "Provider-reported fully diluted valuation (FDV), not circulating market cap.";
  return "No usable valuation is available from the current snapshot.";
}
function tokenAgeText(row, now=Date.now()) {
  const exact=row.token_creation_source==="Solana mint initialization" &&
    Number.isInteger(row.token_created_at) && row.token_created_at>0;
  const stamp=exact ? row.token_created_at*1000 : Date.parse(row.created_at);
  if(!Number.isFinite(stamp)||stamp>now||stamp<=0) return "Unavailable";
  const seconds=Math.floor((now-stamp)/1000);
  const days=Math.floor(seconds/86400), hours=Math.floor(seconds/3600), minutes=Math.floor(seconds/60);
  if(!exact&&minutes===0) return "Pool <1m";
  return (exact?"":"≥ ")+(days>0 ? days+"d" : hours>0 ? hours+"h" : minutes>0 ? minutes+"m" : "<1m");
}

const evidenceLabels = {
  liquidity:"Liquidity", volume_24h:"24h volume", price:"Pool price",
  mint_status:"Mint status", mint_authority:"Mint authority", freeze_authority:"Freeze authority"
};
function watchTime(seconds) {
  const stamp = Number(seconds)*1000;
  return stamp > 0 && Number.isFinite(stamp) ? new Date(stamp) : null;
}
function timeLabel(parent, seconds) {
  const time = watchTime(seconds);
  if (!time) return;
  const text = new Intl.DateTimeFormat(undefined,{month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}).format(time);
  const node = append(parent,"time",text);
  node.dateTime = time.toISOString();
  node.title = time.toLocaleString();
}
function displayEvidence(key,value) {
  if (value === null || value === undefined) return "Not available";
  if (key === "price") return priceText(value);
  if (["liquidity","volume_24h"].includes(key)) {
    const numeric = Number(value);
    return Number.isFinite(numeric) ? new Intl.NumberFormat(undefined,{style:"currency",currency:"USD",maximumFractionDigits:2}).format(numeric) : "Not available";
  }
  if (["mint_authority","freeze_authority"].includes(key) && typeof value==="boolean") return value ? "Active" : "Not active";
  if (key==="mint_status" && value==="verified") return "Verified mint";
  return String(value).replaceAll("_"," ");
}
function activityPanel(parent,title,rows,kind) {
  const panel=append(parent,"section","");
  panel.className="journal-panel";
  const header=append(panel,"div","");
  header.className="section-header";
  append(header,"h2",title);
  append(header,"span",String(rows.length)).className="state-badge";
  if (!rows.length) {
    append(panel,"p",kind==="watchlist" ? "No pools on the watchlist yet." : "No alerts yet.").className="subtle";
    return;
  }
  const render=(container,items)=>{
    const list=append(container,"ul","");
    list.className="journal-list";
    for (const item of items) {
      const row=append(list,"li","");
      if (kind==="watchlist") {
        row.className="journal-row";
        append(row,"span","◇").className="journal-symbol";
        append(row,"strong",identity(item.pool)).title=item.pool;
        append(row,"small","Solana");
      } else {
        row.className="alert-row";
        const labels={watchlist_added:"Added to watchlist",watchlist_removed:"Removed from watchlist",evidence_expired:"Mint evidence expired"};
        append(row,"strong",labels[item.kind] || String(item.kind).replaceAll("_"," ")).className="alert-title";
        const meta=append(row,"div","");
        meta.className="alert-meta";
        append(meta,"span",identity(item.pool)).title=item.pool;
        timeLabel(meta,item.observed);
      }
    }
  };
  render(panel,rows.slice(0,4));
  if (rows.length>4) {
    const more=append(panel,"details","");
    more.className="journal-more";
    more.dataset.panel=kind;
    append(more,"summary","Show "+(rows.length-4)+" more");
    render(more,rows.slice(4));
  }
}
function renderResearch(container,preview,data) {
  const expanded=new Set([...container.querySelectorAll("details[open][data-key]")].map(item=>item.dataset.key));
  container.replaceChildren();
  preview.replaceChildren();
  const review=data.research;
  const saved=data.journal?.decisions || [];
  const available=review?.status==="available";
  preview.hidden=false;
  drawDaily(preview,data);
  container.parentElement.hidden=!review&&!saved.length;
  if (available) {
    const metadata=append(container,"div","");
    metadata.className="research-meta";
    append(metadata,"span","Model · "+review.model).className="research-tag";
    append(metadata,"span","Pool · "+identity(review.pool)).className="research-tag";
    metadata.lastChild.title=review.pool;
    const stamp=append(metadata,"span","");
    stamp.className="research-tag";
    timeLabel(stamp,review.observed_at);
    if (stamp.childNodes.length===0) stamp.remove();
    if (review.refresh_status) append(container,"p","Saved review · "+review.refresh_status.replaceAll("_"," ")).className="subtle";
    append(container,"p",review.summary).className="research-note";
    const source=Object.entries(review.evidence || {});
    if (source.length) {
      append(container,"h3","Cited market evidence").className="research-eyebrow";
      const grid=append(container,"dl","");
      grid.className="evidence-grid";
      for (const [key,value] of source) {
        const tile=append(grid,"div","");
        tile.className="evidence-tile";
        append(tile,"dt",evidenceLabels[key] || key.replaceAll("_"," "));
        append(tile,"dd",displayEvidence(key,value));
      }
      const raw=append(container,"details","");
      raw.className="research-raw";
      raw.dataset.key="raw";
      raw.open=expanded.has("raw");
      append(raw,"summary","Show exact source values");
      const list=append(raw,"ul","");
      for (const [key,value] of source) {
        const item=append(list,"li",evidenceLabels[key] || key.replaceAll("_"," "));
        append(item,"code",value === null ? "null" : String(value));
      }
    }
  } else if (review) append(container,"p","Research "+review.status.replaceAll("_"," ")).className="research-note";
  if (saved.length) {
    const history=append(container,"section","");
    history.className="saved-research";
    append(history,"h3","Saved decisions").className="research-eyebrow";
    for (const item of saved) {
      const entry=append(history,"details","");
      entry.className="decision-item";
      entry.dataset.key=item.pool+":"+item.observed_at;
      entry.open=expanded.has(entry.dataset.key);
      const label=append(entry,"summary","");
      append(label,"strong",identity(item.pool)+" · "+item.model).title=item.pool;
      timeLabel(label,item.observed_at);
      append(entry,"p",item.summary);
      const fields=Object.entries(item.evidence || {});
      if(fields.length) {
        const evidence=append(entry,"dl","");
        evidence.className="evidence-grid saved-evidence";
        for(const [field,value] of fields) {
          const tile=append(evidence,"div","");
          tile.className="evidence-tile";
          append(tile,"dt",evidenceLabels[field] || field.replaceAll("_"," "));
          append(tile,"dd",displayEvidence(field,value));
        }
      }
    }
  }
}
const viewModels = {
  "#terminal": ["Terminal",""],
  "#screener": ["Market Screener","Filter the latest Solana pools by activity, liquidity, age or mint evidence."],
  "#discovery": ["Markets","Search the current Solana pool set and inspect exact-pool candles."],
  "#research": ["AI Research","Review the model's cited evidence and previous research decisions."],
  "#paper": ["Paper Trading","Inspect virtual cash and simulated positions. No wallets or real orders."],
  "#journal": ["Watchlist & Alerts","Browse tracked pools and their recorded activity."]
};
let viewData=null;
function activeNavigation() {
  const current=viewModels[location.hash]?location.hash:"#terminal";
  const mode=current.slice(1);
  document.body.dataset.view=mode;
  const heading=document.querySelector("#view-heading");
  heading.hidden=mode==="terminal";
  document.querySelector("#view-title").textContent=viewModels[current][0];
  document.querySelector("#view-description").textContent=viewModels[current][1];
  const empty=document.querySelector("#view-empty");
  empty.hidden=viewData===null || viewData[mode]!==false;
  empty.textContent=empty.hidden?"":"No "+({research:"AI research",paper:"paper trading data",journal:"watchlist or alert data"}[mode])+" available yet.";
  for (const link of document.querySelectorAll(".sidebar nav a")) {
    const selected=link.hash===current;
    link.classList.toggle("active",selected);
    if (selected) link.setAttribute("aria-current","page");
    else link.removeAttribute("aria-current");
  }
  if(mode==="research") document.querySelector("#research").open=true;
}
window.addEventListener("hashchange",()=>{activeNavigation();window.scrollTo(0,0);});
activeNavigation();
function drawDaily(preview,data) {
  const now = Math.floor(Date.now()/1000);
  const utcToday=Math.floor(now/86400);
  const items=[data.research,...(data.journal?.decisions || [])].filter(item=>item?.status==="available");
  const unique=new Map();
  for(const item of items.sort((a,b)=>b.observed_at-a.observed_at)){
    if(!["watch","neutral","insufficient_evidence"].includes(item.recommendation) ||
        item.observed_at>now || Math.floor(item.observed_at/86400)!==utcToday || unique.has(item.pool)) continue;
    unique.set(item.pool,item);
  }
  const header=append(preview,"div","");
  header.className="section-header";
  append(header,"h2","Daily recommendations");
  append(header,"span","Solana research only · UTC").className="subtle";
  if(!unique.size) {
    append(preview,"p","No evidence-backed recommendations have been published today. Saved reviews are available in AI Research when present.");
  } else {
    const cards=append(preview,"div","");
    cards.className="daily-cards";
    const labels={watch:"Research watch",neutral:"Neutral",insufficient_evidence:"Insufficient evidence"};
    for(const item of [...unique.values()].slice(0,8)){
      const card=append(cards,"article","");
      card.className="daily-card";
      const heading=append(card,"div","");
      heading.className="daily-token";
      const current=markets.find(row => row.pool===item.pool && row.mint===item.mint);
      const token=current?.token ? {...current.token,logo_url:current.token.logo_url || item.token?.logo_url} : item.token;
      const row={token,name:current?.name};
      badge(heading,row);
      append(heading,"strong",displayName(row)).title=item.mint || item.pool;
      append(card,"span",labels[item.recommendation]).className="state-badge";
      timeLabel(card,item.observed_at);
      const evidence=append(card,"a","View evidence");
      evidence.href="#research";
      evidence.addEventListener("click",()=>{const research=document.querySelector("#research");research.open=true;const entry=[...research.querySelectorAll(".decision-item")].find(node=>node.dataset.key===item.pool+":"+item.observed_at);if(entry)entry.open=true;});
    }
  }
}
async function load() {
  refresh.disabled = true;
  statusText.textContent = "Loading market observations…";
  try {
    const response = await fetch("./api/pools");
    const data = await response.json();
    if (!response.ok) throw Error(data.error || "Market source unavailable.");
    details.hidden = !data.journal && !data.paper;
    viewData={research:Boolean(data.research || data.journal?.decisions?.length),paper:Boolean(data.paper),journal:Boolean(data.journal)};
    activeNavigation();
    markets = data.pools;
    setAnalysisModels(data.analysis_models);
    if (!markets.some(row => row.pool === selectedPool)) selectedPool = markets[0]?.pool;
    renderPools();
    drawSelection();
    const journal = document.querySelector("#journal");
    const moreOpen = new Set([...journal.querySelectorAll("details[open][data-panel]")].map(item=>item.dataset.panel));
    journal.replaceChildren();
    journal.hidden = !data.journal;
    if (data.journal) {
      activityPanel(journal,"Watchlist",data.journal.watchlist || [],"watchlist");
      activityPanel(journal,"Alerts",data.journal.alerts || [],"alerts");
      for (const item of journal.querySelectorAll("details[data-panel]")) item.open=moreOpen.has(item.dataset.panel);
    }
    renderResearch(document.querySelector("#research-content"),document.querySelector("#research-preview"),data);
    const paper = document.querySelector("#paper");
    paper.replaceChildren();
    paper.hidden = !data.paper;
    if (data.paper) {
      append(paper,"h2","Paper trading");
      append(paper,"p","Simulation only").className="sim-label";
      append(paper,"p",marketFigure(data.paper.cash)).className="paper-cash";
      append(paper,"p","Virtual cash. No wallet or real orders.").className="paper-disclaimer";
      const list = document.createElement("ul");
      for (const item of data.paper.positions) {
        const position=append(list,"li","");
        position.className="paper-row";
        const token=append(position,"strong",identity(item.pool));
        token.title=item.pool;
        const state=append(position,"span",item.exit_time ? "Closed | " + marketFigure(item.pnl) : "Open");
        state.className="state-badge";
      }
      paper.append(list);
    }
    const sourceMode = ["public","demo","pro"].includes(data.access) ? " (" + data.access + ")" : "";
    const note = data.stale ? "Showing the last available snapshot. " : "";
    statusText.dataset.stale = String(Boolean(data.stale));
    statusText.textContent = note + "CoinGecko" + sourceMode + " · " + data.pools.length + " recent pools · Observed " +
      new Date(data.observed_at * 1000).toLocaleString();
  } catch (error) {
    markets = [];
    selectedPool=null;
    setAnalysisModels([]);
    renderPools();
    drawSelection();
    details.hidden = true;
    viewData={research:false,paper:false,journal:false};
    activeNavigation();
    document.querySelector("#research").hidden = true;
    const daily=document.querySelector("#research-preview");
    daily.replaceChildren(); daily.hidden=false; drawDaily(daily,{});
    statusText.textContent = error instanceof Error ? error.message : "Market data unavailable.";
  } finally {
    refresh.disabled = false;
  }
}


const analyzeButton=document.querySelector("#analyze");
const analyzeModel=document.querySelector("#analyze-model");
const analyzeOutput=document.querySelector("#manual-review");
let analysisModels=[];
let analysisTicket=0;
let analysisPending=false;
let analysisPool=null;

function applyAnalysisState(){
  analyzeModel.disabled=!analysisModels.length || analysisPending;
  analyzeButton.disabled=!selectedPool || !analysisModels.length || analysisPending;
  analyzeButton.textContent=analysisPending?"Analyzing…":"✦ AI Analyze";
}
function setAnalysisModels(models){
  const allowed=Array.isArray(models)?models.filter(m=>typeof m==="string" && /^[A-Za-z0-9_.-]{1,80}$/.test(m)):[];
  if(JSON.stringify(analysisModels)!==JSON.stringify(allowed)){
    const selected=analyzeModel.value;
    analysisModels=allowed;
    analyzeModel.replaceChildren();
    if(!allowed.length) append(analyzeModel,"option","No model available");
    for(const name of allowed){
      const titles={"deepseek-flash":"DeepSeek Flash","deepseek-v4-pro":"DeepSeek V4 Pro"};
      const option=append(analyzeModel,"option",titles[name]||name);
      option.value=name;
    }
    if(allowed.includes(selected)) analyzeModel.value=selected;
  }
  applyAnalysisState();
}
function syncAnalysisSelection(){
  if(analysisPool!==selectedPool){
    analysisPool=selectedPool;
    analysisTicket++;
    analysisPending=false;
    analyzeOutput.hidden=true;
    analyzeOutput.replaceChildren();
  }
  applyAnalysisState();
}
analyzeButton.addEventListener("click",async()=>{
  const pool=selectedPool, model=analyzeModel.value;
  if(!pool||!analysisModels.includes(model)||analysisPending) return;
  const ticket=++analysisTicket;
  analysisPending=true;
  analyzeOutput.hidden=false;
  analyzeOutput.replaceChildren();
  append(analyzeOutput,"h2","On-demand AI analysis");
  const state=append(analyzeOutput,"p","Analyzing "+identity(pool)+" with "+analyzeModel.selectedOptions[0].textContent+"…");
  state.setAttribute("role","status");
  applyAnalysisState();
  analyzeOutput.scrollIntoView({block:"nearest"});
  try{
    const response=await fetch("./api/analyze",{method:"POST",credentials:"same-origin",referrerPolicy:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify({pool,model})});
    const result=await response.json().catch(()=>({}));
    if(ticket!==analysisTicket) return;
    if(response.status===401 || response.status===403) throw Error("Sign in to the private preview again, then retry.");
    if(!response.ok) throw Error(result.error || "Analysis is temporarily unavailable.");
    if(result.pool!==pool||result.model!==model||result.status!=="available") throw Error("Analysis could not be matched to the selected pool and model.");
    state.textContent=identity(pool)+" · "+analyzeModel.selectedOptions[0].textContent+(result.cached?" · Recent analysis":"");
    const observed=append(analyzeOutput,"p","Data observed ");
    timeLabel(observed,result.observed_at);
    append(analyzeOutput,"p",result.summary).className="research-note";
    const evidence=append(analyzeOutput,"dl","");
    evidence.className="evidence-grid";
    for(const [key,value] of Object.entries(result.evidence || {})){
      const tile=append(evidence,"div","");
      tile.className="evidence-tile";
      append(tile,"dt",evidenceLabels[key] || key.replaceAll("_"," "));
      append(tile,"dd",displayEvidence(key,value));
    }
  }catch(error){
    if(ticket===analysisTicket) state.textContent=error.message||"Analysis is temporarily unavailable.";
  }finally{
    if(ticket===analysisTicket){analysisPending=false;applyAnalysisState();}
  }
});

refresh.addEventListener("click", load);
search.addEventListener("input", () => { if (globalSearch) globalSearch.value=search.value; renderPools(); });
globalSearch?.addEventListener("input", () => { search.value=globalSearch.value; renderPools(); });
globalSearch?.addEventListener("keydown", event => { if (event.key === "Enter") search.focus(); });
load();
window.setInterval(load,60000);
