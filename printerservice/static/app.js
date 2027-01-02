// Nur melden, wenn der Drucker fehlt
(function printerNotice() {
  const notice = document.getElementById("printer-off");
  const update = () => fetch("/api/printer").then(r => r.json()).then(d => { notice.hidden = d.online; }).catch(() => {});
  update();
  setInterval(update, 30000);
})();

document.querySelectorAll("[data-confirm]").forEach(form =>
  form.addEventListener("submit", e => { if (!confirm(form.dataset.confirm)) e.preventDefault(); }));

// Ungültige Felder in zugeklappten Bereichen sichtbar machen
document.addEventListener("invalid", e => { const d = e.target.closest("details"); if (d) d.open = true; }, true);

// Übersicht und Detailseite aktuell halten, solange etwas läuft
(function livePage() {
  const main = document.querySelector("main");
  if (!main.querySelector("[data-live]")) return;
  let shown;
  const timer = setInterval(() => fetch(location.href).then(r => r.text()).then(html => {
    const fresh = new DOMParser().parseFromString(html, "text/html").querySelector("main");
    if (fresh.innerHTML !== shown) main.innerHTML = shown = fresh.innerHTML;
    if (!fresh.querySelector("[data-live]")) clearInterval(timer);
  }).catch(() => {}), 3000);
})();

// Zeitplan: Auswahlfelder schreiben in das Cron-Feld
document.querySelectorAll("[data-cron-field]").forEach(field => {
  const raw = field.querySelector("[data-cron-raw]");
  const input = raw.querySelector("input");
  const hint = field.querySelector("[data-cron-hint]");
  const k = Object.fromEntries([...field.querySelectorAll("[data-k]")].map(el => [el.dataset.k, el]));
  const wrap = name => field.querySelector(`[data-k-wrap=${name}]`);

  const m = input.value.trim().match(/^(\d+) (\d+) (\*|\*\/(\d+)|\d+) \* (\*|[0-7])$/);
  k.kind.value = input.value.trim() ? "custom" : "";
  if (m && +m[1] < 60 && +m[2] < 24) {
    const [, min, hour, day, every, weekday] = m;
    const kind = day === "*" ? (weekday === "*" ? "daily" : "weekly")
      : weekday !== "*" ? "custom"
      : every ? (every >= 2 && every <= 15 ? "interval" : "custom")
      : (day >= 1 && day <= 28 ? "monthly" : "custom");
    k.kind.value = kind;
    k.time.value = hour.padStart(2, "0") + ":" + min.padStart(2, "0");
    if (kind === "weekly") k.weekday.value = weekday % 7;
    if (kind === "interval") k.every.value = every;
    if (kind === "monthly") k.day.value = day;
  }

  let timer;
  const check = () => {
    const expr = input.value.trim();
    if (!expr) { hint.textContent = "Läuft nur, wenn du es selbst startest."; hint.classList.remove("bad"); return; }
    fetch("/api/cron?expr=" + encodeURIComponent(expr)).then(r => r.json()).then(d => {
      hint.classList.toggle("bad", !d.valid);
      hint.textContent = d.valid ? "Nächstes Mal: " + d.next[0] : d.error;
    });
  };
  const show = () => {
    const kind = k.kind.value;
    k.weekday.hidden = kind !== "weekly";
    wrap("every").hidden = kind !== "interval";
    wrap("day").hidden = kind !== "monthly";
    wrap("time").hidden = !kind || kind === "custom";
    raw.hidden = kind !== "custom";
  };
  const write = () => {
    const kind = k.kind.value;
    show();
    if (kind !== "custom") {
      const [hour, min] = (k.time.value || "01:00").split(":").map(Number);
      const day = kind === "interval" ? "*/" + (k.every.value || 5) : kind === "monthly" ? k.day.value || 1 : "*";
      input.value = kind ? `${min} ${hour} ${day} * ${kind === "weekly" ? k.weekday.value : "*"}` : "";
    }
    check();
  };
  Object.values(k).forEach(el => el.addEventListener("change", write));
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(check, 300); });
  field.querySelector(".pick").hidden = false;
  show();
  check();
});

