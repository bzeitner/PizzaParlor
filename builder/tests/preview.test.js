const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

function element() {
  return { value: "", textContent: "", innerHTML: "", disabled: false, append() {} };
}

function setupBuilder() {
  const elements = new Map();
  const requests = [];
  const document = {
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, element());
      return elements.get(selector);
    },
    querySelectorAll() { return []; },
    createElement() { return element(); },
  };
  const context = vm.createContext({
    document,
    location: { search: "" },
    URLSearchParams,
    setTimeout() {},
    clearTimeout() {},
    fetch(url) {
      if (url.endsWith("/menu")) return new Promise(() => {});
      return new Promise(resolve => requests.push(resolve));
    },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "app.js"), "utf8"), context);
  return { context, document, requests };
}

function previewResponse(total) {
  return {
    ok: true,
    json: async () => ({
      description: "Pizza order",
      promo_notes: [],
      price: { subtotal: total, discount: "0.00", tax: "0.00", tip: "0.00", total },
    }),
  };
}

test("an old preview cannot enable submission during the debounce after an edit", async () => {
  const { context, document, requests } = setupBuilder();
  const stalePreview = vm.runInContext("changed(); preview()", context);
  vm.runInContext("changed()", context);

  requests[0](previewResponse("5.00"));
  await stalePreview;
  assert.equal(document.querySelector("#submit").disabled, true);
  assert.equal(document.querySelector("#update").disabled, true);
  assert.equal(document.querySelector("#summary").textContent, "Updating total…");

  const currentPreview = vm.runInContext("preview()", context);
  requests[1](previewResponse("7.00"));
  await currentPreview;
  assert.equal(document.querySelector("#submit").disabled, false);
  assert.equal(document.querySelector("#update").disabled, false);
  assert.equal(vm.runInContext("shownTotal", context), "7.00");
});
