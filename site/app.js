(() => {
  // ─── i18n ────────────────────────────────────────────────────────────────
  const I18N = {
    "pt-BR": {
      subtitle:    "SCOBY fotografada sob luz controlada. A câmera acende brevemente em cada captura e volta ao escuro.",
      tabProject:  "O Projeto",
      tabTable:    "Evolução",
      tabMap:      "Mapa de cor",
      dateLabel:   "Data",
      allBtn:      "Todas",
      allDatesOpt: "Todas as datas",
      photosOne:   "foto",
      photosMany:  "fotos",
      colImage:    "Imagem",
      colTime:     "Hora",
      colColor:    "Cor média",
      emptyMsg:    "Nenhuma foto para esta seleção.",
      pageInfo:    (cur, total) => `Página ${cur} de ${total}`,
      prevBtn:     "‹ Anterior",
      nextBtn:     "Próxima ›",
      loading:     "Carregando…",
      errorPrefix: "Erro:",
      mapHelp:     "Cada coluna representa 30 minutos. A cor da célula vem da última foto desse intervalo.",
    },
    "en-US": {
      subtitle:    "SCOBY captured under controlled light. The camera flashes briefly each capture, then returns to dark.",
      tabProject:  "The Project",
      tabTable:    "Evolution",
      tabMap:      "Color map",
      dateLabel:   "Date",
      allBtn:      "All",
      allDatesOpt: "All dates",
      photosOne:   "photo",
      photosMany:  "photos",
      colImage:    "Image",
      colTime:     "Time",
      colColor:    "Avg color",
      emptyMsg:    "No photos for this selection.",
      pageInfo:    (cur, total) => `Page ${cur} of ${total}`,
      prevBtn:     "‹ Prev",
      nextBtn:     "Next ›",
      loading:     "Loading…",
      errorPrefix: "Error:",
      mapHelp:     "Each column represents 30 minutes. The cell color is from the last photo in that interval.",
    },
  };

  function detectLang() {
    const stored = localStorage.getItem("kombucha-lang");
    if (stored && I18N[stored]) return stored;
    const bl = (navigator.language || "").toLowerCase();
    return bl.startsWith("en") ? "en-US" : "pt-BR";
  }

  let lang = detectLang();
  let t    = I18N[lang];

  // ─── DOM refs ────────────────────────────────────────────────────────────
  const $ = (id) => document.getElementById(id);
  const dateSelect = $("date");
  const resetBtn   = $("reset");
  const rowsEl     = $("rows");
  const countEl    = $("count");
  const statusEl   = $("status");
  const prevBtn    = $("prev");
  const nextBtn    = $("next");
  const pageInfoEl = $("page-info");
  const colormapEl = $("colormap");
  const lb       = $("lightbox");
  const lbImg    = $("lb-img");
  const lbCap    = $("lb-caption");
  const lbClose  = $("lb-close");
  const lbPrev   = $("lb-prev");
  const lbNext   = $("lb-next");

  const PAGE_SIZE = 10;
  let allPhotos = [];
  let filtered  = [];
  let pageIndex = 0;
  let mapData   = null;
  let mapLoaded = false;

  // Lightbox navigates whatever list it was opened with (table view → filtered;
  // map view → allPhotos), so prev/next stays sensible per-context.
  let lbList = [];
  let lbIdx  = 0;

  const setStatus = (msg) => { statusEl.textContent = msg || ""; };
  const fmtCount  = (n)   => `${n} ${n === 1 ? t.photosOne : t.photosMany}`;

  function formatDayLabel(dateStr) {
    const [_y, m, d] = dateStr.split("-");
    return lang === "pt-BR" ? `${d}/${m}` : `${m}/${d}`;
  }

  // ─── Translations ───────────────────────────────────────────────────────
  function applyTranslations() {
    document.documentElement.lang = lang;
    document.querySelectorAll("[data-i18n]").forEach(el => {
      const key = el.dataset.i18n;
      if (t[key] !== undefined) el.textContent = t[key];
    });
    const firstOpt = dateSelect.querySelector("option");
    if (firstOpt) firstOpt.textContent = t.allDatesOpt;
    document.querySelectorAll(".lang-btn").forEach(b => {
      b.classList.toggle("active", b.dataset.lang === lang);
    });
    // Show only the project article matching the current language.
    document.querySelectorAll(".project[data-lang]").forEach(el => {
      el.hidden = el.dataset.lang !== lang;
    });
  }

  function setLang(newLang) {
    if (!I18N[newLang] || newLang === lang) return;
    lang = newLang;
    t = I18N[lang];
    localStorage.setItem("kombucha-lang", lang);
    applyTranslations();
    render();
    if (mapLoaded) renderMap();
  }

  // ─── Tabs / views ───────────────────────────────────────────────────────
  function setView(name) {
    document.querySelectorAll(".tab").forEach(b => {
      b.classList.toggle("active", b.dataset.view === name);
    });
    document.querySelectorAll(".view").forEach(v => {
      v.hidden = v.dataset.view !== name;
    });
    localStorage.setItem("kombucha-view", name);
    if (name === "map" && !mapLoaded) loadMap();
  }

  // ─── Table view ─────────────────────────────────────────────────────────
  async function loadAll() {
    setStatus(t.loading);
    const res = await fetch(`/photos/all.json?cb=${Date.now()}`);
    if (!res.ok) throw new Error(`all.json ${res.status}`);
    const data = await res.json();
    allPhotos = data.photos || [];
    populateDateSelect();
    setStatus("");
  }

  function populateDateSelect() {
    const dates = [...new Set(allPhotos.map(p => p.date))];
    dateSelect.innerHTML =
      `<option value="">${t.allDatesOpt}</option>` +
      dates.map(d => `<option value="${d}">${d}</option>`).join("");
  }

  function applyFilter() {
    const dateFilter = dateSelect.value;
    filtered = dateFilter ? allPhotos.filter(p => p.date === dateFilter) : allPhotos.slice();
    pageIndex = 0;
    render();
  }

  function render() {
    countEl.textContent = fmtCount(filtered.length);

    const start = pageIndex * PAGE_SIZE;
    const slice = filtered.slice(start, start + PAGE_SIZE);

    if (slice.length === 0) {
      rowsEl.innerHTML = `<tr><td colspan="3" class="empty">${t.emptyMsg}</td></tr>`;
    } else {
      rowsEl.innerHTML = slice.map((p, i) => {
        const colorCell = p.color
          ? `<div class="color-box">
               <span class="swatch" style="background:${p.color.hex}"></span>
               <span class="color-text">
                 <span class="color-hex">${p.color.hex}</span>
                 <span class="color-rgb">rgb(${p.color.rgb[0]}, ${p.color.rgb[1]}, ${p.color.rgb[2]})</span>
               </span>
             </div>`
          : `<span class="color-placeholder">—</span>`;
        return `
          <tr>
            <td class="thumb-cell">
              <img class="thumb" loading="lazy" src="/photos/${p.filename}" alt="" data-idx="${start + i}">
            </td>
            <td class="time-cell">${p.date}<br><span class="time">${p.time}</span></td>
            <td class="color-cell">${colorCell}</td>
          </tr>`;
      }).join("");

      rowsEl.querySelectorAll(".thumb").forEach(el => {
        el.addEventListener("click", () => openLightbox(filtered, parseInt(el.dataset.idx, 10)));
      });
    }

    const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
    pageInfoEl.textContent = t.pageInfo(pageIndex + 1, totalPages);
    prevBtn.disabled = pageIndex === 0;
    nextBtn.disabled = pageIndex >= totalPages - 1;
  }

  // ─── Map view ───────────────────────────────────────────────────────────
  async function loadMap() {
    if (mapLoaded) return;
    setStatus(t.loading);
    try {
      const res = await fetch(`/photos/colormap.json?cb=${Date.now()}`);
      if (res.ok) {
        mapData = await res.json();
      } else if (res.status === 404) {
        mapData = { dates: [], slots_per_day: 48 };
      } else {
        throw new Error(`colormap.json ${res.status}`);
      }
      renderMap();
      mapLoaded = true;
      setStatus("");
    } catch (e) {
      setStatus(`${t.errorPrefix} ${e.message}`);
    }
  }

  function renderMap() {
    if (!mapData || !mapData.dates || mapData.dates.length === 0) {
      colormapEl.innerHTML = `<p class="empty">${t.emptyMsg}</p>`;
      return;
    }

    const slotsPerDay = mapData.slots_per_day || 48;

    // Hour header: one label every 4 hours, each spanning 8 columns (4h × 2 slots/h)
    const headerCells = [`<div class="cm-corner"></div>`];
    for (let h = 0; h < 24; h += 4) {
      headerCells.push(
        `<div class="cm-hour" style="grid-column: span 8">${String(h).padStart(2, "0")}h</div>`
      );
    }

    // Data rows
    const rows = mapData.dates.map(d => {
      const dayLabel = `<div class="cm-day" title="${d.date}">${formatDayLabel(d.date)}</div>`;
      const cells = d.slots.map((slot, i) => {
        if (!slot) return `<div class="cm-cell empty"></div>`;
        const hh = String(Math.floor(i / 2)).padStart(2, "0");
        const mm = i % 2 === 0 ? "00" : "30";
        const title = `${d.date} ${hh}:${mm} — ${slot.hex} (${slot.time})`;
        return `<div class="cm-cell" style="background:${slot.hex}" title="${title}" data-filename="${slot.filename}"></div>`;
      }).join("");
      return dayLabel + cells;
    }).join("");

    colormapEl.innerHTML = `
      <div class="cm-grid" style="grid-template-columns: minmax(40px, 60px) repeat(${slotsPerDay}, minmax(0, 1fr));">
        ${headerCells.join("")}
        ${rows}
      </div>
    `;

    // Cell click → open in lightbox using the full allPhotos list
    colormapEl.querySelectorAll(".cm-cell[data-filename]").forEach(el => {
      el.addEventListener("click", () => {
        const fn = el.dataset.filename;
        const idx = allPhotos.findIndex(p => p.filename === fn);
        if (idx >= 0) openLightbox(allPhotos, idx);
      });
    });
  }

  // ─── Lightbox ───────────────────────────────────────────────────────────
  function openLightbox(list, idx) {
    lbList = list;
    lbIdx  = idx;
    showLightboxPhoto();
    lb.hidden = false;
    document.body.style.overflow = "hidden";
  }

  function showLightboxPhoto() {
    const p = lbList[lbIdx];
    if (!p) return;
    lbImg.src = `/photos/${p.filename}`;
    lbCap.textContent = `${p.date} ${p.time}  ·  ${lbIdx + 1} / ${lbList.length}`;
  }

  function closeLightbox() {
    lb.hidden = true;
    lbImg.src = "";
    document.body.style.overflow = "";
  }

  function navLightbox(delta) {
    if (lbList.length === 0) return;
    lbIdx = (lbIdx + delta + lbList.length) % lbList.length;
    showLightboxPhoto();
  }

  // ─── Wire-up ────────────────────────────────────────────────────────────
  dateSelect.addEventListener("change", applyFilter);
  resetBtn.addEventListener("click", () => { dateSelect.value = ""; applyFilter(); });
  prevBtn.addEventListener("click", () => { if (pageIndex > 0) { pageIndex--; render(); } });
  nextBtn.addEventListener("click", () => {
    const totalPages = Math.ceil(filtered.length / PAGE_SIZE);
    if (pageIndex < totalPages - 1) { pageIndex++; render(); }
  });

  document.querySelectorAll(".lang-btn").forEach(b => {
    b.addEventListener("click", () => setLang(b.dataset.lang));
  });
  document.querySelectorAll(".tab").forEach(b => {
    b.addEventListener("click", () => setView(b.dataset.view));
  });

  lbClose.addEventListener("click", closeLightbox);
  lbPrev.addEventListener("click",  () => navLightbox(-1));
  lbNext.addEventListener("click",  () => navLightbox(1));
  lb.addEventListener("click", (e) => { if (e.target === lb) closeLightbox(); });
  document.addEventListener("keydown", (e) => {
    if (lb.hidden) return;
    if (e.key === "Escape") closeLightbox();
    else if (e.key === "ArrowLeft")  navLightbox(-1);
    else if (e.key === "ArrowRight") navLightbox(1);
  });

  (async () => {
    try {
      applyTranslations();
      await loadAll();
      applyFilter();
      // Restore last view; new visitors land on the project description.
      setView(localStorage.getItem("kombucha-view") || "project");
    } catch (e) {
      setStatus(`${t.errorPrefix} ${e.message}`);
    }
  })();
})();
