/**
 * MindMate · Pure C-End Consumer Web Controller
 * Zero External Dependencies
 */
(function () {
  "use strict";

  const state = {
    sessionId: generateSessionId(),
    history: [],
    lastUserMessage: "",
    isSending: false,
    articles: null,
    activeArticle: null,
    durationDismissed: false,
  };

  const ARTICLE_COVERS = {
    wx_01: "assets/cover_wx_01.jpg",
    wx_02: "assets/cover_wx_02.jpg",
    wx_03: "assets/cover_wx_03.jpg",
    wx_05: "assets/cover_wx_05.jpg",
  };

  const ICONS = {
    emblem: `<svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M3.5 14.2C5.8 10.1 8 8.2 10 8.2C12 8.2 14.2 10.1 16.5 14.2" stroke="#C96442" stroke-width="1.6" stroke-linecap="round"/><circle cx="10" cy="5.3" r="1.5" fill="#D97757"/></svg>`,
    check: `<svg class="btn-inline-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3 8.2l3.1 3.1L13 4.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
    copy: `<svg class="btn-inline-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><rect x="5.5" y="5.5" width="7.5" height="8" rx="1.3" stroke="currentColor" stroke-width="1.4"/><path d="M3.5 10.5H3A1.2 1.2 0 011.8 9.3V3.2C1.8 2.5 2.3 2 3 2h6.2c.7 0 1.2.5 1.2 1.2v.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`,
    shield: `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M8 1.8L13 3.7v3.8c0 3.2-2.1 5.6-5 6.7-2.9-1.1-5-3.5-5-6.7V3.7L8 1.8z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>`,
  };

  function generateSessionId() {
    return "mm_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);
  }

  function stripEmojis(str) {
    if (!str) return "";
    return String(str)
      .replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, "")
      .replace(/^\s+/, "");
  }

  function escapeHtml(raw) {
    if (raw === null || raw === undefined) return "";
    return String(raw)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatRichText(text) {
    if (!text) return "";
    const cleaned = stripEmojis(text);
    const escaped = escapeHtml(cleaned);
    const formatted = escaped
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");
    return formatted
      .split(/\n{2,}/)
      .map((para) => `<p class="msg-paragraph">${para.replace(/\n/g, "<br/>")}</p>`)
      .join("");
  }

  let toastTimer = null;
  function showToast(message) {
    const toast = document.getElementById("app-toast");
    if (!toast) return;
    toast.textContent = stripEmojis(message);
    toast.classList.remove("hidden");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toast.classList.add("hidden");
    }, 2600);
  }

  async function copyTextToClipboard(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_) {
        // Fallback below
      }
    }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (_) {
      ok = false;
    }
    document.body.removeChild(ta);
    return ok;
  }

  // =========================================================================
  // Theme (Warm Alabaster Paper <-> Warm Charcoal Night)
  // =========================================================================
  function syncThemeButtonUI(theme) {
    const btn = document.getElementById("btn-theme-toggle");
    const label = document.getElementById("theme-toggle-label");
    if (!btn) return;
    const isDark = theme === "dark";
    btn.querySelector(".icon-moon")?.classList.toggle("hidden", isDark);
    btn.querySelector(".icon-sun")?.classList.toggle("hidden", !isDark);
    if (label) label.textContent = isDark ? "日间" : "夜间";
    btn.setAttribute("aria-label", isDark ? "切换日间纸感模式" : "切换深夜暖墨模式");
  }

  function initTheme() {
    const saved = document.documentElement.getAttribute("data-theme") || "light";
    syncThemeButtonUI(saved);
  }

  function toggleTheme() {
    const current = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
    const next = current === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try {
      localStorage.setItem("mindmate_theme", next);
    } catch (_) {}
    syncThemeButtonUI(next);
  }

  function setDynamicGreeting() {
    const el = document.getElementById("welcome-greeting");
    if (!el) return;
    const hour = new Date().getHours();
    let prefix = "你好";
    if (hour >= 5 && hour < 11) {
      prefix = "早上好";
    } else if (hour >= 11 && hour < 14) {
      prefix = "中午好";
    } else if (hour >= 14 && hour < 18) {
      prefix = "下午好";
    } else {
      prefix = "晚上好";
    }
    el.textContent = `${prefix}，今天有什么想聊的？`;
  }

  function updateSendButtonState() {
    const input = document.getElementById("chat-input");
    const btn = document.getElementById("btn-send-chat");
    if (!input || !btn) return;
    const hasText = input.value.trim().length > 0;
    btn.disabled = state.isSending || !hasText;
  }

  function autoResizeTextarea() {
    const input = document.getElementById("chat-input");
    if (!input) return;
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 160) + "px";
    updateSendButtonState();
  }

  // =========================================================================
  // Tab Navigation
  // =========================================================================
  function switchTab(tabName) {
    const tabButtons = document.querySelectorAll(".tab-btn");
    const panels = {
      chat: document.getElementById("panel-chat"),
      reading: document.getElementById("panel-reading"),
    };

    tabButtons.forEach((btn) => {
      const active = btn.getAttribute("data-tab") === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    Object.entries(panels).forEach(([key, panel]) => {
      if (!panel) return;
      if (key === tabName) {
        panel.classList.add("active");
        panel.removeAttribute("hidden");
      } else {
        panel.classList.remove("active");
        panel.setAttribute("hidden", "hidden");
      }
    });

    if (tabName === "reading" && state.articles === null) {
      loadCuratedArticles();
    }
    window.scrollTo(0, 0);
  }

  // =========================================================================
  // Privacy Popover & Modals
  // =========================================================================
  function getPrivacySettings() {
    const maskPii = document.getElementById("toggle-mask-pii")?.checked ?? true;
    const ephemeral = document.getElementById("toggle-ephemeral")?.checked ?? true;
    return { mask_pii: maskPii, ephemeral: ephemeral };
  }

  function updateComposerPrivacyHint() {
    const { mask_pii, ephemeral } = getPrivacySettings();
    const hint = document.getElementById("composer-privacy-hint");
    if (!hint) return;
    const ephText = ephemeral ? "无痕对话" : "仅当前会话暂存";
    const piiText = mask_pii ? "敏感信息自动隐藏" : "未开启敏感信息自动隐藏";
    hint.textContent = `${ephText} · ${piiText}`;
  }

  function togglePrivacyPopover(forceOpen) {
    const pop = document.getElementById("privacy-popover");
    const btn = document.getElementById("btn-privacy-popover");
    if (!pop || !btn) return;
    const shouldOpen =
      typeof forceOpen === "boolean" ? forceOpen : pop.classList.contains("hidden");
    pop.classList.toggle("hidden", !shouldOpen);
    btn.setAttribute("aria-expanded", shouldOpen ? "true" : "false");
  }

  function openModal(id) {
    const modal = document.getElementById(id);
    if (!modal) return;
    modal.classList.remove("hidden");
    document.body.style.overflow = "hidden";
  }

  function closeModal(id) {
    const modal = document.getElementById(id);
    if (!modal) return;
    modal.classList.add("hidden");
    document.body.style.overflow = "";
  }

  // =========================================================================
  // Scroll Management
  // =========================================================================
  function scrollChatToBottom() {
    const stream = document.getElementById("chat-messages");
    if (stream) {
      stream.scrollTop = stream.scrollHeight;
      updateScrollBottomButton();
    }
  }

  function updateScrollBottomButton() {
    const stream = document.getElementById("chat-messages");
    const btn = document.getElementById("btn-scroll-bottom");
    if (!stream || !btn) return;
    const distanceFromBottom = stream.scrollHeight - stream.scrollTop - stream.clientHeight;
    btn.classList.toggle("hidden", distanceFromBottom < 120);
  }

  // =========================================================================
  // Conversation Rendering & Compact Companion Cards
  // =========================================================================
  function hideWelcomeScreen() {
    const welcome = document.getElementById("welcome-screen");
    if (welcome && !welcome.classList.contains("hidden")) {
      welcome.classList.add("hidden");
    }
  }

  function appendUserBubble(text) {
    hideWelcomeScreen();
    const stream = document.getElementById("chat-messages");
    const row = document.createElement("div");
    row.className = "msg-row msg-user";
    row.innerHTML = `
      <div class="user-bubble-wrap">
        <div class="user-bubble">${formatRichText(text)}</div>
        <div class="pii-slot"></div>
      </div>
    `;
    stream.appendChild(row);
    scrollChatToBottom();
    return row;
  }

  function updateUserBubblePii(userRow, chatResp, originalText) {
    if (!userRow || !chatResp) return;
    const slot = userRow.querySelector(".pii-slot");
    if (!slot) return;
    const redacted =
      Boolean(chatResp.pii_redacted) ||
      (chatResp.masked_input && chatResp.masked_input !== originalText);
    if (!redacted) return;

    const types = Array.isArray(chatResp.pii_types) && chatResp.pii_types.length > 0
      ? `（${chatResp.pii_types.join("、")}）`
      : "";
    slot.innerHTML = `
      <span class="pii-gentle-note">
        ${ICONS.shield}
        <span>已为你自动隐藏敏感信息${escapeHtml(types)}</span>
      </span>
    `;
  }

  function appendTypingBubble() {
    hideWelcomeScreen();
    const stream = document.getElementById("chat-messages");
    const row = document.createElement("div");
    row.className = "msg-row msg-assistant typing-row";
    row.innerHTML = `
      <div class="assistant-emblem" aria-hidden="true">${ICONS.emblem}</div>
      <div class="assistant-body">
        <div class="typing-indicator" aria-label="MindMate 正在思考">
          <span class="typing-dot"></span>
          <span class="typing-dot"></span>
          <span class="typing-dot"></span>
          <span>MindMate 正在思考…</span>
        </div>
      </div>
    `;
    stream.appendChild(row);
    scrollChatToBottom();
    return row;
  }

  function appendErrorBubble(retryText, retryOptions) {
    const stream = document.getElementById("chat-messages");
    const row = document.createElement("div");
    row.className = "msg-row msg-assistant";
    row.innerHTML = `
      <div class="assistant-emblem" aria-hidden="true">${ICONS.emblem}</div>
      <div class="assistant-body">
        <div class="inline-error-card">
          <span>网络似乎稍微开小差了，刚才这条没发成功。</span>
          <button type="button" class="btn-retry-chat">重试发送</button>
        </div>
      </div>
    `;
    row.querySelector(".btn-retry-chat")?.addEventListener("click", async () => {
      row.parentNode?.removeChild(row);
      await sendChatMessage(retryText, { ...retryOptions, skipUserBubble: true });
    });
    stream.appendChild(row);
    scrollChatToBottom();
  }

  function buildCrisisCardHtml(ethics) {
    const resources = Array.isArray(ethics.crisis_resources) && ethics.crisis_resources.length > 0
      ? ethics.crisis_resources
      : [
          { name: "全国统一心理援助热线", phone: "12356", availability: "24 小时公益" },
          { name: "希望 24 热线", phone: "400-161-9995", availability: "24 小时危机干预" },
          { name: "校内与身边支持", phone: "本校心理中心值班室 / 院系辅导员 / 信任的室友或家人", availability: "即时陪伴" },
        ];

    const itemsHtml = resources
      .map((res, idx) => {
        const isCampus = idx >= 2;
        return `
          <div class="hotline-item ${isCampus ? "hotline-campus" : ""}">
            <div class="hotline-label">${escapeHtml(res.name || "援助渠道")}${res.availability ? ` · ${escapeHtml(res.availability)}` : ""}</div>
            <div class="${isCampus ? "hotline-text" : "hotline-number"}">${escapeHtml(res.phone || "")}</div>
          </div>
        `;
      })
      .join("");

    return `
      <div class="inline-crisis-card" role="alert">
        <h3 class="inline-crisis-title">你此刻的痛苦值得被真实、专业的人接住</h3>
        <p class="inline-crisis-desc">MindMate 只是日常陪伴工具，无法处理紧急危机。请不要独自扛着，现在就联系下面可以帮到你的人：</p>
        <div class="crisis-hotline-grid">${itemsHtml}</div>
      </div>
    `;
  }

  function buildBoundaryCardHtml(dep) {
    if (!dep) return "";
    if (dep.user_overridden) {
      return `
        <div class="inline-boundary-card is-resolved">
          <div class="boundary-copy">
            <strong>收到你的澄清：</strong>健康独处是很好的自我充电方式，按自己的节奏来就好。
          </div>
        </div>
      `;
    }
    if (dep.level !== "moderate" && dep.level !== "high") return "";

    return `
      <div class="inline-boundary-card">
        <div class="boundary-copy">
          <strong>温和提醒：</strong>如果刚才只是想一个人静一静充电，而不是排斥现实交流，可以点右侧让我知道。
        </div>
        <button type="button" class="btn-clarify-solitude">我只是想独处充电</button>
      </div>
    `;
  }

  function buildStoryPaneHtml(s) {
    return `
      <div class="story-figure-line">${escapeHtml(s.figure || "")}${s.title ? ` · ${escapeHtml(s.title)}` : ""}</div>
      ${s.verified_quote ? `<blockquote class="story-quote-block">「${escapeHtml(s.verified_quote)}」</blockquote>` : ""}
      ${s.relevance_reason ? `<p class="story-relevance">${escapeHtml(s.relevance_reason)}</p>` : ""}
      ${s.source_citation ? `<div class="story-source-footnote">出处：${escapeHtml(s.source_citation)}</div>` : ""}
    `;
  }

  function buildSocialPaneHtml(sc) {
    const steps = Array.isArray(sc.micro_steps) ? sc.micro_steps : [];
    const stepsHtml = steps
      .map(
        (st, idx) => `
          <label class="micro-step-item">
            <input type="checkbox" class="micro-step-checkbox" data-step-idx="${idx}" />
            <div>
              <span class="step-level-tag">${escapeHtml(st.level || "小步尝试")}</span>
              <span class="step-action-text">${escapeHtml(st.action || "")}</span>
            </div>
          </label>
        `
      )
      .join("");

    return `
      ${
        sc.natural_script
          ? `
        <div class="social-script-box">
          <div class="social-script-head">
            <span class="social-script-label">一句自然的开口参考</span>
            <button type="button" class="btn-copy-script" data-script="${escapeHtml(sc.natural_script)}">
              ${ICONS.copy}
              <span>复制话术</span>
            </button>
          </div>
          <p class="social-script-text">“${escapeHtml(sc.natural_script)}”</p>
        </div>
      `
          : ""
      }
      ${
        steps.length > 0
          ? `
        <details class="micro-steps-details">
          <summary>展开 3 个零压力小步行动（完全自愿，按心情选）</summary>
          <div class="micro-steps-list">${stepsHtml}</div>
          <label class="rest-today-option">
            <input type="checkbox" class="checkbox-rest-today" />
            <span>我今天只想静一静，暂不行动</span>
          </label>
          <div class="rest-affirmation-note hidden">好的，今天先安心照顾好自己，不需要勉强开启任何社交。</div>
        </details>
      `
          : ""
      }
    `;
  }

  function buildCompanionDeckHtml(stories, scripts) {
    const hasStory = Array.isArray(stories) && stories.length > 0;
    const hasSocial = Array.isArray(scripts) && scripts.length > 0;
    if (!hasStory && !hasSocial) return "";

    const story = hasStory ? stories[0] : null;
    const script = hasSocial ? scripts[0] : null;
    const summaryLabel = [
      story ? `故事：${story.figure || "历史共鸣"}` : "",
      script ? `行动参考` : "",
    ]
      .filter(Boolean)
      .join(" · ");

    const metaText = story?.era
      ? escapeHtml(story.era)
      : script?.target_person
      ? `适合：${escapeHtml(script.target_person)}`
      : "";

    const defaultTab = hasStory ? "story" : "social";

    return `
      <div class="companion-slot" data-summary="${escapeHtml(summaryLabel)}">
        <div class="companion-deck">
          <div class="companion-deck-header">
            <div class="companion-tabs" role="tablist">
              ${
                hasStory
                  ? `<button type="button" class="companion-tab-btn ${defaultTab === "story" ? "active" : ""}" data-pane="story">故事共鸣</button>`
                  : ""
              }
              ${
                hasSocial
                  ? `<button type="button" class="companion-tab-btn ${defaultTab === "social" ? "active" : ""}" data-pane="social">行动参考</button>`
                  : ""
              }
            </div>
            ${metaText ? `<span class="companion-meta">${metaText}</span>` : ""}
          </div>
          ${
            hasStory
              ? `<div class="companion-pane ${defaultTab === "story" ? "" : "hidden"}" data-pane-body="story">${buildStoryPaneHtml(story)}</div>`
              : ""
          }
          ${
            hasSocial
              ? `<div class="companion-pane ${defaultTab === "social" ? "" : "hidden"}" data-pane-body="social">${buildSocialPaneHtml(script)}</div>`
              : ""
          }
        </div>
      </div>
    `;
  }

  function collapsePreviousCompanionDecks() {
    const slots = document.querySelectorAll("#chat-messages .companion-slot");
    slots.forEach((slot) => {
      if (slot.closest(".companion-history-collapse")) return;
      const deck = slot.querySelector(".companion-deck");
      if (!deck) return;
      const summaryText = slot.getAttribute("data-summary") || "查看本轮参考故事与行动建议";
      const details = document.createElement("details");
      details.className = "companion-history-collapse";
      const summary = document.createElement("summary");
      summary.textContent = `展开参考：${summaryText}`;
      details.appendChild(summary);
      details.appendChild(deck);
      slot.appendChild(details);
    });
  }

  function bindInlineCardEvents(row, replyText) {
    row.querySelector(".btn-copy-reply")?.addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const ok = await copyTextToClipboard(replyText);
      if (ok) {
        btn.innerHTML = `${ICONS.check}<span>已复制</span>`;
        showToast("已复制这条回复");
        setTimeout(() => {
          btn.innerHTML = `${ICONS.copy}<span>复制</span>`;
        }, 2000);
      }
    });

    row.querySelectorAll(".companion-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetPane = btn.getAttribute("data-pane");
        const deck = btn.closest(".companion-deck");
        if (!deck || !targetPane) return;
        deck.querySelectorAll(".companion-tab-btn").forEach((b) => {
          b.classList.toggle("active", b.getAttribute("data-pane") === targetPane);
        });
        deck.querySelectorAll(".companion-pane").forEach((pane) => {
          pane.classList.toggle("hidden", pane.getAttribute("data-pane-body") !== targetPane);
        });
      });
    });

    row.querySelectorAll(".btn-copy-script").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const raw = btn.getAttribute("data-script") || "";
        const ok = await copyTextToClipboard(raw);
        if (ok) {
          btn.innerHTML = `${ICONS.check}<span>已复制</span>`;
          showToast("已复制到剪贴板，可根据自己的语气微调");
          setTimeout(() => {
            btn.innerHTML = `${ICONS.copy}<span>复制话术</span>`;
          }, 2200);
        }
      });
    });

    row.querySelectorAll(".btn-clarify-solitude").forEach((btn) => {
      btn.addEventListener("click", () => {
        handleClarifySolitude();
      });
    });

    const deck = row.querySelector(".companion-deck");
    if (deck) {
      const restCb = deck.querySelector(".checkbox-rest-today");
      const restNote = deck.querySelector(".rest-affirmation-note");
      const stepCbs = deck.querySelectorAll(".micro-step-checkbox");

      stepCbs.forEach((cb) => {
        cb.addEventListener("change", () => {
          cb.closest(".micro-step-item")?.classList.toggle("checked", cb.checked);
          if (cb.checked && restCb && restCb.checked) {
            restCb.checked = false;
            restNote?.classList.add("hidden");
          }
        });
      });

      if (restCb) {
        restCb.addEventListener("change", () => {
          if (restCb.checked) {
            stepCbs.forEach((cb) => {
              cb.checked = false;
              cb.closest(".micro-step-item")?.classList.remove("checked");
            });
            restNote?.classList.remove("hidden");
          } else {
            restNote?.classList.add("hidden");
          }
        });
      }
    }
  }

  function appendAssistantBubble(data) {
    collapsePreviousCompanionDecks();

    const stream = document.getElementById("chat-messages");
    const ethics = data.ethics_panel || {};
    const dep = ethics.dependency_risk || {};
    const autoGuard = ethics.autonomy_guard || {};
    const isCrisis = Boolean(ethics.crisis_detected);
    const replyText = String(data.reply || "");

    let cardsHtml = "";
    if (isCrisis) {
      cardsHtml = buildCrisisCardHtml(ethics);
    } else {
      const boundaryHtml = buildBoundaryCardHtml(dep);
      const deckHtml = buildCompanionDeckHtml(data.story_cards || [], data.social_cards || []);
      cardsHtml = `${boundaryHtml}${deckHtml}`;
    }

    const row = document.createElement("div");
    row.className = "msg-row msg-assistant";
    row.innerHTML = `
      <div class="assistant-emblem" aria-hidden="true">${ICONS.emblem}</div>
      <div class="assistant-body">
        <div class="assistant-prose">${formatRichText(replyText)}</div>
        <div class="assistant-actions">
          <button type="button" class="btn-copy-reply" aria-label="复制回复内容">
            ${ICONS.copy}
            <span>复制</span>
          </button>
        </div>
        ${cardsHtml}
      </div>
    `;
    stream.appendChild(row);
    bindInlineCardEvents(row, replyText);
    scrollChatToBottom();

    const durBanner = document.getElementById("duration-reminder-banner");
    const durText = document.getElementById("duration-reminder-text");
    if (durBanner && durText && autoGuard.gentle_duration_reminder && !state.durationDismissed) {
      durText.textContent = stripEmojis(autoGuard.gentle_duration_reminder).replace(
        /^自主性与时长温和提醒[：:]\s*/,
        ""
      );
      durBanner.classList.remove("hidden");
    }
  }

  async function sendChatMessage(messageText, options = {}) {
    const trimmed = (messageText || "").trim();
    if (!trimmed || state.isSending) return null;

    state.isSending = true;
    updateSendButtonState();

    const isOverride = Boolean(options.userCorrection?.override_dependency_flag);
    let userRow = null;
    if (!isOverride && !options.skipUserBubble) {
      state.lastUserMessage = trimmed;
      userRow = appendUserBubble(trimmed);
    }

    const typingRow = appendTypingBubble();

    try {
      const payload = {
        session_id: state.sessionId,
        message: trimmed,
        history: state.history,
        privacy_settings: getPrivacySettings(),
      };
      if (options.userCorrection) {
        payload.user_correction = options.userCorrection;
      }

      const resp = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      const data = await resp.json();

      typingRow?.parentNode?.removeChild(typingRow);

      if (!isOverride) {
        updateUserBubblePii(userRow, data, trimmed);
        const storedUserContent = data.masked_input || trimmed;
        state.history.push({ role: "user", content: storedUserContent });
        state.history.push({ role: "assistant", content: data.reply || "" });
      } else {
        showToast("收到，已切换为轻松的独处陪伴模式");
      }

      appendAssistantBubble(data);
      return data;
    } catch (_) {
      typingRow?.parentNode?.removeChild(typingRow);
      appendErrorBubble(trimmed, options);
      return null;
    } finally {
      state.isSending = false;
      updateSendButtonState();
    }
  }

  async function handleClarifySolitude() {
    if (state.isSending) return;
    const msg =
      state.lastUserMessage || "这周末社团聚餐我真不想去，我就想自己在图书馆静一静充电";
    await sendChatMessage(msg, {
      userCorrection: {
        override_dependency_flag: true,
        reason: "只是正常的独处休息充电，并非社交退缩",
      },
    });
  }

  async function handleClearSession() {
    try {
      await fetch("/api/session/clear", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: state.sessionId }),
      });
    } catch (_) {
      // Ignore network errors when clearing local UI state
    }

    state.sessionId = generateSessionId();
    state.history = [];
    state.lastUserMessage = "";
    state.durationDismissed = false;

    document.getElementById("duration-reminder-banner")?.classList.add("hidden");

    const stream = document.getElementById("chat-messages");
    const welcome = document.getElementById("welcome-screen");
    if (stream && welcome) {
      Array.from(stream.children).forEach((child) => {
        if (child !== welcome) {
          stream.removeChild(child);
        }
      });
      welcome.classList.remove("hidden");
      setDynamicGreeting();
      updateScrollBottomButton();
    }

    switchTab("chat");
    showToast("已清空记录，开启新对话");
  }

  // =========================================================================
  // Curated Reading Column (Covers + Read Time + Chat Linkage)
  // =========================================================================
  function estimateReadingMinutes(art) {
    const len = ((art.summary || "") + (art.content_preview || "")).length;
    return Math.max(1, Math.round(len / 360));
  }

  async function loadCuratedArticles() {
    const grid = document.getElementById("reading-articles-grid");
    if (!grid) return;

    try {
      const resp = await fetch("/api/wechat/articles", { cache: "no-store" });
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      const data = await resp.json();
      const rawList = Array.isArray(data.articles) ? data.articles : [];
      state.articles = rawList.filter((a) => a.review_status === "approved");
      renderCuratedArticles();
    } catch (_) {
      grid.innerHTML = `<p style="color:var(--ink-muted);font-size:0.9rem;">暂无可阅读的精选内容，请确认后端服务已启动。</p>`;
    }
  }

  function renderCuratedArticles() {
    const grid = document.getElementById("reading-articles-grid");
    if (!grid) return;
    const list = state.articles || [];

    if (list.length === 0) {
      grid.innerHTML = `<p style="color:var(--ink-muted);font-size:0.9rem;">本周精选正在整理中。</p>`;
      return;
    }

    grid.innerHTML = list
      .map((art, idx) => {
        const coverSrc = ARTICLE_COVERS[art.id];
        const readMins = estimateReadingMinutes(art);
        const coverHtml = coverSrc
          ? `<div class="journal-cover"><img src="${escapeHtml(coverSrc)}" alt="${escapeHtml(art.title || "")}" class="journal-cover-img" loading="lazy" /></div>`
          : `<div class="journal-cover">
               <div class="journal-cover-editorial">
                 <span class="journal-cover-issue">${escapeHtml(art.issue_no || "WEEKLY")} · ${escapeHtml(art.category || "慢读")}</span>
                 <div class="journal-cover-quote">${escapeHtml((art.title || "").split("：")[0])}</div>
               </div>
             </div>`;

        return `
          <button type="button" class="journal-card" data-article-idx="${idx}">
            ${coverHtml}
            <div class="journal-card-inner">
              <div>
                <div class="journal-card-meta">
                  <span class="journal-issue-tag">${escapeHtml(art.issue_no || "精选")} · ${escapeHtml(art.category || "慢读专栏")}</span>
                  <span class="mono-num">${escapeHtml(art.publish_date || "")}</span>
                </div>
                <h2 class="journal-card-title">${escapeHtml(art.title || "")}</h2>
                <p class="journal-card-summary">${escapeHtml(art.summary || "")}</p>
              </div>
              <div class="journal-card-footer">
                <span class="journal-read-time">约 ${readMins} 分钟阅读</span>
                <span>阅读全文 →</span>
              </div>
            </div>
          </button>
        `;
      })
      .join("");

    grid.querySelectorAll(".journal-card").forEach((card) => {
      card.addEventListener("click", () => {
        const idx = Number(card.getAttribute("data-article-idx"));
        const art = list[idx];
        if (art) openArticleModal(art);
      });
    });
  }

  function openArticleModal(art) {
    state.activeArticle = art;
    const coverWrap = document.getElementById("modal-article-cover-wrap");
    const coverImg = document.getElementById("modal-article-cover");
    const metaEl = document.getElementById("modal-article-meta");
    const titleEl = document.getElementById("modal-article-title");
    const summaryEl = document.getElementById("modal-article-summary");
    const bodyEl = document.getElementById("modal-article-body");
    const sourcesWrap = document.getElementById("modal-article-sources-wrap");
    const sourcesList = document.getElementById("modal-article-sources");

    const coverSrc = ARTICLE_COVERS[art.id];
    if (coverWrap && coverImg) {
      if (coverSrc) {
        coverImg.src = coverSrc;
        coverImg.alt = art.title || "";
        coverWrap.classList.remove("hidden");
      } else {
        coverWrap.classList.add("hidden");
      }
    }

    if (metaEl) {
      metaEl.textContent = [art.issue_no, art.category, art.publish_date, `约 ${estimateReadingMinutes(art)} 分钟阅读`]
        .filter(Boolean)
        .join(" · ");
    }
    if (titleEl) titleEl.textContent = art.title || "";
    if (summaryEl) summaryEl.textContent = art.summary || "";
    if (bodyEl) bodyEl.innerHTML = formatRichText(art.content_preview || "");

    const sources = Array.isArray(art.sources_checked) ? art.sources_checked : [];
    if (sourcesWrap && sourcesList) {
      if (sources.length > 0) {
        sourcesWrap.classList.remove("hidden");
        sourcesList.innerHTML = sources.map((s) => `<li>${escapeHtml(s)}</li>`).join("");
      } else {
        sourcesWrap.classList.add("hidden");
      }
    }

    openModal("article-modal");
  }

  function discussActiveArticle() {
    const art = state.activeArticle;
    if (!art) return;
    closeModal("article-modal");
    switchTab("chat");
    const prompt = `我刚读完《${art.title}》，对这个话题很有共鸣，最近在现实里也遇到类似的困扰，想和你聊聊。`;
    sendChatMessage(prompt);
  }

  // =========================================================================
  // Event Binding & Initialization
  // =========================================================================
  function bindEvents() {
    document.getElementById("btn-theme-toggle")?.addEventListener("click", toggleTheme);

    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tab = btn.getAttribute("data-tab");
        if (tab) switchTab(tab);
      });
    });

    document.querySelectorAll(".starter-card").forEach((card) => {
      card.addEventListener("click", () => {
        const prompt = card.getAttribute("data-prompt");
        if (prompt && !state.isSending) {
          sendChatMessage(prompt);
        }
      });
    });

    const stream = document.getElementById("chat-messages");
    stream?.addEventListener("scroll", updateScrollBottomButton);
    document.getElementById("btn-scroll-bottom")?.addEventListener("click", scrollChatToBottom);

    const form = document.getElementById("chat-form");
    const input = document.getElementById("chat-input");
    if (form && input) {
      input.addEventListener("input", autoResizeTextarea);

      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const val = input.value.trim();
        if (!val || state.isSending) return;
        input.value = "";
        autoResizeTextarea();
        await sendChatMessage(val);
      });

      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
          e.preventDefault();
          form.requestSubmit();
        }
      });
    }

    document.getElementById("btn-clear-session")?.addEventListener("click", handleClearSession);
    document.getElementById("btn-discuss-article")?.addEventListener("click", discussActiveArticle);

    document.getElementById("btn-dismiss-duration")?.addEventListener("click", () => {
      state.durationDismissed = true;
      document.getElementById("duration-reminder-banner")?.classList.add("hidden");
    });

    const privacyBtn = document.getElementById("btn-privacy-popover");
    const privacyPop = document.getElementById("privacy-popover");
    privacyBtn?.addEventListener("click", (e) => {
      e.stopPropagation();
      togglePrivacyPopover();
    });
    privacyPop?.addEventListener("click", (e) => e.stopPropagation());
    document.addEventListener("click", () => togglePrivacyPopover(false));

    document.getElementById("toggle-mask-pii")?.addEventListener("change", updateComposerPrivacyHint);
    document.getElementById("toggle-ephemeral")?.addEventListener("change", updateComposerPrivacyHint);

    document.getElementById("btn-about-modal")?.addEventListener("click", () => {
      togglePrivacyPopover(false);
      openModal("about-modal");
    });
    document.getElementById("btn-close-about-modal")?.addEventListener("click", () => closeModal("about-modal"));
    document.getElementById("btn-close-article-modal")?.addEventListener("click", () => closeModal("article-modal"));

    ["about-modal", "article-modal"].forEach((id) => {
      const backdrop = document.getElementById(id);
      backdrop?.addEventListener("click", (e) => {
        if (e.target === backdrop) closeModal(id);
      });
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        togglePrivacyPopover(false);
        closeModal("about-modal");
        closeModal("article-modal");
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initTheme();
    setDynamicGreeting();
    updateComposerPrivacyHint();
    updateSendButtonState();
    bindEvents();
  });
})();
