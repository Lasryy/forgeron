// Forgeron docs. Everything on the page is readable without this file; it adds copying, tabs, the search and the small demos (.js-only).
{
  const $ = (q, el = document) => el.querySelector(q);
  const $$ = (q, el = document) => [...el.querySelectorAll(q)];
  const fr = document.documentElement.lang === "fr";
  const t = (french, english) => (fr ? french : english);
  document.documentElement.classList.add("js");

  // Language: remember the choice made with the switch, and stay on the same section.
  $$("a.lang").forEach((a) => a.addEventListener("click", () => {
    try { localStorage.setItem("lang", a.hreflang); } catch { /* storage refused */ }
    a.hash = location.hash;
  }));

  // Copying
  const copy = async (text) => {
    try { await navigator.clipboard.writeText(text); return true; } catch { return false; }
  };
  const say = $("#say");
  $$(".cmd").forEach((box) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "copy";
    b.textContent = t("Copier", "Copy");
    b.addEventListener("click", async () => {
      const ok = await copy($("code", box).textContent.trim());
      b.textContent = ok ? t("Copié", "Copied") : t("Échec", "Failed");
      say.textContent = b.textContent;
      setTimeout(() => { b.textContent = t("Copier", "Copy"); }, 1800);
    });
    box.append(b);
  });
  $$(".asks button").forEach((b) => {
    b.dataset.copy = t("Copier", "Copy");
    b.addEventListener("click", async () => {
      const ok = await copy(b.textContent.trim().replace(/^[«"“]\s*|\s*[»"”]$/g, ""));
      b.dataset.copy = ok ? t("Copié", "Copied") : t("Échec", "Failed");
      b.classList.add("done");
      say.textContent = b.dataset.copy;
      setTimeout(() => { b.dataset.copy = t("Copier", "Copy"); b.classList.remove("done"); }, 1800);
    });
  });

  // Tabs: built from the titled panes, so that the page keeps every pane without JavaScript.
  $$("[data-tabs]").forEach((group, n) => {
    const panes = $$(".pane", group);
    const list = document.createElement("div");
    list.className = "tabs";
    list.setAttribute("role", "tablist");
    list.setAttribute("aria-label", group.dataset.tabs);
    const buttons = panes.map((pane, i) => {
      const title = $("h3", pane);
      const b = document.createElement("button");
      b.type = "button";
      b.id = `tab-${n}-${i}`;
      b.textContent = title.textContent;
      b.setAttribute("role", "tab");
      pane.id ||= `pane-${n}-${i}`;
      b.setAttribute("aria-controls", pane.id);
      pane.setAttribute("role", "tabpanel");
      pane.setAttribute("aria-labelledby", b.id);
      title.hidden = true;
      list.append(b);
      return b;
    });
    const show = (i, focus) => {
      buttons.forEach((b, k) => { b.setAttribute("aria-selected", k === i); b.tabIndex = k === i ? 0 : -1; });
      panes.forEach((p, k) => { p.hidden = k !== i; });
      if (focus) buttons[i].focus();
    };
    buttons.forEach((b, i) => {
      b.addEventListener("click", () => show(i));
      b.addEventListener("keydown", (e) => {
        const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
        if (step) { e.preventDefault(); show((i + step + buttons.length) % buttons.length, true); }
      });
    });
    group.prepend(list);
    show(0);
  });

  // Sources: a sentence of the skill points to its line in the register.
  $$(".src").forEach((b) => b.addEventListener("click", () => {
    const on = b.getAttribute("aria-pressed") !== "true";
    $$(".src").forEach((o) => o.setAttribute("aria-pressed", "false"));
    $$(".reg li").forEach((li) => li.classList.remove("on"));
    if (on) {
      b.setAttribute("aria-pressed", "true");
      $("#" + b.dataset.src).classList.add("on");
    }
  }));

  // Merge: untick a rule or leave the contradiction open, and see what verify answers.
  const merge = $("#merge-demo");
  if (merge) {
    const out = $(".out", merge), colon = t(" :", ":");
    const draw = () => {
      const boxes = $$(".rules input", merge);
      const lost = boxes.filter((b) => !b.checked);
      const choice = $(".pick input:checked", merge);
      const lines = [];
      if (!choice) lines.push(t("M004  deux règles opposées : 72 ou 50 caractères\n      → garde-en une, ou écris quand chacune s'applique",
                                "M004  two opposite rules: 72 or 50 characters\n      → keep one, or write when each applies"));
      lost.sort((a, b) => ("ban" in b.dataset) - ("ban" in a.dataset)).forEach((b) => lines.push("ban" in b.dataset
        ? `M017  ${t("interdiction absente", "missing prohibition")} (${b.dataset.from})${colon} ${b.dataset.rule}\n      → ${t("remets-la : seul l'utilisateur peut y renoncer", "put it back: only the user can give it up")}`
        : `M001  ${t("consigne absente", "missing rule")} (${b.dataset.from})${colon} ${b.dataset.rule}\n      → ${t("remets-la, ou note pourquoi elle disparaît", "put it back, or write down why it goes")}`));
      const kept = boxes.length - lost.length + (choice ? 1 : 0);
      const errors = lost.length + (choice ? 0 : 1);
      const dropped = choice && choice.value === "72" ? "50" : "72";
      lines.push("", errors
        ? t(`${errors} erreur(s) : la fusion n'est pas finie`, `${errors} error(s): the merge is not finished`)
        : t(`0 erreur : ${kept} règles gardées, 1 choix noté\n(${dropped} caractères : abandonné par toi)`,
          `0 errors: ${kept} rules kept, 1 choice written down\n(${dropped} characters: dropped by you)`));
      out.textContent = lines.join("\n").trim();
    };
    merge.addEventListener("change", draw);
    draw();
  }

  // Measure: the rule of benchmark.py (exact test, then a Student interval), when each case is won, lost or equal.
  const dial = $("#dial-demo");
  if (dial) {
    const T = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
      2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042];
    const chance = (up, down) => {
      const n = up + down, top = Math.max(up, down);
      let ways = 0, c = 1;
      for (let k = 0; k <= n; k++) { if (k >= top) ways += c; c = (c * (n - k)) / (k + 1); }
      return Math.min(1, (2 * ways) / 2 ** n);
    };
    // How many more cases would settle the question, if the side that leads won them all.
    const needed = (up, down) => {
      let n = 0;
      while (chance(Math.max(up, down) + n, Math.min(up, down)) > 0.05) n++;
      return n;
    };
    const judge = (up, down, same) => {
      const n = up + down + same, gain = (up - down) / n;
      if (n < 3) return "few";
      const sd = Math.sqrt(Math.max(0, up + down - n * gain ** 2) / (n - 1));
      const half = (T[n - 2] * sd) / Math.sqrt(n), side = gain > 0 ? "gain" : "loss";
      if (Math.abs(gain) >= 0.05) {
        if (chance(up, down) <= 0.05) return side;
        if (Math.abs(gain) > half || !Math.min(up, down)) return Math.max(up, down) >= 3 || Math.abs(gain) > half ? side + "?" : "weak";
        return "mixed";
      }
      return up ? "mixed" : n < 6 ? "short" : "same";
    };
    const words = {
      few: [t("non concluant", "inconclusive"), t("Il faut au moins 3 cas pour un premier avis.", "It takes at least 3 cases for a first opinion.")],
      gain: [t("gain", "gain"), t("Le skill améliore les résultats, si ces cas étaient gardés pour la fin.", "The skill improves the results, if these cases were kept for the end.")],
      loss: [t("régression", "regression"), t("Le skill dégrade les résultats.", "The skill makes the results worse.")],
      "gain?": [t("gain probable", "probable gain"), "", t("Il faut encore au moins {} cas où le skill l'emporte, refaire les mêmes ne suffit pas.",
        "The skill must win at least {} more to settle it: running the same cases again is not enough.")],
      "loss?": [t("régression probable", "probable regression"), "", t("Il faut encore au moins {} cas où l'agent seul l'emporte, refaire les mêmes ne suffit pas.",
        "The agent alone must win at least {} more to settle it: running the same cases again is not enough.")],
      weak: [t("non concluant", "inconclusive"), t("Trop peu de cas changent.", "Too few cases change.")],
      short: [t("non concluant", "inconclusive"), t("Aucun écart jusqu'ici : il faut 6 cas pour conclure.", "No gap so far: it takes 6 cases to conclude.")],
      mixed: [t("non concluant", "inconclusive"), t("Les cas se contredisent : regarde ceux qui reculent.", "The cases disagree: look at the ones that got worse.")],
      same: [t("aucun écart", "no gap"), t("Tout réussit : déjà acquis, retire le skill. Tout échoue : échec des deux côtés, revois-le. Entre les deux : aucun gain.",
        "Everything passes: already known, retire the skill. Everything fails: failure on both sides, rework it. In between: no gain.")],
    };
    const draw = () => {
      const [up, down, same] = ["up", "down", "same"].map((k) => {
        const v = Number($(`[name=${k}]`, dial).value);
        $(`[data-for=${k}]`, dial).textContent = v;
        return v;
      });
      $(".dots", dial).innerHTML = "<i class=up></i>".repeat(up) + "<i class=down></i>".repeat(down) + "<i></i>".repeat(same);
      const kind = judge(up, down, same), n = up + down + same, p = chance(up, down);
      const luck = up + down && n >= 3 ? t(`Le hasard donnerait un tel écart ${p < 0.01 ? "moins d'une fois sur 100" : Math.round(p * 100) + " fois sur 100"}.`,
        `Luck alone would give such a gap ${p < 0.01 ? "less than once" : Math.round(p * 100) + " times"} in 100.`) : "";
      const more = (words[kind][2] || "").replace("{}", needed(up, down));
      $(".verdict", dial).textContent = words[kind][0];
      $(".why", dial).textContent = [words[kind][1], luck, more].filter(Boolean).join(" ");
    };
    dial.addEventListener("input", draw);
    draw();
  }

  // Tools: filter by any word of the row, or by the everyday words listed in data-words. The commands kept for developers come in the same order.
  const find = $("#find-tool");
  if (find) {
    const plain = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    const runs = $$(".run");
    const rows = $$(".tools li").map((el, n) => [el, runs[n], plain(`${el.textContent} ${el.dataset.words}`)]);
    find.addEventListener("input", () => {
      const words = plain(find.value).split(/\s+/).filter(Boolean);
      let shown = 0;
      rows.forEach(([el, run, text]) => { el.hidden = run.hidden = !words.every((w) => text.includes(w)); shown += !el.hidden; });
      $("#no-tool").hidden = shown > 0;
    });
  }

  // On a phone, tables show one card per row: each cell needs the name of its column.
  $$(".stack").forEach((table) => {
    const names = $$("thead th", table).map((th) => th.textContent);
    $$("tbody tr", table).forEach((tr) => [...tr.cells].forEach((td, i) => { td.dataset.l = names[i]; }));
  });
}
