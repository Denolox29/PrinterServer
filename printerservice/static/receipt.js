(function receiptEditor() {
  const state = JSON.parse(JSON.stringify(window.RECEIPT));
  const saved = JSON.stringify(state);
  const paper = document.getElementById("paper");
  const saveBtn = document.getElementById("save-btn");
  const saveState = document.getElementById("save-state");
  let sample = "local_ok";
  let timer;

  const dirty = () => {
    const changed = JSON.stringify(state) !== saved;
    saveBtn.disabled = !changed;
    saveState.textContent = changed ? "Ungespeicherte Änderungen" : "";
  };

  // Einfache Felder
  document.querySelectorAll("[data-bind]").forEach(el => {
    const key = el.dataset.bind;
    if (el.type === "checkbox") el.checked = !!state[key];
    else el.value = state[key];
    el.addEventListener(el.tagName === "SELECT" || el.type === "checkbox" ? "change" : "input", () => {
      state[key] = el.type === "checkbox" ? el.checked : el.type === "number" ? Number(el.value || 0) : el.value;
      changed();
    });
  });

  // Feldlisten
  function renderFields(container) {
    const list = state[container.dataset.fields];
    container.innerHTML = "";
    list.forEach((f, i) => {
      const row = document.createElement("div");
      row.className = "field-row" + (f.enabled ? "" : " off");
      row.innerHTML = `
        <input type="checkbox" class="en" ${f.enabled ? "checked" : ""} aria-label="Drucken">
        <span class="fname">${window.FIELD_NAMES[f.key] || f.key}</span>
        <input type="text" class="lbl" value="" maxlength="30" aria-label="Beschriftung">
        <label class="hide" title="Weglassen, wenn der Wert leer oder 0 ist"><input type="checkbox" ${f.hide_if_empty ? "checked" : ""}> nur wenn nicht 0</label>
        <span class="move">
          <button type="button" class="btn quiet up" ${i === 0 ? "disabled" : ""} aria-label="Nach oben">↑</button>
          <button type="button" class="btn quiet down" ${i === list.length - 1 ? "disabled" : ""} aria-label="Nach unten">↓</button>
        </span>`;
      const lbl = row.querySelector(".lbl");
      lbl.value = f.label;
      row.querySelector(".en").addEventListener("change", e => { f.enabled = e.target.checked; row.classList.toggle("off", !f.enabled); changed(); });
      lbl.addEventListener("input", e => { f.label = e.target.value; changed(); });
      row.querySelector(".hide input").addEventListener("change", e => { f.hide_if_empty = e.target.checked; changed(); });
      row.querySelector(".up").addEventListener("click", () => { [list[i - 1], list[i]] = [list[i], list[i - 1]]; renderFields(container); changed(); });
      row.querySelector(".down").addEventListener("click", () => { [list[i + 1], list[i]] = [list[i], list[i + 1]]; renderFields(container); changed(); });
      container.appendChild(row);
    });
  }
  document.querySelectorAll("[data-fields]").forEach(renderFields);

  // Vorschau
  function draw(data) {
    paper.style.setProperty("--cols", data.width);
    paper.innerHTML = "";
    data.lines.forEach(line => {
      const div = document.createElement("div");
      if (line.length === 1 && line[0].cut) {
        div.className = "cut";
        div.textContent = line[0].cut === "FULL" ? "✂ Vollschnitt" : "✂ Teilschnitt";
      } else {
        div.className = "line";
        line.forEach(seg => {
          const span = document.createElement("span");
          span.textContent = seg.t;
          if (seg.b) span.classList.add("b");
          if (seg.i) span.classList.add("i");
          div.appendChild(span);
        });
        if (!line.length) div.innerHTML = "&nbsp;";
      }
      paper.appendChild(div);
    });
  }

  function refresh() {
    fetch("/api/receipt/preview", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ receipt: state, sample })
    }).then(r => r.json()).then(d => {
      if (d.error) { paper.innerHTML = `<div class="error">${d.error.join("<br>")}</div>`; return; }
      draw(d);
    });
  }

  function changed() { dirty(); clearTimeout(timer); timer = setTimeout(refresh, 200); }

  document.querySelectorAll("[data-sample]").forEach(btn => btn.addEventListener("click", () => {
    document.querySelectorAll("[data-sample]").forEach(b => b.setAttribute("aria-pressed", b === btn));
    sample = btn.dataset.sample;
    refresh();
  }));

  saveBtn.addEventListener("click", () => {
    saveBtn.disabled = true;
    fetch("/api/receipt", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ receipt: state })
    }).then(r => r.json()).then(d => {
      if (d.error) { saveState.textContent = d.error.join(", "); saveBtn.disabled = false; return; }
      location.href = "/receipt?msg=" + encodeURIComponent("Bon gespeichert.");
    });
  });

  const testBtn = document.getElementById("test-btn");
  testBtn.addEventListener("click", () => {
    testBtn.disabled = true;
    const old = testBtn.textContent;
    testBtn.textContent = "Drucke …";
    fetch("/api/receipt/test", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ receipt: state, sample })
    }).then(async r => {
      const d = await r.json();
      testBtn.textContent = r.ok ? "Gedruckt" : (d.detail || "Fehler");
    }).catch(() => { testBtn.textContent = "Fehler"; })
      .finally(() => setTimeout(() => { testBtn.textContent = old; testBtn.disabled = false; }, 2500));
  });

  window.addEventListener("beforeunload", e => { if (!saveBtn.disabled) e.preventDefault(); });
  refresh();
})();
