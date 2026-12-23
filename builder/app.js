const API = "http://localhost:8000/api";
const toppings = ["pepperoni", "sausage", "extra cheese", "onions", "black olives", "green peppers", "bacon", "chicken", "garlic", "artichoke hearts", "sun-dried tomatoes", "pineapple"];
let previewTimer, placed, submissionKey;

function addItem() {
  const node = document.querySelector("#item-template").content.cloneNode(true);
  const article = node.querySelector(".item"), list = node.querySelector(".toppings");
  toppings.forEach(name => { const label = document.createElement("label"); label.innerHTML = `<input type="checkbox" value="${name}"> ${name}`; list.append(label); });
  article.querySelector(".remove").onclick = () => { article.remove(); changed(); };
  article.addEventListener("input", changed); document.querySelector("#items").append(article); changed();
}
function payload() {
  return {items: [...document.querySelectorAll(".item")].map(item => ({
    size: item.querySelector(".size").value, quantity: Number(item.querySelector(".quantity").value),
    toppings: [...item.querySelectorAll('.toppings input:checked')].map(x => x.value),
  })), promo_codes: document.querySelector("#promo").value.split(/[\s,]+/).filter(Boolean),
  tip: {mode: document.querySelector("#tip-mode").value, value: document.querySelector("#tip-value").value}};
}
function changed() { submissionKey = undefined; clearTimeout(previewTimer); previewTimer = setTimeout(preview, 150); }
async function call(path, options = {}) {
  const response = await fetch(`${API}${path}`, options), data = await response.json();
  if (!response.ok) throw new Error(data.error?.message || "Request failed."); return data;
}
async function preview() {
  try {
    const data = await call("/preview", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload())});
    document.querySelector("#message").textContent = "";
    document.querySelector("#summary").innerHTML = `<p>${data.description}</p><dl><dt>Subtotal</dt><dd>$${data.price.subtotal}</dd><dt>Discount</dt><dd>−$${data.price.discount}</dd><dt>Tax</dt><dd>$${data.price.tax}</dd><dt>Tip</dt><dd>$${data.price.tip}</dd><dt>Total</dt><dd><strong>$${data.price.total}</strong></dd></dl>`;
  } catch (error) { document.querySelector("#message").textContent = error.message; document.querySelector("#summary").innerHTML = ""; }
}
function showPlaced(data) { placed = data; document.querySelector("#placed").hidden = false; document.querySelector("#order-info").textContent = `${data.id} — ${data.status} — version ${data.version} — $${data.price.total}`; }
document.querySelector("#add").onclick = addItem;
document.querySelector(".options").addEventListener("input", changed);
document.querySelector("#submit").onclick = async () => { submissionKey ||= crypto.randomUUID(); try { showPlaced(await call("/orders", {method: "POST", headers: {"Content-Type": "application/json", "Idempotency-Key": submissionKey}, body: JSON.stringify(payload())})); } catch (error) { document.querySelector("#message").textContent = `${error.message} You can safely retry Send order.`; } };
document.querySelector("#refresh").onclick = async () => { try { showPlaced(await call(`/orders/${placed.id}`)); } catch (error) { document.querySelector("#message").textContent = error.message; } };
document.querySelector("#update").onclick = async () => { try { showPlaced(await call(`/orders/${placed.id}`, {method: "PUT", headers: {"Content-Type": "application/json"}, body: JSON.stringify({expected_version: placed.version, order: payload()})})); } catch (error) { document.querySelector("#message").textContent = error.message; } };
document.querySelector("#cancel").onclick = async () => { try { showPlaced(await call(`/orders/${placed.id}`, {method: "DELETE", headers: {"Content-Type": "application/json"}, body: JSON.stringify({expected_version: placed.version})})); } catch (error) { document.querySelector("#message").textContent = error.message; } };
addItem();

