import { documentView, link, node, receiptView } from "./views.js";

const { FormData, history, location, URLSearchParams } = window;
const api = "/api/v1";
const $ = (id) => document.getElementById(id);
const supported = new Set(["pdf", "png", "jpg", "jpeg", "tif", "tiff", "txt"]);
const emptyInspector = $("inspector").firstElementChild;
let documents = [];
let receipts = [];
let searchRevision = 0;
let viewRevision = 0;

async function request(path, options) {
  const response = await fetch(`${api}${path}`, options);
  if (response.ok) return response.json();
  const body = await response.json().catch(() => null);
  const detail = Array.isArray(body?.detail)
    ? body.detail[0]?.msg
    : body?.detail;
  throw new Error(detail || `PaperTrail returned HTTP ${response.status}.`);
}

function withJson(method, data) {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  };
}

function updateStatus(element, text, error = false) {
  element.textContent = text;
  element.toggleAttribute("data-error", error);
}

function selectionUrl({ documentId, page, receiptId }) {
  const params = new URLSearchParams(location.search);
  for (const selected of ["document", "page", "receipt"])
    params.delete(selected);
  if (documentId) params.set("document", documentId);
  if (page) params.set("page", page);
  if (receiptId) params.set("receipt", receiptId);
  return `/?${params}#inspector`;
}

function selectedIds() {
  const params = new URLSearchParams(location.search);
  const id = (key) => {
    const value = Number(params.get(key));
    return Number.isSafeInteger(value) && value > 0 ? value : null;
  };
  return {
    documentId: id("document"),
    page: id("page") || 1,
    receiptId: id("receipt"),
  };
}

function renderList(parent, items, emptyText) {
  parent.replaceChildren(...items);
  if (!items.length) parent.append(node("li", emptyText, "empty-list"));
}

function fileRow(label, count, href, active) {
  const row = node("li");
  const item = link(label, href, "", true);
  item.firstChild.replaceWith(node("span", label, "file-name"));
  item.append(node("span", count, "file-detail"));
  if (active) item.setAttribute("aria-current", "page");
  row.append(item);
  return row;
}

function renderLibrary() {
  const { documentId, receiptId } = selectedIds();
  renderList(
    $("documents"),
    documents.map((item) =>
      fileRow(
        item.title,
        `${item.page_count} ${item.page_count === 1 ? "page" : "pages"}`,
        selectionUrl({ documentId: item.id, page: 1 }),
        item.id === documentId && !receiptId,
      ),
    ),
    "No documents yet.",
  );
  renderList(
    $("receipts"),
    receipts.map((item) =>
      fileRow(
        item.source,
        `${item.row_count} ${item.row_count === 1 ? "row" : "rows"}`,
        selectionUrl({ receiptId: item.id }),
        item.id === receiptId,
      ),
    ),
    "No receipts yet.",
  );
}

async function refreshLibrary() {
  [documents, receipts] = await Promise.all([
    request("/documents"),
    request("/receipts"),
  ]);
  renderLibrary();
}

async function openSelection(focus = false) {
  const revision = ++viewRevision;
  const inspector = $("inspector");
  const selection = selectedIds();
  const { documentId, page, receiptId } = selection;
  if (!documentId && !receiptId) {
    inspector.replaceChildren(emptyInspector);
    return;
  }
  inspector.replaceChildren(node("p", "Opening source…"));
  try {
    let view;
    if (receiptId) {
      const receipt = receipts.find((item) => item.id === receiptId);
      const result = await request(`/receipts/${receiptId}`);
      view = receiptView(
        receipt?.source || `Receipt ${receiptId}`,
        result,
        async (row, data) =>
          request(
            `/receipts/${receiptId}/rows/${row}`,
            withJson("PATCH", data),
          ),
      );
    } else {
      const document = documents.find((item) => item.id === documentId);
      const result = await request(`/documents/${documentId}/pages/${page}`);
      view = documentView(document, result, selectionUrl, extractReceipt);
    }
    if (revision !== viewRevision) return;
    inspector.replaceChildren(view);
    if (focus) inspector.querySelector("h2")?.focus();
  } catch (error) {
    if (revision === viewRevision) {
      inspector.replaceChildren(
        node("h2", "Can’t open source"),
        node("p", error.message),
      );
    }
  }
}

async function select(selection) {
  history.pushState({}, "", selectionUrl(selection));
  renderLibrary();
  await openSelection(true);
}