// Formular: Art des Backups, Storage-Box-Felder, Vorschläge aus dem Namen
(function jobForm() {
  const form = document.getElementById("job-form");
  if (!form) return;
  const remote = form.elements.remote_enabled;
  const suggested = [...form.querySelectorAll("[data-suggest]")];
  const fresh = "new" in form.dataset;
  const touched = new Set(suggested.filter(el => el.value));

  const slug = text => text.toLowerCase()
    .replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss")
    .replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);

  const sync = () => {
    const kind = form.dataset.kind = form.elements.kind.value;
    document.getElementById("remote-fields").hidden = kind === "local" && !remote.checked;
    // Auch bei bestehenden Backups: neu eingeschaltete Storage Box bekommt einen Vorschlag
    const id = fresh ? slug(form.elements.name.value) : form.elements.id.value;
    suggested.forEach(el => {
      if (touched.has(el)) return;
      const isSource = el.name === "destination" && kind === "remote";
      el.value = id && !isSource ? el.dataset.suggest.replace("{id}", id) : "";
    });
  };
  suggested.forEach(el => el.addEventListener("input", () => touched.add(el)));
  form.elements.name.addEventListener("input", sync);
  form.addEventListener("change", sync);
  sync();
})();

// Ordner auswählen
(function browser() {
  const dialog = document.getElementById("browser");
  if (!dialog) return;
  const list = dialog.querySelector("[data-browser-list]");
  const label = dialog.querySelector("[data-browser-path]");
  const create = dialog.querySelector("[data-browser-new]");
  const [newName, newButton, newError] = ["input", "button", "small"].map(tag => create.querySelector(tag));
  let input, current;

  const load = path =>
    fetch("/api/dirs?path=" + encodeURIComponent(path)).then(r => r.json()).then(d => {
      current = d.path;
      label.textContent = d.path;
      newName.value = newError.textContent = "";
      list.innerHTML = "";
      const add = (text, path, cls) => {
        const li = document.createElement("li");
        const b = document.createElement("button");
        b.type = "button"; b.textContent = text; b.className = cls;
        b.addEventListener("click", () => load(path));
        li.appendChild(b); list.appendChild(li);
      };
      if (d.parent) add("Eine Ebene höher", d.parent, "up");
      d.dirs.forEach(name => add(name, d.path.replace(/\/$/, "") + "/" + name, "dir"));
      if (d.error || !d.dirs.length) {
        const li = document.createElement("li");
        li.className = "soft"; li.textContent = d.error || "Keine weiteren Ordner";
        list.appendChild(li);
      }
    });

  document.querySelectorAll("[data-browse]").forEach(btn => btn.addEventListener("click", () => {
    input = btn.closest(".path").querySelector("input");
    create.hidden = input.name === "source"; // Freigaben sind nur lesend eingebunden
    load(input.value.trim().replace(/\/+$/, "") || btn.dataset.browse);
    dialog.showModal();
  }));

  newButton.addEventListener("click", () =>
    fetch("/api/dirs", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: current, name: newName.value })
    }).then(r => r.json()).then(d => { if (d.error) newError.textContent = d.error; else load(d.path); }));
  newName.addEventListener("keydown", e => {
    if (e.key === "Enter") { e.preventDefault(); newButton.click(); } // sonst schließt Enter den Dialog
  });

  dialog.querySelector("[data-browser-choose]").addEventListener("click", () => {
    // "/" am Ende = Inhalt des Ordners kopieren
    input.value = current.replace(/\/$/, "") + (input.name === "source" ? "/" : "");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
})();

// Protokoll eines laufenden Backups
(function liveLog() {
  const log = document.getElementById("log");
  if (!log || log.dataset.running !== "1") return;
  log.scrollTop = log.scrollHeight;
  const timer = setInterval(() => {
    fetch("/api/runs/" + log.dataset.run).then(r => r.json()).then(d => {
      const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
      log.textContent = d.log;
      if (atBottom) log.scrollTop = log.scrollHeight;
      document.getElementById("run-duration").textContent = d.duration;
      if (d.status !== "running") { clearInterval(timer); location.reload(); }
    }).catch(() => {});
  }, 2000);
})();
