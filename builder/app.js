// Override with ?api=http://host:port/api when the service runs elsewhere.
const API = new URLSearchParams(location.search).get("api") || "http://localhost:8000/api";
const $ = selector => document.querySelector(selector);

let menu;            // loaded from the service; the page hard-codes no menu items
let placed;          // the last order the service returned
let submissionKey;   // reused when Send is retried for the same order contents
let previewTimer;
let previewSeq = 0;  // only the newest preview may update the screen
let shownTotal;      // total currently displayed, sent back so the service can confirm it

class ApiError extends Error {
  constructor(data) { super(data.error?.message || "Request failed."); this.data = data; }
}

async function call(path, options = {}) {
  const response = await fetch(`${API}${path}`, options);
  const data = await response.json();
  if (!response.ok) throw new ApiError(data);
  return data;
}

function jsonRequest(method, body, headers = {}) {
  return {method, headers: {"Content-Type": "application/json", ...headers}, body: JSON.stringify(body)};
}

function setMessage(text) { $("#message").textContent = text; }

function addItem() {
  const node = $("#item-template").content.cloneNode(true);
  const article = node.querySelector(".item");
  const sizes = article.querySelector(".size");
  for (const size of menu.sizes) sizes.append(new Option(`${size.id} ($${size.base_price})`, size.id));
  const list = article.querySelector(".toppings");
  for (const category of menu.topping_categories) {
    const group = document.createElement("p");
    group.textContent = `${category.id} (+${category.percent_of_base}% of base): `;
    for (const topping of menu.toppings.filter(t => t.category === category.id)) {
      const label = document.createElement("label");
      const box = Object.assign(document.createElement("input"), {type: "checkbox", value: topping.id});
      label.append(box, ` ${topping.id} `);
      group.append(label);
    }
    list.append(group);
  }
  article.querySelector(".remove").onclick = () => { article.remove(); changed(); };
  article.addEventListener("input", changed);
  $("#items").append(article);
  changed();
}

function payload() {
  return {
    items: [...document.querySelectorAll(".item")].map(item => ({
      size: item.querySelector(".size").value,
      quantity: Number(item.querySelector(".quantity").value),
      toppings: [...item.querySelectorAll(".toppings input:checked")].map(box => box.value),
    })),
    promo_codes: $("#promo").value.split(/[\s,]+/).filter(Boolean),
    tip: {mode: $("#tip-mode").value, value: $("#tip-value").value},
  };
}

// Send and Update are only enabled while the displayed total belongs to the current form.
function setTotalCurrent(total) {
  shownTotal = total;
  $("#submit").disabled = total === undefined;
  $("#update").disabled = total === undefined;
}

function changed() {
  submissionKey = undefined;
  // Invalidate in-flight previews immediately, even before the next request starts.
  previewSeq++;
  setTotalCurrent(undefined);
  $("#summary").textContent = "Updating total…";
  $("#notes").textContent = "";
  clearTimeout(previewTimer);
  previewTimer = setTimeout(preview, 150);
}

async function preview() {
  const seq = ++previewSeq;
  try {
    const data = await call("/preview", jsonRequest("POST", payload()));
    if (seq !== previewSeq) return;  // a newer change is already being priced
    setMessage("");
    const p = data.price;
    $("#summary").innerHTML = "";
    $("#summary").append(Object.assign(document.createElement("p"), {textContent: data.description}));
    const rows = [["Subtotal", `$${p.subtotal}`], ["Discount", `−$${p.discount}`], ["Tax", `$${p.tax}`], ["Tip", `$${p.tip}`], ["Total", `$${p.total}`]];
    const list = document.createElement("dl");
    for (const [label, value] of rows) list.append(Object.assign(document.createElement("dt"), {textContent: label}), Object.assign(document.createElement("dd"), {textContent: value}));
    $("#summary").append(list);
    $("#notes").textContent = data.promo_notes.join(" ");
    setTotalCurrent(p.total);
  } catch (error) {
    if (seq !== previewSeq) return;
    setTotalCurrent(undefined);
    setMessage(error.message);
    $("#summary").innerHTML = "";
    $("#notes").textContent = "";
  }
}

function showPlaced(order) {
  placed = order;
  $("#placed").hidden = false;
  $("#order-info").textContent = `${order.id} — ${order.status} — version ${order.version} — $${order.price.total}`;
}

// A refused change still tells us how the order looks now (409 bodies include it).
function handleError(error, retryHint = "") {
  if (error.data?.order) showPlaced(error.data.order);
  if (error.data?.error?.code === "price_mismatch") changed();
  setMessage(`${error.message}${retryHint}`);
}

async function submit() {
  submissionKey ||= crypto.randomUUID();
  try {
    showPlaced(await call("/orders", jsonRequest("POST", {...payload(), expected_total: shownTotal}, {"Idempotency-Key": submissionKey})));
    setMessage("");
  } catch (error) {
    handleError(error, error instanceof ApiError ? "" : " You can safely retry Send order.");
  }
}

async function update() {
  const body = {expected_version: placed.version, order: payload(), expected_total: shownTotal};
  try { showPlaced(await call(`/orders/${placed.id}`, jsonRequest("PUT", body))); setMessage(""); }
  catch (error) { handleError(error, error instanceof ApiError ? "" : " You can safely retry Update."); }
}

async function cancel() {
  try { showPlaced(await call(`/orders/${placed.id}`, jsonRequest("DELETE", {expected_version: placed.version}))); setMessage(""); }
  catch (error) { handleError(error, error instanceof ApiError ? "" : " You can safely retry Cancel."); }
}

async function refresh() {
  try { showPlaced(await call(`/orders/${placed.id}`)); setMessage(""); }
  catch (error) { handleError(error); }
}

async function start() {
  try { menu = await call("/menu"); }
  catch { setMessage("Could not load the menu. Is the order service running on port 8000?"); return; }
  $("#add").onclick = addItem;
  $(".options").addEventListener("input", changed);
  $("#submit").onclick = submit;
  $("#update").onclick = update;
  $("#cancel").onclick = cancel;
  $("#refresh").onclick = refresh;
  addItem();
}

start();
