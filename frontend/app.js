const state = {page:"overview", pantry:[], recipes:[], shopping:[], messages:[], search:"", diet:"all", saved:new Set(), availability:"all", recipeResults:[], mode:"local"};
const $ = (selector, root=document) => root.querySelector(selector);
const esc = value => String(value ?? "").replace(/[&<>"']/g, char => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[char]));
const icons = {"chicken":"🍗","paneer":"🧀","panner":"🧀","spinach":"🥬","palak":"🥬","potato":"🥔","rice":"🍚","tomato":"🍅","onion":"🧅","mutton":"🍖","noodle":"🍜","pav":"🥖","cabbage":"🥬","carrot":"🥕","mushroom":"🍄","cauliflower":"🥦","egg":"🥚","fish":"🐟","prawn":"🍤","pea":"🫛","milk":"🥛","default":"🧺"};
const dishEmoji = {"Rice":"🍚","Curry":"🍛","Paneer":"🧀","Noodles":"🍜","Street Food":"🥙","Snack":"🥟","Breakfast":"🥞","Dessert":"🍮","Seafood":"🍤","Lentils":"🥣","Dry Curry":"🥘","Side Dish":"🥗"};
const palettes = ["","greenish","rosy","yellow","lilac","blueish"];
function emojiFor(name){const key=String(name).toLowerCase();return Object.keys(icons).find(k=>key.includes(k))?icons[Object.keys(icons).find(k=>key.includes(k))]:icons.default}
function foodImage(recipe, extra = "") {
  const emoji = dishEmoji[recipe.category] || "🍲";
  const color = palettes[(recipe.id || 1) % palettes.length];
  const path = String(recipe.image || "");
  const photo = /^assets\/[a-zA-Z0-9_-]+\.(?:jpg|jpeg|png|webp)$/i.test(path)
    ? `<img class="recipe-photo" src="/${esc(path)}?v=stitch-export-2" alt="${esc(recipe.name)}" loading="lazy" onerror="this.remove()">`
    : "";
  return `<div class="recipe-image ${color} ${extra}">${photo}<span class="recipe-emoji">${emoji}</span><span class="image-label">${esc(recipe.cuisine)}</span></div>`;
}
async function api(path, options={}){const response=await fetch(path,{credentials:"same-origin",headers:{"Content-Type":"application/json",...(options.headers||{})},...options});const data=await response.json().catch(()=>({}));if(!response.ok){const error=new Error(data.detail||data.error||`Request failed (${response.status})`);error.status=response.status;throw error}return data}
function toast(message){const root=$("#toast-root");root.innerHTML=`<div class="toast">${esc(message)}</div>`;setTimeout(()=>{root.innerHTML=""},2600)}
function dateText(date){if(!date)return "No date set";const target=new Date(date+"T00:00:00");const now=new Date();now.setHours(0,0,0,0);const diff=Math.round((target-now)/86400000);if(diff<0)return `Past estimate · ${Math.abs(diff)}d`;if(diff===0)return "Estimated today";if(diff===1)return "Estimated tomorrow";return `Est. in ${diff} days`}
function expiryClass(date){if(!date)return "";const target=new Date(date+"T00:00:00");const now=new Date();now.setHours(0,0,0,0);const diff=Math.round((target-now)/86400000);return diff<0?"past":diff<=3?"soon":"ok"}
function fmtDate(date){return new Date(date).toLocaleDateString(undefined,{weekday:"short",month:"short",day:"numeric"})}
function setPage(page){state.page=page;state.search="";state.diet="all";state.availability="all";$("#sidebar").classList.remove("open");document.querySelectorAll(".nav-link").forEach(b=>b.classList.toggle("active",b.dataset.page===page));$("#breadcrumb").textContent=({overview:"Overview",assistant:"Ask Pantry AI",pantry:"My pantry",recipes:"Recipes",saved:"Saved recipes",shopping:"Shopping list"})[page]||"Overview";renderPage();window.scrollTo({top:0,behavior:"smooth"})}
function isUseSoon(item) {
  return Number(item.quantity) > 0 && expiryClass(item.expiry_date) === "soon";
}
function refreshExpiryReminders() {
  const items = state.pantry.filter(isUseSoon).sort((a, b) =>
    a.expiry_date.localeCompare(b.expiry_date) || a.name.localeCompare(b.name));
  const bell = $("#expiry-bell");
  bell.querySelector("i").hidden = !items.length;
  bell.setAttribute("aria-label", `Expiry reminders: ${items.length} due soon`);
  $("#reminder-items").innerHTML = items.length ? `<ul class="reminder-list">${items.map(item =>
    `<li><div><strong>${esc(item.name)}</strong><small>${esc(item.quantity)} ${esc(item.unit)} · ${esc(item.location)}</small></div>
    <span><strong>${dateText(item.expiry_date)}</strong><small>${esc(item.expiry_date)}</small></span></li>`).join("")}</ul>`
    : "<p>No pantry items have an estimated expiry today or in the next three days.</p>";
}

function pantrySummary() {
  return state.pantry.filter(isUseSoon).length;
}
function matchSummary(recipe) {
  if (!recipe.checks) return "";
  if (recipe.ready) return "All ingredients on hand";
  const shortages = [...recipe.missing].sort((a, b) =>
    Number(parseFloat(b.available) > 0) - Number(parseFloat(a.available) > 0));
  const notes = shortages.map(item => `Need ${item.quantity} more ${item.name}`);
  notes.push(...recipe.pending.map(item => `Check quantity of ${item.name}`));
  const preview = notes.slice(0, 2).join(" · ");
  return notes.length > 2 ? `${preview} · +${notes.length - 2} in recipe` : preview;
}
function ingredientAmounts(recipe) {
  return (recipe.checks || recipe.ingredients).map(item => {
    let detail = "";
    if (item.status === "short") detail = ` · Have ${item.available} · Need ${item.shortfall} more`;
    if (item.status === "enough") detail = ` · Have ${item.available} ✓`;
    if (item.status === "check") detail = ` · Have ${item.available} · Check unit or preparation`;
    const addButton = item.status === "short"
      ? ` <button type="button" class="btn btn-quiet btn-sm" data-action="add-shortage" data-id="${recipe.id}" data-ingredient="${esc(item.name)}">Add ${esc(item.shortfall)} to shopping list</button>`
      : "";
    return `<li><strong>${esc(item.name)}</strong> · Recipe calls for ${esc(item.quantity)}${esc(detail)}${addButton}</li>`;
  }).join("");
}
function oneIngredientShort(recipe) {
  return recipe.missing?.length === 1 && recipe.pending?.length === 0;
}

function shortageButton(recipe) {
  if (!["recipes", "saved"].includes(state.page) || !oneIngredientShort(recipe)) return "";
  const ingredient = recipe.missing[0];
  return `<button class="btn btn-primary btn-sm" style="width:100%;margin-top:8px"
    data-action="add-shortage" data-id="${recipe.id}" data-ingredient="${esc(ingredient.name)}">
    Add ${esc(ingredient.shortfall)} ${esc(ingredient.name)} to shopping list</button>`;
}

function bookmarkButton(recipe) {
  const saved = state.saved.has(recipe.id);
  return `<button class="btn btn-quiet btn-sm" data-action="bookmark" data-id="${recipe.id}"
    aria-label="Bookmark ${esc(recipe.name)}" aria-pressed="${saved}">
    <span class="material-symbols-outlined" aria-hidden="true">${saved ? "bookmark" : "bookmark_add"}</span>
    ${saved ? "Saved" : "Save recipe"}</button>`;
}

async function toggleBookmark(button, id) {
  button.disabled = true;
  const saved = !state.saved.has(id);
  try {
    await api("/api/saved-recipes", {method: "POST", body: JSON.stringify({recipeId: id, saved})});
    if (saved) state.saved.add(id);
    else state.saved.delete(id);
    renderPage();
    toast(saved ? "Recipe saved" : "Recipe removed from favourites");
  } finally {
    button.disabled = false;
  }
}

function cardRecipe(recipe, showReason=false){return `<article class="recipe-card">${foodImage(recipe)}<div class="recipe-body"><h3>${esc(recipe.name)}</h3>${bookmarkButton(recipe)}<p class="recipe-description">${esc(recipe.description)}</p><div class="recipe-meta"><span>◷ ${recipe.prepMinutes} min</span>${recipe.matchPercent!==undefined?`<span class="match">${recipe.matchPercent}% pantry match</span>`:`<span>${recipe.servings} servings</span>`}</div>${recipe.checks?`<div class="reason">${esc(matchSummary(recipe))}</div>`:`<div class="recipe-tags">${(recipe.diet||[]).slice(0,2).map(x=>`<span class="tag">${esc(x)}</span>`).join("")}<span class="tag">${esc(recipe.category)}</span></div>`}<button class="btn btn-quiet btn-sm" style="width:100%;margin-top:12px" data-action="recipe-detail" data-id="${recipe.id}">See recipe</button>${shortageButton(recipe)}</div></article>`}
function renderStats(){const count=state.pantry.length;const recipesReady=state.pantry.length?Math.min(12,Math.max(2,Math.ceil(count*1.3))):0;return `<div class="stats-grid"><div class="stat-card"><div><div class="stat-label">In your pantry</div><div class="stat-value">${count}</div><div class="stat-note">ingredients tracked</div></div><span class="stat-icon"><span class="material-symbols-outlined">kitchen</span></span></div><div class="stat-card"><div><div class="stat-label">Use soon</div><div class="stat-value">${pantrySummary()}</div><div class="stat-note">estimated within 3 days</div></div><span class="stat-icon gold"><span class="material-symbols-outlined">schedule</span></span></div><div class="stat-card"><div><div class="stat-label">Indian recipes</div><div class="stat-value">${state.recipes.length}</div><div class="stat-note">ready to explore</div></div><span class="stat-icon green"><span class="material-symbols-outlined">menu_book</span></span></div><div class="stat-card"><div><div class="stat-label">Shopping list</div><div class="stat-value">${state.shopping.filter(x=>!x.checked).length}</div><div class="stat-note">items to pick up</div></div><span class="stat-icon"><span class="material-symbols-outlined">shopping_basket</span></span></div></div>`}
function renderExpiring(){if(!state.pantry.length)return `<div class="empty-state"><span class="material-symbols-outlined">kitchen</span><h3>Your pantry starts here</h3><p>Add a few ingredients and Pantry AI can match recipes to what you have.</p><button class="btn btn-primary btn-sm" data-action="add-ingredient"><span class="material-symbols-outlined">add</span>Add first ingredient</button></div>`;const sorted=state.pantry.filter(isUseSoon).sort((a,b)=>a.expiry_date.localeCompare(b.expiry_date)).slice(0,4);if(!sorted.length)return `<div class="empty-state"><span class="material-symbols-outlined">event_available</span><h3>No ingredients due soon</h3><p>Add optional expiry estimates to see what may need using soon.</p></div>`;return `<div class="expiring-list">${sorted.map(item=>`<div class="ingredient-row"><div class="ingredient-name"><span class="food-icon">${emojiFor(item.name)}</span><div><strong>${esc(item.name)}</strong><small>${esc(item.location)}</small></div></div><span class="quantity">${esc(item.quantity)} ${esc(item.unit)}</span><span class="expiry-pill ${expiryClass(item.expiry_date)}">${dateText(item.expiry_date)}</span></div>`).join("")}</div>`}
function renderOverview(){const items=state.pantry.filter(x=>x.expiry_date).sort((a,b)=>a.expiry_date.localeCompare(b.expiry_date));const query=state.pantry.map(x=>x.name).join(" ");const recs=state.recipeResults.length?state.recipeResults.slice(0,3):state.recipes.slice(0,3);return `<div class="page-head"><div><div class="eyebrow">YOUR KITCHEN AT A GLANCE</div><h1 class="page-title">Good food starts right here.</h1><p class="subtitle">A little less food waste, a lot more “what's for dinner?” solved.</p></div><div class="head-actions"><button class="btn btn-quiet" data-page="pantry"><span class="material-symbols-outlined">inventory_2</span>My pantry</button><button class="btn btn-primary" data-action="add-ingredient"><span class="material-symbols-outlined">add</span>Add ingredient</button></div></div>${renderStats()}<div class="ask-banner"><div class="ask-orb"><span class="material-symbols-outlined">auto_awesome</span></div><div class="ask-copy"><strong>Not sure what to make?</strong><p>Ask Pantry AI for ideas using ingredients you already have.</p></div><button class="btn btn-primary" data-page="assistant">Ask Pantry AI<span class="material-symbols-outlined">arrow_forward</span></button></div><div class="grid home-layout"><section class="panel"><div class="panel-head"><h2 class="panel-title">A little nudge to use soon</h2><button class="text-link" data-page="pantry">See pantry →</button></div>${renderExpiring()}</section><section class="panel"><div class="panel-head"><h2 class="panel-title">Quick ideas</h2><button class="text-link" data-page="recipes">All recipes →</button></div><p class="subtitle" style="font-size:11px;margin:0 0 13px">${state.pantry.length?"Suggestions based on your tracked pantry.":"Add pantry items for personalised matches."}</p>${recs.slice(0,3).map(r=>`<div class="ingredient-row" style="grid-template-columns:1fr auto"><div class="ingredient-name"><span class="food-icon">${dishEmoji[r.category]||"🍲"}</span><div><strong>${esc(r.name)}</strong><small>${r.prepMinutes} min · ${esc(r.cuisine)}</small></div></div><button class="tiny-btn" aria-label="Open recipe" data-action="recipe-detail" data-id="${r.id}"><span class="material-symbols-outlined">arrow_forward</span></button></div>`).join("")}</section></div><div class="section-head"><h2>Recipes for your kitchen</h2><button class="text-link" data-page="recipes">Explore all ${state.recipes.length} recipes →</button></div><div class="recipe-grid">${recs.map(r=>cardRecipe(r,true)).join("")}</div>`}
function ingredientTable(){if(!state.pantry.length)return `<div class="empty-state"><span class="material-symbols-outlined">kitchen</span><h3>Nothing on the shelf yet</h3><p>Add ingredients to keep an eye on quantities, use-by estimates, and recipe matches.</p><button class="btn btn-primary btn-sm" data-action="add-ingredient"><span class="material-symbols-outlined">add</span>Add ingredient</button></div>`;return `<table class="pantry-table"><thead><tr><th>Ingredient</th><th>Quantity</th><th>Storage</th><th>Estimated expiry</th><th></th></tr></thead><tbody>${state.pantry.map(item=>`<tr><td><div class="table-name"><span class="food-icon">${emojiFor(item.name)}</span>${esc(item.name)}</div></td><td>${esc(item.quantity)} ${esc(item.unit)}</td><td>${esc(item.location)}</td><td><span class="expiry-pill ${expiryClass(item.expiry_date)}">${item.expiry_date?`${esc(item.expiry_date)} · ${dateText(item.expiry_date)}`:"No estimate"}</span></td><td><div class="row-actions"><button class="tiny-btn" title="Use one unit" data-action="use-one" data-id="${item.id}"><span class="material-symbols-outlined">remove</span></button><button class="tiny-btn" title="Edit ingredient" data-action="edit-ingredient" data-id="${item.id}"><span class="material-symbols-outlined">edit</span></button><button class="tiny-btn" title="Remove ingredient" data-action="delete-pantry" data-id="${item.id}"><span class="material-symbols-outlined">delete</span></button></div></td></tr>`).join("")}</tbody></table>`}
function renderPantry(){return `<div class="page-head"><div><div class="eyebrow">WHAT'S IN YOUR KITCHEN</div><h1 class="page-title">My pantry</h1><p class="subtitle">Keep your ingredients and estimated expiry dates in one handy place.</p></div><button class="btn btn-primary" data-action="add-ingredient"><span class="material-symbols-outlined">add</span>Add ingredient</button></div><div class="notice">Expiry dates are optional estimates to help plan meals. They do not determine whether food is safe to eat.</div><div class="pantry-toolbar"><input id="pantry-search" class="inline-search" placeholder="Search pantry ingredients…" style="margin-right:auto"><span class="tag">${state.pantry.length} items</span></div><section class="panel" id="pantry-table-wrap">${ingredientTable()}</section><div class="section-head"><h2>Cook something with these</h2><button class="text-link" data-page="assistant">Ask the assistant →</button></div><p class="subtitle" style="font-size:12px">Tell Pantry AI what you feel like eating and it will compare recipes with your current pantry.</p>`}
function visibleRecipes(){let recipes = state.recipes;
  if (state.page === "saved") recipes = recipes.filter(recipe => state.saved.has(recipe.id));
  if (state.availability === "ready") recipes = recipes.filter(recipe => recipe.ready);
  if (state.availability === "one") recipes = recipes.filter(oneIngredientShort);
  if(state.search){const q=state.search.toLowerCase();recipes=recipes.filter(r=>(r.name+" "+r.description+" "+r.cuisine+" "+r.category+" "+r.ingredients.map(i=>i.name).join(" ")).toLowerCase().includes(q))}if(state.diet!=="all")recipes=recipes.filter(r=>r.diet.includes(state.diet)||(state.diet==="vegetarian"&&r.diet.includes("vegan")));return recipes}
function renderRecipes(){
  if (state.page === "saved" && !state.saved.size) {
    return `<h1 class="page-title">Saved recipes</h1><section class="panel empty-state"><h3>No favourites yet</h3><p>Select Save recipe on a dish to keep it here.</p><button class="btn btn-primary" data-page="recipes">Browse recipes</button></section>`;
  }
  const recipes=visibleRecipes();return `<div class="page-head"><div><div class="eyebrow">A TABLE FULL OF POSSIBILITIES</div><h1 class="page-title">${state.page === "saved" ? "Saved recipes" : "Indian recipes"}</h1><p class="subtitle">Familiar favourites and regional dishes, ready to meet your pantry.</p></div><button class="btn btn-primary" data-page="assistant"><span class="material-symbols-outlined">auto_awesome</span>Find my dinner</button></div><div class="toolbar"><input id="recipe-search" class="inline-search" placeholder="Search recipes, dishes or ingredients…" value="${esc(state.search)}"><select id="diet-filter" class="select"><option value="all">All diets</option><option value="vegetarian" ${state.diet==="vegetarian"?"selected":""}>Vegetarian</option><option value="vegan" ${state.diet==="vegan"?"selected":""}>Vegan</option><option value="gluten-free" ${state.diet==="gluten-free"?"selected":""}>Gluten-free</option></select><select id="availability-filter" aria-label="Pantry availability" class="select"><option value="all">All pantry matches</option><option value="ready" ${state.availability==="ready"?"selected":""}>Ready to cook</option><option value="one" ${state.availability==="one"?"selected":""}>Missing just one</option></select><span class="tag">${recipes.length} recipes</span></div><div class="recipe-grid">${recipes.map(r=>cardRecipe(r)).join("")||`<div class="panel empty-state" style="grid-column:1/-1"><span class="material-symbols-outlined">search_off</span><h3>No recipes found</h3><p>${state.availability === "one" ? "No recipes match these filters with exactly one ingredient short. Update your pantry or clear the filters." : "Try another dish or clear your filters."}</p><button class="btn btn-quiet btn-sm" data-action="clear-search">Clear filters</button></div>`}</div>`}
function markdown(text){let html=esc(text);html=html.replace(/\*\*(.+?)\*\*/g,"<strong>$1</strong>").replace(/^\s*[-•]\s+(.+)$/gm,"• $1").replace(/\n/g,"<br>");return html}
function renderMessage(message) {
  const content = message.role === "assistant" ? markdown(message.content) : esc(message.content);
  const cards = (message.recipes || []).map((recipe, index) => `
    <div class="mini-recipe"><strong>${index + 1}. ${esc(recipe.name)}</strong>
      <small>${recipe.matchPercent}% pantry match · ${recipe.prepMinutes} min</small>
      <button class="btn btn-quiet btn-sm" data-action="recipe-detail" data-id="${recipe.id}">See recipe</button>
    </div>`).join("");
  const hasPlanTotal = message.role === "assistant" && message.id && message.content.startsWith("Three-day meal plan")
    && message.content.includes("\nShopping total for all three dinners\n");
  const planButton = hasPlanTotal ? `<div><button class="btn btn-primary btn-sm" data-action="add-plan" data-id="${Number(message.id)}" ${message.planAdded ? "disabled" : ""}>${message.planAdded ? "Added to shopping list" : "Add missing ingredients to shopping list"}</button></div>` : "";
  const provider = message.provider === "gemini" ? "Gemini" : message.provider === "local" ? "Local reply" : "";
  return `<div class="message ${message.role}">${provider ? `<small class="reply-provider">${provider}</small>` : ""}${content}${planButton}${cards ? `<div class="message-recipes">${cards}</div>` : ""}</div>`;
}
function renderAssistant(){if(!state.messages.length)state.messages=[{role:"assistant",content:"Namaste! I’m your Pantry AI cooking companion. I can look at the ingredients you’ve added, find Indian recipes from my recipe collection, and help you use things marked to expire soon.\n\nWhat sounds good today?"}];return `<div class="chat-wrap"><div class="page-head"><div><div class="eyebrow">YOUR PANTRY, MEET YOUR COOKING BRAIN</div><h1 class="page-title">Ask Pantry AI</h1><p class="subtitle">A conversational recipe helper grounded in your pantry and Indian recipes.</p></div><span class="tag"><span class="material-symbols-outlined" style="font-size:14px">${state.mode==="gemini"?"cloud_done":"offline_bolt"}</span>${state.mode==="gemini"?"Gemini configured":"Local RAG mode"}</span></div><section class="chat-panel"><div class="chat-header"><div class="assistant-avatar"><span class="material-symbols-outlined">auto_awesome</span></div><div><strong>Pantry AI assistant</strong><div class="online">Here to help you cook</div></div></div><div class="chat-messages" id="chat-messages">${state.messages.map(renderMessage).join("")}</div><div class="chat-suggestions"><button class="suggestion" data-prompt="Plan three days of dinners for 2 people using my pantry.">Three-day meal plan</button><button class="suggestion" data-prompt="What can I cook with the ingredients in my pantry?">🍲 Use what I have</button><button class="suggestion" data-prompt="What should I cook using ingredients that expire soon?">⏳ Use soon</button><button class="suggestion" data-prompt="Suggest a quick vegetarian Indian dinner">🌿 Quick vegetarian dinner</button><button class="suggestion" data-prompt="How do I make paneer curry?">🧀 Paneer curry</button></div><form class="chat-compose" id="chat-form"><textarea id="chat-input" rows="1" placeholder="Ask for dinner ideas, steps for the second recipe, or a serving change…" aria-label="Message Pantry AI"></textarea><button class="btn btn-primary" type="submit" aria-label="Send message"><span class="material-symbols-outlined">send</span></button></form><div class="chat-note">Recipe suggestions come from your pantry and the Indian recipe collection. Expiry dates are estimates.</div></section></div>`}
const aisleIngredients = {
  "Produce": "cabbage|capsicum|bell pepper|carrot|cauliflower|cilantro|coriander|coconut|curry leaves|drumstick|eggplant|brinjal|garlic|ginger|green chilli|green chili|lemon|mint|mixed vegetables|mushrooms|mushroom|okra|bhindi|onion|peas|potato|potatoes|aloo|red chilli|spinach|palak|spring onion|tomato|tomatoes",
  "Dairy & eggs": "butter|cream|egg|eggs|milk|whole milk|paneer|panner|yogurt|yoghurt|curd|dahi|cheese|ghee",
  "Meat & seafood": "chicken|fish|minced meat|mutton|prawns|prawn|shrimp",
  "Grains, pulses & nuts": "basmati rice|rice|cooked rice|flattened rice|poha|chickpeas|chickpea|chana|kidney beans|rajma|moth beans|noodles|red lentils|lentils|toor dal|urad dal|cashews|peanuts",
  "Spices & seasonings": "amchur|bay leaf|biryani masala|black pepper|cardamom|chaat masala|chole masala|coriander powder|coriander seeds|cumin|jeera|dried red chilli|fenugreek seeds|garam masala|misal masala|mustard seeds|pav bhaji masala|red chilli powder|saffron|sambar powder|sesame seeds|tamarind|turmeric|haldi|salt",
  "Oils, sauces & canned goods": "coconut milk|ginger garlic paste|mustard oil|oil|rose water|soy sauce|tamarind chutney|tomato ketchup|vinegar",
  "Flour & baking": "all purpose flour|cornflour|corn flour|eno fruit salt|gram flour|besan|semolina|sugar|flour|atta",
  "Bread & snacks": "farsan|kulcha|pani puri shells|pav|bread",
  "Refrigerated foods": "dosa batter|idli batter",
};

const aisleByName = new Map(Object.entries(aisleIngredients).flatMap(([aisle, names]) =>
  names.split("|").map(name => [name, aisle])
));

function shoppingAisle(name) {
  const key = name.toLowerCase().trim().replace(/[-_]+/g, " ").replace(/\s+/g, " ");
  return aisleByName.get(key) || aisleByName.get(key.replace(/ies$/, "i").replace(/s$/, "")) || "Other items";
}

function shoppingByAisle(items) {
  const groups = new Map();
  for (const item of items) {
    const aisle = shoppingAisle(item.name);
    if (!groups.has(aisle)) groups.set(aisle, []);
    groups.get(aisle).push(item);
  }
  return [...Object.keys(aisleIngredients), "Other items"].filter(aisle => groups.has(aisle)).map(aisle =>
    `<section class="shopping-aisle"><h3>${esc(aisle)}</h3>${groups.get(aisle).map(shoppingRow).join("")}</section>`
  ).join("");
}

function openInstamartList() {
  const items = state.shopping.filter(item => !item.checked);
  if (!items.length) return;
  const dialog = $("#instamart-dialog");
  const choices = $("#instamart-items");
  const status = $("#instamart-status");
  const next = $("#instamart-next");
  const list = $("#instamart-list");
  choices.innerHTML = items.map((item, index) =>
    `<label class="instamart-item"><input type="checkbox" value="${index}" checked>
      <span>${esc(item.name)}</span><strong>${esc(item.quantity)}</strong></label>`).join("");
  const selected = () => Array.from(choices.querySelectorAll("input:checked"), input => items[Number(input.value)]);
  function updateCount() {
    const count = selected().length;
    next.disabled = count === 0;
    status.textContent = `${count} of ${items.length} selected`;
  }
  function showReview(review) {
    $("#instamart-choices").hidden = review;
    $("#instamart-selection-actions").hidden = review;
    $("#instamart-review").hidden = !review;
    $("#instamart-review-actions").hidden = !review;
    updateCount();
  }
  choices.onchange = updateCount;
  next.onclick = () => {
    list.value = selected().map(item => `${item.name} — ${item.quantity}`).join("\n");
    showReview(true);
    $("#instamart-copy").focus();
  };
  $("#instamart-back").onclick = () => { showReview(false); next.focus(); };
  $("#instamart-copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(list.value);
      status.textContent = "List copied. Open Instamart when ready.";
    } catch {
      list.focus();
      list.select();
      status.textContent = "Copy the selected text using your device’s Copy command.";
    }
  };
  showReview(false);
  dialog.showModal();
}

function renderShopping(){const open=state.shopping.filter(x=>!x.checked),done=state.shopping.filter(x=>x.checked);return `<div class="page-head"><div><div class="eyebrow">YOUR NEXT MARKET RUN</div><h1 class="page-title">Shopping list</h1><p class="subtitle">Your shopping items are grouped by grocery aisle.</p></div><div class="head-actions"><button class="btn btn-quiet" data-action="instamart" ${open.length ? "" : "disabled"}>Shop with Instamart</button><button class="btn btn-primary" data-action="add-shopping"><span class="material-symbols-outlined">add</span>Add an item</button></div></div><section class="panel"><div class="panel-head"><h2 class="panel-title">To pick up</h2><span class="tag">${open.length} items</span></div>${open.length?shoppingByAisle(open):`<div class="empty-state"><span class="material-symbols-outlined">done_all</span><h3>All caught up</h3><p>Add recipe ingredients or jot down something for the market.</p><button class="btn btn-quiet btn-sm" data-action="add-shopping"><span class="material-symbols-outlined">add</span>Add item</button></div>`}${done.length?`<div class="section-head"><h2 style="font-size:16px">Picked up</h2><button class="text-link" data-action="clear-done">Clear completed</button></div>${done.map(shoppingRow).join("")}`:""}</section>`}
function shoppingRow(item) {
  const purchase = item.checked ? "" : `<button type="button" class="btn btn-quiet btn-sm"
    data-action="toggle-shopping" data-id="${item.id}" aria-haspopup="dialog">Mark purchased</button>`;
  return `<div class="shopping-row ${item.checked ? "done" : ""}">
    <input type="checkbox" ${item.checked ? "checked disabled" : ""} data-action="toggle-shopping"
      data-id="${item.id}" id="shop-${item.id}">
    <label for="shop-${item.id}">${esc(item.name)} <span style="color:#90867e">${esc(item.quantity || "")}</span></label>
    ${purchase}<button class="tiny-btn" data-action="delete-shopping" data-id="${item.id}" aria-label="Remove">
      <span class="material-symbols-outlined">close</span></button></div>`;
}
function renderPage(){refreshExpiryReminders();const root=$("#page-content");root.innerHTML=state.page==="assistant"?renderAssistant():state.page==="pantry"?renderPantry():["recipes","saved"].includes(state.page)?renderRecipes():state.page==="shopping"?renderShopping():renderOverview();bindPageInputs();if(state.page==="assistant"){$("#chat-messages").scrollTop=$("#chat-messages").scrollHeight}}
function renderAuth(signup=false,error=""){state.messages=[];document.body.classList.add("auth-mode");$("#sidebar").style.display="none";$(".topbar").style.display="none";$("#page-content").innerHTML=`<div class="auth-layout"><section class="auth-card"><div class="brand"><span class="brand-mark"><span class="material-symbols-outlined">eco</span></span><span>Pantry AI</span></div><div class="eyebrow">A FRESH START IN YOUR KITCHEN</div><h1 class="page-title">${signup?"Create your kitchen account":"Welcome back"}</h1><p class="subtitle">Your pantry, recipes, and conversations stay in your account.</p>${error?`<div class="notice auth-error">${esc(error)}</div>`:""}<form id="auth-form" class="auth-form">${signup?`<div class="field"><label for="auth-name">Your name</label><input id="auth-name" name="name" autocomplete="name" maxlength="100" required></div>`:""}<div class="field"><label for="auth-email">Email address</label><input id="auth-email" name="email" type="email" autocomplete="email" maxlength="254" required></div><div class="field"><label for="auth-password">Password</label><input id="auth-password" name="password" type="password" autocomplete="${signup?"new-password":"current-password"}" minlength="10" required><small>At least 10 characters.</small></div><button class="btn btn-primary" type="submit">${signup?"Create account":"Sign in"}</button></form><button class="text-link auth-switch" data-action="auth-switch" data-signup="${!signup}">${signup?"Already have an account? Sign in":"New to Pantry AI? Create an account"}</button><p class="auth-privacy">Your pantry data is private to your account.</p></section></div>`;$("#auth-form").addEventListener("submit",async e=>{e.preventDefault();const body=Object.fromEntries(new FormData(e.currentTarget));try{await api(`/api/auth/${signup?"register":"login"}`,{method:"POST",body:JSON.stringify(body)});document.body.classList.remove("auth-mode");$("#sidebar").style.display="";$(".topbar").style.display="";await loadData(true);openKitchenPage()}catch(err){renderAuth(signup,err.message)}})}
function bindPageInputs(){
  const availability = $("#availability-filter");
  availability?.addEventListener("change", () => {
    state.availability = availability.value;
    renderPage();
    $("#availability-filter").focus();
  });
  const pantrySearch=$("#pantry-search");if(pantrySearch)pantrySearch.addEventListener("input",()=>{const value=pantrySearch.value.toLowerCase();const filtered=state.pantry.filter(x=>x.name.toLowerCase().includes(value));$("#pantry-table-wrap").innerHTML=filtered.length?`<table class="pantry-table"><thead><tr><th>Ingredient</th><th>Quantity</th><th>Storage</th><th>Estimated expiry</th><th></th></tr></thead><tbody>${filtered.map(item=>`<tr><td><div class="table-name"><span class="food-icon">${emojiFor(item.name)}</span>${esc(item.name)}</div></td><td>${esc(item.quantity)} ${esc(item.unit)}</td><td>${esc(item.location)}</td><td><span class="expiry-pill ${expiryClass(item.expiry_date)}">${item.expiry_date?dateText(item.expiry_date):"No estimate"}</span></td><td><button class="tiny-btn" data-action="edit-ingredient" data-id="${item.id}"><span class="material-symbols-outlined">edit</span></button><button class="tiny-btn" data-action="delete-pantry" data-id="${item.id}"><span class="material-symbols-outlined">delete</span></button></td></tr>`).join("")}</tbody></table>`:`<div class="empty-state"><h3>No matching ingredients</h3></div>`});const rs=$("#recipe-search");if(rs)rs.addEventListener("input",()=>{state.search=rs.value;const cursor=rs.selectionStart;renderPage();const field=$("#recipe-search");field.focus();field.setSelectionRange(cursor,cursor)});const diet=$("#diet-filter");if(diet)diet.addEventListener("change",()=>{state.diet=diet.value;renderPage()});const form=$("#chat-form");if(form)form.addEventListener("submit",sendChat);const input=$("#chat-input");if(input)input.addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();form.requestSubmit()}})}
