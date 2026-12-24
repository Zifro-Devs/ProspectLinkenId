(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => {
      switch (ch) {
        case "&": return "&amp;";
        case "<": return "&lt;";
        case ">": return "&gt;";
        case '"': return "&quot;";
        case "'": return "&#39;";
        default: return ch;
      }
    });
  }

  function fmtNum(value) {
    const n = Number(value);
    if (!Number.isFinite(n)) return "—";
    return n.toLocaleString("es-CO");
  }

  function fmtMoney(value) {
    if (value === null || value === undefined || value === "") return "—";
    const n = Number(value);
    if (!Number.isFinite(n)) return "—";
    if (n === 0) return "$0.00";
    const abs = Math.abs(n);
    if (abs < 0.01) {
      return "$" + n.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
    }
    if (abs < 1) {
      return "$" + n.toFixed(3).replace(/0$/, "");
    }
    return "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
  }

  function parseDate(value) {
    if (!value) return null;
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? null : d;
  }

  function fmtDateTime(value) {
    const d = parseDate(value);
    if (!d) return "—";
    return d.toLocaleDateString("es-CO", { day: "2-digit", month: "short", year: "numeric" }) +
      " · " + d.toLocaleTimeString("es-CO", { hour: "2-digit", minute: "2-digit" });
  }

  function fmtDate(value) {
    const d = parseDate(value);
    if (!d) return "—";
    return d.toLocaleDateString("es-CO", { day: "2-digit", month: "short", year: "numeric" });
  }

  function normalizeText(value) {
    return String(value || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  }

  function normalizeDomain(value) {
    let d = String(value || "").trim().toLowerCase();
    d = d.replace(/^[a-z]+:\/\//, "");
    d = d.split("/")[0].split("?")[0].split("#")[0];
    if (d.startsWith("www.")) d = d.slice(4);
    d = d.split(":")[0].replace(/\.+$/, "");
    return d;
  }

  async function api(path, { method = "GET", body } = {}) {
    const opts = { method, headers: { Accept: "application/json" } };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(path, opts);
    } catch (err) {
      throw new Error("No se pudo conectar con el servidor local.");
    }
    let data = null;
    const ct = res.headers.get("content-type") || "";
    if (ct.includes("json")) {
      try { data = await res.json(); } catch (err) { data = null; }
    }
    if (res.status === 401) {
      window.location.href = "/login";
      throw new Error("Sesión expirada. Inicia sesión nuevamente.");
    }
    if (!res.ok) {
      let msg = `Error ${res.status}`;
      if (data && data.detail) {
        msg = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
      throw new Error(msg);
    }
    return data;
  }

  let toastTimer = null;
  function toast(message, isError = false) {
    const el = $("#toast");
    if (!el) return;
    el.textContent = message;
    el.classList.toggle("is-error", Boolean(isError));
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, isError ? 6500 : 4200);
  }

  // ---------------------------------------------------------------------------
  // Opciones
  // ---------------------------------------------------------------------------
  const COUNTRY_GROUPS = [
    { value: "latam", label: "Latinoamérica" },
    { value: "eu", label: "Unión Europea" },
    { value: "eea", label: "Espacio Económico Europeo" },
    { value: "dach", label: "DACH (DE, AT, CH)" },
    { value: "nordics", label: "Nórdicos" },
    { value: "baltics", label: "Bálticos" },
    { value: "benelux", label: "Benelux" },
    { value: "cee", label: "Europa Central y Oriental" },
    { value: "cis", label: "CEI" },
    { value: "post_soviet", label: "Ex Unión Soviética" },
    { value: "mena", label: "MENA" },
    { value: "gcc", label: "GCC (Golfo)" },
  ];

  const SENIORITY_OPTIONS = [
    { value: "cxo", label: "Alta dirección (CEO, CTO…)" },
    { value: "vp", label: "Vicepresidente" },
    { value: "director", label: "Director" },
    { value: "manager", label: "Gerente" },
    { value: "founder", label: "Fundador" },
    { value: "owner", label: "Dueño" },
    { value: "head", label: "Jefe de área" },
    { value: "partner", label: "Socio" },
    { value: "senior", label: "Senior" },
    { value: "entry", label: "Junior / inicial" },
    { value: "intern", label: "Practicante" },
    { value: "other", label: "Otro" },
  ];

  const MUST_HAVE_OPTIONS = [
    { value: "email", label: "Cualquier correo" },
    { value: "personalEmail", label: "Correo personal" },
    { value: "workEmail", label: "Correo de trabajo" },
  ];

  const COUNTRIES_RAW =
    "af:Afganistán|al:Albania|de:Alemania|ad:Andorra|ao:Angola|ag:Antigua y Barbuda|sa:Arabia Saudita|dz:Argelia|ar:Argentina|am:Armenia|au:Australia|at:Austria|az:Azerbaiyán|bs:Bahamas|bd:Bangladés|bb:Barbados|bh:Baréin|be:Bélgica|bz:Belice|bj:Benín|by:Bielorrusia|bo:Bolivia|ba:Bosnia y Herzegovina|bw:Botsuana|br:Brasil|bn:Brunéi|bg:Bulgaria|bf:Burkina Faso|bi:Burundi|bt:Bután|cv:Cabo Verde|kh:Camboya|cm:Camerún|ca:Canadá|qa:Catar|td:Chad|cl:Chile|cn:China|cy:Chipre|co:Colombia|km:Comoras|cg:Congo|cd:RD del Congo|kp:Corea del Norte|kr:Corea del Sur|cr:Costa Rica|ci:Costa de Marfil|hr:Croacia|cu:Cuba|dk:Dinamarca|dj:Yibuti|dm:Dominica|ec:Ecuador|eg:Egipto|sv:El Salvador|ae:Emiratos Árabes Unidos|er:Eritrea|sk:Eslovaquia|si:Eslovenia|es:España|us:Estados Unidos|ee:Estonia|sz:Esuatini|et:Etiopía|ph:Filipinas|fi:Finlandia|fj:Fiyi|fr:Francia|ga:Gabón|gm:Gambia|ge:Georgia|gh:Ghana|gi:Gibraltar|gd:Granada|gr:Grecia|gl:Groenlandia|gt:Guatemala|gn:Guinea|gw:Guinea-Bisáu|gq:Guinea Ecuatorial|gy:Guyana|ht:Haití|hn:Honduras|hk:Hong Kong|hu:Hungría|in:India|id:Indonesia|iq:Irak|ir:Irán|ie:Irlanda|is:Islandia|ky:Islas Caimán|fo:Islas Feroe|mh:Islas Marshall|sb:Islas Salomón|tc:Islas Turcas y Caicos|vg:Islas Vírgenes Británicas|vi:Islas Vírgenes de EE. UU.|il:Israel|it:Italia|jm:Jamaica|jp:Japón|jo:Jordania|kz:Kazajistán|ke:Kenia|kg:Kirguistán|ki:Kiribati|kw:Kuwait|la:Laos|ls:Lesoto|lv:Letonia|lb:Líbano|lr:Liberia|ly:Libia|li:Liechtenstein|lt:Lituania|lu:Luxemburgo|mo:Macao|mk:Macedonia del Norte|mg:Madagascar|my:Malasia|mw:Malaui|mv:Maldivas|ml:Malí|mt:Malta|ma:Marruecos|mu:Mauricio|mr:Mauritania|mx:México|fm:Micronesia|md:Moldavia|mc:Mónaco|mn:Mongolia|me:Montenegro|mz:Mozambique|na:Namibia|nr:Nauru|np:Nepal|ni:Nicaragua|ne:Níger|ng:Nigeria|no:Noruega|nz:Nueva Zelanda|om:Omán|nl:Países Bajos|pk:Pakistán|pw:Palaos|ps:Palestina|pa:Panamá|pg:Papúa Nueva Guinea|py:Paraguay|pe:Perú|pf:Polinesia Francesa|pl:Polonia|pt:Portugal|pr:Puerto Rico|gb:Reino Unido|cf:República Centroafricana|cz:República Checa|do:República Dominicana|rw:Ruanda|ro:Rumania|ru:Rusia|ws:Samoa|sm:San Marino|lc:Santa Lucía|vc:San Vicente y las Granadinas|st:Santo Tomé y Príncipe|sn:Senegal|rs:Serbia|sc:Seychelles|sl:Sierra Leona|sg:Singapur|sy:Siria|so:Somalia|lk:Sri Lanka|za:Sudáfrica|sd:Sudán|ss:Sudán del Sur|se:Suecia|ch:Suiza|sr:Surinam|th:Tailandia|tw:Taiwán|tz:Tanzania|tj:Tayikistán|tl:Timor Oriental|tg:Togo|to:Tonga|tt:Trinidad y Tobago|tn:Túnez|tm:Turkmenistán|tr:Turquía|tv:Tuvalu|ua:Ucrania|ug:Uganda|uy:Uruguay|uz:Uzbekistán|vu:Vanuatu|va:Vaticano|ve:Venezuela|vn:Vietnam|ye:Yemen|zm:Zambia|zw:Zimbabue";

  const COUNTRIES = COUNTRIES_RAW.split("|").map((entry) => {
    const idx = entry.indexOf(":");
    return { value: entry.slice(0, idx), label: entry.slice(idx + 1) };
  });

  const FILTER_LABELS = {
    titleKeywords: "Cargo", titleMatch: "Match", seniority: "Seniority", departments: "Departamento",
    headlineKeywords: "Titular", headlineAlsoKeywords: "Titular +", excludeHeadlineKeywords: "Titular −",
    countries: "País", countryGroups: "Región", excludeCountries: "País −", localityKeywords: "Ciudad",
    employerIndustries: "Industria", companyDomains: "Empresa", excludeCompanyDomains: "Empresa −",
    employeeCountMin: "Empleados ≥", employeeCountMax: "Empleados ≤", includeUnknownEmployerSize: "Tamaño desconocido",
    employerHqCountries: "Sede", careerStartYearMin: "Inicio ≥", careerStartYearMax: "Inicio ≤",
    currentRoleStartedAfterYear: "Cargo desde ≥", currentRoleStartedBeforeYear: "Cargo desde ≤",
    currentRoleStartedAfterDate: "Cargo desde", schools: "Escuela", pastEmployerDomains: "Ex empleador",
    pastEmployerCountries: "País ex empleador", pastTitleKeywords: "Cargo pasado", leftPastEmployerAfterYear: "Salida ≥",
    leftPastEmployerBeforeYear: "Salida ≤", stillThereCounts: "Sigue allí", excludeTitleKeywords: "Cargo −",
    mustHave: "Debe tener", connectionsMin: "Conexiones ≥", connectionsMax: "Conexiones ≤",
    activeAfter: "Activo desde", updatedAfter: "Actualizado desde", excludeLowSignal: "Sin baja señal",
    requireCurrentPosition: "Cargo actual", onlyBetweenJobs: "Entre trabajos", maxPerCompany: "Máx/empresa",
    sampleSeed: "Semilla",
  };

  // ---------------------------------------------------------------------------
  // Estado
  // ---------------------------------------------------------------------------
  const state = {
    status: null,
    pricePer1000: 6,
    pricePerProfile: 0.006,
    instantCap: 25,
    tierCap: 10000,
    maxRequestedCount: 25,
    estimate: null,
    estimateDirty: true,
    estimateError: null,
    estimateSeq: 0,
    estimateTimer: null,
    chipFields: {},
    multis: {},
    activeSearchId: null,
    pollTimer: null,
    pollErrors: 0,
    jobRunning: false,
    startingSearch: false,
    lastSearch: null,
    results: { q: "", sort: "probability", page: 1, pageSize: 25, total: 0, pages: 1, items: [], searchId: null, summary: null, cleared: false, noNew: false },
    resultsSeq: 0,
    resultsDebounce: null,
    ai: { status: null, statusSeq: 0, job: null, pollTimer: null },
    drawerSeq: 0,
    drawerMode: null,
    drawerProfileId: null,
  };

  // ---------------------------------------------------------------------------
  // ChipInput / MultiSelect
  // ---------------------------------------------------------------------------
  class ChipInput {
    constructor(el, onChange) {
      this.el = el;
      this.field = el.dataset.field;
      this.max = parseInt(el.dataset.max || "0", 10) || 0;
      this.placeholder = el.dataset.placeholder || "";
      this.values = [];
      this.onChange = onChange;
      this.isDomain = /_domains$/.test(this.field);
      this.el.innerHTML = "";
      this.input = document.createElement("input");
      this.input.type = "text";
      this.input.className = "chip-entry";
      this.input.placeholder = this.placeholder;
      this.input.autocomplete = "off";
      this.input.setAttribute("aria-label", this.placeholder || this.field);
      this.el.appendChild(this.input);

      this.el.addEventListener("click", (e) => {
        if (e.target.closest(".chip button")) return;
        this.input.focus();
      });
      this.input.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === ",") {
          e.preventDefault();
          this.commit(this.input.value);
          this.input.value = "";
        } else if (e.key === "Backspace" && !this.input.value && this.values.length) {
          this.values.pop();
          this.changed();
        }
      });
      this.input.addEventListener("input", () => {
        if (this.input.value.includes(",")) {
          const parts = this.input.value.split(",");
          const remainder = parts.pop();
          parts.forEach((part) => this.add(part));
          this.input.value = remainder;
          this.changed();
        }
      });
      this.input.addEventListener("blur", () => {
        if (this.input.value.trim()) {
          this.commit(this.input.value);
          this.input.value = "";
        }
      });
      this.input.addEventListener("paste", (e) => {
        const text = (e.clipboardData || window.clipboardData)?.getData("text") || "";
        if (/[,\n;]/.test(text)) {
          e.preventDefault();
          text.split(/[,\n;]+/).forEach((part) => this.add(part));
          this.changed();
        }
      });
      this.render();
    }

    normalize(value) {
      let text = String(value || "").trim();
      if (this.isDomain) text = normalizeDomain(text);
      return text;
    }

    add(raw) {
      const value = this.normalize(raw);
      if (!value) return false;
      if (this.values.some((v) => v.toLowerCase() === value.toLowerCase())) return false;
      if (this.max && this.values.length >= this.max) {
        toast(`Máximo ${this.max} valores en este filtro.`, true);
        return false;
      }
      this.values.push(value);
      return true;
    }

    commit(raw) {
      const before = this.values.length;
      String(raw || "").split(",").forEach((part) => this.add(part));
      if (this.values.length !== before) this.changed();
      else this.render();
    }

    changed() {
      this.render();
      this.onChange();
    }

    removeAt(index) {
      this.values.splice(index, 1);
      this.changed();
    }

    getValues() {
      return [...this.values];
    }

    render() {
      this.input.placeholder = this.values.length ? "" : this.placeholder;
      $$(".chip", this.el).forEach((chip) => chip.remove());
      this.values.forEach((value, index) => {
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.appendChild(document.createTextNode(value));
        const btn = document.createElement("button");
        btn.type = "button";
        btn.textContent = "×";
        btn.setAttribute("aria-label", `Quitar ${value}`);
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          this.removeAt(index);
        });
        chip.appendChild(btn);
        this.el.insertBefore(chip, this.input);
      });
    }
  }

  class MultiSelect {
    constructor(el, { options, placeholder, onChange }) {
      this.el = el;
      this.options = options || [];
      this.selected = [];
      this.placeholder = placeholder || "Seleccionar…";
      this.onChange = onChange;
      this.el.innerHTML = `
        <div class="multi-trigger" tabindex="0" role="button" aria-haspopup="listbox" aria-expanded="false">
          <span class="multi-values"></span>
          <span class="multi-caret" aria-hidden="true">▾</span>
        </div>
        <div class="multi-panel">
          <input type="search" class="multi-search" placeholder="Buscar…" autocomplete="off" aria-label="Buscar opciones">
          <div class="multi-options" role="listbox" aria-multiselectable="true"></div>
        </div>`;
      this.trigger = $(".multi-trigger", this.el);
      this.valuesEl = $(".multi-values", this.el);
      this.search = $(".multi-search", this.el);
      this.optionsEl = $(".multi-options", this.el);

      this.trigger.addEventListener("click", (e) => {
        const removeBtn = e.target.closest("button[data-remove]");
        if (removeBtn) {
          e.stopPropagation();
          this.toggleValue(removeBtn.dataset.remove, false, true);
          return;
        }
        this.toggleOpen();
      });
      this.trigger.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          this.toggleOpen();
        } else if (e.key === "Escape") {
          this.close();
        }
      });
      this.search.addEventListener("input", () => this.renderOptions());
      this.search.addEventListener("keydown", (e) => {
        if (e.key === "Escape") this.close();
      });
      this.optionsEl.addEventListener("change", (e) => {
        const input = e.target.closest("input[data-value]");
        if (!input) return;
        this.toggleValue(input.dataset.value, input.checked, false);
      });
      document.addEventListener("click", (e) => {
        if (!this.el.contains(e.target)) this.close();
      });
      this.renderTrigger();
    }

    toggleOpen() {
      const willOpen = !this.el.classList.contains("is-open");
      $$(".multi.is-open").forEach((other) => {
        if (other !== this.el) {
          other.classList.remove("is-open");
          const otherTrigger = $(".multi-trigger", other);
          if (otherTrigger) otherTrigger.setAttribute("aria-expanded", "false");
        }
      });
      this.el.classList.toggle("is-open", willOpen);
      this.trigger.setAttribute("aria-expanded", String(willOpen));
      if (willOpen) {
        this.search.value = "";
        this.renderOptions();
        setTimeout(() => this.search.focus(), 0);
      }
    }

    close() {
      this.el.classList.remove("is-open");
      this.trigger.setAttribute("aria-expanded", "false");
    }

    toggleValue(value, checked, renderOptions = true) {
      if (checked) {
        if (!this.selected.includes(value)) this.selected.push(value);
      } else {
        this.selected = this.selected.filter((v) => v !== value);
      }
      this.renderTrigger();
      if (renderOptions) this.renderOptions();
      this.onChange();
    }

    getValues() {
      return [...this.selected];
    }

    labelFor(value) {
      const opt = this.options.find((o) => o.value === value);
      return opt ? opt.label : value;
    }

    renderTrigger() {
      if (!this.selected.length) {
        this.valuesEl.innerHTML = `<span class="multi-placeholder">${esc(this.placeholder)}</span>`;
        return;
      }
      this.valuesEl.innerHTML = this.selected.map((value) => `
        <span class="chip" title="${esc(value)}">${esc(this.labelFor(value))}
          <button type="button" data-remove="${esc(value)}" aria-label="Quitar ${esc(this.labelFor(value))}">×</button>
        </span>`).join("");
    }

    renderOptions() {
      const query = normalizeText(this.search.value.trim());
      const selected = new Set(this.selected);
      const filtered = this.options.filter((opt) => {
        if (!query) return true;
        return normalizeText(opt.label).includes(query) || normalizeText(opt.value).includes(query);
      });
      if (!filtered.length) {
        this.optionsEl.innerHTML = `<div class="multi-empty">Sin resultados</div>`;
        return;
      }
      this.optionsEl.innerHTML = filtered.map((opt) => `
        <label class="multi-option">
          <input type="checkbox" data-value="${esc(opt.value)}" ${selected.has(opt.value) ? "checked" : ""}>
          <span>${esc(opt.label)}</span>
        </label>`).join("");
    }
  }

  function initComponents() {
    $$(".chip-field").forEach((el) => {
      state.chipFields[el.dataset.field] = new ChipInput(el, () => scheduleEstimate());
    });
    const multiConfig = {
      seniority: { options: SENIORITY_OPTIONS, placeholder: "Seleccionar nivel…" },
      countries: { options: COUNTRIES, placeholder: "Seleccionar países…" },
      exclude_countries: { options: COUNTRIES, placeholder: "Ninguno" },
      employer_hq_countries: { options: COUNTRIES, placeholder: "Cualquier país" },
      past_employer_countries: { options: COUNTRIES, placeholder: "Cualquier país" },
      country_groups: { options: COUNTRY_GROUPS, placeholder: "Seleccionar grupos…" },
      must_have: { options: MUST_HAVE_OPTIONS, placeholder: "Sin requisito" },
    };
    $$("[data-multiselect]").forEach((el) => {
      const cfg = multiConfig[el.dataset.multiselect];
      if (!cfg) return;
      state.multis[el.dataset.multiselect] = new MultiSelect(el, {
        ...cfg,
        onChange: () => scheduleEstimate(),
      });
    });
  }

  // ---------------------------------------------------------------------------
  // Filtros y estimación
  // ---------------------------------------------------------------------------
  function collectFilters() {
    const filters = {};
    Object.entries(state.chipFields).forEach(([field, comp]) => { filters[field] = comp.getValues(); });
    Object.entries(state.multis).forEach(([field, comp]) => { filters[field] = comp.getValues(); });
    $$("#searchForm [data-filter]").forEach((el) => {
      const key = el.dataset.filter;
      if (el.type === "checkbox") {
        if (el.checked) filters[key] = true;
      } else if (el.type === "number") {
        if (el.value !== "" && Number.isFinite(el.valueAsNumber)) filters[key] = Math.trunc(el.valueAsNumber);
      } else {
        const value = el.value.trim();
        if (value) filters[key] = value;
      }
    });
    // El mercado es siempre Colombia.
    filters.countries = ["co"];
    return filters;
  }

  function currentQuantity() {
    const input = $("#requestedCount");
    if (!input || input.value === "") return NaN;
    return Math.trunc(input.valueAsNumber);
  }

  function currentMode() {
    return "run";
  }

  function clientIssues(filters, qty, mode) {
    const issues = [];
    const maxQty = state.maxRequestedCount || 25;
    if (!Number.isFinite(qty) || qty < 1 || qty > maxQty) {
      issues.push(`Puedes buscar como máximo ${fmtNum(maxQty)} clientes por búsqueda.`);
    }
    if (mode === "instant" && Number.isFinite(qty) && qty > state.instantCap) {
      issues.push(`Instant API admite máximo ${state.instantCap} perfiles por solicitud. Usa ejecución estándar o reduce la cantidad.`);
    }
    const whoKeys = ["title_keywords", "headline_keywords", "company_domains", "past_employer_domains", "employer_industries", "locality_keywords", "past_employer_countries"];
    if (!whoKeys.some((key) => Array.isArray(filters[key]) && filters[key].length)) {
      issues.push("Escribe un cargo o una ciudad para buscar.");
    }
    if (Array.isArray(filters.seniority) && filters.seniority.includes("other")) {
      const conflict = filters.seniority.filter((v) => ["owner", "head", "partner", "senior", "entry", "intern"].includes(v));
      if (conflict.length) issues.push("Seniority 'other' no se puede combinar con owner, head, partner, senior, entry o intern.");
    }
    if (filters.only_between_jobs) {
      const conflicts = [];
      if (filters.seniority?.length) conflicts.push("seniority");
      if (filters.departments?.length) conflicts.push("departamentos");
      if (filters.company_domains?.length) conflicts.push("empresas actuales");
      if (filters.exclude_company_domains?.length) conflicts.push("empresas excluidas");
      if (filters.employer_industries?.length) conflicts.push("industrias");
      if (filters.employer_hq_countries?.length) conflicts.push("país de sede");
      if (filters.employee_count_min != null || filters.employee_count_max != null) conflicts.push("tamaño de empresa");
      if (filters.require_current_position) conflicts.push("requerir cargo actual");
      if (filters.max_per_company != null) conflicts.push("máximo por empresa");
      if (conflicts.length) issues.push(`'Solo entre trabajos' no se combina con: ${conflicts.join(", ")}.`);
    }
    const pairs = [
      ["employee_count_min", "employee_count_max", "tamaño de empresa"],
      ["career_start_year_min", "career_start_year_max", "inicio profesional"],
      ["current_role_started_after_year", "current_role_started_before_year", "antigüedad en el cargo"],
      ["connections_min", "connections_max", "conexiones"],
    ];
    pairs.forEach(([minKey, maxKey, label]) => {
      if (filters[minKey] != null && filters[maxKey] != null && filters[minKey] > filters[maxKey]) {
        issues.push(`El valor mínimo de ${label} no puede superar el máximo.`);
      }
    });
    return issues;
  }

  function countAdvancedFilters(filters) {
    const primary = new Set(["title_keywords", "seniority", "countries", "locality_keywords", "employer_industries", "company_domains", "title_match"]);
    let count = 0;
    Object.entries(filters).forEach(([key, value]) => {
      if (primary.has(key)) return;
      if (Array.isArray(value)) { if (value.length) count += 1; }
      else if (value === true) count += 1;
      else if (value !== null && value !== undefined && value !== "") count += 1;
    });
    return count;
  }

  function updateEstimateDisplay() {
    const qty = currentQuantity();
    const mode = currentMode();
    const safeQty = Number.isFinite(qty) && qty > 0 ? qty : 0;
    const cost = safeQty * state.pricePer1000 / 1000;
    const costEl = $("#estimatedCost");
    if (costEl) costEl.textContent = safeQty ? fmtMoney(cost) : "—";
    const priceNote = $("#priceNote");
    if (priceNote) {
      priceNote.textContent = safeQty ? `${fmtNum(safeQty)} × ${fmtMoney(state.pricePerProfile)} por perfil` : "";
    }
    const exclusionNote = $("#exclusionNote");
    if (exclusionNote) {
      if (state.estimate && state.estimate.exclusions) {
        const ex = state.estimate.exclusions;
        exclusionNote.textContent = mode === "run"
          ? `Excluye ${fmtNum(ex.datasets)} dataset(s) y ${fmtNum(ex.person_ids)} persona(s) guardadas`
          : `Instant API · excluye ${fmtNum(ex.person_ids)} personas guardadas`;
      } else {
        exclusionNote.textContent = "";
      }
    }
    const aiNote = $("#aiEstimateNote");
    if (aiNote) {
      const ai = state.ai.status;
      if (!ai) aiNote.textContent = "";
      else if (ai.prompt_error) aiNote.textContent = `IA: ${ai.prompt_error}`;
      else if (!ai.configured) aiNote.textContent = "IA: falta OPENROUTER_API_KEY";
      else {
        const per = ai.to_analyze_count > 0 ? ai.estimated_cost_usd / ai.to_analyze_count : 0.00045;
        aiNote.textContent = safeQty ? `IA automática: ~${fmtMoney(Math.max(0.0001, per) * safeQty)}` : "";
      }
    }
    const advEl = $("#advancedCount");
    if (advEl) {
      const count = countAdvancedFilters(collectFilters());
      advEl.textContent = count ? `${count} activo${count > 1 ? "s" : ""}` : "";
    }
  }

  function currentIssues(extraError) {
    const filters = collectFilters();
    const qty = currentQuantity();
    const mode = currentMode();
    const issues = clientIssues(filters, qty, mode);
    if (state.estimate && state.estimate.errors) {
      state.estimate.errors.forEach((msg) => { if (!issues.includes(msg)) issues.push(msg); });
    }
    if (extraError && !issues.includes(extraError)) issues.push(extraError);
    if (state.estimateError && !issues.includes(state.estimateError)) issues.push(state.estimateError);
    return issues;
  }

  function updateSearchButton() {
    const btn = $("#searchBtn");
    if (!btn) return;
    const qty = currentQuantity();
    const busy = state.jobRunning || state.startingSearch;
    if (state.jobRunning) btn.textContent = "Procesando…";
    else if (state.startingSearch) btn.textContent = "Buscando…";
    else btn.textContent = Number.isFinite(qty) && qty > 0 ? `Buscar ${fmtNum(qty)} clientes` : "Buscar clientes";
    // Siempre se puede pulsar si hay una cantidad válida; al pulsar se espera/valida la estimación.
    btn.disabled = Boolean(busy || !Number.isFinite(qty) || qty < 1);
  }

  function renderEstimate(extraError) {
    const issues = currentIssues(extraError || state.estimateError);
    const issuesEl = $("#estimateIssues");
    if (issuesEl) {
      if (issues.length) {
        issuesEl.hidden = false;
        issuesEl.classList.toggle("is-hint", issues.length === 1 && issues[0].includes("Escribe un cargo"));
        issuesEl.innerHTML = `<ul>${issues.map((msg) => `<li>${esc(msg)}</li>`).join("")}</ul>`;
      } else {
        issuesEl.hidden = true;
        issuesEl.classList.remove("is-hint");
        issuesEl.innerHTML = "";
      }
    }
    const warningsEl = $("#estimateWarnings");
    if (warningsEl) {
      warningsEl.hidden = true;
      warningsEl.innerHTML = "";
    }
    updateEstimateDisplay();
    updateSearchButton(issues);
  }

  function scheduleEstimate() {
    clearTimeout(state.estimateTimer);
    state.estimateDirty = true;
    state.estimateError = null;
    updateEstimateDisplay();
    updateSearchButton();
    state.estimateTimer = setTimeout(() => requestEstimate(), 350);
  }

  async function requestEstimate() {
    const seq = ++state.estimateSeq;
    const filters = collectFilters();
    const qty = currentQuantity();
    const mode = currentMode();
    if (!Number.isFinite(qty) || qty < 1) {
      state.estimate = null;
      state.estimateDirty = false;
      state.estimateError = null;
      renderEstimate();
      return;
    }
    try {
      const data = await api("/api/estimate", { method: "POST", body: { filters, requested_count: qty, execution_mode: mode } });
      if (seq !== state.estimateSeq) return;
      state.estimate = data;
      state.estimateDirty = false;
      state.estimateError = null;
      renderEstimate();
    } catch (err) {
      if (seq !== state.estimateSeq) return;
      state.estimate = null;
      state.estimateDirty = false;
      state.estimateError = err.message;
      renderEstimate(err.message);
    }
  }

  // ---------------------------------------------------------------------------
  // Estado de servicios
  // ---------------------------------------------------------------------------
  async function loadStatus(initial = false) {
    try {
      const data = await api("/api/status");
      state.status = data;
      state.pricePer1000 = Number(data.config.price_per_1000_usd) || 6;
      state.pricePerProfile = Number(data.config.price_per_profile_usd) || state.pricePer1000 / 1000;
      state.instantCap = Number(data.config.instant_cap) || 25;
      state.tierCap = Number(data.config.profile_tier_cap) || 10000;
      state.maxRequestedCount = Number(data.config.max_requested_count) || 25;
      if (initial) {
        const qtyInput = $("#requestedCount");
        if (qtyInput) {
          qtyInput.max = String(state.maxRequestedCount);
          if (!qtyInput.dataset.touched) {
            qtyInput.value = String(Math.min(Number(data.config.default_requested_count) || 25, state.maxRequestedCount));
          }
        }
        const mode = data.config.default_execution_mode || "run";
        const radio = $(`input[name="executionMode"][value="${mode}"]`);
        if (radio) radio.checked = true;
      }
      renderStatus();
      if (initial) {
        scheduleEstimate();
        loadAiStatus();
        loadResults();
      } else {
        requestEstimate();
      }
    } catch (err) {
      const cluster = $("#statusCluster");
      if (cluster) cluster.innerHTML = `<span class="sys-state" title="${esc(err.message)}"><i class="sys-dot error"></i>Sin conexión</span>`;
    }
  }

  function renderStatus() {
    const cluster = $("#statusCluster");
    if (!cluster) return;
    const data = state.status;
    if (!data) return;
    const apify = data.apify || {};
    const database = data.database || {};
    const notes = [];
    let dot = "ok";
    let label = "Apify · PostgreSQL";
    if (!database.configured || !database.ok) {
      dot = "error";
      label = database.configured ? "Base de datos con error" : "Base de datos pendiente";
      if (database.error) notes.push(database.error);
    } else if (!apify.configured) {
      dot = "warn";
      label = "Apify pendiente · PostgreSQL";
      if (apify.error) notes.push(apify.error);
    } else if (!apify.ok) {
      dot = "error";
      label = "Apify con error · PostgreSQL";
      if (apify.error) notes.push(apify.error);
    } else if (apify.username) {
      notes.push(`Conectado como @${apify.username}${apify.plan ? " · plan " + apify.plan : ""}`);
    }
    cluster.innerHTML = `
      <span class="sys-state" title="${esc(notes.join(" · "))}"><i class="sys-dot ${dot}"></i>${esc(label)}</span>
      <button type="button" class="status-refresh" id="refreshStatusBtn">Actualizar</button>`;
    const creditLine = $("#creditLine");
    if (creditLine) {
      creditLine.textContent = apify.ok && apify.credit_usd != null
        ? `${apify.credit_label || "Crédito"}: ${fmtMoney(apify.credit_usd)}`
        : "";
    }
    const refreshBtn = $("#refreshStatusBtn");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", async () => {
        await loadStatus(false);
        await loadAiStatus();
        await loadResults();
      });
    }
  }

  // ---------------------------------------------------------------------------
  // Count previo
  // ---------------------------------------------------------------------------
  async function runCount() {
    const filters = collectFilters();
    const hasFilters = Object.values(filters).some((value) => {
      if (Array.isArray(value)) return value.length > 0;
      if (typeof value === "boolean") return value;
      if (typeof value === "number") return true;
      return typeof value === "string" && value.trim().length > 0;
    });
    const box = $("#countResult");
    box.hidden = false;
    box.classList.remove("is-error");
    if (!hasFilters) {
      box.innerHTML = `<span class="fine">Añade al menos un filtro para consultar disponibilidad.</span>`;
      return;
    }
    const btn = $("#countBtn");
    const originalLabel = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Consultando…";
    box.innerHTML = `<span class="fine">Consultando conteo sin cargo por fila…</span>`;
    try {
      const data = await api("/api/apify/count", { method: "POST", body: { filters } });
      let html = data.total != null
        ? `<strong>${fmtNum(data.total)}</strong>perfiles coinciden con los filtros actuales`
        : `<strong>Conteo recibido</strong>`;
      const notes = [];
      if (data.summary && typeof data.summary === "object") {
        const bits = [];
        ["total", "counted", "costUsd", "capped", "hasMore"].forEach((key) => {
          if (data.summary[key] != null) bits.push(`${key}: ${data.summary[key]}`);
        });
        if (bits.length) notes.push(bits.join(" · "));
      }
      (data.items || []).forEach((item) => {
        if (item && typeof item === "object") {
          const text = item._note || item._error || (item._status && item._status !== "ok" ? `${item._status}: ${item.value || item.count || ""}` : "");
          if (text) notes.push(String(text));
        }
      });
      html += `<span class="fine">Modo count vía Instant API: sin cargo por fila.</span>`;
      if (notes.length) html += `<ul class="count-items">${notes.slice(0, 6).map((n) => `<li>${esc(n)}</li>`).join("")}</ul>`;
      box.innerHTML = html;
    } catch (err) {
      box.classList.add("is-error");
      box.innerHTML = `<strong>No se pudo consultar</strong>${esc(err.message)}`;
    } finally {
      btn.disabled = false;
      btn.textContent = originalLabel;
    }
  }

  // ---------------------------------------------------------------------------
  // Pipeline único: búsqueda Apify -> análisis IA automático
  // ---------------------------------------------------------------------------
  function stopSearchPolling() {
    if (state.pollTimer) {
      clearTimeout(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function stopAiPolling() {
    if (state.ai.pollTimer) {
      clearTimeout(state.ai.pollTimer);
      state.ai.pollTimer = null;
    }
  }

  function showPipeline() {
    const card = $("#jobCard");
    if (card) card.hidden = false;
  }

  let pipelineToken = 0;

  function renderPipelineSearch(search) {
    pipelineToken += 1;
    showPipeline();
    const spinner = $("#jobSpinner");
    if (spinner) spinner.className = "spinner";
    $("#jobTitle").textContent = search?.status === "pending" ? "Preparando la búsqueda…" : "Buscando clientes…";
    $("#jobSub").textContent = "Esto puede tardar unos segundos.";
    const fill = $("#jobProgressFill");
    fill.classList.add("is-indeterminate");
    fill.style.width = "35%";
    $("#jobNotes").innerHTML = "";
  }

  function renderPipelineAi(search, aiJob) {
    pipelineToken += 1;
    showPipeline();
    const spinner = $("#jobSpinner");
    if (spinner) spinner.className = "spinner";
    $("#jobTitle").textContent = "Analizando los perfiles con IA…";
    const total = Number(aiJob.total) || 0;
    const processed = Number(aiJob.processed) || 0;
    $("#jobSub").textContent = total ? `${fmtNum(processed)} de ${fmtNum(total)} analizados` : "";
    const fill = $("#jobProgressFill");
    fill.classList.remove("is-indeterminate");
    fill.style.width = `${total ? Math.round((processed / total) * 100) : 0}%`;
    $("#jobNotes").innerHTML = "";
  }

  function finishPipeline(search, aiJob) {
    pipelineToken += 1;
    const token = pipelineToken;
    showPipeline();
    const fill = $("#jobProgressFill");
    fill.classList.remove("is-indeterminate");
    fill.style.width = "100%";
    const spinner = $("#jobSpinner");
    const failedSearch = Boolean(search && search.status === "failed");
    const failedAi = Boolean(aiJob && aiJob.status === "failed");
    const failedAiOnly = Boolean(!search && failedAi);
    spinner.className = "spinner " + (failedSearch || failedAiOnly ? "is-error" : "is-done");
    const notes = [];
    if (failedSearch) {
      $("#jobTitle").textContent = "No se pudo completar la búsqueda";
      $("#jobSub").textContent = "Intenta nuevamente en unos minutos.";
      notes.push(`<li class="is-error">No se pudo completar la búsqueda. Intenta nuevamente.</li>`);
    } else if (failedAiOnly) {
      $("#jobTitle").textContent = "No se pudo analizar con IA";
      $("#jobSub").textContent = "Los clientes quedaron guardados.";
      notes.push(`<li class="is-error">El análisis con IA quedó incompleto. Puedes reintentarlo arriba.</li>`);
    } else if (search) {
      const delivered = Number(search.delivered_count) || 0;
      $("#jobTitle").textContent = `Listo: ${fmtNum(delivered)} clientes nuevos`;
      if (aiJob) $("#jobSub").textContent = failedAi ? "El análisis con IA quedó incompleto" : `${fmtNum(aiJob.analyzed)} analizados con IA`;
      else $("#jobSub").textContent = delivered ? "Clientes listos para revisar" : "No se encontraron clientes nuevos con estos filtros";
      if (failedAi) notes.push(`<li class="is-muted">Parte del análisis con IA quedó pendiente; puedes reintentarlo arriba.</li>`);
    } else {
      $("#jobTitle").textContent = `Listo: ${fmtNum(aiJob.analyzed)} clientes analizados`;
      $("#jobSub").textContent = failedAi ? "Algunos perfiles quedaron pendientes" : "Lista actualizada";
    }
    $("#jobNotes").innerHTML = notes.join("");
    if (!notes.length) {
      setTimeout(() => {
        if (pipelineToken === token) {
          const card = $("#jobCard");
          if (card) card.hidden = true;
        }
      }, 3200);
    }
  }

  function finishSearchPipeline(search, aiJob) {
    state.jobRunning = false;
    state.lastSearch = search;
    if (search?.id && search.status === "completed") {
      state.results.searchId = search.id;
      state.results.page = 1;
      state.results.cleared = false;
      state.results.noNew = Number(search.delivered_count || 0) === 0;
    }
    finishPipeline(search, aiJob);
    updateSearchButton();
    loadStatus(false);
    loadAiStatus();
    loadResults();
  }

  async function continueToAi(search) {
    await loadAiStatus();
    const ai = state.ai.status;
    if (ai && ai.configured && !ai.prompt_error) {
      try {
        const job = await api("/api/ai/analyze", { method: "POST", body: { search_id: search.id } });
        state.ai.job = job;
        renderPipelineAi(search, job);
        trackAiJob(job.id, { kind: "search", search });
        return;
      } catch (err) {
        // Sin perfiles pendientes o error al iniciar: se muestran los resultados guardados.
      }
    }
    finishSearchPipeline(search, null);
  }

  function startSearchPolling(searchId) {
    stopSearchPolling();
    state.pollErrors = 0;
    const tick = async () => {
      if (state.activeSearchId !== searchId) return;
      try {
        const search = await api(`/api/searches/${searchId}`);
        if (state.activeSearchId !== searchId) return;
        state.pollErrors = 0;
        state.lastSearch = search;
        if (search.status === "completed" || search.status === "failed") {
          stopSearchPolling();
          state.activeSearchId = null;
          if (search.status === "failed") {
            finishSearchPipeline(search, null);
            toast(`La búsqueda falló: ${String(search.error || "sin detalle").slice(0, 150)}`, true);
          } else {
            await continueToAi(search);
          }
          return;
        }
        renderPipelineSearch(search);
        state.pollTimer = setTimeout(tick, 2000);
      } catch (err) {
        state.pollErrors += 1;
        if (state.pollErrors >= 5) {
          stopSearchPolling();
          state.jobRunning = false;
          updateSearchButton();
          toast(`No se pudo consultar la búsqueda: ${err.message}`, true);
          return;
        }
        state.pollTimer = setTimeout(tick, 2200);
      }
    };
    tick();
  }

  async function startSearch() {
    if (state.jobRunning || state.startingSearch) return;
    state.startingSearch = true;
    updateSearchButton();
    try {
      // Si el usuario escribió un valor y pulsó Buscar sin Enter, el blur lo convierte en etiqueta.
      if (document.activeElement && typeof document.activeElement.blur === "function") {
        document.activeElement.blur();
      }
      clearTimeout(state.estimateTimer);
      // Esperar la validación actualizada antes de lanzar la búsqueda (nunca fallar en silencio).
      if (state.estimateDirty || !state.estimate || state.estimate.requested_count !== currentQuantity()) {
        await requestEstimate();
      }
      if (state.estimateDirty) {
        await requestEstimate();
      }
      const issues = currentIssues();
      if (issues.length) {
        renderEstimate();
        toast(issues[0], true);
        return;
      }
      const filters = collectFilters();
      const qty = currentQuantity();
      const mode = currentMode();
      const row = await api("/api/searches", {
        method: "POST",
        body: { filters, requested_count: qty, execution_mode: mode, confirm_estimate: true },
      });
      state.activeSearchId = row.id;
      state.lastSearch = row;
      state.jobRunning = true;
      state.results.cleared = false;
      state.results.noNew = false;
      renderPipelineSearch(row);
      startSearchPolling(row.id);
    } catch (err) {
      toast(err.message || "No se pudo iniciar la búsqueda. Intenta nuevamente.", true);
    } finally {
      state.startingSearch = false;
      updateSearchButton();
      updateResultsHeader();
    }
  }

  function trackAiJob(jobId, context) {
    stopAiPolling();
    let errors = 0;
    const tick = async () => {
      try {
        const job = await api(`/api/ai/jobs/${jobId}`);
        errors = 0;
        state.ai.job = job;
        if (context.kind === "search") renderPipelineAi(context.search, job);
        else if (context.kind === "pending") renderPipelineAi(null, job);
        else if (context.kind === "drawer") {
          const btn = $("#drawerAnalyzeBtn");
          if (btn) btn.textContent = `Analizando… ${fmtNum(job.processed)}/${fmtNum(job.total)}`;
        }
        if (job.status === "completed" || job.status === "failed") {
          stopAiPolling();
          if (context.kind === "search") {
            finishSearchPipeline(context.search, job);
          } else if (context.kind === "pending") {
            state.jobRunning = false;
            finishPipeline(null, job);
            updateSearchButton();
            loadAiStatus();
            loadResults();
            toast(
              job.status === "completed" ? "Análisis con IA completado." : "El análisis con IA quedó incompleto.",
              job.status !== "completed"
            );
          } else if (context.kind === "drawer") {
            loadAiStatus();
            loadResults();
            if (state.drawerMode === "profile" && state.drawerProfileId === context.profileId && !$("#drawer").hidden) {
              openDrawer(context.profileId);
            }
            toast(
              job.status === "completed" ? "Perfil analizado con IA." : "No se pudo analizar este perfil.",
              job.status !== "completed"
            );
          }
          return;
        }
        state.ai.pollTimer = setTimeout(tick, 2000);
      } catch (err) {
        errors += 1;
        if (errors >= 5) {
          stopAiPolling();
          state.jobRunning = false;
          if (context.kind === "search") finishSearchPipeline(context.search, null);
          updateSearchButton();
          toast("No se pudo consultar el avance del análisis.", true);
          return;
        }
        state.ai.pollTimer = setTimeout(tick, 2000);
      }
    };
    tick();
  }

  async function startPendingAnalysis() {
    const ai = state.ai.status;
    if (!ai || !ai.configured || state.jobRunning) return;
    state.jobRunning = true;
    updateSearchButton();
    updateResultsHeader();
    try {
      const body = {};
      if (state.results.searchId) body.search_id = state.results.searchId;
      const job = await api("/api/ai/analyze", { method: "POST", body });
      state.ai.job = job;
      renderPipelineAi(null, job);
      trackAiJob(job.id, { kind: "pending" });
    } catch (err) {
      state.jobRunning = false;
      updateSearchButton();
      updateResultsHeader();
      if (!/pendientes/i.test(err.message)) toast("No se pudo iniciar el análisis con IA.", true);
    }
  }

  // ---------------------------------------------------------------------------
  // Estado IA y resultados unificados
  // ---------------------------------------------------------------------------
  async function loadAiStatus() {
    const seq = ++state.ai.statusSeq;
    try {
      const data = await api("/api/ai/status");
      if (seq !== state.ai.statusSeq) return;
      state.ai.status = data;
      updateEstimateDisplay();
      updateSearchButton();
      updateResultsHeader();
    } catch (err) {
      // el estado principal ya muestra errores de conexión
    }
  }

  function updateSettingsConfirm() {
    const text = $("#confirmText");
    if (!text) return;
    const ai = state.ai.status;
    text.textContent = ai && ai.configured ? "Confirmo el costo estimado (Apify + IA)" : "Confirmo el costo estimado";
  }

  function aiBandLabel(band) {
    if (band === "alta") return "Muy probable";
    if (band === "media") return "Probable";
    if (band === "baja") return "Poco probable";
    return "";
  }

  function updateResultsHeader() {
    const summary = $("#resultsSummary");
    const ai = state.ai.status;
    const total = state.results.total;
    if (state.results.q.trim()) {
      if (summary) summary.textContent = `${fmtNum(total)} cliente${total === 1 ? "" : "s"} encontrado${total === 1 ? "" : "s"} en todos los clientes guardados`;
      const pendingBtn = $("#pendingAiBtn");
      if (pendingBtn) pendingBtn.hidden = true;
      const clearBtn = $("#clearResultsBtn");
      if (clearBtn) clearBtn.hidden = true;
      updateSearchButton();
      return;
    }
    const counts = state.results.summary || { total, with_ai: 0, pending: total };
    if (summary) {
      let text = `${fmtNum(total)} cliente${total === 1 ? "" : "s"}`;
      if (counts.with_ai) text += ` · ${fmtNum(counts.with_ai)} analizados con IA`;
      if (counts.pending > 0 && ai && ai.configured && !ai.prompt_error) {
        text += ` · ${fmtNum(counts.pending)} pendientes`;
      }
      summary.textContent = text;
    }
    const btn = $("#pendingAiBtn");
    if (btn) {
      const show = Boolean(ai && ai.configured && !ai.prompt_error && counts.pending > 0);
      btn.hidden = !show || state.jobRunning || state.startingSearch;
      btn.disabled = state.jobRunning || state.startingSearch;
      if (show) btn.textContent = `Analizar ${fmtNum(counts.pending)} con IA`;
    }
    const clearBtn = $("#clearResultsBtn");
    if (clearBtn) {
      const showClear = Boolean(state.results.searchId && state.results.total > 0);
      clearBtn.hidden = !showClear || state.jobRunning || state.startingSearch;
      clearBtn.disabled = state.jobRunning || state.startingSearch;
    }
    updateSearchButton();
  }

  function updateExportLinks() {
    const params = new URLSearchParams();
    const searchingByName = Boolean(state.results.q.trim());
    if (searchingByName) params.set("q", state.results.q.trim());
    if (!searchingByName && state.results.searchId) params.set("search_id", state.results.searchId);
    const suffix = params.toString() ? `&${params.toString()}` : "";
    const csv = $("#exportCsvBtn");
    const xlsx = $("#exportXlsxBtn");
    const canExport = Boolean(state.results.searchId || searchingByName);
    if (csv) {
      csv.hidden = !canExport;
      csv.setAttribute("href", `/api/export?format=csv${suffix}`);
    }
    if (xlsx) {
      xlsx.hidden = !canExport;
      xlsx.setAttribute("href", `/api/export?format=xlsx${suffix}`);
    }
  }

  async function clearVisibleResults() {
    if (state.jobRunning || state.startingSearch) return;
    const btn = $("#clearResultsBtn");
    if (btn) btn.disabled = true;
    try {
      await api("/api/results/clear", { method: "POST", body: { search_id: state.results.searchId || null } });
      state.results.searchId = null;
      state.results.items = [];
      state.results.total = 0;
      state.results.pages = 1;
      state.results.page = 1;
      state.results.q = "";
      state.results.summary = { total: 0, with_ai: 0, failed: 0, pending: 0 };
      state.results.cleared = true;
      state.results.noNew = false;
      const input = $("#resultSearchName");
      if (input) input.value = "";
      renderResults();
      updateResultsHeader();
      toast("Lista limpia. Los clientes siguen guardados para no repetirlos.");
    } catch (err) {
      toast("No se pudo limpiar la lista.", true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function loadResults() {
    const body = $("#resultsBody");
    const seq = ++state.resultsSeq;
    const params = new URLSearchParams();
    const searchingByName = Boolean(state.results.q.trim());
    if (searchingByName) {
      params.set("q", state.results.q.trim());
      params.set("all_saved", "true");
      if (state.results.searchId) params.set("search_id", state.results.searchId);
    } else if (state.results.searchId) {
      params.set("search_id", state.results.searchId);
    }
    params.set("sort", state.results.sort);
    params.set("order", state.results.sort === "name" ? "asc" : "desc");
    params.set("page", String(state.results.page));
    params.set("page_size", String(state.results.pageSize));
    if (body && !state.results.items.length) {
      body.innerHTML = `<tr><td colspan="5" class="table-empty">Cargando…</td></tr>`;
    }
    try {
      const data = await api(`/api/results?${params.toString()}`);
      if (seq !== state.resultsSeq) return;
      state.results.items = data.items || [];
      state.results.total = data.total || 0;
      state.results.page = data.page || 1;
      state.results.pages = data.pages || 1;
      if (data.search_id) state.results.searchId = data.search_id;
      state.results.summary = data.summary || null;
      if (data.search_id && !searchingByName) state.results.cleared = false;
      if (data.search_id && data.total > 0 && !searchingByName) state.results.noNew = false;
      renderResults();
      updateResultsHeader();
    } catch (err) {
      if (seq !== state.resultsSeq) return;
      if (body) body.innerHTML = `<tr><td colspan="4" class="table-empty">No se pudieron cargar los resultados.</td></tr>`;
    }
  }

  function contactCheckIcon() {
    return '<span class="contact-box" aria-hidden="true"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.4 8.4l2.9 2.9 6.3-6.5"/></svg></span>';
  }

  async function toggleContacted(profileId, contacted, button, metaEl) {
    if (button) button.disabled = true;
    try {
      const res = await api(`/api/profiles/${profileId}/contacted`, { method: "POST", body: { contacted } });
      const active = Boolean(res.contacted_at);
      const item = state.results.items.find((r) => r.id === profileId);
      if (item) item.contacted_at = res.contacted_at;
      if (button) {
        button.classList.toggle("is-contacted", active);
        button.setAttribute("aria-pressed", String(active));
        button.title = active ? "Clic para desmarcar" : "Marcar como escrito";
        button.disabled = false;
      }
      if (metaEl) metaEl.textContent = active ? `Marcado el ${fmtDateTime(res.contacted_at)}` : "Aún no le has escrito";
      $$("[data-contact-toggle]").forEach((btn) => {
        if (btn.dataset.contactToggle !== profileId) return;
        btn.classList.toggle("is-contacted", active);
        btn.setAttribute("aria-pressed", String(active));
        btn.title = active ? "Clic para desmarcar" : "Marcar como escrito";
      });
      toast(active ? "Marcado como escrito." : "Marcado como no escrito.");
    } catch (err) {
      if (button) button.disabled = false;
      toast("No se pudo actualizar el estado de contacto.", true);
    }
  }

  function renderResults() {
    const body = $("#resultsBody");
    const items = state.results.items;
    const count = $("#resultsCount");
    const info = $("#resultsPageInfo");
    if (count) count.textContent = `${fmtNum(state.results.total)} cliente${state.results.total === 1 ? "" : "s"}`;
    if (info) info.textContent = `Página ${fmtNum(state.results.page)} de ${fmtNum(state.results.pages)}`;
    $("#resultsPrevPage").disabled = state.results.page <= 1;
    $("#resultsNextPage").disabled = state.results.page >= state.results.pages;
    updateExportLinks();

    if (!items.length) {
      const hasFilter = Boolean(state.results.q.trim());
      const message = hasFilter
        ? "No encontramos clientes con ese nombre."
        : state.results.cleared
          ? "Lista limpia. Los clientes siguen guardados para no repetirlos. Haz una nueva búsqueda para ver clientes nuevos."
          : state.results.noNew
            ? "No se encontraron clientes nuevos con estos filtros. Los clientes repetidos no se guardan ni se vuelven a analizar."
            : "Aquí verás los clientes que encuentres. Escribe un cargo o una ciudad arriba y pulsa Buscar clientes.";
      body.innerHTML = `<tr><td colspan="5" class="table-empty">${message}</td></tr>`;
      return;
    }

    body.innerHTML = items.map((row) => {
      const hasAi = row.ai_status === "completed" && row.probability != null;
      const band = row.band || "";
      const probText = hasAi ? `${row.probability}%` : "—";
      const bandText = hasAi ? aiBandLabel(band) : "Pendiente de analizar";
      const reason = hasAi ? (row.reason || "") : "Todavía no hemos analizado este perfil.";
      const sub = [row.company_name, row.location].filter(Boolean).join(" · ");
      return `<tr data-profile-id="${esc(row.id)}" class="${row.contacted_at ? "is-contacted-row" : ""}">
        <td><div class="ai-profile"><strong title="${esc(row.full_name || "")}">${esc(row.full_name || "Sin nombre")}</strong>${sub ? `<span>${esc(sub)}</span>` : ""}</div></td>
        <td><div class="job-title-text">${esc(row.job_title || "—")}</div></td>
        <td class="num"><span class="ai-prob ${esc(band)}">${esc(probText)}</span><span class="ai-band">${esc(bandText)}</span></td>
        <td><div class="ai-reason cell-clamp ${hasAi ? "" : "is-empty"}" title="${esc(reason)}">${esc(reason)}</div></td>
        <td><button type="button" class="contact-btn ${row.contacted_at ? "is-contacted" : ""}" data-contact-toggle="${esc(row.id)}" aria-pressed="${row.contacted_at ? "true" : "false"}" title="${row.contacted_at ? "Clic para desmarcar" : "Marcar como escrito"}">${contactCheckIcon()}<span>Ya le escribí</span></button></td>
      </tr>`;
    }).join("");
  }

  // ---------------------------------------------------------------------------
  // Drawer: perfil con IA
  // ---------------------------------------------------------------------------
  function formatPoint(value) {
    if (value === null || value === undefined) return "";
    if (typeof value === "object") {
      const year = value.year;
      const month = value.month;
      if (year && month) return `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}`;
      if (year) return String(year);
      return String(value.date || value.text || "").trim();
    }
    if (typeof value === "number") return String(value);
    return String(value).trim();
  }

  function formatPeriod(entry) {
    if (!entry || typeof entry !== "object") return "";
    const range = entry.dateRange && typeof entry.dateRange === "object" ? entry.dateRange : {};
    const start = formatPoint(entry.startDate ?? entry.start_date ?? entry.start ?? entry.from ?? entry.startYear ?? entry.start_year ?? range.start);
    let end = formatPoint(entry.endDate ?? entry.end_date ?? entry.end ?? entry.to ?? entry.endYear ?? entry.end_year ?? range.end);
    if (entry.current || entry.isCurrent || entry.present || /present|presente|actualidad|now/i.test(String(end))) end = "Presente";
    if (start && end) return `${start} – ${end}`;
    if (start) return `desde ${start}`;
    if (end) return end;
    return String(entry.duration || entry.tenure || "").trim();
  }

  function experienceItems(exp) {
    if (!exp) return [];
    const arr = Array.isArray(exp) ? exp : (typeof exp === "string" ? [exp] : (typeof exp === "object" ? [exp] : []));
    return arr.map((entry) => {
      if (typeof entry === "string") return { title: entry, meta: "", desc: "" };
      if (!entry || typeof entry !== "object") return null;
      const title = entry.title || entry.position || entry.role || entry.jobTitle || entry.job_title || "Experiencia";
      const company = entry.companyName || entry.company_name || entry.company || entry.organization || entry.employer || "";
      const period = formatPeriod(entry);
      const loc = entry.location || entry.locationName || "";
      const meta = [company, period, loc].filter(Boolean).join(" · ");
      const desc = entry.description || entry.summary || "";
      return { title, meta, desc };
    }).filter(Boolean);
  }

  function educationItems(edu) {
    if (!edu) return [];
    const arr = Array.isArray(edu) ? edu : (typeof edu === "string" ? [edu] : (typeof edu === "object" ? [edu] : []));
    return arr.map((entry) => {
      if (typeof entry === "string") return { title: entry, meta: "" };
      if (!entry || typeof entry !== "object") return null;
      const school = entry.schoolName || entry.school_name || entry.school || entry.name || entry.institution || "";
      const degree = entry.degree || entry.degreeName || entry.studyType || entry.program || "";
      const field = entry.fieldOfStudy || entry.field_of_study || entry.field || "";
      const program = [degree, field].filter(Boolean).join(", ");
      const title = program || school || "Educación";
      const period = formatPeriod(entry);
      const meta = [program ? school : "", period].filter(Boolean).join(" · ");
      return { title, meta };
    }).filter(Boolean);
  }

  function skillTags(skills) {
    if (!skills) return [];
    const arr = Array.isArray(skills) ? skills : (typeof skills === "string" ? [skills] : (typeof skills === "object" ? [skills] : []));
    return arr.map((entry) => {
      if (typeof entry === "string") return entry.trim();
      if (entry && typeof entry === "object") return String(entry.name || entry.skill || entry.label || entry.title || "").trim();
      return String(entry ?? "").trim();
    }).filter(Boolean);
  }

  function renderAiDrawerSection(analysis) {
    if (!analysis) {
      return `<section class="drawer-ai">
        <div class="ai-drawer-head">
          <h3>Análisis de IA</h3>
        </div>
        <p class="ai-placeholder">Este cliente todavía no tiene análisis. Pulsa el botón para calcular qué tan probable es que compre.</p>
        <button class="btn small accent" id="drawerAnalyzeBtn" type="button">Analizar con IA</button>
      </section>`;
    }
    if (analysis.status !== "completed") {
      return `<section class="drawer-ai">
        <div class="ai-drawer-head">
          <h3>Análisis de IA</h3>
        </div>
        <p class="ai-placeholder">No se pudo completar el análisis de este cliente.</p>
        <button class="btn small accent" id="drawerAnalyzeBtn" type="button">Volver a intentar</button>
      </section>`;
    }
    const band = analysis.band || "";
    const factors = Array.isArray(analysis.factors) ? analysis.factors : [];
    const risks = Array.isArray(analysis.risk_flags) ? analysis.risk_flags : [];
    return `<section class="drawer-ai">
      <div class="ai-drawer-head">
        <div>
          <h3>Análisis de IA</h3>
          <span class="ai-band">${esc(aiBandLabel(band))}</span>
        </div>
        <span class="ai-prob ${esc(band)}">${esc(analysis.probability)}%</span>
      </div>
      ${analysis.profile_brief ? `<p class="ai-brief">${esc(analysis.profile_brief)}</p>` : ""}
      <div class="ai-section-label">Por qué recomendamos a este cliente</div>
      <p class="ai-explain">${esc(analysis.reason || "")}</p>
      ${factors.length ? `<div class="ai-section-label">Puntos clave</div>
        <ul class="ai-factor-list">${factors.map((f) => `<li class="${esc(f.impact || "neutral")}"><strong>${esc(f.label || "Punto clave")}:</strong> ${esc(f.detail || "")}</li>`).join("")}</ul>` : ""}
      ${risks.length ? `<div class="ai-section-label">A tener en cuenta</div>
        <ul class="ai-risk-list">${risks.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
    </section>`;
  }

  function openDrawer(profileId) {
    const drawer = $("#drawer");
    const backdrop = $("#drawerBackdrop");
    state.drawerMode = "profile";
    state.drawerProfileId = profileId;
    backdrop.hidden = false;
    drawer.hidden = false;
    drawer.setAttribute("aria-hidden", "false");
    $("#drawerName").textContent = "Cargando perfil…";
    $("#drawerHeadline").textContent = "";
    const topLink = $("#drawerViewProfile");
    if (topLink) topLink.hidden = true;
    $("#drawerBody").innerHTML = `<p class="fine">Obteniendo el perfil…</p>`;
    const seq = ++state.drawerSeq;
    api(`/api/profiles/${profileId}`).then((profile) => {
      if (seq !== state.drawerSeq || state.drawerMode !== "profile") return;
      renderDrawer(profile);
    }).catch((err) => {
      if (seq !== state.drawerSeq) return;
      $("#drawerName").textContent = "Perfil no disponible";
      $("#drawerBody").innerHTML = `<div class="issue-list">${esc(err.message)}</div>`;
    });
  }

  function renderDrawer(p) {
    $("#drawerName").textContent = p.full_name || "Sin nombre";
    $("#drawerHeadline").textContent = p.headline || p.job_title || "";
    const topLink = $("#drawerViewProfile");
    if (topLink) {
      if (p.profile_url) {
        topLink.href = p.profile_url;
        topLink.hidden = false;
      } else {
        topLink.hidden = true;
      }
    }

    const parts = [];
    const contacted = Boolean(p.contacted_at);
    parts.push(`<div class="drawer-contact">
      <button type="button" class="contact-btn ${contacted ? "is-contacted" : ""}" id="drawerContactBtn" data-profile-id="${esc(p.id)}" aria-pressed="${contacted ? "true" : "false"}" title="${contacted ? "Clic para desmarcar" : "Marcar como escrito"}">${contactCheckIcon()}<span>Ya le escribí</span></button>
      <span class="contact-meta" id="drawerContactMeta">${contacted ? `Marcado el ${fmtDateTime(p.contacted_at)}` : "Aún no le has escrito"}</span>
    </div>`);
    parts.push(renderAiDrawerSection(p.ai_analysis));

    const clientSections = [];
    const aboutParts = [];
    if (p.headline) aboutParts.push(p.headline);
    if (p.about && p.about !== p.headline) aboutParts.push(p.about);
    if (aboutParts.length) {
      clientSections.push(`<div class="drawer-section"><h3>Sobre esta persona</h3><div class="drawer-text">${esc(aboutParts.join("\n\n"))}</div></div>`);
    }

    const expItems = experienceItems(p.experience);
    if (expItems.length) {
      clientSections.push(`<div class="drawer-section"><h3>Experiencia</h3><div class="timeline">${expItems.map((item) => `
        <div class="timeline-item">
          <strong>${esc(item.title)}</strong>
          ${item.meta ? `<span class="timeline-meta">${esc(item.meta)}</span>` : ""}
          ${item.desc ? `<div class="timeline-desc">${esc(item.desc)}</div>` : ""}
        </div>`).join("")}</div></div>`);
    }

    const eduItems = educationItems(p.education);
    if (eduItems.length) {
      clientSections.push(`<div class="drawer-section"><h3>Educación</h3><div class="timeline">${eduItems.map((item) => `
        <div class="timeline-item">
          <strong>${esc(item.title)}</strong>
          ${item.meta ? `<span class="timeline-meta">${esc(item.meta)}</span>` : ""}
        </div>`).join("")}</div></div>`);
    }

    const skills = skillTags(p.skills);
    if (skills.length) {
      clientSections.push(`<div class="drawer-section"><h3>Habilidades</h3><div class="tags">${skills.map((s) => `<span class="tag">${esc(s)}</span>`).join("")}</div></div>`);
    }

    parts.push(`<section class="drawer-client">
      <div class="drawer-client-head">
        <h3>Información del cliente</h3>
      </div>
      ${clientSections.join("")}
    </section>`);

    $("#drawerBody").innerHTML = parts.join("");
    const drawerAnalyzeBtn = $("#drawerAnalyzeBtn");
    if (drawerAnalyzeBtn && p.id) drawerAnalyzeBtn.addEventListener("click", () => startDrawerAnalysis(p.id));
    const drawerContactBtn = $("#drawerContactBtn");
    if (drawerContactBtn && p.id) {
      drawerContactBtn.addEventListener("click", () => {
        const next = drawerContactBtn.getAttribute("aria-pressed") !== "true";
        toggleContacted(p.id, next, drawerContactBtn, $("#drawerContactMeta"));
      });
    }
  }

  function closeDrawer() {
    const drawer = $("#drawer");
    const backdrop = $("#drawerBackdrop");
    drawer.hidden = true;
    drawer.setAttribute("aria-hidden", "true");
    backdrop.hidden = true;
    state.drawerSeq += 1;
    state.drawerMode = null;
    state.drawerProfileId = null;
  }

  async function startDrawerAnalysis(profileId) {
    const btn = $("#drawerAnalyzeBtn");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Analizando…";
    }
    try {
      const job = await api("/api/ai/analyze", {
        method: "POST",
        body: { profile_ids: [profileId], force: true },
      });
      state.ai.job = job;
      trackAiJob(job.id, { kind: "drawer", profileId });
    } catch (err) {
      toast(err.message, true);
      if (btn) {
        btn.disabled = false;
        btn.textContent = "Analizar con IA";
      }
    }
  }

  // ---------------------------------------------------------------------------
  // Drawer: historial
  // ---------------------------------------------------------------------------
  function filtersSummaryHtml(actorInput) {
    if (!actorInput || typeof actorInput !== "object") return "";
    const chips = [];
    Object.keys(FILTER_LABELS).forEach((key) => {
      const value = actorInput[key];
      if (value === undefined || value === null || value === "" || value === false) return;
      if (Array.isArray(value) && !value.length) return;
      let display;
      if (value === true) display = "";
      else if (Array.isArray(value)) {
        const shown = value.slice(0, 3).join(", ");
        display = value.length > 3 ? `${shown} +${value.length - 3}` : shown;
      } else display = String(value);
      chips.push(`<span class="fchip"><b>${esc(FILTER_LABELS[key])}</b>${display ? " " + esc(display) : ""}</span>`);
    });
    return chips.join("");
  }

  async function openHistory() {
    const drawer = $("#drawer");
    const backdrop = $("#drawerBackdrop");
    state.drawerMode = "history";
    state.drawerProfileId = null;
    backdrop.hidden = false;
    drawer.hidden = false;
    drawer.setAttribute("aria-hidden", "false");
    $("#drawerName").textContent = "Historial de búsquedas";
    $("#drawerHeadline").textContent = "Consulta lo que has buscado cada día";
    $("#drawerBody").innerHTML = `<p class="fine">Cargando historial…</p>`;
    const seq = ++state.drawerSeq;
    try {
      const data = await api("/api/history?limit=50");
      if (seq !== state.drawerSeq || state.drawerMode !== "history") return;
      renderHistoryDrawer(data);
    } catch (err) {
      if (seq !== state.drawerSeq) return;
      $("#drawerBody").innerHTML = `<div class="issue-list">${esc(err.message)}</div>`;
    }
  }

  function renderHistoryDrawer(data) {
    const searches = data.searches || [];
    const parts = [];
    if (!searches.length) parts.push(`<p class="fine">Todavía no hay búsquedas.</p>`);
    searches.forEach((s) => {
      const status = s.status === "completed" ? "Completada" : s.status === "failed" ? "Fallida" : "En proceso";
      const statusKey = s.status || "pending";
      const delivered = Number(s.delivered_count) || 0;
      const requested = Number(s.requested_count) || 0;
      const cost = s.cost_usd != null ? fmtMoney(s.cost_usd) : "—";
      parts.push(`<div class="history-item">
        <div class="history-item-head">
          <span class="date-cell">${esc(fmtDateTime(s.created_at))}</span>
          <span class="badge ${esc(statusKey)}">${esc(status)}</span>
        </div>
        <div class="history-item-text">${fmtNum(delivered)} cliente${delivered === 1 ? "" : "s"} nuevo${delivered === 1 ? "" : "s"} de ${fmtNum(requested)} solicitado${requested === 1 ? "" : "s"}</div>
        <div class="history-item-cost">${esc(cost)}</div>
        ${s.status === "failed" ? `<div class="history-item-error">No se pudo completar la búsqueda.</div>` : ""}
      </div>`);
    });
    $("#drawerBody").innerHTML = parts.join("");
  }

  // ---------------------------------------------------------------------------
  // Editor de criterios de IA
  // ---------------------------------------------------------------------------
  async function openPromptEditor() {
    const drawer = $("#drawer");
    const backdrop = $("#drawerBackdrop");
    state.drawerMode = "criteria";
    state.drawerProfileId = null;
    backdrop.hidden = false;
    drawer.hidden = false;
    drawer.setAttribute("aria-hidden", "false");
    $("#drawerName").textContent = "Criterios de IA";
    $("#drawerHeadline").textContent = "Responde estas preguntas para enseñarle a la IA qué clientes te interesan";
    const topLink = $("#drawerViewProfile");
    if (topLink) topLink.hidden = true;
    $("#drawerBody").innerHTML = `<p class="fine">Cargando preguntas…</p>`;
    const seq = ++state.drawerSeq;
    try {
      const data = await api("/api/ai/criteria");
      if (seq !== state.drawerSeq || state.drawerMode !== "criteria") return;
      renderCriteriaForm(data);
    } catch (err) {
      if (seq !== state.drawerSeq) return;
      $("#drawerBody").innerHTML = `<div class="issue-list">No se pudieron cargar los criterios. ${esc(err.message || "")}</div>`;
    }
  }

  function renderCriteriaForm(data) {
    const answers = data.answers || {};
    const questions = data.questions || [];
    const html = questions.map((q) => {
      if (q.type === "textarea") {
        const value = answers[q.id] || "";
        return `<div class="criteria-question">
          <label for="crit_${esc(q.id)}">${esc(q.label)}</label>
          ${q.help ? `<p class="criteria-help">${esc(q.help)}</p>` : ""}
          <textarea id="crit_${esc(q.id)}" class="criteria-input" data-qid="${esc(q.id)}" rows="3" placeholder="${esc(q.placeholder || "")}">${esc(value)}</textarea>
        </div>`;
      }
      if (q.type === "checkboxes") {
        const selected = new Set(Array.isArray(answers[q.id]) ? answers[q.id] : []);
        return `<div class="criteria-question">
          <label>${esc(q.label)}</label>
          ${q.help ? `<p class="criteria-help">${esc(q.help)}</p>` : ""}
          <div class="criteria-options">
            ${(q.options || []).map((opt) => `<label class="criteria-option">
              <input type="checkbox" data-qid="${esc(q.id)}" value="${esc(opt.value)}" ${selected.has(opt.value) ? "checked" : ""}>
              <span>${esc(opt.label)}</span>
            </label>`).join("")}
          </div>
        </div>`;
      }
      if (q.type === "radio") {
        const current = answers[q.id] || "";
        return `<div class="criteria-question">
          <label>${esc(q.label)}</label>
          ${q.help ? `<p class="criteria-help">${esc(q.help)}</p>` : ""}
          <div class="criteria-options">
            ${(q.options || []).map((opt) => `<label class="criteria-option criteria-radio">
              <input type="radio" name="crit_${esc(q.id)}" data-qid="${esc(q.id)}" value="${esc(opt.value)}" ${current === opt.value ? "checked" : ""}>
              <span><strong>${esc(opt.label)}</strong>${opt.description ? `<small>${esc(opt.description)}</small>` : ""}</span>
            </label>`).join("")}
          </div>
        </div>`;
      }
      return "";
    }).join("");
    const updated = data.updated_at ? `Última actualización: ${esc(fmtDateTime(data.updated_at))}. ` : "";
    $("#drawerBody").innerHTML = `
      <p class="criteria-intro">${updated}Estas son tus respuestas guardadas: puedes cambiarlas cuando quieras. Al guardar, la IA usará los nuevos criterios para calcular el porcentaje de cada cliente.</p>
      <form id="criteriaForm" class="criteria-form" novalidate>${html}
        <div class="prompt-actions">
          <button type="button" class="btn small accent" id="savePromptBtn">Guardar cambios</button>
          <span class="fine" id="promptSaveStatus"></span>
        </div>
      </form>`;
    $("#savePromptBtn").addEventListener("click", async () => {
      const out = {};
      $$(".criteria-input", $("#drawerBody")).forEach((el) => { out[el.dataset.qid] = el.value.trim(); });
      const checkboxGroups = {};
      $$('input[type="checkbox"][data-qid]', $("#drawerBody")).forEach((el) => {
        const id = el.dataset.qid;
        if (!checkboxGroups[id]) checkboxGroups[id] = [];
        if (el.checked) checkboxGroups[id].push(el.value);
      });
      Object.entries(checkboxGroups).forEach(([id, values]) => { out[id] = values; });
      const radio = $('input[type="radio"][data-qid]:checked', $("#drawerBody"));
      if (radio) out[radio.dataset.qid] = radio.value;
      const btn = $("#savePromptBtn");
      const status = $("#promptSaveStatus");
      btn.disabled = true;
      status.textContent = "Guardando…";
      try {
        const saved = await api("/api/ai/criteria", { method: "PUT", body: { answers: out } });
        renderCriteriaForm(saved);
        const statusEl = $("#promptSaveStatus");
        if (statusEl) statusEl.textContent = "Cambios guardados";
        toast("Criterios guardados. Los clientes actuales quedaron pendientes de reanalizar.");
        await loadAiStatus();
        await loadResults();
      } catch (err) {
        status.textContent = "";
        toast(err.message || "No se pudieron guardar las respuestas.", true);
      } finally {
        btn.disabled = false;
      }
    });
  }

  // ---------------------------------------------------------------------------
  // Eventos
  // ---------------------------------------------------------------------------
  function bindEvents() {
    const qtyInput = $("#requestedCount");
    qtyInput.addEventListener("input", () => {
      qtyInput.dataset.touched = "1";
      if (Number.isFinite(qtyInput.valueAsNumber) && qtyInput.valueAsNumber > state.maxRequestedCount) {
        qtyInput.value = String(state.maxRequestedCount);
      }
      scheduleEstimate();
    });
    qtyInput.addEventListener("change", () => {
      let value = Number.isFinite(qtyInput.valueAsNumber) ? Math.trunc(qtyInput.valueAsNumber) : state.maxRequestedCount;
      value = Math.max(1, Math.min(state.maxRequestedCount, value));
      qtyInput.value = String(value);
      scheduleEstimate();
    });

    const searchForm = $("#searchForm");
    searchForm.addEventListener("input", (e) => {
      const target = e.target;
      if (target.matches("[data-filter]") && target.type !== "checkbox" && target.tagName !== "SELECT") scheduleEstimate();
    });
    searchForm.addEventListener("change", (e) => {
      const target = e.target;
      if (target.matches("[data-filter]") && (target.type === "checkbox" || target.tagName === "SELECT" || target.type === "month")) scheduleEstimate();
    });

    $("#searchBtn").addEventListener("click", startSearch);
    $("#pendingAiBtn").addEventListener("click", startPendingAnalysis);
    $("#clearResultsBtn").addEventListener("click", clearVisibleResults);
    $("#promptBtn").addEventListener("click", openPromptEditor);
    const logoutBtn = $("#logoutBtn");
    if (logoutBtn) {
      logoutBtn.addEventListener("click", async () => {
        try { await api("/api/auth/logout", { method: "POST" }); } catch (err) {}
        window.location.href = "/login";
      });
    }
    $("#drawerClose").addEventListener("click", closeDrawer);
    $("#drawerBackdrop").addEventListener("click", closeDrawer);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !$("#drawer").hidden) closeDrawer();
    });

    const resultSearch = $("#resultSearchName");
    resultSearch.addEventListener("input", () => {
      clearTimeout(state.resultsDebounce);
      state.resultsDebounce = setTimeout(() => {
        state.results.q = resultSearch.value;
        state.results.page = 1;
        updateExportLinks();
        loadResults();
      }, 300);
    });
    resultSearch.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        clearTimeout(state.resultsDebounce);
        state.results.q = resultSearch.value;
        state.results.page = 1;
        updateExportLinks();
        loadResults();
      }
    });
    $("#resultSort").addEventListener("change", (e) => {
      state.results.sort = e.target.value;
      state.results.page = 1;
      loadResults();
    });
    $("#resultPageSize").addEventListener("change", (e) => {
      state.results.pageSize = parseInt(e.target.value, 10) || 25;
      state.results.page = 1;
      loadResults();
    });
    $("#resultsPrevPage").addEventListener("click", () => {
      if (state.results.page > 1) {
        state.results.page -= 1;
        loadResults();
      }
    });
    $("#resultsNextPage").addEventListener("click", () => {
      if (state.results.page < state.results.pages) {
        state.results.page += 1;
        loadResults();
      }
    });
    $("#resultsBody").addEventListener("click", (e) => {
      const contactBtn = e.target.closest("[data-contact-toggle]");
      if (contactBtn) {
        e.stopPropagation();
        const next = contactBtn.getAttribute("aria-pressed") !== "true";
        toggleContacted(contactBtn.dataset.contactToggle, next, contactBtn, null);
        return;
      }
      if (e.target.closest("a")) return;
      const tr = e.target.closest("tr[data-profile-id]");
      if (tr) openDrawer(tr.dataset.profileId);
    });
  }

  function init() {
    initComponents();
    bindEvents();
    loadStatus(true);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
