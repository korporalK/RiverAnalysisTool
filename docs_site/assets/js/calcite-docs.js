/* ==========================================================================
   RiverAnalysisTool Documentation — Interactive Calcite UI Behavior
   - Instant client-side search across all pages & 119 parameters
   - Light / Dark theme persistence
   - Collapsible ArcGIS Pro toolset sidebar + mobile drawer
   - Sticky right-hand "On this page" TOC scroll-spy
   - ArcGIS Pro Dialog / Python Parameters tab toggle + parameter filter
   - One-click code block copy
   ========================================================================== */

(function () {
  "use strict";

  const root = document.documentElement;
  const siteRoot = document.body.getAttribute("data-site-root") || "./";

  /* 1. Light / Dark Mode Toggle */
  const THEME_KEY = "river-analysis-docs-theme";
  const themeBtn = document.getElementById("theme-toggle-btn");

  function applyTheme(theme) {
    root.setAttribute("data-theme", theme);
    if (themeBtn) {
      themeBtn.textContent = theme === "dark" ? "Light Mode" : "Dark Mode";
      themeBtn.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    }
  }

  const savedTheme = localStorage.getItem(THEME_KEY);
  const prefersDark =
    window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  applyTheme(savedTheme || (prefersDark ? "dark" : "light"));

  if (themeBtn) {
    themeBtn.addEventListener("click", function () {
      const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      localStorage.setItem(THEME_KEY, next);
      applyTheme(next);
    });
  }

  /* 2. Mobile Sidebar Drawer & Collapsible Toolset Groups */
  const menuBtn = document.getElementById("mobile-menu-btn");
  const sidebar = document.getElementById("docs-sidebar");
  if (menuBtn && sidebar) {
    menuBtn.addEventListener("click", function () {
      sidebar.classList.toggle("open");
    });
    document.addEventListener("click", function (e) {
      if (
        sidebar.classList.contains("open") &&
        !sidebar.contains(e.target) &&
        !menuBtn.contains(e.target)
      ) {
        sidebar.classList.remove("open");
      }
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

  /* 3. Right-hand Sticky "On this page" TOC Scroll-Spy */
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

  /* 4. ArcGIS Pro Dialog / Python Parameter Tabs + Live Parameter Filter */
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
    if (filterInput) {
      filterInput.addEventListener("input", function () {
        const q = filterInput.value.trim().toLowerCase();
        paramSection.querySelectorAll("tr.param-row").forEach(function (row) {
          const text = (row.getAttribute("data-search") || row.textContent || "").toLowerCase();
          row.style.display = !q || text.includes(q) ? "" : "none";
        });
      });
    }
  }

  /* 5. One-Click Copy Buttons on Code Blocks */
  document.querySelectorAll("pre").forEach(function (pre) {
    if (pre.querySelector(".copy-code-btn")) return;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "copy-code-btn";
    btn.textContent = "Copy";
    btn.addEventListener("click", function () {
      const code = pre.querySelector("code");
      const text = code ? code.textContent : pre.textContent;
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () {
          btn.textContent = "Copied!";
          setTimeout(function () {
            btn.textContent = "Copy";
          }, 1500);
        });
      }
    });
    pre.appendChild(btn);
  });

  /* 6. Instant Client-Side Search across All Pages & 119 Parameters */
  const searchInput = document.getElementById("site-search-input");
  const searchResults = document.getElementById("site-search-results");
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
      return;
    }
    if (searchIndex === null) {
      searchResults.innerHTML = '<div class="search-empty">Loading search index...</div>';
      searchResults.classList.add("open");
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
      return;
    }
    searchResults.innerHTML = top
      .map(function (m) {
        const it = m.item;
        const badgeClass = it.kind === "parameter" ? "search-result-badge param" : "search-result-badge";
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
        searchInput.focus();
      } else if (e.key === "Escape") {
        searchResults.classList.remove("open");
        searchInput.blur();
      }
    });
    document.addEventListener("click", function (e) {
      if (!searchInput.contains(e.target) && !searchResults.contains(e.target)) {
        searchResults.classList.remove("open");
      }
    });
  }
})();