async function sendChat(event) {
  event.preventDefault();
  const input = $("#chat-input");
  const question = input.value.trim();
  if (!question || state.messages.some(message => message.loading)) return;
  input.value = "";
  const messages = state.messages;
  const waiting = {role: "assistant", content: "Checking your recipes…", loading: true};
  messages.push({role: "user", content: question}, waiting);
  renderPage();
  try {
    const result = await api("/api/chat", {method: "POST", body: JSON.stringify({message: question})});
    Object.assign(waiting, {id: result.id, content: result.answer, recipes: result.recipes, provider: result.replyProvider, loading: false});
  } catch (error) {
    Object.assign(waiting, {content: error.message, loading: false});
  }
  if (state.messages === messages && state.page === "assistant") renderPage();
}
function openIngredientModal(item=null){const editing=!!item;const value=item||{};const root=$("#modal-root");root.innerHTML=`<div class="modal-backdrop" data-action="close-modal"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title"><div class="modal-header"><h2 id="modal-title">${editing?"Edit ingredient":"Add to your pantry"}</h2><button class="icon-button" data-action="close-modal" aria-label="Close"><span class="material-symbols-outlined">close</span></button></div><form class="modal-body" id="ingredient-form"><div class="form-grid"><div class="field full"><label for="ingredient-name">Ingredient name</label><input required id="ingredient-name" name="name" placeholder="e.g. spinach" value="${esc(value.name||"")}"></div><div class="field"><label for="ingredient-quantity">Quantity</label><input id="ingredient-quantity" name="quantity" type="number" min="0" step="any" value="${esc(value.quantity??1)}"></div><div class="field"><label for="ingredient-unit">Unit</label><select id="ingredient-unit" name="unit">${["item","g","kg","ml","L","cup","tbsp","tsp","bunch","pack","piece","clove","pinch"].map(x=>`<option ${value.unit===x?"selected":""}>${x}</option>`).join("")}</select></div><div class="field"><label for="ingredient-location">Storage location</label><select id="ingredient-location" name="location">${["Pantry","Fridge","Freezer","Counter"].map(x=>`<option ${value.location===x?"selected":""}>${x}</option>`).join("")}</select></div><div class="field"><label for="ingredient-expiry">Estimated expiry</label><input id="ingredient-expiry" name="expiryDate" type="date" value="${esc(value.expiry_date||"")}"></div></div><div class="notice" style="margin-top:14px">Expiry is optional. Enter an estimate from your label or your own judgment.</div><div class="modal-actions"><button class="btn btn-quiet" type="button" data-action="close-modal">Cancel</button><button class="btn btn-primary" type="submit">${editing?"Save changes":"Add ingredient"}</button></div></form></section></div>`;$("#ingredient-form").addEventListener("submit",async e=>{e.preventDefault();const form=new FormData(e.currentTarget);const body=Object.fromEntries(form.entries());body.quantity=Number(body.quantity||1);if(!body.expiryDate)body.expiryDate=null;try{if(editing)await api(`/api/pantry/${item.id}`,{method:"PATCH",body:JSON.stringify(body)});else await api("/api/pantry",{method:"POST",body:JSON.stringify(body)});$("#modal-root").innerHTML="";await loadData();renderPage();toast(editing?"Ingredient updated":"Added to your pantry")}catch(error){toast(error.message)}})}
function splitShoppingAmount(value) {
  return /^(\d+(?:[./]\d+)?|\.\d+)\s*([a-zA-Z]*)(?:\s+(cooked|sprouted|juice))?$/i.exec(String(value).trim());
}

