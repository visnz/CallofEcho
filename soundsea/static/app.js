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

  const cardSort = $("[data-card-sort-control]");
  if (cardSort) {
    const shuffle = $("[data-card-reshuffle]");
    const settingsKey = "soundsea-card-order";
    const pinyin = new Intl.Collator("zh-Hans-u-co-pinyin", { sensitivity: "base", numeric: true });
    const tie = new Intl.Collator("en", { numeric: true });
    const lists = [railList, $(".wall")].filter(Boolean).map(list => {
      const cards = $$("[data-card-sort-id]", list);
      return { list, cards, tail: cards.at(-1)?.nextSibling || null };
    });
    const newSeed = () => Math.floor(Math.random() * 2 ** 32);
    let seed = newSeed();
    try {
      const saved = JSON.parse(localStorage.getItem(settingsKey));
      if (saved && [...cardSort.options].some(option => option.value === saved.mode)) {
        cardSort.value = saved.mode;
        if (Number.isInteger(saved.seed)) seed = saved.seed;
      }
    } catch (err) { }

    // 以卡片 ID 和种子生成顺序，切换分组或详情页时保留相对位置。
    const randomRank = (id) => {
      let hash = seed;
      for (const char of id) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619);
      return (hash ^ (hash >>> 16)) >>> 0;
    };
    const arrange = () => {
      const mode = cardSort.value;
      shuffle.hidden = mode !== "random";
      const byIngest = (a, b) => tie.compare(a.cardSortCreated, b.cardSortCreated)
        || Number(a.cardSortIngest) - Number(b.cardSortIngest);
      const compare = {
        newest: (a, b) => byIngest(b, a),
        oldest: byIngest,
        name: (a, b) => pinyin.compare(a.cardSortName, b.cardSortName),
        entries: (a, b) => Number(b.cardSortEntries) - Number(a.cardSortEntries),
        random: (a, b) => randomRank(a.cardSortId) - randomRank(b.cardSortId),
      }[mode];
      for (const { list, cards, tail } of lists) {
        const ordered = [...cards];
        if (compare) ordered.sort(({ dataset: a }, { dataset: b }) =>
          Number(b.cardSortPriority) - Number(a.cardSortPriority) || compare(a, b));
        const fragment = document.createDocumentFragment();
        ordered.forEach(card => fragment.appendChild(card));
        list.insertBefore(fragment, tail);
      }
    };
    const saveOrder = () => {
      try { localStorage.setItem(settingsKey, JSON.stringify({ mode: cardSort.value, seed })); }
      catch (err) { }
      arrange();
    };
    cardSort.addEventListener("change", saveOrder);
    shuffle.addEventListener("click", () => {
      seed = newSeed();
      saveOrder();
    });
    if (cardSort.value !== "updated") arrange();
  }

  const bulkToggle = $("[data-card-bulk-toggle]");
  if (bulkToggle) {
    const form = $("#card-bulk-form");
    const candidates = $$("[data-card-sort-id]").filter(card => card.dataset.cardSortPriority !== "2");
    const selected = new Set();
    const groupName = form.elements.group_name;
    const actions = $$('button[type="submit"]', form);
    const update = () => {
      for (const card of candidates) {
        if (form.hidden) {
          card.removeAttribute("role");
          card.removeAttribute("aria-checked");
        } else {
          card.setAttribute("role", "checkbox");
          card.setAttribute("aria-checked", String(selected.has(card.dataset.cardSortId)));
        }
      }
      $("[data-bulk-count]", form).textContent = `已选 ${selected.size} 张`;
      actions.forEach(button => {
        button.disabled = !selected.size || (button.value === "group" && !groupName.value.trim());
      });
    };
    bulkToggle.addEventListener("click", () => {
      form.hidden = !form.hidden;
      bulkToggle.textContent = form.hidden ? "多选" : "退出多选";
      bulkToggle.setAttribute("aria-expanded", String(!form.hidden));
      if (form.hidden) selected.clear();
      update();
    });
    for (const card of candidates) {
      card.addEventListener("click", event => {
        if (form.hidden) return;
        event.preventDefault();
        const id = card.dataset.cardSortId;
        if (!selected.delete(id)) selected.add(id);
        update();
      });
      card.addEventListener("keydown", event => {
        if (!form.hidden && event.key === " ") {
          event.preventDefault();
          card.click();
        }
      });
    }
    $("[data-bulk-all]", form).onclick = () => {
      candidates.forEach(card => selected.add(card.dataset.cardSortId));
      update();
    };
    $("[data-bulk-clear]", form).onclick = () => {
      selected.clear();
      update();
    };
    groupName.addEventListener("input", update);
    let submitting = false;
    form.addEventListener("submit", event => {
      const action = event.submitter?.value;
      if (!action || !selected.size || submitting || (action === "group" && !groupName.value.trim())) {
        event.preventDefault();
        return;
      }
      if (action === "trash" && !window.confirm(`将这 ${selected.size} 张人设卡及其派生版本移入回收站？`)) {
        event.preventDefault();
        return;
      }
      for (const id of selected) {
        const input = document.createElement("input");
        input.type = "hidden";
        input.name = "card_ids";
        input.value = id;
        form.appendChild(input);
      }
      submitting = true;
    });
    window.addEventListener("pageshow", event => {
      if (!event.persisted) return;
      submitting = false;
      $$('[name="card_ids"]', form).forEach(input => input.remove());
    });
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
      if (!form.hasAttribute("data-dirty") || !dirty || form.hidden || !form.offsetParent) return;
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
  let previewCard = null;
  if (lightbox) {
    const stage = $("[data-lightbox-stage]", lightbox);
    const img = $("[data-lightbox-img]", lightbox);
    const cap = $("[data-lightbox-caption]", lightbox);
    const details = $("#lightbox-details", lightbox);
    const detailsToggle = $("[data-lightbox-details-toggle]", lightbox);
    let scale = 1, offsetX = 0, offsetY = 0;
    let drag = null;

    const applyTransform = (next, x, y) => {
      scale = next;
      const limitX = Math.max(0, (img.offsetWidth * scale - stage.clientWidth) / 2);
      const limitY = Math.max(0, (img.offsetHeight * scale - stage.clientHeight) / 2);
      offsetX = Math.max(-limitX, Math.min(x, limitX));
      offsetY = Math.max(-limitY, Math.min(y, limitY));
      img.style.transform = `translate(${offsetX}px, ${offsetY}px) scale(${scale})`;
      stage.classList.toggle("is-zoomed", scale > 1);
    };

    const showDetails = (visible) => {
      details.hidden = !visible;
      lightbox.classList.toggle("has-details", visible);
      detailsToggle.setAttribute("aria-expanded", String(visible));
      detailsToggle.textContent = visible ? "收起详情" : "详情";
      if (lightbox.open) applyTransform(scale, offsetX, offsetY);
    };
    detailsToggle.addEventListener("click", () => showDetails(details.hidden));

    stage.addEventListener("wheel", (event) => {
      event.preventDefault();
      if (!img.complete || !img.naturalWidth || !event.deltaY) return;
      const delta = event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? stage.clientHeight : 1);
      const next = Math.max(1, Math.min(8, scale * Math.exp(-delta * 0.0025)));
      if (next === scale) return;
      const rect = stage.getBoundingClientRect();
      const x = event.clientX - rect.left - rect.width / 2;
      const y = event.clientY - rect.top - rect.height / 2;
      const ratio = next / scale;
      applyTransform(next, x - (x - offsetX) * ratio, y - (y - offsetY) * ratio);
    }, { passive: false });

    stage.addEventListener("pointerdown", (event) => {
      if (scale === 1 || event.button !== 0 || drag) return;
      drag = { id: event.pointerId, x: event.clientX - offsetX, y: event.clientY - offsetY };
      stage.setPointerCapture(event.pointerId);
      stage.classList.add("is-panning");
    });
    stage.addEventListener("pointermove", (event) => {
      if (drag?.id !== event.pointerId) return;
      applyTransform(scale, event.clientX - drag.x, event.clientY - drag.y);
    });
    stage.addEventListener("lostpointercapture", () => {
      drag = null;
      stage.classList.remove("is-panning");
    });
    window.addEventListener("resize", () => {
      if (lightbox.open && scale > 1) applyTransform(scale, offsetX, offsetY);
    });

    const openPreview = (trigger, revealDetails = false) => {
      applyTransform(1, 0, 0);
      if (!lightbox.contains(trigger)) {
        previewCard = trigger.closest("[data-appearance-item]");
        const preview = previewCard?.querySelector("[data-appearance-preview]");
        details.replaceChildren();
        if (preview) details.append(preview.content.cloneNode(true));
        details.scrollTop = 0;
        detailsToggle.hidden = !preview;
        const view = trigger.closest("[data-appearance-view]")?.dataset.appearanceView;
        showDetails(Boolean(preview && (revealDetails || view === "compact" || view === "small")));
      }
      img.src = trigger.dataset.zoom;
      img.alt = trigger.dataset.alt || trigger.dataset.caption || "";
      if (cap) cap.textContent = trigger.dataset.caption || "";
      if (lightbox.open) return;
      if (typeof lightbox.showModal === "function") lightbox.showModal();
      else lightbox.setAttribute("open", "");
    };

    document.addEventListener("click", (e) => {
      const trigger = e.target.closest("[data-zoom]");
      if (trigger) openPreview(trigger);
    });

    window.addEventListener("pageshow", () => {
      const url = new URL(location.href);
      const id = url.searchParams.get("preview_asset");
      if (!id) return;
      const scrollTop = Number(url.searchParams.get("preview_scroll"));
      url.searchParams.delete("preview_asset");
      url.searchParams.delete("preview_scroll");
      history.replaceState(history.state, "", url);

      const card = $(`[data-appearance-item="${CSS.escape(id)}"]`);
      const image = card?.querySelector(".appearance-image");
      if (image) {
        image.focus({preventScroll:true});
        openPreview(image, true);
      }
      if (Number.isFinite(scrollTop)) window.scrollTo({top: scrollTop, behavior: "instant"});
    }, {once: true});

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
    const versionToolbar = $(".card-sheet-toolbar");
    if (versionToolbar && $(".card-version-tabs", versionToolbar)) {
      const syncFieldOffset = () => {
        const inset = parseFloat(getComputedStyle(versionToolbar).top) || 0;
        sheet.style.setProperty("--card-field-offset", (inset + versionToolbar.offsetHeight + 12) + "px");
      };
      syncFieldOffset();
      const toolbarObserver = new ResizeObserver(syncFieldOffset);
      toolbarObserver.observe(versionToolbar);
      $$(".card-version-tab[href]", versionToolbar).forEach((link) => {
        link.addEventListener("click", () => {
          const readingLine = versionToolbar.getBoundingClientRect().bottom + 12;
          let nearest;
          let distance = Infinity;
          for (const field of $$("[data-field][id]", sheet)) {
            if (!field.getClientRects().length) continue;
            const bounds = field.getBoundingClientRect();
            if (bounds.bottom <= readingLine || bounds.top >= window.innerHeight) continue;
            const gap = Math.max(0, bounds.top - readingLine);
            if (gap < distance) {
              nearest = field;
              distance = gap;
            }
          }
          link.hash = nearest?.id || "";
        });
      });
      const anchor = location.hash.slice(1);
      const field = anchor.startsWith("f-") && document.getElementById(anchor);
      if (field && sheet.contains(field)) {
        requestAnimationFrame(() => field.scrollIntoView({ block: "start", behavior: "instant" }));
      }
    }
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

  $$("form:not(#card-bulk-form)").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (event.defaultPrevented) return;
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
        nameInput.value = "";
        if (btn.closest("[data-module-images]")) {
          upForm.action = btn.closest("[data-module-images]").dataset.moduleImages + encodeURIComponent(slotInput.value) + "/upload";
          nameInput.required = !nameInput.hidden;
          nameInput.maxLength = 40;
          nameInput.placeholder = "图片词条名称，例如背景图";
          hintEl.textContent = nameInput.hidden ? "" : "先填写名称，再选择或粘贴图片";
        }
        fileInput.value = "";
        status.textContent = "";
        if (typeof upDialog.showModal === "function") upDialog.showModal();
        else upDialog.setAttribute("open", "");
        if (nameInput.required) nameInput.focus(); else upDialog.focus();
      }
      if (e.target.closest("[data-close-upload]")) closeDialog();
    });
    upDialog.addEventListener("click", (e) => {
      if (e.target === upDialog) closeDialog();
    });

    const manager = $("[data-module-images]");
    if (manager) {
      // 只更新图片区，保留正在编辑的模组正文。
      let busy = false;
      const update = async (form) => {
        if (busy) return;
        busy = true;
        const submit = $('button[type="submit"]', form);
        submit.disabled = true;
        try {
          const response = await fetch(form.action, {method: "POST", body: new FormData(form)});
          const query = new URL(response.url).searchParams;
          const page = new DOMParser().parseFromString(await response.text(), "text/html");
          const slots = page.querySelector(".module-image-slots");
          if (!response.ok || !slots || query.get("toast_kind") !== "ok")
            throw new Error(query.get("toast") || "图片更新失败，请检查文件并重试");
          $(".module-image-slots", manager).replaceWith(slots);
          closeDialog();
          toast(query.get("toast"), "ok");
        } catch (err) {
          if (upDialog.open) status.textContent = err.message;
          else toast(err.message, "error");
        } finally {
          busy = false;
          submit.disabled = false;
        }
      };
      [manager, upForm].forEach((el) => el.addEventListener("submit", (e) => {
        e.preventDefault();
        e.stopImmediatePropagation();
        update(e.target);
      }, true));
    }
    fileInput.addEventListener("change", () => {
      if (!fileInput.files.length) return;
      status.textContent = "已选择：" + fileInput.files[0].name;
      if ((manager || fileInput.dataset.transfer) && upForm.checkValidity()) upForm.requestSubmit();
      else if (nameInput.required && !nameInput.value) nameInput.focus();
      delete fileInput.dataset.transfer;
    });
  }

  $$("[data-copy-export]").forEach((btn) => btn.addEventListener("click", async () => {
    try {
      const res = await fetch(btn.dataset.copyExport);
      if (!res.ok || res.redirected || !await copyText(await res.text())) throw new Error();
      toast("已复制到剪贴板", "ok");
    } catch {
      toast("复制失败，请检查剪贴板权限或下载文件", "error");
    }
  }));
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-edit-look]");
    if (!button) return;
    const card = lightbox?.contains(button) ? previewCard : button.closest("[data-appearance-item]");
    card?.querySelector("[data-look-editor]")?.showModal();
  });
  $$("[data-close-look]").forEach((btn) => btn.addEventListener("click", () => btn.closest("dialog").close()));

  // 文件选择、拖放与粘贴都交给原表单验证和提交。文本输入时不截走普通粘贴。
  const editor = $(".prompt-editor");
  if (editor) {
    const attachments = $("input[name=attachments]", editor);
    let pending = [];
    const draw = () => {
      const grid = $("[data-new-attachments]", editor);
      $$("img", grid).forEach(img => URL.revokeObjectURL(img.src));
      grid.replaceChildren();
      const dt = new DataTransfer();
      pending.forEach((file, index) => {
        dt.items.add(file);
        const button = document.createElement("button");
        button.type = "button";
        button.title = "移除待上传附件";
        if (/^image\/(png|jpeg|webp|gif|bmp)$/.test(file.type)) {
          const image = new Image();
          image.src = URL.createObjectURL(file);
          image.alt = file.name;
          button.append(image, "× 移除");
        } else {
          button.classList.add("prompt-file");
          button.textContent = file.name + " ×";
        }
        button.onclick = () => { pending.splice(index, 1); draw(); };
        grid.append(button);
      });
      attachments.files = dt.files;
      $("[data-file-name]", editor).textContent = pending.length ? "＋ 继续添加附件" : "＋ 选择、拖入或粘贴附件";
    };
    attachments?.addEventListener("change", () => {
      pending.push(...attachments.files);
      draw();
    });
    $("[data-copy-prompt]", editor).onclick = async () => {
      const body = editor.elements.body.value;
      if (!body.trim()) return toast("请先填写提示词", "info");
      if (await copyText(body)) toast("已复制提示词正文", "ok");
      else toast("复制失败，请检查剪贴板权限", "error");
    };
    editor.addEventListener("submit", async e => {
      e.preventDefault();
      e.stopImmediatePropagation();
      if (editor.getAttribute("aria-busy") === "true") return;
      editor.setAttribute("aria-busy", "true");
      const button = $('button[type="submit"]', editor);
      button.disabled = true;
      try {
        const res = await fetch(editor.action, {method:"POST", body:new FormData(editor)});
        if (!res.ok) throw new Error((await res.json()).detail);
        if (!res.redirected) throw new Error("未能确认保存结果");
        editor.removeAttribute("data-dirty");
        window.location.assign(res.url);
      } catch (err) {
        toast(err.message || "保存失败，内容已保留", "error");
        editor.removeAttribute("aria-busy");
        button.disabled = false;
      }
    }, true);
  }
  // 元数据只向本站请求预览，图片和私密开关到保存时才一起提交。
  const metadataRequest = async (url, options, connectionMessage) => {
    let res;
    try {
      res = await fetch(url, options);
    } catch {
      throw new Error(connectionMessage);
    }
    const result = await res.json().catch(() => null);
    if (!res.ok) {
      const detail = [result?.detail, result?.error].find(value => typeof value === "string" && value);
      const messages = {401: "请重新登录", 413: "上传内容超过服务器大小限制"};
      throw new Error(detail || messages[res.status] || `服务返回 HTTP ${res.status}`);
    }
    if (!result) throw new Error("服务返回的内容无法读取，请确认站点仍在线");
    return result;
  };

  $$(".look-json").forEach(box => {
    const form = box.closest("form");
    const input = $("textarea", box);
    const file = $("[data-json-file]", box);
    const preview = $(".look-preview", box);
    const error = $(".look-error", form);
    const manual = $(".look-manual", form);
    const refill = box.closest("details.look-refill");
    const id = box.dataset.lookId;
    const collection = box.dataset.metadataCollection;
    const api = "/" + collection;
    let timer, revision = 0;
    const report = (message) => {
      error.hidden = !message;
      error.textContent = message;
    };
    const changed = () => {
      clearTimeout(timer);
      const current = ++revision;
      const text = input.value.trim();
      report("");
      if (manual) {
        manual.hidden = !!text;
        $$("input,select,textarea", manual).forEach(el => el.disabled = !!text);
        if (text && refill) refill.open = true;
      }
      preview.textContent = "";
      if (!text) return;
      timer = setTimeout(async () => {
        try {
          const obj = await metadataRequest(api + "/preview", {method:"POST",
            body:new URLSearchParams({metadata:text, asset_id:id})},
            "连接不到声海回廊。请确认站点在线，JSON 已保留。");
          if (current !== revision) return;
          const details = collection === "poses" ? [obj.description, obj.suggested_use] : [obj.category, obj.media_type, obj.tags];
          preview.textContent = [obj.title, ...details].filter(Boolean).join(" · ");
        } catch (err) {
          if (current === revision) preview.textContent = `预览失败 · ${err.message}`;
        }
      }, 260);
    };
    input.addEventListener("input", changed);
    const fill = text => { input.value = text; changed(); };
    if (refill) refill.addEventListener("toggle", () => {
      $("summary", refill).textContent = !refill.open && input.value.trim() ? "将按 JSON 回填" : "回填 JSON";
    });
    const loadFile = async f => {
      if (!f || !f.name.toLowerCase().endsWith(".json") || f.size > 1024 * 1024)
        return report("请选择 1 MiB 以内的 JSON 文件");
      try { fill(await f.text()); } catch { report("文件读取失败，请重新选择"); }
    };
    file.addEventListener("change", () => {
      if (file.files.length) loadFile(file.files[0]);
      file.value = "";
    });
    $("[data-paste-json]", box).onclick = async () => {
      try {
        const text = await navigator.clipboard.readText();
        if (!text.trim()) return report("请先复制 JSON 文本");
        fill(text);
      } catch { input.focus(); report("请在输入框内按 Ctrl+V 粘贴"); }
    };
    if (id) $("[data-load-json]", box).onclick = async () => {
      try {
        const res = await fetch(api + "/" + id + "/export.json");
        if (!res.ok) throw new Error();
        fill(await res.text());
      } catch { report("读取失败，请刷新重试"); }
    };
    ["dragover", "dragleave", "drop"].forEach(name => box.addEventListener(name, e => {
      e.preventDefault();
      e.stopPropagation();
      box.classList.toggle("is-dragging", name === "dragover");
      if (name !== "drop") return;
      if (e.dataTransfer.files.length) loadFile(e.dataTransfer.files[0]);
      else if (e.dataTransfer.getData("text/plain")) fill(e.dataTransfer.getData("text/plain"));
    }));
    form.addEventListener("paste", e => {
      const f = e.clipboardData.files[0];
      if (!f?.name.toLowerCase().endsWith(".json")) return;
      e.preventDefault();
      if (refill) refill.open = true;
      loadFile(f);
    });
    form.addEventListener("submit", async e => {
      e.preventDefault();
      e.stopImmediatePropagation();
      const save = $('button[type="submit"]', form);
      if (save.disabled) return;
      save.disabled = true;
      report("");
      const scrollTop = window.scrollY;
      try {
        const obj = await metadataRequest(form.action,
          {method:"POST", headers:{Accept:"application/json"}, body:new FormData(form)},
          "保存连接中断，输入已保留。重试前请先在列表里确认是否已保存。");
        const url = new URL(id ? location.href : api, location.origin);
        if (obj.selected) url.searchParams.set("selected", obj.selected);
        if (form.elements.is_private.checked) url.searchParams.set("include_private", "1");
        if (collection === "appearance" && id && lightbox?.open) {
          url.searchParams.set("preview_asset", id);
          url.searchParams.set("preview_scroll", String(scrollTop));
        }
        url.searchParams.set("toast", obj.message);
        url.searchParams.set("toast_kind", "ok");
        location.assign(url);
      } catch (err) {
        report(err.message || "保存失败，已保留输入内容");
        error.scrollIntoView({block:"nearest"});
        save.disabled = false;
      }
    }, true);
  });

  const transfers = new Map();
  $$('input[type="file"]:not([data-json-file])').forEach((input) => {
    const zone = input.labels?.[0] || input;
    const json = input.accept === ".json";
    let status = zone.querySelector("[data-file-name]");
    if (input.id !== "upload-file" && !status) {
      status = document.createElement("small");
      status.className = "file-hint";
      status.textContent = json ? (input.multiple ? "可多选或拖入多个 JSON · Ctrl+V" : "拖入或粘贴 JSON · Ctrl+V") : "可拖入或粘贴文件";
      input.after(status);
    }
    if (json && !input.form.querySelector("[data-import-paste]")) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-ghost btn-sm";
      btn.dataset.importPaste = "";
      btn.textContent = "从剪贴板读取";
      (zone === input ? status : zone).after(btn);
    }
    if (zone !== input && zone !== $("#paste-zone")) {
      zone.tabIndex = 0;
      zone.addEventListener("keydown", (event) => {
        if (event.target === zone && (event.key === "Enter" || event.key === " ")) {
          event.preventDefault();
          input.click();
        }
      });
    }
    transfers.set(zone, input);
    input.addEventListener("change", () => {
      if (input.matches("[data-appearance-file],[data-appearance-sources]")) {
        const label = input.labels[0];
        let thumbs = $(".look-thumbs", label);
        if (!thumbs) {
          thumbs = document.createElement("span");
          thumbs.className = "look-thumbs";
          label.append(thumbs);
        }
        $$("img", thumbs).forEach(img => URL.revokeObjectURL(img.src));
        thumbs.replaceChildren();
        for (const file of [...input.files].slice(0, 6)) {
          const img = new Image();
          img.alt = file.name;
          img.src = URL.createObjectURL(file);
          thumbs.append(img);
        }
      }
      if (status && input.name !== "attachments" && input.files.length) status.textContent = [...input.files].map(f => f.name).join("、");
    });
  });
  const receive = (input, data) => {
    let files = [...data.files];
    if (!files.length && (!input.accept || input.accept === ".json")) {
      const text = data.getData("text/plain");
      if (text.trim()) files = [new File([text], input.accept ? "clipboard.json" : "clipboard.txt",
        {type: input.accept ? "application/json" : "text/plain"})];
    }
    if (!files.length) return false;
    const types = input.accept.toLowerCase().split(",");
    if (input.accept && files.some(f => !types.some(t => t.startsWith(".")
      ? f.name.toLowerCase().endsWith(t) : t.endsWith("/*") ? f.type.startsWith(t.slice(0,-1)) : f.type === t))) {
      const message = "文件类型不匹配，请选择 " + input.accept;
      if (input.id === "upload-file") $("#paste-status").textContent = message;
      else toast(message, "error");
      return true;
    }
    if (input.multiple && input.hasAttribute("data-appearance-sources")) files.unshift(...input.files);
    const dt = new DataTransfer();
    for (const file of (input.multiple ? files : files.slice(0, 1))) dt.items.add(file);
    input.files = dt.files;
    input.dataset.transfer = "1";
    input.dispatchEvent(new Event("change", {bubbles:true}));
    return true;
  };
  const targetFor = (el) => {
    const slot = el.closest(".module-drop");
    if (slot) return slot;
    for (const [zone, input] of transfers) if (zone.contains(el) || input === el) return input;
    return null;
  };
  const transferTo = (target, data) => {
    if (target.matches(".module-drop")) {
      target.click();
      target = $("#upload-file");
    }
    return receive(target, data);
  };
  for (const name of ["dragover","dragleave","drop"]) document.addEventListener(name, (e) => {
    const target = targetFor(e.target);
    if (!target) return;
    e.preventDefault();
    const zone = target.labels?.[0] || target;
    zone.classList.toggle("is-dragging", name === "dragover");
    if (name === "drop") transferTo(target, e.dataTransfer);
  });
  document.addEventListener("paste", (e) => {
    if (e.defaultPrevented) return;
    const data = e.clipboardData;
    if (e.target.closest(".look-json") && !data.files.length) return;
    const defaultMetadata = $(".appearance-upload .look-json, .pose-settings .look-json");
    if (data.files[0]?.name.toLowerCase().endsWith(".json") && defaultMetadata) {
      const target = $("dialog[open] .look-json") || defaultMetadata;
      target.closest("details").open = true;
      const dt = new DataTransfer();
      dt.items.add(data.files[0]);
      const field = $("[data-json-file]", target);
      field.files = dt.files;
      field.dispatchEvent(new Event("change"));
      e.preventDefault();
      return;
    }
    const files = data.files.length;
    if (!files && e.target.closest('textarea,input:not([type="file"]),[contenteditable]')) return;
    let target = targetFor(e.target);
    if ($("#upload-dialog")?.open) target = $("#upload-file");
    if (!target && files) target = e.target.closest(".look-editor")?.querySelector("[data-appearance-sources]");
    if (!target && files) target = $(".prompt-editor input[name=attachments]");
    if (!target && files && $("#appearance-main-file")) {
      $(".appearance-upload").open = true;
      target = $("#appearance-main-file");
    }
    if (!target && files && e.target.closest("form")) {
      const candidates = $$('input[type=file]', e.target.closest("form"));
      if (candidates.length === 1) target = candidates[0];
    }
    if (!target) target = $$('input[accept=".json"]').find(el => el.getClientRects().length);
    if (target && transferTo(target, data)) e.preventDefault();
  });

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
    const grid = $("#appearance-grid", appearanceLibrary);
    const views = $("[data-appearance-views]", appearanceLibrary);
    if (grid && views) {
      const viewKey = "soundsea-appearance-view";
      const buttons = $$("[data-appearance-view-button]", views);
      const setView = (view) => {
        grid.dataset.appearanceView = view;
        buttons.forEach((button) => {
          button.setAttribute("aria-pressed", String(button.dataset.appearanceViewButton === view));
        });
      };
      try {
        const saved = window.localStorage.getItem(viewKey);
        if (buttons.some((button) => button.dataset.appearanceViewButton === saved)) setView(saved);
      } catch (err) { }
      buttons.forEach((button) => button.addEventListener("click", () => {
        const view = button.dataset.appearanceViewButton;
        setView(view);
        try { window.localStorage.setItem(viewKey, view); } catch (err) { }
      }));
      views.hidden = false;
    }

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
        button.setAttribute("aria-label", button.title);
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

    const tagPanel = $("[data-appearance-tag-panel]", appearanceLibrary);
    if (tagPanel) {
      const panelKey = "soundsea-appearance-tags-open";
      try {
        const saved = window.localStorage.getItem(panelKey);
        if (saved !== null) tagPanel.open = saved === "true";
      } catch (err) { }
      tagPanel.addEventListener("toggle", () => {
        try { window.localStorage.setItem(panelKey, String(tagPanel.open)); } catch (err) { }
      });
    }

    const tagForm = $("[data-appearance-tags]", appearanceLibrary);
    const mergeOpen = $("[data-tag-merge-open]", appearanceLibrary);
    const mergeDialog = $("[data-tag-merge-dialog]", appearanceLibrary);
    if (mergeOpen && mergeDialog) {
      const selectedTags = () => $$("[data-mergeable]:checked", tagForm).map((input) => input.value);
      const syncMergeButton = () => { mergeOpen.disabled = selectedTags().length < 2; };
      tagForm.addEventListener("change", syncMergeButton);
      syncMergeButton();
      mergeOpen.addEventListener("click", () => {
        const sources = selectedTags();
        const inputs = sources.map((value) => {
          const input = document.createElement("input");
          input.type = "hidden";
          input.name = "source_tags";
          input.value = value;
          return input;
        });
        const chips = sources.map((value) => {
          const chip = document.createElement("span");
          chip.className = "tag";
          chip.textContent = value;
          return chip;
        });
        $("[data-tag-merge-inputs]", mergeDialog).replaceChildren(...inputs);
        $("[data-tag-merge-sources]", mergeDialog).replaceChildren(...chips);
        mergeDialog.showModal();
        $('input[name="target_tag"]', mergeDialog).focus();
      });
      $("[data-tag-merge-close]", mergeDialog).addEventListener("click", () => mergeDialog.close());
    }

    const applyFilter = (key, value) => {
      const url = new URL(window.location.href);
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
      url.searchParams.delete("page");
      window.location.assign(url);
    };
    $$("[data-appearance-filter]", appearanceLibrary).forEach((select) => {
      select.addEventListener("change", () => applyFilter(select.dataset.appearanceFilter, select.value));
    });
    $("[data-private-filter]", appearanceLibrary)?.addEventListener("change", (event) => {
      applyFilter("include_private", event.currentTarget.checked ? "1" : "");
    });

  }

  $$("[data-appearance-unlink]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm("从这张人设卡移除此素材引用？")) event.preventDefault();
    });
  });
})();
