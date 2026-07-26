/* 五面投研工作台 —— Vue3(global) + ECharts，单页、同源、无构建。 */
const { createApp } = Vue;
const API = "/api/v1";

/* ---------- ECharts 配置构造 ---------- */
const PALETTE = ["#2f6bff", "#16a34a", "#f59e0b", "#ef4444", "#8b5cf6", "#06b6d4", "#ec4899", "#84cc16"];
function buildOption(spec) {
  const kind = spec.kind, d = spec.data || {};
  const titleCfg = { text: spec.title, left: "center", top: 4,
    textStyle: { fontSize: 13, fontWeight: 600, color: "#374151" } };

  if (kind === "pie") {
    return {
      color: PALETTE, title: titleCfg,
      tooltip: { trigger: "item", formatter: "{b}: {c} ({d}%)" },
      legend: { bottom: 0, type: "scroll", textStyle: { fontSize: 11 } },
      series: [{
        type: "pie", radius: ["42%", "66%"], center: ["50%", "52%"],
        avoidLabelOverlap: true, label: { fontSize: 11, formatter: "{b}\n{d}%" },
        data: (d.series || []).map(s => ({ name: s.name, value: s.value })),
      }],
    };
  }
  if (kind === "gauge") {
    const v = d.value ?? 0;
    const col = v >= 60 ? "#16a34a" : (v <= 40 ? "#ef4444" : "#f59e0b");
    return {
      title: titleCfg,
      series: [{
        type: "gauge", min: d.min ?? 0, max: d.max ?? 100, radius: "82%", center: ["50%", "58%"],
        progress: { show: true, width: 12, itemStyle: { color: col } },
        axisLine: { lineStyle: { width: 12 } },
        axisLabel: { fontSize: 9, distance: 14 }, pointer: { width: 5 },
        detail: { valueAnimation: true, formatter: "{value}", fontSize: 24, color: col, offsetCenter: [0, "72%"] },
        data: [{ value: Math.round(v * 10) / 10 }],
      }],
    };
  }
  if (kind === "wordcloud") {
    const words = (d.words || []).map(w => ({ name: w.name, value: w.value }));
    return {
      title: titleCfg, tooltip: { show: true, formatter: "{b}: {c}" },
      series: [{
        type: "wordCloud", shape: "circle", left: "center", top: 24, width: "94%", height: "82%",
        sizeRange: [12, 46], rotationRange: [0, 0], gridSize: 8, drawOutOfBound: false,
        textStyle: { color: () => PALETTE[Math.floor(Math.random() * PALETTE.length)] },
        emphasis: { textStyle: { fontWeight: "bold" } },
        data: words,
      }],
    };
  }
  if (kind === "sunburst") {
    return {
      title: titleCfg, color: PALETTE, tooltip: { trigger: "item" },
      series: [{
        type: "sunburst", radius: [0, "92%"], center: ["50%", "54%"],
        data: d.nodes || [], label: { fontSize: 10, minAngle: 8 },
        levels: [{}, { r0: "0%", r: "48%" }, { r0: "48%", r: "88%", label: { rotate: "tangential" } }],
      }],
    };
  }
  if (kind === "treemap") {
    const items = (d.words || d.items || []).map(w => ({ name: w.name, value: w.value }));
    return {
      title: titleCfg, color: PALETTE, tooltip: { trigger: "item", formatter: "{b}: {c}" },
      series: [{ type: "treemap", top: 28, roam: false, breadcrumb: { show: false },
        label: { fontSize: 11 }, data: items }],
    };
  }
  // bar / line
  const rotate = (d.x && d.x.length > 8) ? 32 : 0;
  const series = (d.series || []).map(s => ({
    name: s.name, type: kind === "line" ? "line" : "bar", data: s.data,
    smooth: kind === "line", showSymbol: false,
    areaStyle: kind === "line" ? { opacity: 0.07 } : undefined,
    barMaxWidth: 34,
  }));
  return {
    color: PALETTE, title: titleCfg,
    tooltip: { trigger: "axis" },
    legend: { top: 24, type: "scroll", textStyle: { fontSize: 11 } },
    grid: { left: 50, right: 22, top: series.length > 1 ? 54 : 42, bottom: rotate ? 58 : 34 },
    xAxis: { type: "category", data: d.x || [], axisLabel: { fontSize: 10, rotate, interval: "auto" } },
    yAxis: { type: "value", axisLabel: { fontSize: 10 }, splitLine: { lineStyle: { color: "#f0f2f7" } } },
    series,
  };
}