function shoppingUnits(name, requestedUnit = "") {
  const normalize = text => text.trim().toLowerCase().replace(/\bpanner\b/g, "paneer");
  const ingredient = normalize(name);
  const units = new Set();
  function add(unit) { if (unit) units.add(unit); }
  add(requestedUnit);
  const groups = [
    [/^(milk|water|oil|coconut milk|lemon juice|vinegar)$/, ["ml", "L"]],
    [/^(paneer|chicken|mutton|fish|prawns?|.*rice|.*flour|sugar|butter|noodles)$/, ["g", "kg"]],
    [/^(eggs?|onions?|potato(?:es)?|tomato(?:es)?|carrots?|lemons?)$/, ["piece"]],
  ];
  for (const [pattern, options] of groups) {
    if (pattern.test(ingredient)) options.forEach(add);
  }
  for (const recipe of state.recipes) {
    for (const item of recipe.ingredients) {
      if (normalize(item.name) !== ingredient) continue;
      const amount = splitShoppingAmount(item.quantity.replace(/^a pinch$/i, "1 pinch"));
      if (amount) add(amount[2] || "piece");
    }
  }
  for (const lot of state.pantry) {
    if (normalize(lot.name) === ingredient) add(lot.unit);
  }
  return [...units];
}

function unitOptions(units) {
  return units.map(unit => `<option value="${esc(unit)}"></option>`).join("");
}

