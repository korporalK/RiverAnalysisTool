/* ==========================================================================
   RiverAnalysisTool Documentation — Interactive Calcite UI Behavior
   - Instant client-side search across all pages & 119 parameters
   - Light / Dark theme persistence + Mermaid diagram theme sync
   - Reading-progress river bar
   - Collapsible ArcGIS Pro toolset sidebar + mobile drawer + mobile search
   - Interactive pathway & tabbed interface switchers
   - Parameter dialog/python toggle, live filter & #param-* hash auto-expand
   - Click-to-zoom figure lightbox & one-click copy buttons
   ========================================================================== */

(function () {
  "use strict";

  const root = document.documentElement;
  const siteRoot = document.body.getAttribute("data-site-root") || "./";

  /* 1. Mermaid Render Helper + Light / Dark Mode Toggle */
  function renderMermaidDiagrams(theme) {
    if (!window.mermaid) return;
    const nodes = document.querySelectorAll(".mermaid[data-mermaid-src]");
    if (nodes.length === 0) return;

    const isDark = theme === "dark";
    window.mermaid.initialize({
      startOnLoad: false,
      theme: "base",
      securityLevel: "loose",
      flowchart: {
        htmlLabels: true,
        curve: "basis",
        padding: 18,
        nodeSpacing: 34,
        rankSpacing: 46,
        useMaxWidth: true,
      },
      themeVariables: isDark
        ? {
            background: "#1b242e",
            primaryColor: "#102a3d",
            primaryTextColor: "#f1f5f9",
            primaryBorderColor: "#38bdf8",
            lineColor: "#2dd4bf",
            secondaryColor: "#0f2f2e",
            secondaryBorderColor: "#2dd4bf",
            tertiaryColor: "#1b242e",
            clusterBkg: "#151c24",
            clusterBorder: "#334354",
            edgeLabelBackground: "#151c24",
            fontFamily: "Avenir Next, Segoe UI, -apple-system, sans-serif",
            fontSize: "14px",
          }
        : {
            background: "#f4f7f9",
            primaryColor: "#e4f4f9",
            primaryTextColor: "#0f172a",
            primaryBorderColor: "#006d9c",
            lineColor: "#0f766e",
            secondaryColor: "#e6f7f5",
            secondaryBorderColor: "#0f766e",
            tertiaryColor: "#ffffff",
            clusterBkg: "#ffffff",
            clusterBorder: "#cbd5e1",
            edgeLabelBackground: "#ffffff",
            fontFamily: "Avenir Next, Segoe UI, -apple-system, sans-serif",
            fontSize: "14px",
          },
    });

    nodes.forEach(function (node) {
      node.removeAttribute("data-processed");
      const baseSrc = node.getAttribute("data-mermaid-src") || "";
      const classStyles = isDark
        ? "\nclassDef input fill:#0c2d42,stroke:#38bdf8,color:#f1f5f9,stroke-width:1.6px;" +
          "\nclassDef part1 fill:#0f2f2e,stroke:#2dd4bf,color:#f1f5f9,stroke-width:1.6px;" +
          "\nclassDef part2 fill:#102a3d,stroke:#56ccf2,color:#f1f5f9,stroke-width:1.6px;" +
          "\nclassDef part3 fill:#2e240c,stroke:#fbbf24,color:#fef3c7,stroke-width:1.6px;" +
          "\nclassDef output fill:#1e293b,stroke:#94a3b8,color:#f1f5f9,stroke-width:1.6px;" +
          "\nclassDef warn fill:#35141c,stroke:#fb7185,color:#ffe4e6,stroke-width:1.8px;" +
          "\nclassDef decision fill:#1b242e,stroke:#38bdf8,color:#f1f5f9,stroke-width:1.6px;"
        : "\nclassDef input fill:#eef6fc,stroke:#0284c7,color:#0f172a,stroke-width:1.6px;" +
          "\nclassDef part1 fill:#e6f7f5,stroke:#0f766e,color:#0f172a,stroke-width:1.6px;" +
          "\nclassDef part2 fill:#e4f4f9,stroke:#006d9c,color:#0f172a,stroke-width:1.6px;" +
          "\nclassDef part3 fill:#fef7e8,stroke:#b45309,color:#0f172a,stroke-width:1.6px;" +
          "\nclassDef output fill:#f8fafc,stroke:#475569,color:#0f172a,stroke-width:1.6px;" +
          "\nclassDef warn fill:#fef1f4,stroke:#be123c,color:#881337,stroke-width:1.8px;" +
          "\nclassDef decision fill:#ffffff,stroke:#006d9c,color:#0f172a,stroke-width:1.6px;";
      node.textContent = baseSrc + classStyles;
    });

    if (typeof window.mermaid.run === "function") {
      window.mermaid.run({ nodes: nodes }).catch(function () {});
    }
  }

  const THEME_KEY = "river-analysis-docs-theme";
  const themeBtn = document.getElementById("theme-toggle-btn");

  function applyTheme(theme) {
    root.setAttribute("data-theme", theme);
    if (themeBtn) {
      const labelEl = themeBtn.querySelector(".theme-label");
      const labelText = theme === "dark" ? "Light Mode" : "Dark Mode";
      if (labelEl) {
        labelEl.textContent = labelText;
      } else {
        themeBtn.textContent = labelText;
      }
      themeBtn.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    }
    renderMermaidDiagrams(theme);
  }

  const savedTheme = localStorage.getItem(THEME_KEY);
  const prefersDark =
    window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  const initialTheme = savedTheme || (prefersDark ? "dark" : "light");
  applyTheme(initialTheme);

  window.addEventListener("load", function () {
    renderMermaidDiagrams(root.getAttribute("data-theme") || initialTheme);
  });

  if (themeBtn) {
    themeBtn.addEventListener("click", function () {
      const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      localStorage.setItem(THEME_KEY, next);
      applyTheme(next);
    });
  }

  /* 2. Reading Progress River Bar */
  const progressBar = document.getElementById("scroll-progress-bar");
  if (progressBar) {
    let ticking = false;
    function updateProgress() {
      const docEl = document.documentElement;
      const maxScroll = docEl.scrollHeight - window.innerHeight;
      const pct = maxScroll > 0 ? Math.min(100, Math.max(0, (window.scrollY / maxScroll) * 100)) : 0;
      progressBar.style.width = pct.toFixed(1) + "%";
      ticking = false;
    }
    window.addEventListener(
      "scroll",
      function () {
        if (!ticking) {
          window.requestAnimationFrame(updateProgress);
          ticking = true;
        }
      },
      { passive: true }
    );
    updateProgress();
  }

  /* 3. Mobile Sidebar Drawer, Backdrop & Mobile Search Toggle */
  const menuBtn = document.getElementById("mobile-menu-btn");
  const sidebar = document.getElementById("docs-sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");

  function closeDrawer() {
    if (sidebar) sidebar.classList.remove("open");
    if (backdrop) backdrop.classList.remove("open");
    if (menuBtn) menuBtn.setAttribute("aria-expanded", "false");
  }

  if (menuBtn && sidebar) {
    menuBtn.addEventListener("click", function () {
      const isOpen = sidebar.classList.toggle("open");
      if (backdrop) backdrop.classList.toggle("open", isOpen);
      menuBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    });
    if (backdrop) {
      backdrop.addEventListener("click", closeDrawer);
    }
    sidebar.querySelectorAll("a.nav-link").forEach(function (link) {
      link.addEventListener("click", function () {
        if (window.innerWidth <= 860) closeDrawer();
      });
    });
  }

  const header = document.querySelector(".calcite-header");
  const mobileSearchBtn = document.getElementById("mobile-search-btn");
  const searchInput = document.getElementById("site-search-input");
  const searchResults = document.getElementById("site-search-results");
  const srLiveRegion = document.getElementById("sr-live-region");

  function announce(msg) {
    if (srLiveRegion) {
      srLiveRegion.textContent = msg;
    }
  }

  if (mobileSearchBtn && header && searchInput) {
    mobileSearchBtn.addEventListener("click", function () {
      header.classList.add("header-search-open");
      searchInput.focus();
    });
  }

  document.querySelectorAll(".nav-group-toggle").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const group = btn.closest(".nav-group");
      if (group) {
        group.classList.toggle("collapsed");
        btn.setAttribute("aria-expanded", !group.classList.contains("collapsed"));
      }
    });
  });

  /* 4. Right-hand Sticky "On this page" TOC Scroll-Spy */
  const tocLinks = Array.from(document.querySelectorAll(".docs-toc .toc-link"));
  if (tocLinks.length > 0 && "IntersectionObserver" in window) {
    const headingMap = new Map();
    tocLinks.forEach(function (link) {
      const id = (link.getAttribute("href") || "").replace(/^#/, "");
      const el = document.getElementById(id);
      if (el) headingMap.set(el, link);
    });

    const observer = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            tocLinks.forEach(function (l) {
              l.classList.remove("active");
            });
            const activeLink = headingMap.get(entry.target);
            if (activeLink) activeLink.classList.add("active");
          }
        });
      },
      { rootMargin: "-70px 0px -70% 0px", threshold: 0.01 }
    );

    headingMap.forEach(function (_link, el) {
      observer.observe(el);
    });
  }

  /* 5. Interactive Pathway Selector & Tabbed Code/Interface Blocks (+ Keyboard Arrows) */
  function attachTabKeyboardNav(tabBtns) {
    const arr = Array.from(tabBtns);
    arr.forEach(function (btn, idx) {
      btn.addEventListener("keydown", function (e) {
        let nextIdx = -1;
        if (e.key === "ArrowRight") nextIdx = (idx + 1) % arr.length;
        else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + arr.length) % arr.length;
        else if (e.key === "Home") nextIdx = 0;
        else if (e.key === "End") nextIdx = arr.length - 1;
        if (nextIdx >= 0) {
          e.preventDefault();
          arr[nextIdx].focus();
          arr[nextIdx].click();
        }
      });
    });
  }

  document.querySelectorAll(".pathway-box").forEach(function (box) {
    const btns = box.querySelectorAll(".pathway-btn[data-pathway]");
    const panels = box.querySelectorAll(".pathway-panel[data-pathway]");
    attachTabKeyboardNav(btns);
    btns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        const target = btn.getAttribute("data-pathway");
        btns.forEach(function (b) {
          b.classList.toggle("active", b === btn);
          b.setAttribute("aria-selected", b === btn ? "true" : "false");
        });
        panels.forEach(function (p) {
          p.classList.toggle("active", p.getAttribute("data-pathway") === target);
        });
      });
    });
  });

  document.querySelectorAll(".code-tabs-box").forEach(function (box) {
    const btns = box.querySelectorAll(".code-tab-btn[data-tab-target]");
    const panels = box.querySelectorAll(".code-tab-panel[data-tab-id]");
    attachTabKeyboardNav(btns);
    btns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        const target = btn.getAttribute("data-tab-target");
        btns.forEach(function (b) {
          b.classList.toggle("active", b === btn);
          b.setAttribute("aria-selected", b === btn ? "true" : "false");
        });
        panels.forEach(function (p) {
          p.classList.toggle("active", p.getAttribute("data-tab-id") === target);
        });
      });
    });
  });

  /* 6. ArcGIS Pro Dialog / Python Parameter Tabs + Live Filter + Hash Auto-Expand */
  const paramSection = document.getElementById("parameters-section");
  if (paramSection) {
    const tabBtns = paramSection.querySelectorAll(".tab-btn[data-param-view]");
    tabBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        const view = btn.getAttribute("data-param-view");
        tabBtns.forEach(function (b) {
          b.classList.toggle("active", b === btn);
        });
        paramSection.classList.toggle("view-dialog", view === "dialog");
        paramSection.classList.toggle("view-python", view === "python");
      });
    });

    const filterInput = document.getElementById("param-filter-input");
    const filterCount = document.getElementById("param-filter-count");
    const paramGroups = Array.from(paramSection.querySelectorAll("details.param-group"));
    const allRows = Array.from(paramSection.querySelectorAll("tr.param-row"));

    if (filterInput) {
      filterInput.addEventListener("input", function () {
        const q = filterInput.value.trim().toLowerCase();
        let shown = 0;

        paramGroups.forEach(function (grp) {
          let grpShown = 0;
          grp.querySelectorAll("tr.param-row").forEach(function (row) {
            const text = (row.getAttribute("data-search") || row.textContent || "").toLowerCase();
            const match = !q || text.includes(q);
            row.style.display = match ? "" : "none";
            if (match) {
              grpShown += 1;
              shown += 1;
            }
          });
          if (q) {
            grp.style.display = grpShown > 0 ? "" : "none";
            if (grpShown > 0) grp.open = true;
          } else {
            grp.style.display = "";
            grp.open = grp.getAttribute("data-default-open") === "true";
          }
        });

        if (filterCount) {
          filterCount.textContent = q ? shown + " of " + allRows.length + " shown" : "";
        }
      });
    }

    function revealParamHash() {
      const hash = window.location.hash;
      if (!hash || !hash.startsWith("#param-")) return;
      const targetRow = document.getElementById(hash.slice(1));
      if (!targetRow) return;
      const parentGroup = targetRow.closest("details.param-group");
      if (parentGroup) parentGroup.open = true;
      allRows.forEach(function (r) {
        r.classList.remove("param-highlight");
      });
      targetRow.classList.add("param-highlight");
      setTimeout(function () {
        targetRow.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 60);
    }

    revealParamHash();
    window.addEventListener("hashchange", revealParamHash);
  }

  /* 7. Pinned Copy Buttons in Non-Scrolling Code Block Headers */
  const COPY_ICON =
    '<svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">' +
    '<path d="M4 2h8a1 1 0 0 1 1 1v9h-1V3H4V2zm-2 3a1 1 0 0 1 1-1h7a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V5zm1 0v9h7V5H3z"/>' +
    "</svg>";
  const CHECK_ICON =
    '<svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">' +
    '<path d="M6.2 12.6L2.3 8.7l.9-.9 3 3 6.6-6.6.9.9-7.5 7.5z"/>' +
    "</svg>";

  function setCopyButtonState(btn, copied, defaultLabel) {
    btn.classList.toggle("copied", copied);
    btn.innerHTML = (copied ? CHECK_ICON : COPY_ICON) + "<span>" + (copied ? "Copied" : defaultLabel) + "</span>";
  }

  function attachCopyHandler(btn, getTextFn, defaultLabel) {
    setCopyButtonState(btn, false, defaultLabel);
    btn.addEventListener("click", function () {
      const text = getTextFn();
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () {
          setCopyButtonState(btn, true, defaultLabel);
          announce("Copied to clipboard");
          setTimeout(function () {
            setCopyButtonState(btn, false, defaultLabel);
          }, 1600);
        });
      }
    });
  }

  function inferCodeLabel(pre) {
    const explicit = pre.getAttribute("data-lang");
    if (explicit) return explicit;
    if (pre.classList.contains("wrap-pre")) return "Prompt";
    const code = pre.querySelector("code");
    const cls = (code && code.className) || "";
    const match = cls.match(/language-([a-z0-9_-]+)/i);
    if (match) {
      const raw = match[1].toLowerCase();
      const map = {
        bash: "Bash",
        sh: "Shell",
        powershell: "PowerShell",
        pwsh: "PowerShell",
        python: "Python",
        py: "Python",
        bibtex: "BibTeX",
        yaml: "YAML",
        json: "JSON",
        text: "Prompt",
      };
      return map[raw] || raw.toUpperCase();
    }
    const txt = (code ? code.textContent : pre.textContent) || "";
    if (/^\s*(from |import |pipe\s*=|res\s*=|fc\s*=|arcpy\.)/m.test(txt)) return "Python";
    if (/^\s*(New-Item|Copy-Item|pwsh)/m.test(txt)) return "PowerShell";
    if (/^\s*@software\{/m.test(txt)) return "BibTeX";
    return "Command";
  }

  document.querySelectorAll("pre").forEach(function (pre) {
    if (pre.closest(".code-block-shell")) return;
    const shell = document.createElement("div");
    shell.className = "code-block-shell";
    const bar = document.createElement("div");
    bar.className = "code-block-header";
    const lang = document.createElement("span");
    lang.className = "code-block-lang";
    lang.textContent = inferCodeLabel(pre);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "copy-code-btn";
    btn.setAttribute("aria-label", "Copy " + lang.textContent.toLowerCase());
    attachCopyHandler(
      btn,
      function () {
        const code = pre.querySelector("code");
        return (code ? code.textContent : pre.textContent || "").trim();
      },
      "Copy"
    );
    bar.appendChild(lang);
    bar.appendChild(btn);
    pre.parentNode.insertBefore(shell, pre);
    shell.appendChild(bar);
    shell.appendChild(pre);
  });

  document.querySelectorAll(".copy-text-btn[data-copy-target]").forEach(function (btn) {
    const targetId = btn.getAttribute("data-copy-target");
    const targetEl = document.getElementById(targetId);
    if (targetEl) {
      attachCopyHandler(
        btn,
        function () {
          return (targetEl.textContent || "").trim();
        },
        btn.textContent || "Copy"
      );
    }
  });

  /* 8. Click-to-Zoom Figure Lightbox */
  const figures = document.querySelectorAll("figure.doc-figure img");
  if (figures.length > 0) {
    const lb = document.createElement("div");
    lb.className = "lightbox-backdrop";
    lb.setAttribute("role", "dialog");
    lb.setAttribute("aria-modal", "true");
    lb.setAttribute("aria-label", "Figure Preview");
    lb.innerHTML =
      '<div class="lightbox-dialog">' +
      '<div class="lightbox-header"><button type="button" class="lightbox-close">Close</button></div>' +
      '<img class="lightbox-img" src="" alt="" />' +
      '<div class="lightbox-caption"></div>' +
      "</div>";
    document.body.appendChild(lb);

    const lbImg = lb.querySelector(".lightbox-img");
    const lbCap = lb.querySelector(".lightbox-caption");
    const lbClose = lb.querySelector(".lightbox-close");

    function closeLightbox() {
      lb.classList.remove("open");
    }

    figures.forEach(function (img) {
      img.addEventListener("click", function () {
        lbImg.src = img.src;
        lbImg.alt = img.alt || "";
        const fig = img.closest("figure");
        const cap = fig ? fig.querySelector("figcaption") : null;
        lbCap.innerHTML = cap ? cap.innerHTML : img.alt || "";
        lb.classList.add("open");
      });
    });

    lbClose.addEventListener("click", closeLightbox);
    lb.addEventListener("click", function (e) {
      if (e.target === lb) closeLightbox();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && lb.classList.contains("open")) closeLightbox();
    });
  }

  /* 9. Instant Client-Side Search across All Pages & 119 Parameters */
  let searchIndex = null;
  let indexLoading = false;

  function loadSearchIndex() {
    if (searchIndex !== null || indexLoading) return;
    indexLoading = true;
    fetch(siteRoot + "assets/search-index.json")
      .then(function (r) {
        return r.json();
      })
      .then(function (data) {
        searchIndex = Array.isArray(data) ? data : [];
        if (searchInput && searchInput.value.trim()) {
          renderSearch(searchInput.value.trim());
        }
      })
      .catch(function () {
        searchIndex = [];
      });
  }

  function escapeHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function scoreItem(item, tokens) {
    const title = (item.title || "").toLowerCase();
    const subtitle = (item.subtitle || "").toLowerCase();
    const text = (item.text || "").toLowerCase();
    const keywords = (item.keywords || "").toLowerCase();
    let score = 0;
    for (let i = 0; i < tokens.length; i++) {
      const tok = tokens[i];
      if (title === tok) score += 40;
      else if (title.includes(tok)) score += 16;
      else if (keywords.includes(tok)) score += 10;
      else if (subtitle.includes(tok)) score += 8;
      else if (text.includes(tok)) score += 4;
      else return 0;
    }
    return score;
  }

  function renderSearch(query) {
    if (!searchResults) return;
    if (!query) {
      searchResults.classList.remove("open");
      searchResults.innerHTML = "";
      if (searchInput) searchInput.setAttribute("aria-expanded", "false");
      return;
    }
    if (searchIndex === null) {
      searchResults.innerHTML = '<div class="search-empty">Loading search index...</div>';
      searchResults.classList.add("open");
      if (searchInput) searchInput.setAttribute("aria-expanded", "true");
      loadSearchIndex();
      return;
    }
    const tokens = query.toLowerCase().split(/\s+/).filter(Boolean);
    const matches = [];
    for (let i = 0; i < searchIndex.length; i++) {
      const item = searchIndex[i];
      const sc = scoreItem(item, tokens);
      if (sc > 0) matches.push({ item: item, score: sc });
    }
    matches.sort(function (a, b) {
      return b.score - a.score;
    });
    const top = matches.slice(0, 14);
    if (top.length === 0) {
      searchResults.innerHTML =
        '<div class="search-empty">No matches for "' + escapeHtml(query) + '".</div>';
      searchResults.classList.add("open");
      if (searchInput) searchInput.setAttribute("aria-expanded", "true");
      announce("0 search results");
      return;
    }
    searchResults.innerHTML = top
      .map(function (m) {
        const it = m.item;
        const badgeClass =
          it.kind === "parameter" ? "search-result-badge param" : "search-result-badge";
        const href = siteRoot + it.url;
        return (
          '<a class="search-result-item" href="' +
          escapeHtml(href) +
          '">' +
          '<div class="search-result-header">' +
          '<span class="search-result-title">' +
          escapeHtml(it.title) +
          "</span>" +
          '<span class="' +
          badgeClass +
          '">' +
          escapeHtml(it.badge || it.kind) +
          "</span>" +
          "</div>" +
          '<div class="search-result-snippet">' +
          escapeHtml((it.snippet || it.text || "").slice(0, 145)) +
          "</div>" +
          "</a>"
        );
      })
      .join("");
    searchResults.classList.add("open");
    if (searchInput) searchInput.setAttribute("aria-expanded", "true");
    announce(top.length + " search results shown");
  }

  if (searchInput && searchResults) {
    searchInput.addEventListener("focus", loadSearchIndex);
    searchInput.addEventListener("input", function () {
      renderSearch(searchInput.value.trim());
    });
    document.addEventListener("keydown", function (e) {
      if (
        (e.key === "/" || (e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey))) &&
        document.activeElement !== searchInput &&
        !/INPUT|TEXTAREA/.test((document.activeElement || {}).tagName || "")
      ) {
        e.preventDefault();
        if (header) header.classList.add("header-search-open");
        searchInput.focus();
      } else if (e.key === "Escape") {
        searchResults.classList.remove("open");
        searchInput.setAttribute("aria-expanded", "false");
        if (header) header.classList.remove("header-search-open");
        searchInput.blur();
        closeDrawer();
      }
    });
    document.addEventListener("click", function (e) {
      if (!searchInput.contains(e.target) && !searchResults.contains(e.target)) {
        searchResults.classList.remove("open");
        searchInput.setAttribute("aria-expanded", "false");
        if (
          header &&
          header.classList.contains("header-search-open") &&
          (!mobileSearchBtn || !mobileSearchBtn.contains(e.target))
        ) {
          header.classList.remove("header-search-open");
        }
      }
    });
  }
})();
