// Druckerstatus oben rechts
(function printerPill() {
  const pill = document.getElementById("printer-pill");
  if (!pill) return;
  const update = () =>
    fetch("/api/printer").then(r => r.json()).then(d => {
      pill.classList.toggle("online", d.online);
      pill.classList.toggle("offline", !d.online);
      pill.querySelector(".label").textContent = d.online ? "Drucker online" : "Drucker offline";
    }).catch(() => {});
  update();
  setInterval(update, 30000);
})();

// Cron-Felder: Vorlagen + nächste Läufe
document.querySelectorAll("[data-cron]").forEach(input => {
  const field = input.closest(".field");
  const hint = field.querySelector("[data-cron-hint]");
  const preset = field.querySelector("[data-cron-preset]");
  const defaultHint = hint.textContent;
  let timer;
  const check = () => {
    const expr = input.value.trim();
    if (!expr) { hint.textContent = defaultHint; hint.classList.remove("bad"); input.classList.remove("invalid"); return; }
    fetch("/api/cron?expr=" + encodeURIComponent(expr)).then(r => r.json()).then(d => {
      input.classList.toggle("invalid", !d.valid);
      hint.classList.toggle("bad", !d.valid);
      hint.textContent = d.valid ? "Nächste Läufe: " + d.next.join(" · ") : d.error;
    });
  };
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(check, 300); });
  preset.addEventListener("change", () => { input.value = preset.value; preset.selectedIndex = 0; check(); });
  check();
});

// ID aus dem Namen vorschlagen (nur bei neuen Jobs)
(function idFromName() {
  const name = document.querySelector("[data-name-source]");
  const id = document.querySelector("[data-id-target]");
  if (!name || !id || id.hasAttribute("data-touched")) return;
  id.addEventListener("input", () => id.setAttribute("data-touched", ""));
  name.addEventListener("input", () => {
    if (id.hasAttribute("data-touched")) return;
    id.value = name.value.toLowerCase()
      .replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss")
      .replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);
  });
})();

// Bereiche ein-/ausblenden (Remote-Felder)
document.querySelectorAll("[data-toggle]").forEach(box => {
  const target = document.querySelector(box.dataset.toggle);
  const sync = () => target.classList.toggle("collapsed", !box.checked);
  box.addEventListener("change", sync);
  sync();
});

// Ordner-Browser
(function browser() {
  const dialog = document.getElementById("browser");
  if (!dialog) return;
  const list = dialog.querySelector("[data-browser-list]");
  const label = dialog.querySelector("[data-browser-path]");
  let input, current;

  const load = path =>
    fetch("/api/dirs?path=" + encodeURIComponent(path)).then(r => r.json()).then(d => {
      current = d.path;
      label.textContent = d.path;
      list.innerHTML = "";
      const add = (text, path, cls) => {
        const li = document.createElement("li");
        const b = document.createElement("button");
        b.type = "button"; b.textContent = text; b.className = cls || "";
        b.addEventListener("click", () => load(path));
        li.appendChild(b); list.appendChild(li);
      };
      if (d.parent) add("↑ ..", d.parent, "up");
      d.dirs.forEach(name => add("📁 " + name, d.path.replace(/\/$/, "") + "/" + name));
      if (d.error) { const li = document.createElement("li"); li.className = "muted"; li.textContent = d.error; list.appendChild(li); }
      else if (!d.dirs.length) { const li = document.createElement("li"); li.className = "muted"; li.textContent = "Keine Unterordner"; list.appendChild(li); }
    });

  document.querySelectorAll("[data-browse]").forEach(btn => btn.addEventListener("click", () => {
    input = btn.closest(".path").querySelector("input");
    const start = input.value.trim() || "/mnt";
    load(start.replace(/\/+$/, "") || "/mnt");
    dialog.showModal();
  }));

  dialog.querySelector("[data-browser-choose]").addEventListener("click", () => {
    // Quelle mit "/" am Ende = Inhalt kopieren (wie bisher)
    const trailing = input.name === "source" ? "/" : "";
    input.value = current.replace(/\/$/, "") + trailing;
  });
})();

// Live-Log eines laufenden Backups
(function liveLog() {
  const log = document.getElementById("log");
  if (!log) return;
  const stick = () => { log.scrollTop = log.scrollHeight; };
  stick();
  if (log.dataset.live !== "1") return;
  const timer = setInterval(() => {
    fetch("/api/runs/" + log.dataset.run).then(r => r.json()).then(d => {
      const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
      log.textContent = d.log;
      if (atBottom) stick();
      document.getElementById("run-duration").textContent = d.duration;
      if (d.status !== "running") { clearInterval(timer); location.reload(); }
    });
  }, 2000);
})();