function openPurchaseModal(item, checkbox) {
  const root = $("#modal-root");
  const requested = String(item.quantity || "").trim();
  const parsed = splitShoppingAmount(requested) || /^(\d+(?:[./]\d+)?|\.\d+)\s+(.+)$/.exec(requested);
  const suggestions = shoppingUnits(item.name, parsed?.[2]);
  const unit = parsed?.[2] || suggestions[0] || "";
  const name = parsed?.[3] === "juice" ? `${item.name} juice`
    : parsed?.[3] ? `${parsed[3]} ${item.name}` : item.name;
  root.innerHTML = `<div class="modal-backdrop"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="purchase-title">
    <div class="modal-header"><h2 id="purchase-title">Add purchase to pantry</h2></div>
    <form class="modal-body" id="purchase-form">
      <p><strong>${esc(name)}</strong> · Shopping list: ${esc(requested)}</p>
      <div class="form-grid">
        <label class="field">Quantity purchased<input name="quantity" type="text" required value="${esc(parsed?.[1] || "")}" placeholder="e.g. 150 or 1/2"></label>
        <label class="field">Unit<input name="unit" list="purchase-units" required maxlength="30" value="${esc(unit)}" placeholder="e.g. g or pack"></label>
        <datalist id="purchase-units">${unitOptions(suggestions)}</datalist>
        <label class="field">Storage location<select name="location" required><option value="">Choose location</option>
          ${["Pantry","Fridge","Freezer","Counter"].map(loc=>`<option>${loc}</option>`).join("")}</select></label>
        <label class="field">Estimated expiry<input name="expiryDate" type="date" required></label>
        <label class="field full"><span><input type="checkbox" name="unknown" style="height:auto"> I don’t know the expiry date</span></label>
      </div>
      <p role="status"></p><div class="modal-actions"><button type="button" class="btn btn-quiet">Cancel</button>
      <button type="submit" class="btn btn-primary">Add to pantry</button></div>
    </form></section></div>`;
  const form = $("#purchase-form", root);
  const fields = form.elements;
  let saving = false;
  function cancel() {
    if (saving) return;
    closeModal();
    checkbox.focus();
  }
  $('button[type="button"]', form).onclick = cancel;
  form.onkeydown = event => { if (event.key === "Escape") cancel(); };
  fields.unknown.onchange = () => {
    fields.expiryDate.disabled = fields.unknown.checked;
    fields.expiryDate.required = !fields.unknown.checked;
  };
  form.onsubmit = async event => {
    event.preventDefault();
    if (saving) return;
    saving = true;
    const body = {quantity: fields.quantity.value.trim(), unit: fields.unit.value.trim(),
      location: fields.location.value, expiryDate: fields.unknown.checked ? null : fields.expiryDate.value};
    for (const control of fields) control.disabled = true;
    let result;
    try {
      result = await api(`/api/shopping-list/${item.id}/purchase`, {method: "POST", body: JSON.stringify(body)});
    } catch (error) {
      saving = false;
      for (const control of fields) control.disabled = false;
      fields.expiryDate.disabled = fields.unknown.checked;
      $('[role="status"]', form).textContent = error.message;
      return;
    }
    closeModal();
    try {
      await loadData();
      renderPage();
      toast(result.alreadyPurchased ? "Purchase already recorded" : `Added ${body.quantity} ${body.unit} of ${name} to your pantry`);
    } catch {
      toast("Purchase saved. Refresh to see your pantry.");
    }
  };
  fields.quantity.focus();
}
function openShoppingModal() {
  const root = $("#modal-root");
  root.innerHTML = `<div class="modal-backdrop" data-action="close-modal"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="shop-title">
    <div class="modal-header"><h2 id="shop-title">Add a shopping item</h2><button class="icon-button" data-action="close-modal" aria-label="Close">×</button></div>
    <form class="modal-body" id="shopping-form"><div class="form-grid">
      <label class="field full">Ingredient<input required name="name" id="shop-name" placeholder="e.g. paneer"></label>
      <label class="field">Quantity<input required name="quantity" id="shop-quantity" value="1" placeholder="e.g. 150 or 1/2"></label>
      <label class="field">Unit<input name="unit" id="shop-unit" list="shop-units" maxlength="30" placeholder="Choose or type a unit"></label>
      <datalist id="shop-units"></datalist></div>
      <div class="modal-actions"><button class="btn btn-quiet" type="button" data-action="close-modal">Cancel</button><button class="btn btn-primary" type="submit">Add to list</button></div>
    </form></section></div>`;
  const form = $("#shopping-form");
  const {name, unit, quantity} = form.elements;
  let manualUnit = false;
  name.addEventListener("input", () => {
    const suggestions = shoppingUnits(name.value);
    $("#shop-units").innerHTML = unitOptions(suggestions);
    if (!manualUnit) unit.value = suggestions[0] || "";
  });
  unit.addEventListener("input", () => { manualUnit = Boolean(unit.value.trim()); });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const parsed = splitShoppingAmount(quantity.value);
    if (!parsed || Number(parsed[1].split("/")[0]) <= 0 || /\/0+$/.test(parsed[1])) return toast("Enter a positive quantity, such as 150 or 1/2.");
    const chosenUnit = parsed[2] || unit.value.trim();
    if (!chosenUnit) { unit.focus(); return toast("Choose or type a unit for this item."); }
    const amount = [parsed[1], chosenUnit, parsed[3]].filter(Boolean).join(" ");
    if (amount.length > 50) return toast("Shorten the quantity or unit.");
    try {
      await api("/api/shopping-list", {method: "POST", body: JSON.stringify({name: name.value.trim(), quantity: amount})});
      await loadData();
      closeModal();
      renderPage();
      toast("Added to shopping list");
    } catch (error) { toast(error.message); }
  });
}
function recipeModal(id){const recipe=state.recipeResults.find(r=>r.id===Number(id))||state.recipes.find(r=>r.id===Number(id));if(!recipe)return;const root=$("#modal-root");root.innerHTML=`<div class="modal-backdrop" data-action="close-modal"><section class="modal" role="dialog" aria-modal="true"><div class="modal-header"><h2>${esc(recipe.name)}</h2><button class="icon-button" data-action="close-modal"><span class="material-symbols-outlined">close</span></button></div><div class="modal-body">${foodImage(recipe,"detail-hero")}<p class="subtitle" style="font-size:12px">${esc(recipe.description)} · ${recipe.prepMinutes} min · serves ${recipe.servings}</p>${recipe.have?`<div class="notice" style="margin-top:12px">Pantry match: ${recipe.matchPercent}% · ${recipe.have.length} ingredients available · ${recipe.missing.length} to get${recipe.pending?.length ? ` · ${recipe.pending.length} to check` : ""}</div>`:""}<div class="detail-section"><h3>Ingredients</h3><ul class="ingredient-check">${ingredientAmounts(recipe)}</ul></div><div class="detail-section"><h3>Let's cook</h3><ol>${recipe.steps.map(step=>`<li>${esc(step)}</li>`).join("")}</ol></div><div class="modal-actions cook-actions"><button class="btn btn-primary" data-action="cook-recipe" data-id="${recipe.id}">Cook this</button><button class="btn btn-quiet" data-action="ask-recipe" data-name="${esc(recipe.name)}">Ask AI about this</button>${recipe.missing?.length?`<button class="btn btn-primary" data-action="add-missing" data-id="${recipe.id}">Add missing to list</button>`:""}</div></div></section></div>`}
function cookIngredient(item) {
  const lots = item.lots.map(lot => `
    <label class="cook-lot">
      <span>${esc(lot.location)} · ${esc(lot.stock)} ${esc(lot.unit)} available
        ${lot.expiry ? ` · dated ${esc(lot.expiry)}` : ""}</span>
      <span>Deduct <input type="text" data-lot="${lot.id}" aria-label="Deduct ${esc(item.name)} in ${esc(lot.unit)} from ${esc(lot.location)}"
        value="${esc(lot.take)}" required> ${esc(lot.unit)}</span>
    </label>`).join("");
  const note = item.status === "short" ? `Short by ${item.shortfall}.`
    : item.status === "check" ? `Check unit or preparation. Pantry: ${item.available}.` : "";
  return `<li><strong>${esc(item.name)}</strong> · Recipe needs ${esc(item.quantity)}
    ${note ? `<div>${esc(note)}</div>` : ""}${lots || "<small>No pantry deduction</small>"}</li>`;
}

