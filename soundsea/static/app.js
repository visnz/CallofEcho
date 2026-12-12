/* 声海回廊 · 交互层：无依赖、渐进增强 */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  /* ---------- 人设栏：文字列表 / 头像网格 ---------- */

  const railList = $("#rail-list[data-rail-view]");
  if (railList) {
    const buttons = $$("[data-rail-view-button]");
    let savedView = "list";
    try {
      savedView = window.localStorage.getItem("soundsea-card-rail-view") || "list";
    } catch (err) {
      savedView = "list";
    }
    const setView = (view, persist) => {
      const selected = ["grid", "grid-4"].includes(view) ? view : "list";
      railList.dataset.railView = selected;
      buttons.forEach((button) => {
        const active = button.dataset.railViewButton === selected;
        button.classList.toggle("is-active", active);
        button.setAttribute("aria-pressed", String(active));
      });
      if (persist) {
        try { window.localStorage.setItem("soundsea-card-rail-view", selected); } catch (err) { }
      }
    };
    buttons.forEach((button) => {
      button.addEventListener("click", () => setView(button.dataset.railViewButton, true));
    });
    setView(savedView, false);
  }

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
        if (el.matches(".kv-k, .kv-v")) return; // 键值字段单独切，见下面
        el.readOnly = !on;
      });
      $$(".kv-field", sheet).forEach((field) => {
        const view = $(".kv-view", field);
        const edit = $(".kv-edit", field);
        if (view) view.hidden = on;
        if (edit) edit.hidden = !on;
        $$(".kv-k, .kv-v", field).forEach((el) => { el.disabled = !on; });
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

    // 键值行是运行时增删的，原生 form.reset() 恢复不了行数，取消编辑时
    // 连同 input/textarea 原值一并换成页面加载时的快照
    const kvRowsSnapshot = new Map();
    $$("[data-kv-rows]", sheet).forEach((el) => kvRowsSnapshot.set(el, el.innerHTML));

    const cancelEdit = () => {
      const dirty = sheet.soundseaIsDirty && sheet.soundseaIsDirty();
      if (dirty && !window.confirm("放弃未保存的修改？")) return;
      kvRowsSnapshot.forEach((html, el) => { el.innerHTML = html; });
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

    // 键值字段（亲密/一般行为反应）：加一行 / 删一行
    sheet.addEventListener("click", (e) => {
      const addBtn = e.target.closest("[data-kv-add]");
      if (addBtn) {
        e.preventDefault();
        const field = addBtn.dataset.kvAdd;
        const rows = $(`[data-kv-rows="${field}"]`, sheet);
        if (!rows) return;
        const row = document.createElement("div");
        row.className = "kv-row";
        row.innerHTML =
          `<input type="text" name="${field}__k" placeholder="情境" class="kv-k">` +
          `<textarea name="${field}__v" placeholder="反应" rows="1" data-autosize class="kv-v"></textarea>` +
          `<button type="button" class="btn btn-ghost btn-sm kv-remove" data-kv-remove title="删除这一行" aria-label="删除这一行">` +
          `<svg class="icon" aria-hidden="true"><use href="#i-trash"></use></svg></button>`;
        rows.appendChild(row);
        $(".kv-k", row).focus({ preventScroll: true });
        sheet.dispatchEvent(new Event("input", { bubbles: true }));
        return;
      }
      const removeBtn = e.target.closest("[data-kv-remove]");
      if (removeBtn) {
        e.preventDefault();
        const row = removeBtn.closest(".kv-row");
        const rows = row && row.parentElement;
        if (row) row.remove();
        if (rows && !rows.children.length) {
          // 至少留一行空行，不然加不回去
          const empty = document.createElement("div");
          empty.className = "kv-row";
          const field = rows.dataset.kvRows;
          empty.innerHTML =
            `<input type="text" name="${field}__k" placeholder="情境" class="kv-k">` +
            `<textarea name="${field}__v" placeholder="反应" rows="1" data-autosize class="kv-v"></textarea>` +
            `<button type="button" class="btn btn-ghost btn-sm kv-remove" data-kv-remove title="删除这一行" aria-label="删除这一行">` +
            `<svg class="icon" aria-hidden="true"><use href="#i-trash"></use></svg></button>`;
          rows.appendChild(empty);
        }
        sheet.dispatchEvent(new Event("input", { bubbles: true }));
      }
    });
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

  /* ---------- 视觉栏上传弹窗（选择文件 / Ctrl+V 粘贴） ---------- */

  const upDialog = $("#upload-dialog");
  if (upDialog) {
    const slotInput = $("#upload-slot", upDialog);
    const titleEl = $("#upload-title", upDialog);
    const hintEl = $("#upload-hint", upDialog);
    const nameInput = $("#upload-name", upDialog);
    const fileInput = $("#upload-file", upDialog);
    const status = $("#paste-status", upDialog);
    const upForm = $("#upload-form", upDialog);

    const closeDialog = () => {
      if (typeof upDialog.close === "function") upDialog.close();
      else upDialog.removeAttribute("open");
    };

    document.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-upload]");
      if (btn && upDialog.contains(btn) === false) {
        e.preventDefault(); // 上传按钮在 <summary> 里：只开弹窗，不触发展开/收起
        slotInput.value = btn.dataset.slot || "custom";
        titleEl.textContent = "上传" + (btn.dataset.slotLabel || "图片");
        hintEl.textContent = btn.dataset.slotHint || "";
        nameInput.hidden = !btn.dataset.needTitle;
        fileInput.value = "";
        status.textContent = "";
        if (typeof upDialog.showModal === "function") upDialog.showModal();
        else upDialog.setAttribute("open", "");
        upDialog.focus();
      }
      if (e.target.closest("[data-close-upload]")) closeDialog();
    });
    upDialog.addEventListener("click", (e) => {
      if (e.target === upDialog) closeDialog();
    });

    fileInput.addEventListener("change", () => {
      if (fileInput.files.length) status.textContent = "已选择：" + fileInput.files[0].name;
    });

    // 粘贴即上传：从剪贴板取第一张图，塞进 file input 后直接提交
    upDialog.addEventListener("paste", (e) => {
      const items = e.clipboardData && e.clipboardData.items;
      if (!items) return;
      for (const item of items) {
        if (item.type && item.type.startsWith("image/")) {
          const file = item.getAsFile();
          if (!file) continue;
          const dt = new DataTransfer();
          dt.items.add(file);
          fileInput.files = dt.files;
          status.textContent = "已粘贴图片，正在上传…";
          upForm.requestSubmit();
          e.preventDefault();
          break;
        }
      }
    });

    // 拖拽上传：把图片文件拖进粘贴区即提交，与粘贴行为一致
    const pasteZone = $("#paste-zone", upDialog);
    if (pasteZone) {
      const submitFiles = (files) => {
        const file = [...(files || [])].find((f) => f.type && f.type.startsWith("image/"));
        if (!file) {
          status.textContent = "拖入的不是图片文件";
          return;
        }
        const dt = new DataTransfer();
        dt.items.add(file);
        fileInput.files = dt.files;
        status.textContent = "已拖入图片，正在上传…";
        upForm.requestSubmit();
      };
      ["dragenter", "dragover"].forEach((ev) =>
        pasteZone.addEventListener(ev, (e) => {
          e.preventDefault();
          pasteZone.classList.add("dragging");
        }));
      ["dragleave", "drop"].forEach((ev) =>
        pasteZone.addEventListener(ev, (e) => {
          e.preventDefault();
          pasteZone.classList.remove("dragging");
        }));
      pasteZone.addEventListener("drop", (e) => submitFiles(e.dataTransfer && e.dataTransfer.files));
    }
  }

  /* ---------- 导入卡片：从剪贴板读取 JSON（复用文件通道，与选文件等价） ---------- */
  $$("[data-import-paste]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const form = btn.closest("form");
      const input = form && form.querySelector('input[type="file"]');
      if (!form || !input) return;
      let text = "";
      try {
        text = await navigator.clipboard.readText();
      } catch (err) {
        if (window.soundseaToast) window.soundseaToast("读不到剪贴板：浏览器拒绝了权限，请改用选择文件", "error");
        return;
      }
      if (!text || !text.trim()) {
        if (window.soundseaToast) window.soundseaToast("剪贴板是空的，先复制一段 JSON 再点这里", "info");
        return;
      }
      const dt = new DataTransfer();
      dt.items.add(new File([text], "clipboard.json", { type: "application/json" }));
      input.files = dt.files;
      form.requestSubmit();
    });
  });

  /* ---------- 外观库：多入口图片导入与本地灵感篮 ---------- */
  const appearanceLibrary = $("[data-appearance-library]");
  if (appearanceLibrary) {
    const basketKey = "soundsea-appearance-basket";
    const maximum = Number(appearanceLibrary.dataset.basketLimit) || 100;
    const list = $("[data-basket-list]", appearanceLibrary);
    const count = $("[data-basket-count]", appearanceLibrary);
    const inputs = $("[data-basket-inputs]", appearanceLibrary);
    const submit = $("[data-basket-submit]", appearanceLibrary);
    const clear = $("[data-basket-clear]", appearanceLibrary);
    let basket = [];
    try {
      const stored = JSON.parse(window.localStorage.getItem(basketKey) || "[]");
      if (Array.isArray(stored)) {
        basket = stored.filter((item) => item && typeof item.id === "string" &&
          typeof item.title === "string").slice(0, maximum);
      }
    } catch (err) { basket = []; }

    const renderBasket = () => {
      list.replaceChildren();
      basket.forEach((item) => {
        const row = document.createElement("li");
        const title = document.createElement("span");
        title.textContent = item.title;
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "appearance-basket-remove";
        remove.textContent = "×";
        remove.setAttribute("aria-label", "从灵感篮移除 " + item.title);
        remove.addEventListener("click", () => {
          basket = basket.filter((entry) => entry.id !== item.id);
          persistBasket();
        });
        row.append(title, remove);
        list.append(row);
      });
      count.textContent = String(basket.length);
      submit.disabled = basket.length === 0 ||
        !$('select[name="card_id"]', appearanceLibrary).value;
      clear.disabled = basket.length === 0;
      $$("[data-basket-pick]", appearanceLibrary).forEach((button) => {
        const selected = basket.some((item) => item.id === button.dataset.basketPick);
        button.classList.toggle("is-picked", selected);
        button.setAttribute("aria-pressed", String(selected));
        button.title = selected ? "从灵感篮移除" : "加入灵感篮";
        button.innerHTML = selected
          ? '<svg class="icon" aria-hidden="true"><use href="#i-check"></use></svg>'
          : '<svg class="icon" aria-hidden="true"><use href="#i-plus"></use></svg>';
      });
      inputs.replaceChildren();
      basket.forEach((item) => {
        const input = document.createElement("input");
        input.type = "hidden";
        input.name = "asset_id";
        input.value = item.id;
        inputs.append(input);
      });
    };
    const persistBasket = () => {
      try { window.localStorage.setItem(basketKey, JSON.stringify(basket)); } catch (err) { }
      renderBasket();
    };
    $$("[data-basket-pick]", appearanceLibrary).forEach((button) => {
      button.addEventListener("click", () => {
        const id = button.dataset.basketPick;
        if (basket.some((item) => item.id === id)) {
          basket = basket.filter((item) => item.id !== id);
        } else if (basket.length < maximum) {
          basket.push({ id, title: button.dataset.title || "未命名素材" });
        } else if (window.soundseaToast) {
          window.soundseaToast("灵感篮最多暂存 " + maximum + " 项", "info");
        }
        persistBasket();
      });
    });
    $('select[name="card_id"]', appearanceLibrary)?.addEventListener("change", renderBasket);
    clear.addEventListener("click", () => { basket = []; persistBasket(); });
    renderBasket();

    const typeFilter = $("[data-appearance-type-filter]");
    typeFilter?.addEventListener("change", () => {
      const url = new URL(window.location.href);
      if (typeFilter.value) url.searchParams.set("media_type", typeFilter.value);
      else url.searchParams.delete("media_type");
      url.searchParams.delete("page");
      window.location.assign(url);
    });
    $("[data-private-filter]")?.addEventListener("change", (event) => {
      const url = new URL(window.location.href);
      if (event.currentTarget.checked) url.searchParams.set("include_private", "1");
      else url.searchParams.delete("include_private");
      url.searchParams.delete("page");
      window.location.assign(url);
    });

    const setFiles = (input, files, append = true) => {
      if (!input || !files || !files.length) return false;
      const existing = append && input.multiple ? [...input.files] : [];
      const accepted = [...files].filter((file) => file.type.startsWith("image/"));
      const next = input.multiple ? [...existing, ...accepted] : accepted.slice(0, 1);
      if (!next.length) return false;
      const transfer = new DataTransfer();
      next.slice(0, 6).forEach((file) => transfer.items.add(file));
      input.files = transfer.files;
      const form = input.closest("form");
      const label = form?.querySelector('[data-file-name][for="' + input.id + '"]') ||
        input.closest(".field")?.querySelector("[data-file-name]");
      if (label) label.textContent = input.multiple
        ? next.slice(0, 6).map((file) => file.name).join("、")
        : next[0].name;
      return true;
    };
    $$("[data-appearance-drop]").forEach((zone) => {
      const input = zone.dataset.target
        ? document.getElementById(zone.dataset.target)
        : zone.closest("label")?.querySelector('input[type="file"]');
      if (!input) return;
      ["dragenter", "dragover"].forEach((name) => zone.addEventListener(name, (event) => {
        event.preventDefault();
        zone.classList.add("is-dragging");
      }));
      ["dragleave", "drop"].forEach((name) => zone.addEventListener(name, (event) => {
        event.preventDefault();
        zone.classList.remove("is-dragging");
      }));
      zone.addEventListener("drop", (event) => {
        if (!setFiles(input, event.dataTransfer?.files) && window.soundseaToast) {
          window.soundseaToast("请拖入图片文件", "info");
        }
      });
    });
    $$("[data-appearance-file], [data-appearance-sources]").forEach((input) => {
      input.addEventListener("change", () => setFiles(input, input.files, false));
    });
    document.addEventListener("paste", (event) => {
      const files = [...(event.clipboardData?.items || [])]
        .filter((item) => item.type.startsWith("image/"))
        .map((item) => item.getAsFile()).filter(Boolean);
      if (!files.length) return;
      const activeForm = document.activeElement?.closest("form");
      let target = document.activeElement?.matches('input[type="file"]')
        ? document.activeElement
        : activeForm?.querySelector("[data-appearance-sources]");
      if (!target) target = $("#appearance-main-file");
      if (!setFiles(target, files)) return;
      event.preventDefault();
      const status = target.closest("form")?.querySelector("[data-appearance-upload-status]");
      if (status) status.textContent = target.multiple ? "来源参考图已粘贴" : "主图已粘贴";
    });
  }

  $$("[data-appearance-unlink]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm("从这张人设卡移除此素材引用？")) event.preventDefault();
    });
  });
})();
