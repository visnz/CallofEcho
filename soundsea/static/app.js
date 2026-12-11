/* 声海回廊 · 交互层：无依赖、渐进增强 */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  /* ---------- 分段视图 / 编辑模式 ---------- */

  $$("[data-tabs]").forEach((bar) => {
    const scope = bar.closest("[data-tab-scope]") || bar.parentElement;
    const buttons = $$("[data-tab]", bar);
    if (!buttons.length) return;

    const activate = (value) => {
      buttons.forEach((b) => b.classList.toggle("is-on", b.dataset.tab === value));
      $$("[data-pane]", scope).forEach((pane) => {
        pane.hidden = pane.dataset.pane !== value;
      });
      $$("[data-show-on-tab]", scope).forEach((el) => {
        el.hidden = el.dataset.showOnTab !== value;
      });
    };

    buttons.forEach((b) => {
      b.addEventListener("click", () => activate(b.dataset.tab));
    });

    const initial = (buttons.find((b) => b.classList.contains("is-on")) || buttons[0]).dataset.tab;
    activate(initial);
  });

  /* ---------- 未保存提醒 ---------- */

  $$("form[data-dirty]").forEach((form) => {
    let dirty = false;
    const flags = $$("[data-dirty-flag]", form.closest("[data-tab-scope]") || document);

    const mark = (value) => {
      dirty = value;
      flags.forEach((f) => { f.hidden = !value; });
    };

    form.addEventListener("input", () => mark(true));
    form.addEventListener("change", () => mark(true));
    form.addEventListener("submit", () => mark(false));
    form.addEventListener("reset", () => mark(false));
    form.soundseaIsDirty = () => dirty;

    window.addEventListener("beforeunload", (e) => {
      if (!dirty || form.hidden || !form.offsetParent) return;
      e.preventDefault();
      e.returnValue = "";
    });
  });

  /* ---------- 复制 ---------- */

  const copyText = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (err) {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "-1000px";
      document.body.appendChild(ta);
      ta.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      ta.remove();
      return ok;
    }
  };

  document.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-copy]");
    if (!btn) return;
    const target = $(btn.dataset.copy);
    if (!target) return;
    const ok = await copyText(target.textContent || "");
    const label = btn.dataset.label || btn.textContent;
    btn.dataset.label = label;
    btn.classList.toggle("is-done", ok);
    btn.textContent = ok ? "已复制" : "复制失败";
    window.setTimeout(() => {
      btn.textContent = btn.dataset.label;
      btn.classList.remove("is-done");
    }, 1600);
  });

  /* ---------- 图片灯箱 ---------- */

  const lightbox = $("#lightbox");
  if (lightbox) {
    document.addEventListener("click", (e) => {
      const trigger = e.target.closest("[data-zoom]");
      if (!trigger) return;
      const img = $("[data-lightbox-img]", lightbox);
      const cap = $("[data-lightbox-caption]", lightbox);
      if (!img) return;
      img.src = trigger.dataset.zoom;
      img.alt = trigger.dataset.alt || "";
      if (cap) cap.textContent = trigger.dataset.caption || "";
      if (typeof lightbox.showModal === "function") lightbox.showModal();
      else lightbox.setAttribute("open", "");
    });

    lightbox.addEventListener("click", (e) => {
      if (e.target === lightbox || e.target.closest("[data-close]")) {
        if (typeof lightbox.close === "function") lightbox.close();
        else lightbox.removeAttribute("open");
      }
    });
  }

  /* ---------- 讲台：侧栏即时过滤 ---------- */

  $$("[data-filter-input]").forEach((input) => {
    const list = document.getElementById(input.dataset.filterInput);
    if (!list) return;
    let composing = false;

    const apply = () => {
      const q = input.value.trim().toLowerCase();
      $$("[data-filter-item]", list).forEach((item) => {
        const hay = (item.dataset.search || item.textContent || "").toLowerCase();
        item.hidden = q !== "" && !hay.includes(q);
      });
      const empty = $("[data-filter-empty]", list);
      if (empty) {
        const visible = $$("[data-filter-item]", list).some((i) => !i.hidden);
        empty.hidden = visible;
      }
    };

    input.addEventListener("compositionstart", () => { composing = true; });
    input.addEventListener("compositionend", () => { composing = false; apply(); });
    input.addEventListener("input", () => { if (!composing) apply(); });
  });

  /* ---------- 键盘：/ 聚焦检索，Esc 退出 ---------- */

  document.addEventListener("keydown", (e) => {
    const tag = (e.target.tagName || "").toLowerCase();
    const typing = tag === "input" || tag === "textarea" || tag === "select" ||
      e.target.isContentEditable;

    if (e.key === "/" && !typing && !e.metaKey && !e.ctrlKey && !e.altKey) {
      const search = $("[data-filter-input]");
      if (search) {
        e.preventDefault();
        search.focus();
        search.select();
      }
    }

    if (e.key === "Escape" && tag === "input" && e.target.matches("[data-filter-input]")) {
      if (e.target.value) {
        e.target.value = "";
        e.target.dispatchEvent(new Event("input"));
      } else {
        e.target.blur();
      }
    }
  });

  /* ---------- 关闭离线横幅 ---------- */

  const banner = $("[data-banner]");
  const dismiss = $("[data-dismiss-banner]");
  if (banner && dismiss) {
    if (sessionStorage.getItem("soundsea-banner-dismissed") === "1") banner.hidden = true;
    dismiss.addEventListener("click", () => {
      banner.hidden = true;
      try { sessionStorage.setItem("soundsea-banner-dismissed", "1"); } catch (e) { /* 忽略 */ }
    });
  }

  /* ---------- 资料表单：原地编辑 / 自适应高度 ---------- */

  const sheet = $("form[data-sheet]");

  const autosize = (ta) => {
    ta.style.height = "auto";
    ta.style.height = ta.scrollHeight + 2 + "px";
  };
  const autosizeAll = () => $$("textarea[data-autosize]").forEach((ta) => {
    if (ta.offsetParent) autosize(ta);
  });

  if (sheet) {
    autosizeAll();
    sheet.addEventListener("input", (e) => {
      if (e.target.matches("textarea[data-autosize]")) autosize(e.target);
    });
    window.addEventListener("resize", autosizeAll);
    $$("[data-tab]").forEach((b) => b.addEventListener("click", () => window.setTimeout(autosizeAll, 0)));

    const jsonForm = $("#form-json");
    const readOnlyJson = $("[data-read-only]");
    const startBtns = $$("[data-edit-start]");
    const onBox = $("[data-edit-on]");
    const toggle = $("[data-edit-toggle]");
    const toggleLabel = toggle && $("[data-edit-label]", toggle);
    const toggleIcon = toggle && $("use", toggle);
    // 切换编辑时保留 ?group= 等筛选参数，只增删 edit
    const urlWithEdit = (on) => {
      const p = new URLSearchParams(location.search);
      if (on) p.set("edit", "1"); else p.delete("edit");
      const s = p.toString();
      return location.pathname + (s ? "?" + s : "");
    };

    const setEditing = (on) => {
      sheet.toggleAttribute("data-editing", on);
      $$("input[name], textarea[name]", sheet).forEach((el) => {
        if (el.name === "change_note") return;
        el.readOnly = !on;
      });
      $$("[data-edit-only]").forEach((el) => { el.hidden = !on; });
      if (readOnlyJson) readOnlyJson.hidden = on;
      if (onBox) onBox.hidden = !on;
      startBtns.forEach((b) => { b.hidden = on; });
      if (toggleLabel) toggleLabel.textContent = on ? "关闭编辑模式" : "打开编辑模式";
      if (toggleIcon) toggleIcon.setAttribute("href", on ? "#i-x" : "#i-edit");
      if (toggle) {
        toggle.classList.toggle("btn-primary", !on);
        toggle.classList.toggle("btn-secondary", on);
      }
      history.replaceState(null, "", urlWithEdit(on));
      window.setTimeout(autosizeAll, 0);
    };

    const cancelEdit = () => {
      const dirty = sheet.soundseaIsDirty && sheet.soundseaIsDirty();
      if (dirty && !window.confirm("放弃未保存的修改？")) return;
      sheet.reset();
      if (jsonForm) jsonForm.reset();
      setEditing(false);
    };

    startBtns.concat(toggle ? [toggle] : []).forEach((el) => {
      el.addEventListener("click", (e) => {
        e.preventDefault();
        if (sheet.hasAttribute("data-editing")) cancelEdit();
        else {
          setEditing(true);
          const first = $("input[name]:not([readonly]), textarea[name]:not([readonly])", sheet);
          if (first) first.focus({ preventScroll: true });
        }
      });
    });
    $$("[data-edit-cancel]").forEach((b) => b.addEventListener("click", cancelEdit));
  }

  /* ---------- 样例卡：隐藏不关心的字段（仅存本机） ---------- */

  const hideable = $("form[data-hideable]");
  if (hideable) {
    const KEY = "soundsea.hidden-fields";
    let hidden = [];
    try { hidden = JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (e) { hidden = []; }
    const unhideBtn = $("[data-unhide-all]");
    const countEl = unhideBtn && $("[data-hidden-count]", unhideBtn);

    const apply = () => {
      $$("[data-field]", hideable).forEach((el) => {
        el.classList.toggle("is-hidden", hidden.includes(el.dataset.field));
      });
      $$("[data-fm-field]").forEach((row) => {
        row.classList.toggle("is-off", hidden.includes(row.dataset.fmField));
      });
      if (unhideBtn) unhideBtn.hidden = !hidden.length;
      if (countEl) countEl.textContent = String(hidden.length);
      document.dispatchEvent(new Event("soundsea:fields-changed"));
    };
    const save = () => {
      try { localStorage.setItem(KEY, JSON.stringify(hidden)); } catch (e) { /* 忽略 */ }
      apply();
    };

    hideable.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-hide-field]");
      if (!btn) return;
      e.preventDefault();
      const key = btn.dataset.hideField;
      if (!hidden.includes(key)) hidden.push(key);
      save();
    });
    if (unhideBtn) unhideBtn.addEventListener("click", () => { hidden = []; save(); });
    apply();
  }

  /* ---------- 字段目录：跳转 + 滚动高亮 ---------- */

  const fmap = $("[data-field-map]");
  if (fmap) {
    const count = $("[data-fm-count]", fmap);

    const refreshCount = () => {
      const rows = $$("[data-fm-field]", fmap);
      const filled = rows.filter((r) => !r.classList.contains("is-empty")).length;
      if (count) count.textContent = filled + " / " + rows.length + " 已填";
    };
    refreshCount();
    document.addEventListener("soundsea:fields-changed", refreshCount);

    const showTab = (name) => {
      const btn = $('[data-tab="' + name + '"]');
      if (btn && !btn.classList.contains("is-on")) btn.click();
    };

    fmap.addEventListener("click", (e) => {
      const row = e.target.closest(".toc-item");
      if (!row) return;
      if (row.hasAttribute("data-jump-json")) {
        showTab("json");
        const pane = $('[data-pane="json"]');
        if (pane) pane.scrollIntoView({ behavior: "smooth", block: "start" });
        return;
      }
      const target = document.getElementById(row.dataset.jump);
      if (!target) return;
      showTab("page");
      target.classList.remove("is-hidden");
      target.scrollIntoView({ behavior: "smooth", block: "center" });
      const input = $("input, textarea", target);
      if (input && !input.readOnly) input.focus({ preventScroll: true });
      target.classList.add("is-flash");
      window.setTimeout(() => target.classList.remove("is-flash"), 1400);
    });

    // 滚动时高亮当前看到的字段，并把目录项滚进可视区
    const items = $$(".toc-item[data-jump]", fmap);
    const byId = new Map(items.map((it) => [it.dataset.jump, it]));
    let current = null;
    const mark = (id) => {
      if (current === id) return;
      current = id;
      items.forEach((it) => it.classList.toggle("is-current", it.dataset.jump === id));
      // 只滚动目录自身，不用 scrollIntoView，以免窄屏下把整页拽走
      const active = byId.get(id);
      const box = $(".toc-body", fmap);
      if (active && box) {
        const a = active.getBoundingClientRect();
        const b = box.getBoundingClientRect();
        if (a.top < b.top) box.scrollTop -= b.top - a.top + 8;
        else if (a.bottom > b.bottom) box.scrollTop += a.bottom - b.bottom + 8;
      }
    };

    if ("IntersectionObserver" in window && items.length) {
      const seen = new Map();
      const io = new IntersectionObserver((entries) => {
        entries.forEach((en) => seen.set(en.target.id, en.isIntersecting ? en : null));
        const top = Array.from(seen.values())
          .filter(Boolean)
          .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
        if (top) mark(top.target.id);
      }, { rootMargin: "-140px 0px -55% 0px", threshold: 0 });
      items.forEach((it) => {
        const el = document.getElementById(it.dataset.jump);
        if (el) io.observe(el);
      });
    }
  }

  /* ---------- 右侧提示栏（toast） ---------- */

  const toastStack = $("#toast-stack");
  const TOAST_ICON = { error: "#i-alert", ok: "#i-check-circle", info: "#i-info" };

  const toast = (message, kind) => {
    if (!toastStack || !message) return;
    kind = TOAST_ICON[kind] ? kind : "info";
    const el = document.createElement("div");
    el.className = "toast toast-" + kind;
    el.setAttribute("role", kind === "error" ? "alert" : "status");
    el.innerHTML = '<svg class="icon" aria-hidden="true"><use></use></svg>' +
      '<p class="toast-msg"></p>' +
      '<button class="toast-x" type="button" aria-label="关闭提示">' +
      '<svg class="icon" aria-hidden="true"><use href="#i-x"></use></svg></button>';
    $("use", el).setAttribute("href", TOAST_ICON[kind]);
    $(".toast-msg", el).textContent = message; // 只当纯文本，不解析 HTML
    toastStack.appendChild(el);

    let timer;
    const close = () => {
      window.clearTimeout(timer);
      el.classList.add("is-leaving");
      window.setTimeout(() => el.remove(), 220);
    };
    const arm = () => { timer = window.setTimeout(close, kind === "error" ? 6500 : 3500); };
    $(".toast-x", el).addEventListener("click", close);
    el.addEventListener("mouseenter", () => window.clearTimeout(timer));
    el.addEventListener("mouseleave", arm);
    arm();
  };
  window.soundseaToast = toast;

  // 服务端通过 ?toast=…&toast_kind=… 传递一次性提示，显示后从地址栏清掉
  const params = new URLSearchParams(location.search);
  if (params.has("toast")) {
    toast(params.get("toast"), params.get("toast_kind") || "info");
    params.delete("toast");
    params.delete("toast_kind");
    const rest = params.toString();
    history.replaceState(null, "", location.pathname + (rest ? "?" + rest : "") + location.hash);
  }

  /* ---------- 表单提交中的按钮状态 ---------- */

  $$("form").forEach((form) => {
    form.addEventListener("submit", () => {
      const btn = form.querySelector('button[type="submit"]:not([form])');
      if (!btn) return;
      btn.dataset.original = btn.textContent;
      btn.disabled = true;
      btn.textContent = "保存中…";
      window.setTimeout(() => {
        btn.disabled = false;
        if (btn.dataset.original) btn.textContent = btn.dataset.original;
      }, 6000);
    });
  });
})();