/* ---------- 图表组件 ---------- */
const EChart = {
  props: { spec: Object, height: { type: String, default: "300px" } },
  template: `<div class="echart" :style="{height}"></div>`,
  mounted() {
    this.render();
    // 监听容器尺寸变化：报告页 Tab 用 v-show 切换，图表初始化时容器为 display:none（尺寸 0），
    // 切到「分面图表」后容器获得真实尺寸，ResizeObserver 触发 resize，避免图表挤在左上角。
    this._ro = new ResizeObserver(() => this.resizeChart());
    this._ro.observe(this.$el);
    this._winResize = () => this.resizeChart();
    window.addEventListener("resize", this._winResize);
  },
  beforeUnmount() {
    if (this._ro) this._ro.disconnect();
    window.removeEventListener("resize", this._winResize);
    if (this.inst) this.inst.dispose();
  },
  watch: { spec: { deep: true, handler() { this.render(); } } },
  methods: {
    resizeChart() {
      const el = this.$el;
      if (this.inst && el && el.clientWidth > 0 && el.clientHeight > 0) this.inst.resize();
    },
    render() {
      if (!this.spec) return;
      if (!this.inst) this.inst = echarts.init(this.$el);
      this.inst.setOption(buildOption(this.spec), true);
      this.$nextTick(() => this.resizeChart());
    },
  },
};

/* ---------- 分面结果块 ---------- */
const FaceBlock = {
  components: { EChart },
  props: { fr: Object },
  template: `
    <div class="fb">
      <div class="fb-h">
        <span class="ft">{{ fr.title }}</span>
        <span :class="['pill', pillCls]">{{ statusCn }}</span>
      </div>
      <div class="fb-sum">{{ fr.summary || '（暂无小结）' }}</div>
      <div class="kv" v-if="kvs.length">
        <span v-for="(k,i) in kvs" :key="i"><b>{{ k.k }}</b>：{{ k.v }}</span>
      </div>
      <div class="charts" v-if="(fr.charts||[]).length">
        <e-chart v-for="(c,i) in fr.charts" :key="i" :spec="c"
                 :height="c.kind==='gauge' ? '240px' : '300px'"></e-chart>
      </div>
    </div>`,
  computed: {
    pillCls() { return this.fr.status === "ok" ? "done" : (this.fr.status === "empty" ? "pending" : "failed"); },
    statusCn() { return ({ ok: "完成", empty: "无数据", partial: "部分数据", error: "异常" })[this.fr.status] || this.fr.status; },
    kvs() {
      const m = this.fr.metrics || {}, out = [];
      for (const [k, v] of Object.entries(m)) {
        if (v === null || v === undefined) continue;
        if (typeof v === "object") continue;
        if (["note", "scope", "scope_key", "scope_level"].includes(k)) continue;
        out.push({ k, v });
        if (out.length >= 8) break;
      }
      return out;
    },
  },
};

/* ---------- 主应用 ---------- */
const ICONS = {
  workbench: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 3h7v7H3zM14 3h7v4h-7zM14 11h7v10h-7zM3 14h7v7H3z"/></svg>',
  report: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h6"/></svg>',
  history: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 3v5h5"/><path d="M3.05 13A9 9 0 1 0 6 5.3L3 8"/><path d="M12 7v5l3 2"/></svg>',
  collect: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M7 10l5 5 5-5M12 15V3"/></svg>',
  market: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><path d="M12 3v4M12 17v4M3 12h4M17 12h4"/></svg>',
  watch: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2l2.9 6.3 6.9.8-5.1 4.7 1.4 6.8L12 17.8 5.9 21.4l1.4-6.8L2.2 9.9l6.9-.8z"/></svg>',
};
const FACE_CN = { fundamental: "基本面", event: "题材面", sentiment: "情绪面", capital: "资金面", technical: "技术面" };