function openCookModal(id) {
  const recipe = state.recipes.find(row => row.id === id);
  if (!recipe) return;
  const root = $("#modal-root");
  root.innerHTML = `<div class="modal-backdrop"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="cook-title">
    <div class="modal-header"><h2 id="cook-title">Cook ${esc(recipe.name)}</h2></div>
    <form class="modal-body" id="cook-form">
      <label class="field">Servings <input name="servings" type="number" min="1" max="100" step="1" required value="${recipe.servings}"></label>
      <p>Review the amounts you used. Enter 0 to skip an entry.</p>
      <ul class="ingredient-check cook-ingredients"></ul><p class="notice" role="status"></p>
      <div class="modal-actions"><button type="button" class="btn btn-quiet" data-action="close-modal">Cancel</button>
      <button type="submit" class="btn btn-primary" disabled>Confirm deductions</button></div>
    </form></section></div>`;
  const form = $("#cook-form", root);
  const servings = form.elements.servings;
  const list = $(".cook-ingredients", form);
  const status = $('[role="status"]', form);
  const confirm = $('button[type="submit"]', form);
  const cancel = $('button[type="button"]', form);
  let revision = 0;
  let plan;
  let requestId;
  let saving = false;

  async function preview(message = "") {
    const current = ++revision;
    plan = null;
    confirm.disabled = true;
    list.innerHTML = "";
    status.textContent = "Choose a serving count from 1 to 100.";
    if (!servings.validity.valid) return;
    status.textContent = "Checking your pantry…";
    try {
      const result = await api("/api/cook/preview", {method: "POST",
        body: JSON.stringify({recipeId: id, servings: servings.valueAsNumber})});
      if (current !== revision || !form.isConnected) return;
      plan = result;
      requestId = crypto.randomUUID();
      list.innerHTML = plan.ingredients.map(cookIngredient).join("");
      confirm.disabled = !list.querySelector("input");
      status.textContent = message || (confirm.disabled ? "No matching pantry quantities to deduct."
        : "Entries with the earliest expiry are selected first.");
    } catch (error) {
      if (current === revision) status.textContent = error.message;
    }
  }
  servings.addEventListener("input", () => preview());
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (!plan || saving) return;
    const inputs = [...list.querySelectorAll("input[data-lot]")];
    const amounts = Object.fromEntries(inputs.map(input => [input.dataset.lot, input.value.trim()]));
    saving = true;
    confirm.disabled = cancel.disabled = servings.disabled = true;
    inputs.forEach(input => input.disabled = true);
    try {
      await api("/api/cook/confirm", {method: "POST", body: JSON.stringify({
        recipeId: id, servings: plan.servings, version: plan.version, requestId, amounts
      })});
    } catch (error) {
      saving = false;
      cancel.disabled = servings.disabled = false;
      if (error.status === 409) await preview(error.message);
      else {
        inputs.forEach(input => input.disabled = false);
        confirm.disabled = false;
        status.textContent = error.message;
      }
      return;
    }
    closeModal();
    try {
      await loadData();
      renderPage();
      toast(`Cooked ${recipe.name} for ${plan.servings}. Pantry updated.`);
    } catch {
      toast("Deductions saved. Refresh to see your updated pantry.");
    }
  });
  servings.focus();
  preview();
}

