interface DocsAssistantEmbed {
    setMetadataHooks(hooks: () => Promise<Record<string, string | number>>): void;
    setLocale(locale: string): void;
    setAssistantTitle(title: string): void;
}

declare global {
    interface Window {
        linnexFlowUI?: DocsAssistantEmbed;
        __docsAssistantLoading?: Promise<DocsAssistantEmbed> | null;
        document$?: { subscribe(fn: () => void): void };
    }
}

export {};

(() => {
  const labels = () => {
    const isRu = (document.documentElement.lang || "").toLowerCase().startsWith("ru");
    return isRu
      ? {
          filter: "Найти инструкцию в разделе",
          tools: "Найти инструмент или набор прав",
          matches: "Найдено",
          empty: "Ничего не найдено. Попробуйте другое слово.",
          copy: "Копировать ссылку",
          copied: "Скопировано",
          failed: "Не удалось",
          assistantFailed: "AI-помощник недоступен",
        }
      : {
          filter: "Find a guide in this section",
          tools: "Find a tool or permission preset",
          matches: "Matches",
          empty: "No matches. Try another keyword.",
          copy: "Copy link",
          copied: "Copied",
          failed: "Copy failed",
          assistantFailed: "AI assistant unavailable",
        };
  };

  const docsLanguage = (): string => {
    const htmlLang = (document.documentElement.lang || "").toLowerCase();
    if (htmlLang.startsWith("en") || window.location.pathname.includes("/documentation/en/")) {
      return "en";
    }
    return "ru";
  };

  const enhanceCopyPage = () => {
    const article = document.querySelector(".md-content__inner");
    const trail = document.querySelector(".md-path");
    if (!article || article.querySelector(".docs-welcome") || document.querySelector(".docs-copy-page")) return;
    const text = labels();

    const button = document.createElement("button");
    button.type = "button";
    button.className = "docs-copy-page";
    button.setAttribute("aria-label", text.copy);
    button.title = text.copy;
    button.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
      <rect x="9" y="9" width="12" height="12" rx="2"/>
      <path d="M6 15H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v1"/>
    </svg><span aria-live="polite">${text.copy}</span>`;
    if (trail) trail.append(button);
    else article.prepend(button);

    button.addEventListener("click", async () => {
      const label = button.querySelector("span");
      if (!label) return;
      try {
        await navigator.clipboard.writeText(window.location.href);
        button.classList.add("is-copied");
        label.textContent = text.copied;
        window.setTimeout(() => {
          button.classList.remove("is-copied");
          label.textContent = text.copy;
        }, 1600);
      } catch (_) {
        label.textContent = text.failed;
      }
    });
  };

  const markExternalLinks = () => {
    document.querySelectorAll<HTMLAnchorElement>(".md-content a[href^='http']").forEach((link) => {
      if (link.hostname !== window.location.hostname) {
        link.setAttribute("target", "_blank");
        link.setAttribute("rel", "noopener noreferrer");
      }
    });
  };

  const normalizeGeneratedLabels = () => {
    const isRu = (document.documentElement.lang || "").toLowerCase().startsWith("ru");
    const replacements = new Map<string, string>([
      ["Networkle", "NetWorkle"],
      [
        "Networkle shell",
        isRu ? "NetWorkle: оболочка записной книжки" : "NetWorkle: notebook shell",
      ],
      [
        "Networkle settings hub",
        isRu ? "NetWorkle: хаб настроек" : "NetWorkle: settings hub",
      ],
    ]);

    document.querySelectorAll(".md-nav__link .md-ellipsis, .md-nav__title").forEach((node) => {
      const current = (node.textContent || "").replace(/\s+/g, " ").trim();
      const replacement = replacements.get(current);
      if (!replacement) return;

      const ellipsis = node.matches(".md-ellipsis") ? node : node.querySelector(".md-ellipsis");
      if (ellipsis) {
        ellipsis.textContent = replacement;
        return;
      }

      for (const child of Array.from(node.childNodes)) {
        if (child.nodeType === Node.TEXT_NODE && (child.textContent || "").trim()) {
          child.textContent = ` ${replacement} `;
          return;
        }
      }
    });
  };

  const waitForDocsAssistant = () => new Promise<DocsAssistantEmbed>((resolve, reject) => {
    if (window.linnexFlowUI) {
      resolve(window.linnexFlowUI);
      return;
    }
    const timer = window.setTimeout(() => {
      window.removeEventListener("linnex-flow-ui-mounted", onMounted);
      reject(new Error("docs assistant mount timeout"));
    }, 8000);
    const onMounted = () => {
      window.clearTimeout(timer);
      window.removeEventListener("linnex-flow-ui-mounted", onMounted);
      if (!window.linnexFlowUI) {
        reject(new Error("docs assistant mount missing linnexFlowUI"));
        return;
      }
      resolve(window.linnexFlowUI);
    };
    window.addEventListener("linnex-flow-ui-mounted", onMounted);
  });

  const configureDocsAssistantMetadata = (embed: DocsAssistantEmbed | undefined) => {
    if (!embed || typeof embed.setMetadataHooks !== "function") {
      throw new Error("docs assistant: linnexFlowUI.setMetadataHooks is required");
    }
    embed.setMetadataHooks(async () => ({
      page_url: window.location.href,
      page_title: document.title,
      docs_language: docsLanguage(),
      docs_path: window.location.pathname,
      viewport_width: window.innerWidth,
      viewport_height: window.innerHeight,
    }));
    embed.setLocale(docsLanguage());
    embed.setAssistantTitle(docsLanguage() === "ru" ? "Спросить ИИ" : "Ask AI");
  };

  const platformUiOrigin = (): string => {
    const meta = document.querySelector<HTMLMetaElement>('meta[name="docs-platform-ui-origin"]');
    const fromMeta = meta && typeof meta.content === "string" ? meta.content.trim() : "";
    if (fromMeta) {
      return fromMeta.replace(/\/+$/, "");
    }
    return window.location.origin;
  };

  const assertJavascriptModuleUrl = async (url: string) => {
    const response = await fetch(url, { method: "GET", cache: "no-store" });
    const contentType = (response.headers.get("content-type") || "").toLowerCase();
    if (!response.ok) {
      throw new Error(`docs assistant script HTTP ${response.status}`);
    }
    if (!contentType.includes("javascript") && !contentType.includes("ecmascript")) {
      throw new Error(
        `docs assistant script MIME ${contentType || "unknown"} (нужен /static/core на origin платформы, не zensical serve)`,
      );
    }
  };

  const ensureDocsAssistantLoaded = async (): Promise<DocsAssistantEmbed> => {
    if (window.linnexFlowUI) {
      configureDocsAssistantMetadata(window.linnexFlowUI);
      return window.linnexFlowUI;
    }
    if (window.__docsAssistantLoading) {
      const embed = await window.__docsAssistantLoading;
      configureDocsAssistantMetadata(embed);
      return embed;
    }

    const origin = platformUiOrigin();
    const scriptUrl = `${origin}/static/core/lib/embed-flow-ui/flow-ui-embed-autoload.js`;

    window.__docsAssistantLoading = (async () => {
      await assertJavascriptModuleUrl(scriptUrl);
      const embed = await new Promise<DocsAssistantEmbed>((resolve, reject) => {
        const script = document.createElement("script");
        script.type = "module";
        script.src = scriptUrl;
        script.dataset.embedId = "docs_assistant";
        script.dataset.presentation = "drawer";
        script.dataset.position = "bottom-right";
        script.dataset.theme = "light";
        script.dataset.locale = docsLanguage();
        script.dataset.showLauncher = "false";
        script.dataset.initialOpen = "false";
        script.dataset.flowsBaseUrl = `${origin}/flows`;
        script.dataset.platformUiOrigin = origin;
        script.dataset.tokenUrl = `${origin}/frontend/api/public/docs-assistant/session`;
        script.dataset.tokenExpiresSeconds = "600";
        script.dataset.useCredentials = "false";
        script.dataset.toggleEventName = "linnex-docs-assistant-toggle";
        script.onload = async () => {
          try {
            resolve(await waitForDocsAssistant());
          } catch (error) {
            reject(error);
          }
        };
        script.onerror = () => reject(new Error("cannot load docs assistant script"));
        document.head.appendChild(script);
      });
      configureDocsAssistantMetadata(embed);
      return embed;
    })();

    try {
      return await window.__docsAssistantLoading;
    } catch (error) {
      window.__docsAssistantLoading = null;
      throw error;
    }
  };

  const bindDocsAssistant = () => {
    document.querySelectorAll("[data-docs-ask-ai]").forEach((node) => {
      if (!(node instanceof HTMLButtonElement) || node.dataset.docsAskAiBound === "true") {
        return;
      }
      node.dataset.docsAskAiBound = "true";
      node.addEventListener("click", async () => {
        const text = labels();
        try {
          node.disabled = true;
          await ensureDocsAssistantLoaded();
          configureDocsAssistantMetadata(window.linnexFlowUI);
          window.dispatchEvent(
            new CustomEvent("linnex-docs-assistant-toggle", {
              detail: { open: true },
            }),
          );
        } catch (_) {
          node.setAttribute("title", text.assistantFailed);
        } finally {
          node.disabled = false;
        }
      });
    });
  };

  const bindHomeSearch = () => {
    const find = document.querySelector<HTMLButtonElement>(".docs-find");
    const trigger = document.querySelector<HTMLButtonElement>(".md-search__button");
    if (!find || !trigger || find.dataset.shortcut) return;
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        document.body.classList.toggle("docs-search-in-header", !entry.isIntersecting);
      }
    }, { rootMargin: "-68px 0px 0px" });
    observer.observe(find);
    find.dataset.shortcut = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘ K" : "Ctrl K";
    find.onclick = () => trigger.click();
  };

  const bindDirectoryFilter = () => {
    const article = document.querySelector(".md-content__inner");
    if (!article || article.querySelector(".docs-filter")) return;
    const catalog = article.querySelector('a[href$="mcp-tools.json"]')?.closest("p");
    const heading = catalog ?? article.querySelector("h2");
    const entries = article.querySelectorAll<HTMLElement>(catalog ? "table tbody tr" : ".docs-link-card");
    if (!heading || entries.length < 10) return;
    if (catalog) article.classList.add("docs-tools");

    const text = labels();
    const placeholder = catalog ? text.tools : text.filter;
    const bar = document.createElement("div");
    bar.className = "docs-filter";
    const field = document.createElement("input");
    field.type = "search";
    field.placeholder = placeholder;
    field.setAttribute("aria-label", placeholder);
    const status = document.createElement("output");
    bar.append(field, status);
    if (catalog) heading.after(bar);
    else heading.before(bar);

    const groups = article.querySelectorAll<HTMLElement>(catalog ? "table" : ".docs-link-grid");
    const normalize = (value: string) => value.toLowerCase().replaceAll("ё", "е");
    const update = () => {
      const terms = normalize(field.value.trim()).split(/\s+/);
      let count = 0;
      for (const entry of entries) {
        const title = normalize(entry.textContent);
        entry.hidden = !terms.every((term) => title.includes(term));
        if (!entry.hidden) count++;
      }
      for (const group of groups) {
        if (catalog) {
          group.hidden = !group.querySelector("tbody tr:not([hidden])");
          continue;
        }
        const section = group.previousElementSibling;
        if (!(section instanceof HTMLHeadingElement)) continue;
        group.hidden = !group.querySelector("a:not([hidden])");
        section.hidden = group.hidden;
        const item = document.querySelector(`.md-nav--secondary a[href="#${CSS.escape(section.id)}"]`);
        if (item instanceof HTMLElement) item.hidden = group.hidden;
      }
      status.textContent = count > 0 ? `${text.matches} · ${count}` : text.empty;
    };
    field.addEventListener("input", update);
    update();
  };

  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    const drawer = document.querySelector<HTMLInputElement>("#__drawer:checked");
    if (!drawer) return;
    drawer.click();
    document.querySelector<HTMLElement>('header label[for="__drawer"]')?.focus();
  });

  const boot = () => {
    document.querySelectorAll<HTMLLabelElement>('header label[role="button"]').forEach((toggle) => {
      toggle.onkeydown = (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          toggle.click();
        }
      };
    });
    bindDirectoryFilter();
    bindHomeSearch();
    enhanceCopyPage();
    markExternalLinks();
    normalizeGeneratedLabels();
    bindDocsAssistant();
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot, { once: true });
  } else {
    boot();
  }

  if (window.document$ && typeof window.document$.subscribe === "function") {
    window.document$.subscribe(boot);
  }
})();