function searchResult(hit) {
  const row = node("li");
  const document = documents.find((item) => item.id === hit.document_id);
  if (hit.domain === "plan_page" && hit.page_number) {
    const name = document
      ? `${document.title} / Page ${hit.page_number}`
      : hit.filename;
    row.append(
      link(
        name,
        selectionUrl({ documentId: hit.document_id, page: hit.page_number }),
        "result-title",
        true,
      ),
    );
  } else if (hit.domain === "receipt") {
    row.append(
      link(
        hit.filename,
        selectionUrl({ receiptId: hit.document_id }),
        "result-title",
        true,
      ),
    );
  } else {
    row.append(node("span", hit.filename, "result-title"));
  }
  row.append(node("p", hit.snippet));
  return row;
}

async function search() {
  const revision = ++searchRevision;
  const query = new URLSearchParams(location.search).get("q")?.trim() || "";
  const matches = $("matches");
  $("search").value = query;
  matches.hidden = !query;
  if (!query) return;
  matches.replaceChildren(node("p", "Searching…"));
  try {
    const { results } = await request(
      `/search?${new URLSearchParams({ q: query })}`,
    );
    if (revision !== searchRevision) return;
    matches.replaceChildren(
      node("h2", results.length ? "Search results" : "No matching text"),
    );
    if (results.length) {
      const list = node("ul", null, "result-list");
      list.append(...results.map(searchResult));
      matches.append(list);
    }
  } catch (error) {
    if (revision === searchRevision)
      matches.replaceChildren(node("p", error.message));
  }
}

async function extractReceipt(source, text) {
  const result = await request(
    "/process",
    withJson("POST", { source: source.slice(0, 500), text }),
  );
  await refreshLibrary();
  await select({ receiptId: result.receipt_id });
}

async function upload(files) {
  const input = $("file-input");
  const status = $("upload-status");
  if (input.disabled || !files.length) return;
  input.disabled = true;
  try {
    let added = 0;
    let active;
    const errors = [];
    for (const file of files) {
      updateStatus(status, `Adding ${file.name}…`);
      try {
        const extension = file.name.split(".").at(-1).toLowerCase();
        if (!supported.has(extension))
          throw new Error("Choose a PDF, image, or text file.");
        const hasReceiptText = extension === "txt";
        const data = new FormData();
        data.append("file", file);
        const addedFile = await request(
          hasReceiptText ? "/upload" : "/documents",
          { method: "POST", body: data },
        );
        active = hasReceiptText
          ? { receiptId: addedFile.receipt_id }
          : { documentId: addedFile.id, page: 1 };
        added += 1;
      } catch (error) {
        errors.push(`${file.name}: ${error.message}`);
      }
    }
    if (active) {
      await refreshLibrary();
      await select(active);
      await search();
    }
    const summary =
      added > 0 ? `Added ${added} ${added === 1 ? "file" : "files"}.` : "";
    updateStatus(
      status,
      [summary, ...errors].filter(Boolean).join(" "),
      errors.length > 0,
    );
  } catch (error) {
    updateStatus(status, error.message, true);
  } finally {
    input.disabled = false;
    input.value = "";
  }
}

$("search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const url = new URL(location.href);
  const q = $("search").value.trim();
  if (q) url.searchParams.set("q", q);
  else url.searchParams.delete("q");
  history.pushState({}, "", url);
  search();
});

$("paste-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.submitter;
  const status = $("workspace-status");
  button.disabled = true;
  updateStatus(status, "Extracting receipt rows…");
  try {
    await extractReceipt(
      $("receipt-name").value.trim() || "Manual receipt",
      $("receipt-text").value,
    );
    event.target.reset();
    updateStatus(status, "Receipt added.");
  } catch (error) {
    updateStatus(status, error.message, true);
  } finally {
    button.disabled = false;
  }
});

$("file-input").addEventListener("change", (event) =>
  upload([...event.target.files]),
);
$("drop-zone").addEventListener("dragover", (event) => {
  if (!event.dataTransfer.types.includes("Files")) return;
  event.preventDefault();
  event.currentTarget.setAttribute("data-dragging", "");
});
$("drop-zone").addEventListener("dragleave", (event) => {
  if (!event.currentTarget.contains(event.relatedTarget))
    event.currentTarget.removeAttribute("data-dragging");
});
$("drop-zone").addEventListener("drop", (event) => {
  event.preventDefault();
  event.currentTarget.removeAttribute("data-dragging");
  upload([...event.dataTransfer.files]);
});

document.addEventListener("click", (event) => {
  const anchor = event.target.closest("a[data-selection]");
  if (
    !anchor ||
    event.button !== 0 ||
    event.metaKey ||
    event.ctrlKey ||
    event.shiftKey ||
    event.altKey
  )
    return;
  event.preventDefault();
  history.pushState({}, "", anchor.href);
  renderLibrary();
  openSelection(true);
});
window.addEventListener("popstate", () => {
  renderLibrary();
  search();
  openSelection();
});

try {
  await refreshLibrary();
  await Promise.all([search(), openSelection()]);
} catch (error) {
  updateStatus($("workspace-status"), error.message, true);
}