function closeModal(){$("#modal-root").innerHTML=""}
async function saveRecipeShortages(recipeId, ingredient) {
  const recipe = state.recipeResults.find(row => row.id === recipeId)
    || state.recipes.find(row => row.id === recipeId);
  const shortages = (recipe?.missing || []).filter(row => !ingredient || row.name === ingredient);
  if (!shortages.length) return;

  const dialogButtons = document.querySelectorAll('[data-action="add-shortage"], [data-action="add-missing"]');
  for (const control of dialogButtons) control.disabled = true;
  try {
    const shopping = await api("/api/shopping-list");
    for (const shortage of shortages) {
      const quantity = shortage.shortfall || shortage.quantity;
      const listed = shopping.some(row => !row.checked && row.name === shortage.name && row.quantity === quantity);
      if (listed) continue;
      const saved = await api("/api/shopping-list", {
        method: "POST",
        body: JSON.stringify({ name: shortage.name, quantity })
      });
      shopping.unshift(saved);
    }
    state.shopping = shopping;
    $("#shopping-count").textContent = shopping.filter(row => !row.checked).length;
    closeModal();
    setPage("shopping");
    toast(ingredient ? `${ingredient} · ${shortages[0].quantity} on your shopping list` : "Missing ingredients are on your shopping list");
  } finally {
    for (const control of dialogButtons) control.disabled = false;
  }
}
async function handleClick(event){const page=event.target.closest("[data-page]");if(page){setPage(page.dataset.page);return}const prompt=event.target.closest("[data-prompt]");if(prompt){if(state.page!=="assistant")setPage("assistant");requestAnimationFrame(()=>{$("#chat-input").value=prompt.dataset.prompt;$("#chat-form").requestSubmit()});return}const target=event.target.closest("[data-action]");if(!target)return;const action=target.dataset.action;const id=Number(target.dataset.id);try{if(action==="add-plan"){
    target.disabled=true;
    try {
      await api(`/api/shopping-list/plan/${id}`, {method:"POST", body:"{}"});
      const message = state.messages.find(row => row.id === id);
      if (message) message.planAdded = true;
      await loadData();
      setPage("shopping");
      toast("Meal plan added to shopping list");
    } finally { target.disabled=false; }
    return;
  }if(action==="instamart")return openInstamartList();if(action==="bookmark")return await toggleBookmark(target,id);if(action==="auth-switch")return renderAuth(target.dataset.signup==="true");if(action==="logout"){await api("/api/auth/logout",{method:"POST",body:"{}"});return renderAuth()}if(action==="add-ingredient")return openIngredientModal();if(action==="edit-ingredient")return openIngredientModal(state.pantry.find(x=>x.id===id));if(action==="close-modal"){if(target===event.target||target.tagName==="BUTTON")closeModal();return}if(action==="recipe-detail")return recipeModal(id);if(action==="cook-recipe")return openCookModal(id);if(action==="add-shopping")return openShoppingModal();if(action==="delete-pantry"){if(confirm("Remove this ingredient from your pantry?")){await api(`/api/pantry/${id}`,{method:"DELETE"});await loadData();renderPage();toast("Ingredient removed")}return}if(action==="use-one"){const item=state.pantry.find(x=>x.id===id);if(!item)return;const quantity=Math.max(0,Number(item.quantity)-1);if(quantity===0)await api(`/api/pantry/${id}`,{method:"DELETE"});else await api(`/api/pantry/${id}`,{method:"PATCH",body:JSON.stringify({name:item.name, quantity, unit:item.unit, location:item.location, expiryDate:item.expiry_date})});await loadData();renderPage();toast(quantity?"Pantry quantity updated":"Ingredient used up");return}if(action==="delete-shopping"){await api(`/api/shopping-list/${id}`,{method:"DELETE"});await loadData();renderPage();return}if(action==="toggle-shopping"){
    const item=state.shopping.find(row=>row.id===id);
    if(item && !item.checked){
      if (target.type === "checkbox") target.checked=false;
      openPurchaseModal(item,target);
    }
    return;
  }
  if(action==="clear-done"){for(const item of state.shopping.filter(x=>x.checked))await api(`/api/shopping-list/${item.id}`,{method:"DELETE"});await loadData();renderPage();return}if(action==="clear-search"){state.search="";state.diet="all";state.availability="all";renderPage();return}if(action==="add-missing" || action==="add-shortage"){
    await saveRecipeShortages(id, target.dataset.ingredient);
    return;
  }
  if(action==="ask-recipe"){const name=target.dataset.name;closeModal();setPage("assistant");requestAnimationFrame(()=>{$("#chat-input").value=`Tell me more about ${name} and how to make it.`;$("#chat-form").requestSubmit()});return}}catch(error){toast(error.message)}}