createApp({
  components: { EChart, FaceBlock },
  data() {
    return {
      activeView: "workbench",
      views: [
        { id: "workbench", label: "研究台", icon: ICONS.workbench },
        { id: "market", label: "市场雷达", icon: ICONS.market },
        { id: "watch", label: "自选股", icon: ICONS.watch },
        { id: "report", label: "报告", icon: ICONS.report },
        { id: "history", label: "历史", icon: ICONS.history },
        { id: "collect", label: "数据采集", icon: ICONS.collect },
      ],
      apiKey: localStorage.getItem("invest_api_key") || "",
      healthText: "",
      templates: [], allFaces: [], industries: [], codeSuggest: [],
      target: { level: "company", code: "", name: "", industry: "", market: "A" },
      selectedTpl: "",
      generating: false, genStatus: "", genCls: "", genPct: 0,
      quickFace: "fundamental", quickRunning: false, quickStatus: "", quickCls: "", quickResult: null,
      report: null, reportId: null, rtab: "body",
      history: [],
      histFav: false, histTag: "", compareIds: [], compareData: [],
      col: { code: "", market: "A股", maxItems: 200, busy: false, status: "", cls: "", status2: "", cls2: "" },
      full: { busy: false, jobId: "", status: "", cls: "", pct: 0, total: 0, done: 0, ok: 0, failed: 0, failures: [] },
      yb: { title: "", text: "", industry: "", max: 3, busy: false, status: "", cls: "", pct: 0 },
      brief: { industry: "", tw: "", busy: false, status: "", cls: "" },
      radar: null, radarBusy: false, radarErr: "", radarAuto: true, radarTimer: null,
      morning: { data: null, busy: false, status: "", cls: "" },
      wl: { overview: [], busy: false, addCode: "", status: "", cls: "" },
      holds: { items: [], busy: false, form: { code: "", name: "", cost_price: null, shares: null, open_date: "", note: "" }, status: "", cls: "" },
      alerts: { items: [], unread: 0, rules: [], busy: false,
                form: { name: "", scope_type: "watchlist", scope_key: "", rule_type: "temp_jump", channel: "log" },
                status: "", cls: "" },
      ops: { tasks: [], busy: false },
      kimi: {
        tyc: { keyword: "", discoverQ: "", apiCallName: "", company: "", ingest: false, industry: "", busy: false, status: "", cls: "", text: "" },
        fin: { code: "", param: "", category: "profitability", start: "", end: "", busy: false, status: "", cls: "", text: "" },
        rt: { ticker: "", type: "realtime_price", busy: false, status: "", cls: "", text: "" },
        quota: { count: 0, limit: 0, remaining: 0 },
      },
      _codeTimer: null,
    };
  },
  computed: {
    tplForLevel() { return this.templates.filter(t => t.scope === this.target.level); },
    canGenerate() {
      return this.target.level === "company" ? !!this.target.code.trim() : !!this.target.industry.trim();
    },
    renderedBody() {
      const md = (this.report && this.report.content) || "";
      return window.marked ? marked.parse(md) : md;
    },
    allTags() {
      const set = new Set();
      for (const it of this.history) {
        (it.tags || "").split(",").map(t => t.trim()).filter(Boolean).forEach(t => set.add(t));
      }
      return [...set];
    },
    filteredHistory() {
      return this.history.filter(it => {
        if (this.histFav && !it.is_favorite) return false;
        if (this.histTag && !(it.tags || "").split(",").map(t => t.trim()).includes(this.histTag)) return false;
        return true;
      });
    },
  },
  watch: {
    tplForLevel(list) {
      if (!list.find(t => t.template_id === this.selectedTpl)) this.selectedTpl = list[0] ? list[0].template_id : "";
    },
    activeView(v) {
      if (v === "market") { if (!this.radar) this.loadRadar(); this.loadMorning(); }
      if (v === "watch") { this.loadWatch(); this.loadAlerts(); this.loadHoldings(); this.loadRules(); }
      if (v === "collect") { this.loadOps(); this.loadQuota(); }
    },
  },
  methods: {
    faceCn(f) { return FACE_CN[f] || f; },
    statusCn(s) { return ({ done: "完成", pending: "排队", processing: "生成中", failed: "失败" })[s] || s; },
    fmtTime(t) { return (t || "").replace("T", " ").slice(0, 19); },
    saveKey() { localStorage.setItem("invest_api_key", this.apiKey); this.ping(); },
    headers() { const h = { "Content-Type": "application/json" }; if (this.apiKey) h["X-API-Key"] = this.apiKey; return h; },
    async api(path, opts = {}) {
      const r = await fetch(API + path, { headers: this.headers(), ...opts });
      if (!r.ok) {
        let detail = r.status;
        try { detail = (await r.json()).detail || detail; } catch (e) {}
        throw new Error(detail);
      }
      return r.status === 204 ? null : r.json();
    },
    sleep(ms) { return new Promise(r => setTimeout(r, ms)); },

    async ping() {
      try { await this.api("/health"); this.healthText = "● 服务在线"; }
      catch (e) { this.healthText = "● 连接失败：" + e.message; }
    },
    setLevel(lv) { this.target.level = lv; },

    onCodeInput() {
      clearTimeout(this._codeTimer);
      const q = this.target.code.trim();
      if (q.length < 1) { this.codeSuggest = []; return; }
      this._codeTimer = setTimeout(async () => {
        try { this.codeSuggest = await this.api(`/instruments/search?q=${encodeURIComponent(q)}&limit=8`); }
        catch (e) { this.codeSuggest = []; }
      }, 250);
    },

    async loadInit() {
      this.ping();
      try { this.templates = await this.api("/templates"); } catch (e) {}
      try { this.allFaces = (await this.api("/faces")).faces || []; } catch (e) {}
      try { this.industries = await this.api("/industries"); } catch (e) {}
      this.loadHistory();
    },

    targetPayload(extra = {}) {
      return {
        level: this.target.level,
        code: this.target.level === "company" ? this.target.code.trim() : "",
        name: this.target.name.trim() || (this.target.level === "industry" ? this.target.industry.trim() : ""),
        industry: this.target.industry.trim(),
        market: "A", time_window: "", ...extra,
      };
    },

    /* ---- 生成报告 ---- */
    async generate() {
      if (!this.selectedTpl) { this.genCls = "err"; this.genStatus = "请选择报告模板"; return; }
      this.generating = true; this.genCls = ""; this.genStatus = "正在发起生成任务…"; this.genPct = 8;
      try {
        const body = this.targetPayload({ template_id: this.selectedTpl, faces_override: [] });
        const { report_id } = await this.api("/reports/extended", { method: "POST", body: JSON.stringify(body) });
        this.reportId = report_id;
        await this.pollReport(report_id);
      } catch (e) {
        this.genCls = "err"; this.genStatus = "生成失败：" + e.message;
      } finally {
        this.generating = false;
      }
    },
    async pollReport(id) {
      let tick = 0;
      while (true) {
        await this.sleep(2200); tick++;
        this.genPct = Math.min(92, 12 + tick * 6);
        const rep = await this.api(`/reports/${id}`);
        if (rep.status === "done") {
          this.genPct = 100; this.genCls = "ok"; this.genStatus = "报告已生成。";
          await this.openReportData(id);
          this.loadHistory();
          this.activeView = "report"; this.rtab = "body";
          return;
        }
        if (rep.status === "failed") { this.genCls = "err"; this.genStatus = "生成失败：" + (rep.error || "未知错误"); return; }
        this.genStatus = "五面取数 + LLM 合成中…（首次采集可能较慢）";
      }
    },
    async openReportData(id) {
      try {
        this.report = await this.api(`/reports/${id}/data`); this.reportId = id;
      } catch (e) {
        const rep = await this.api(`/reports/${id}`);
        this.report = { template_name: rep.template_type, target: { name: rep.industry }, content: rep.content, faces: [] };
        this.reportId = id;
      }
    },
    exportUrl(fmt) { return `${API}/reports/${this.reportId}/export?format=${fmt}`; },

    /* ---- 单面试跑 ---- */
    async runSingleFace() {
      this.quickRunning = true; this.quickCls = ""; this.quickStatus = "运行中…"; this.quickResult = null;
      try {
        const fr = await this.api(`/faces/${this.quickFace}/run`, {
          method: "POST", body: JSON.stringify(this.targetPayload()),
        });
        this.quickResult = fr;
        this.quickCls = fr.status === "ok" ? "ok" : "warn";
        this.quickStatus = "完成（" + (fr.status) + "）";
      } catch (e) {
        this.quickCls = "err"; this.quickStatus = "失败：" + e.message;
      } finally {
        this.quickRunning = false;
      }
    },

    /* ---- 历史 ---- */
    async loadHistory() {
      try { this.history = await this.api("/reports"); } catch (e) { this.history = []; }
    },
    async openHistory(it) {
      if (it.status !== "done") { this.activeView = "report"; this.report = null; return; }
      await this.openReportData(it.id);
      this.activeView = "report"; this.rtab = "body";
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
    async toggleFavorite(it) {
      try {
        const r = await this.api(`/reports/${it.id}`, { method: "PATCH", body: JSON.stringify({ is_favorite: !it.is_favorite }) });
        it.is_favorite = r.is_favorite;
      } catch (e) {}
    },
    async editTags(it) {
      const v = window.prompt("标签（逗号分隔）", it.tags || "");
      if (v === null) return;
      try {
        const r = await this.api(`/reports/${it.id}`, { method: "PATCH", body: JSON.stringify({ tags: v }) });
        it.tags = r.tags;
      } catch (e) {}
    },
    toggleCompare(it) {
      const i = this.compareIds.indexOf(it.id);
      if (i >= 0) this.compareIds.splice(i, 1);
      else { if (this.compareIds.length >= 2) this.compareIds.shift(); this.compareIds.push(it.id); }
    },
    renderMd(md) { return window.marked ? marked.parse(md || "") : (md || ""); },
    async doCompare() {
      if (this.compareIds.length < 2) return;
      this.compareData = [];
      for (const id of this.compareIds) {
        try { const rep = await this.api(`/reports/${id}`); this.compareData.push(rep); } catch (e) {}
      }
    },

    /* ---- 采集 ---- */
    async collectOne(kind) {
      const c = this.col;
      const isText = kind === "sentiment" || kind === "events";
      const setS = (cls, msg) => { if (isText) { c.cls2 = cls; c.status2 = msg; } else { c.cls = cls; c.status = msg; } };
      if ((kind === "financial" || kind === "prices" || kind === "capital") && !c.code.trim()) {
        setS("err", "请填写股票代码"); return;
      }
      c.busy = true; setS("", "采集中…");
      try {
        let res;
        const code = encodeURIComponent(c.code.trim());
        if (kind === "financial") res = await this.api("/collect/jianwei/financial", { method: "POST", body: JSON.stringify({ code: c.code.trim(), faces: [] }) });
        else if (kind === "prices") res = await this.api(`/collect/prices?code=${code}`, { method: "POST" });
        else if (kind === "capital") res = await this.api(`/collect/capital?code=${code}`, { method: "POST" });
        else if (kind === "sentiment") res = await this.api(`/collect/jianwei/sentiment?market=${encodeURIComponent(c.market)}&max_items=${c.maxItems}&recompute=true`, { method: "POST" });
        else if (kind === "events") res = await this.api("/collect/jianwei/events", { method: "POST" });
        setS("ok", "完成：" + JSON.stringify(res));
        if (kind === "financial") this.api("/industries").then(d => this.industries = d).catch(() => {});
      } catch (e) {
        setS("err", "失败：" + e.message);
      } finally {
        c.busy = false;
      }
    },

    /* ---- Kimi 会员数据库 ---- */
    async loadQuota() {
      try { this.kimi.quota = await this.api("/collect/kimi/quota"); } catch (e) {}
    },
    _kimiText(res) {
      let t = res.text || "";
      if (res.files && res.files.length) t += "\n\n[CSV 落盘] " + res.files.join("\n");
      if (res.ingested) t += "\n\n[已灌入知识库] document_id=" + res.ingested.document_id + " chunks=" + res.ingested.chunk_count;
      return t;
    },
    async _kimiRun(box, fn) {
      box.busy = true; box.cls = ""; box.status = "调用中…"; box.text = "";
      try {
        const res = await fn();
        box.text = this._kimiText(res);
        box.cls = "ok"; box.status = "完成";
      } catch (e) {
        box.cls = "err"; box.status = "失败：" + e.message;
      } finally {
        box.busy = false;
        this.loadQuota();
      }
    },
    async kimiTycSearch() {
      const t = this.kimi.tyc;
      if (!t.keyword.trim()) { t.cls = "err"; t.status = "请填写公司关键词"; return; }
      await this._kimiRun(t, () => this.api(`/collect/kimi/tianyancha/search?keyword=${encodeURIComponent(t.keyword.trim())}`, { method: "POST" }));
    },
    async kimiTycDiscover() {
      const t = this.kimi.tyc;
      if (!t.discoverQ.trim()) { t.cls = "err"; t.status = "请填写接口发现关键词"; return; }
      await this._kimiRun(t, () => this.api(`/collect/kimi/tianyancha/discover?query=${encodeURIComponent(t.discoverQ.trim())}`, { method: "POST" }));
    },
    async kimiTycFetch() {
      const t = this.kimi.tyc;
      if (!t.apiCallName.trim() || !t.company.trim()) { t.cls = "err"; t.status = "需填写 api_call_name 与公司全称"; return; }
      const qs = `api_call_name=${encodeURIComponent(t.apiCallName.trim())}&company=${encodeURIComponent(t.company.trim())}&ingest=${t.ingest}&industry=${encodeURIComponent(t.industry.trim())}`;
      await this._kimiRun(t, () => this.api(`/collect/kimi/tianyancha/fetch?${qs}`, { method: "POST" }));
    },
    async kimiFinance(api) {
      const f = this.kimi.fin;
      if (!f.code.trim()) { f.cls = "err"; f.status = "请填写股票代码"; return; }
      let qs = `codes=${encodeURIComponent(f.code.trim())}`;
      if (f.param.trim()) qs += `&financial_parameter=${encodeURIComponent(f.param.trim())}`;
      if (f.category) qs += `&category=${encodeURIComponent(f.category)}`;
      if (f.start.trim()) qs += `&start_date=${encodeURIComponent(f.start.trim())}`;
      if (f.end.trim()) qs += `&end_date=${encodeURIComponent(f.end.trim())}`;
      await this._kimiRun(f, () => this.api(`/collect/kimi/finance/${api}?${qs}`, { method: "POST" }));
    },
    async kimiRealtime() {
      const r = this.kimi.rt;
      if (!r.ticker.trim()) { r.cls = "err"; r.status = "请填写 ticker（带后缀，如 600519.SH）"; return; }
      await this._kimiRun(r, () => this.api(`/collect/kimi/stock?ticker=${encodeURIComponent(r.ticker.trim())}&type=${r.type}`, { method: "POST" }));
    },

    /* ---- 一键采集全A（每日增量） ---- */
    async collectAll() {
      const f = this.full;
      f.busy = true; f.cls = ""; f.status = "发起技术日线采集任务（通达信）…"; f.pct = 0; f.failed = 0; f.failures = [];
      try {
        const job = await this.api("/collect/all", { method: "POST", body: JSON.stringify({ kinds: ["prices"] }) });
        f.jobId = job.job_id;
        await this._pollFull(job.job_id);
      } catch (e) {
        f.cls = "err"; f.status = "失败：" + e.message; f.busy = false;
      }
    },
    async retryFailed() {
      const f = this.full;
      if (!f.jobId || f.failed <= 0) return;
      f.busy = true; f.cls = ""; f.status = "重采失败项…"; f.pct = 0;
      try {
        const job = await this.api(`/collect/all/jobs/${f.jobId}/retry`, { method: "POST" });
        f.jobId = job.job_id;
        await this._pollFull(job.job_id);
      } catch (e) {
        f.cls = "err"; f.status = "失败：" + e.message; f.busy = false;
      }
    },
    async _pollFull(id) {
      const f = this.full;
      while (true) {
        await this.sleep(2000);
        const j = await this.api(`/collect/all/jobs/${id}`);
        f.total = j.total; f.done = j.done; f.ok = j.ok; f.failed = j.failed; f.failures = j.failures || [];
        f.pct = j.total > 0 ? Math.min(100, (j.done / j.total) * 100) : 0;
        const phaseTxt = j.phase === "north" ? "采集北向…"
          : j.phase === "index" ? `采集指数 ${j.current_code || ""}…`
          : (j.phase === "done" ? "" : `进行中 ${j.current_code || ""}`);
        if (j.status === "running") {
          f.status = `${phaseTxt}｜完成 ${j.done}/${j.total}（成功 ${j.ok}／跳过 ${j.skipped}／失败 ${j.failed}）`;
        } else if (j.status === "done") {
          f.pct = 100; f.cls = j.failed > 0 ? "" : "ok";
          f.status = `完成：成功 ${j.ok}，跳过 ${j.skipped}，失败 ${j.failed}`;
          f.busy = false; break;
        } else {
          f.cls = "err"; f.status = "失败：" + (j.error || "未知错误"); f.busy = false; break;
        }
      }
    },

    /* ---- 研报采集（研报酷） ---- */
    async collectYanbao() {
      const y = this.yb;
      y.busy = true; y.cls = ""; y.status = "发起采集任务…"; y.pct = 0;
      try {
        const job = await this.api("/collect/yanbaocool/jobs", {
          method: "POST",
          body: JSON.stringify({ title_include: y.title.trim(), text_include: y.text.trim(), industry: y.industry.trim(), max_items: y.max }),
        });
        while (true) {
          await this.sleep(1500);
          const j = await this.api(`/collect/yanbaocool/jobs/${job.job_id}`);
          const total = j.total || 0;
          if (total > 0) y.pct = Math.min(100, (j.attempted / total) * 100);
          if (j.status === "running") {
            y.status = `命中 ${j.matched}，计划 ${total} ｜ 已处理 ${j.attempted}/${total}` + (j.current_title ? `，当前：${j.current_title}` : "…");
          } else if (j.status === "done") {
            y.pct = 100; y.cls = "ok";
            y.status = `完成：入库 ${j.ingested}，跳过 ${j.skipped}，失败 ${(j.failures || []).length}（命中 ${j.matched}）`;
            break;
          } else { y.cls = "err"; y.status = "失败：" + (j.error || "未知错误"); break; }
        }
      } catch (e) {
        y.cls = "err"; y.status = "失败：" + e.message;
      } finally {
        y.busy = false;
      }
    },

    /* ---- 生成行业简报（brief） ---- */
    async genBrief() {
      const b = this.brief;
      if (!b.industry.trim()) { b.cls = "err"; b.status = "请填写行业名称"; return; }
      b.busy = true; b.cls = ""; b.status = "正在发起简报生成…";
      try {
        const { report_id } = await this.api("/reports", {
          method: "POST",
          body: JSON.stringify({ industry: b.industry.trim(), time_window: b.tw.trim(), template: "brief" }),
        });
        let tick = 0;
        while (true) {
          await this.sleep(2200); tick++;
          const rep = await this.api(`/reports/${report_id}`);
          if (rep.status === "done") {
            b.cls = "ok"; b.status = "简报已生成。";
            await this.openReportData(report_id);
            this.loadHistory();
            this.activeView = "report"; this.rtab = "body";
            window.scrollTo({ top: 0, behavior: "smooth" });
            break;
          }
          if (rep.status === "failed") { b.cls = "err"; b.status = "生成失败：" + (rep.error || "未知错误"); break; }
          b.status = "检索研报 + 多段生成中…（首次可能较慢）";
        }
      } catch (e) {
        b.cls = "err"; b.status = "生成失败：" + e.message;
      } finally {
        b.busy = false;
      }
    },

    /* ---- 市场雷达 ---- */
    async loadRadar() {
      this.radarBusy = true; this.radarErr = "";
      try {
        this.radar = await this.api("/market/radar");
      } catch (e) {
        this.radarErr = "加载失败：" + e.message;
      } finally {
        this.radarBusy = false;
      }
    },
    async refreshRadarNow() {
      this.radarBusy = true; this.radarErr = "";
      try {
        await this.api("/market/refresh", { method: "POST" });
        await this.sleep(4000);
        await this.loadRadar();
      } catch (e) {
        this.radarErr = "刷新失败：" + e.message;
        this.radarBusy = false;
      }
    },
    startRadarTimer() {
      if (this.radarTimer) clearInterval(this.radarTimer);
      this.radarTimer = setInterval(() => {
        if (this.radarAuto && this.activeView === "market") this.loadRadar();
      }, 5 * 60 * 1000);
    },
    labelCn(l) { return ({ pos: "正面", neg: "负面", neu: "中性" })[l] || l; },

    /* ---- 盘前速览 ---- */
    async loadMorning() {
      try { this.morning.data = await this.api("/market/morning-brief"); } catch (e) { this.morning.data = null; }
    },
    async generateMorning() {
      this.morning.busy = true; this.morning.cls = ""; this.morning.status = "生成中（含综述）…";
      try {
        const d = await this.api("/market/morning-brief/generate?with_llm=true", { method: "POST" });
        this.morning.data = d; this.morning.cls = "ok"; this.morning.status = "已生成速览报告 #" + (d.report_id || "");
        this.loadHistory();
      } catch (e) { this.morning.cls = "err"; this.morning.status = "失败：" + e.message; }
      finally { this.morning.busy = false; }
    },

    /* ---- 自选股 ---- */
    async loadWatch() {
      this.wl.busy = true;
      try { this.wl.overview = await this.api("/watchlist/overview"); } catch (e) { this.wl.overview = []; }
      finally { this.wl.busy = false; }
    },
    async addWatch(code, name = "", industry = "") {
      code = (code || "").trim();
      if (!code) { this.wl.cls = "err"; this.wl.status = "请填写代码"; return; }
      try {
        await this.api("/watchlist", { method: "POST", body: JSON.stringify({ code, name, industry }) });
        this.wl.addCode = ""; this.wl.cls = "ok"; this.wl.status = "已加入自选：" + code;
        this.loadWatch();
      } catch (e) { this.wl.cls = "err"; this.wl.status = "失败：" + e.message; }
    },
    async addWatchFromEvent(s) {
      if (!s || !s.code) return;
      await this.addWatch(s.code, s.name || "");
    },
    async removeWatch(code) {
      try { await this.api(`/watchlist/${encodeURIComponent(code)}`, { method: "DELETE" }); this.loadWatch(); }
      catch (e) { this.wl.cls = "err"; this.wl.status = "失败：" + e.message; }
    },
    openWatchTarget(code) {
      this.target.level = "company"; this.target.code = code; this.activeView = "workbench";
      window.scrollTo({ top: 0, behavior: "smooth" });
    },

    /* ---- 持仓 ---- */
    async loadHoldings() {
      try { this.holds.items = await this.api("/holdings"); } catch (e) { this.holds.items = []; }
    },
    async saveHolding() {
      const f = this.holds.form;
      if (!f.code.trim()) { this.holds.cls = "err"; this.holds.status = "请填写代码"; return; }
      this.holds.busy = true;
      try {
        await this.api("/holdings", { method: "POST", body: JSON.stringify({
          code: f.code.trim(), name: f.name.trim(),
          cost_price: Number(f.cost_price) || 0, shares: Number(f.shares) || 0,
          open_date: f.open_date.trim(), note: f.note.trim(),
        }) });
        this.holds.cls = "ok"; this.holds.status = "已保存：" + f.code;
        this.holds.form = { code: "", name: "", cost_price: null, shares: null, open_date: "", note: "" };
        this.loadHoldings();
      } catch (e) { this.holds.cls = "err"; this.holds.status = "失败：" + e.message; }
      finally { this.holds.busy = false; }
    },
    async removeHolding(code) {
      try { await this.api(`/holdings/${encodeURIComponent(code)}`, { method: "DELETE" }); this.loadHoldings(); }
      catch (e) { this.holds.cls = "err"; this.holds.status = "失败：" + e.message; }
    },

    /* ---- 预警 ---- */
    async loadAlerts() {
      try { const d = await this.api("/alerts"); this.alerts.items = d.items || []; this.alerts.unread = d.unread || 0; }
      catch (e) { this.alerts.items = []; this.alerts.unread = 0; }
    },
    async loadRules() {
      try { this.alerts.rules = await this.api("/alert-rules"); } catch (e) { this.alerts.rules = []; }
    },
    async createRule() {
      const f = this.alerts.form;
      this.alerts.busy = true;
      try {
        await this.api("/alert-rules", { method: "POST", body: JSON.stringify({
          name: f.name.trim() || f.rule_type, scope_type: f.scope_type, scope_key: f.scope_key.trim(),
          rule_type: f.rule_type, channel: f.channel, params: {},
        }) });
        this.alerts.cls = "ok"; this.alerts.status = "规则已创建";
        this.loadRules();
      } catch (e) { this.alerts.cls = "err"; this.alerts.status = "失败：" + e.message; }
      finally { this.alerts.busy = false; }
    },
    async deleteRule(id) {
      try { await this.api(`/alert-rules/${id}`, { method: "DELETE" }); this.loadRules(); }
      catch (e) { this.alerts.cls = "err"; this.alerts.status = "失败：" + e.message; }
    },
    async evaluateAlerts() {
      this.alerts.busy = true; this.alerts.cls = ""; this.alerts.status = "评估中…";
      try {
        const r = await this.api("/alerts/evaluate", { method: "POST" });
        this.alerts.cls = "ok"; this.alerts.status = `评估完成：规则 ${r.rules}，新命中 ${r.triggered}`;
        this.loadAlerts();
      } catch (e) { this.alerts.cls = "err"; this.alerts.status = "失败：" + e.message; }
      finally { this.alerts.busy = false; }
    },
    async readAlert(id) {
      try { await this.api(`/alerts/${id}/read`, { method: "POST" }); this.loadAlerts(); }
      catch (e) {}
    },

    /* ---- 任务历史 ---- */
    async loadOps() {
      this.ops.busy = true;
      try { this.ops.tasks = await this.api("/ops/tasks?limit=30"); } catch (e) { this.ops.tasks = []; }
      finally { this.ops.busy = false; }
    },
  },
  mounted() { this.loadInit(); this.startRadarTimer(); this.loadAlerts(); },
}).mount("#app");
