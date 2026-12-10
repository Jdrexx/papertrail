export function node(tag, text = null, className = "") {
  const element = document.createElement(tag);
  if (text !== null) element.textContent = text;
  if (className) element.className = className;
  return element;
}

export function link(text, href, className = "", selected = false) {
  const element = node("a", text, className);
  element.href = href;
  if (selected) element.dataset.selection = "";
  return element;
}

function heading(title, action) {
  const wrapper = node("div", null, "inspector-heading");
  const text = node("h2", title);
  text.tabIndex = -1;
  wrapper.append(text, action);
  return wrapper;
}

export function documentView(info, page, selectionUrl, extractReceipt) {
  const view = document.createDocumentFragment();
  const title = info?.title || `Document ${page.document_id}`;
  const pageCount = info?.page_count;
  const isPdf = title.toLowerCase().endsWith(".pdf");
  const original = link(
    "Open original",
    `/api/v1/documents/${page.document_id}/file${isPdf ? `#page=${page.page_number}` : ""}`,
    "button",
  );
  original.target = "_blank";
  original.rel = "noopener";
  view.append(heading(title, original));

  const nav = node("nav", null, "page-nav");
  nav.setAttribute("aria-label", "Source pages");
  const pageLink = (label, number) =>
    link(
      label,
      selectionUrl({ documentId: page.document_id, page: number }),
      "",
      true,
    );
  if (page.page_number > 1)
    nav.append(pageLink("Previous", page.page_number - 1));
  const label = pageCount
    ? `Page ${page.page_number} of ${pageCount}`
    : `Page ${page.page_number}`;
  nav.append(node("span", label));
  if (page.page_number < pageCount)
    nav.append(pageLink("Next", page.page_number + 1));
  view.append(nav);

  const pre = node(
    "pre",
    page.text || "No text was extracted from this page.",
    "source-text",
  );
  pre.tabIndex = 0;
  view.append(pre);
  if (page.text.trim() && page.text.length <= 200_000) {
    const extract = node("button", "Extract receipt rows from page", "button");
    const status = node("p", "", "workspace-status");
    status.setAttribute("role", "status");
    extract.addEventListener("click", async () => {
      status.textContent = "Extracting receipt rows…";
      status.removeAttribute("data-error");
      extract.disabled = true;
      try {
        await extractReceipt(`${title} / Page ${page.page_number}`, page.text);
      } catch (error) {
        status.textContent = error.message;
        status.setAttribute("data-error", "");
      } finally {
        extract.disabled = false;
      }
    });
    view.append(extract, status);
  }
  return view;
}

function reviewField(label, name, value) {
  const wrapper = node("label", label);
  const input = node("input");
  input.name = name;
  input.value = value;
  input.required = name !== "date";
  if (name === "amount") input.inputMode = "decimal";
  wrapper.append(input);
  return wrapper;
}

function receiptRow(row, rowNumber, saveRow) {
  const form = node("form", null, "receipt-row");
  form.setAttribute("aria-label", `Receipt row ${rowNumber}`);
  const save = node("button", "Save row", "button primary");
  const status = node("p", "", "row-status");
  status.setAttribute("role", "status");
  form.append(
    reviewField("Date", "date", row.date),
    reviewField("Description", "description", row.description),
    reviewField("Amount", "amount", row.amount),
    save,
    node("p", `Original: ${row.raw}`, "original-line"),
    status,
  );
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new window.FormData(form));
    save.disabled = true;
    status.textContent = "Saving…";
    status.removeAttribute("data-error");
    try {
      await saveRow(rowNumber, data);
      status.textContent = "Row saved.";
    } catch (error) {
      status.textContent = error.message;
      status.setAttribute("data-error", "");
    } finally {
      save.disabled = false;
    }
  });
  return form;
}

export function receiptView(title, receipt, saveRow) {
  const view = document.createDocumentFragment();
  const download = link(
    "Download CSV",
    `/api/v1/receipts/${receipt.receipt_id}/export.csv`,
    "button",
  );
  view.append(heading(title, download));
  if (!receipt.rows.length) {
    view.append(
      node(
        "p",
        "No receipt rows were found. Paste text with one amount per line and try again.",
      ),
    );
  } else {
    view.append(
      ...receipt.rows.map((row, index) => receiptRow(row, index + 1, saveRow)),
    );
  }
  return view;
}