function openKitchenPage() {
  const params = new URLSearchParams(location.search);
  const page = params.get("page");
  setPage(["overview", "pantry", "recipes", "saved", "assistant", "shopping"].includes(page) ? page : "overview");
  if (state.page === "recipes" && params.has("recipe")) recipeModal(params.get("recipe"));
  if (state.page === "pantry" && params.get("add") === "1") openIngredientModal();
}

let dataVersion = 0;

async function restoreChatHistory() {
  const original = state.messages;
  try {
    const history = await api("/api/chat/history");
    if (state.messages !== original || original.some(message => message.role === "user")) return;
    if (Array.isArray(history) && history.length) {
      state.messages = history;
      if (state.page === "assistant") renderPage();
    }
  } catch (error) {
    console.warn("Could not restore chat history:", error.message);
  }
}

async function loadData(restoreChat = false) {
  const version = ++dataVersion;
  const [pantry, recipes, shopping, health, saved] = await Promise.all([
    api("/api/pantry"), api("/api/recipes"), api("/api/shopping-list"), api("/api/health"), api("/api/saved-recipes")
  ]);
  if (version !== dataVersion) return;
  Object.assign(state, {pantry, recipes, shopping, saved: new Set(saved), mode: health.aiMode, recipeResults: []});
  $("#recipe-count").textContent = recipes.length;
  $("#shopping-count").textContent = shopping.filter(item => !item.checked).length;
  if (restoreChat) void restoreChatHistory();
  if (!pantry.length) return;

  const ingredients = pantry.filter(item => Number(item.quantity) > 0 && expiryClass(item.expiry_date) !== "past");
  const query = encodeURIComponent(ingredients.map(item => item.name).join(" ") || "recipe");
  // Render the saved inventory immediately, then update suggestions when retrieval finishes.
  api(`/api/recipes?q=${query}&limit=8`).then(results => {
    if (version !== dataVersion || !Array.isArray(results)) return;
    state.recipeResults = results;
    if (state.page === "overview" && !document.body.classList.contains("auth-mode")) renderPage();
  }).catch(error => console.warn("Could not refresh recipe suggestions:", error.message));
}
$("#expiry-bell").addEventListener("click", () => {
  refreshExpiryReminders();
  $("#expiry-reminders").showModal();
});
document.addEventListener("click",handleClick);$("#menu-toggle").addEventListener("click",()=>$("#sidebar").classList.toggle("open"));$("#today-label").textContent=new Date().toLocaleDateString(undefined,{weekday:"long",month:"long",day:"numeric"});
api("/api/health").then(async health=>{state.mode=health.aiMode||"local";state.production=health.vectorStore==="postgresql-pgvector";if(state.production){try{await api("/api/me")}catch(error){if(error.status===401)return renderAuth();throw error}}await loadData(true);openKitchenPage()}).catch(error=>{$("#page-content").innerHTML=`<section class="panel empty-state"><span class="material-symbols-outlined">error</span><h3>Pantry AI could not load</h3><p>${esc(error.message)}. Start the app with Docker Compose or <code>python backend/server.py</code>.</p></section>`});

