"""HTML shell for public UI Kit component playground preview."""

from __future__ import annotations

import html
import json

from core.frontend.viewport import PLATFORM_MOBILE_VIEWPORT_CONTENT
from core.types import JsonObject


def build_design_system_preview_html(
    *,
    component: str,
    variant_id: str,
    import_url: str,
    props: JsonObject,
    content: str,
    invoke: str,
    imports: list[str],
    dispatch: list[JsonObject],
    title: str,
) -> str:
    safe_title = html.escape(title, quote=True)
    props_json = json.dumps(props, ensure_ascii=False)
    import_json = json.dumps(import_url, ensure_ascii=False)
    component_json = json.dumps(component, ensure_ascii=False)
    variant_json = json.dumps(variant_id, ensure_ascii=False)
    content_json = json.dumps(content, ensure_ascii=False)
    invoke_json = json.dumps(invoke, ensure_ascii=False)
    imports_json = json.dumps(imports, ensure_ascii=False)
    dispatch_json = json.dumps(dispatch, ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="ru" data-theme="light">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="{PLATFORM_MOBILE_VIEWPORT_CONTENT}" />
  <meta name="color-scheme" content="light" />
  <title>{safe_title} — UI Kit preview</title>
  <link rel="stylesheet" href="/static/core/assets/css/tokens.css" />
  <link rel="stylesheet" href="/static/core/assets/css/reset.css" />
  <style>
    html, body {{
      margin: 0;
      min-height: 100%;
      background: var(--bg-primary, #fff);
      color: var(--text-primary, #111);
    }}
    ui-kit-root {{
      display: block;
      padding: var(--space-6, 24px);
      max-width: 960px;
      margin: 0 auto;
    }}
    /* Контейнерные компоненты (split, viewers) наследуют высоту от родителя:
       в приложении это shell-layout, в preview — сцена фиксированной высоты. */
    #mount {{
      /* Процентные высоты контейнерных компонентов разрешаются только от определённой
         высоты родителя; overflow: visible не обрезает более высокое содержимое. */
      height: 420px;
      overflow: visible;
      display: block;
    }}
  </style>
</head>
<body>
  <ui-kit-root data-testid="ui-kit-root">
    <div id="mount"></div>
  </ui-kit-root>
  <script type="module">
    const componentTag = {component_json};
    const importUrl = {import_json};
    const props = {props_json};

    const {{ createPreviewElement, uiKitRuntimeReady }} = await import('/static/core/lib/design-system/preview-bootstrap.js');
    await uiKitRuntimeReady;
    await import(importUrl);
    const mount = document.querySelector('#mount');
    if (!mount) {{
      throw new Error('ui-kit mount node missing');
    }}

    const el = createPreviewElement(componentTag);
    // Slot-контент варианта (кнопки, sheets, композиции) вставляется до props —
    // как разметка хост-страницы в реальном приложении.
    const slotContent = {content_json};
    if (slotContent) {{
      el.innerHTML = slotContent;
    }}
    for (const [key, value] of Object.entries(props)) {{
      if (value === null || value === undefined) {{
        continue;
      }}
      // Lit reactive properties — JS-свойства элемента: так работают и camelCase-ключи
      // (streamUrl), и object-props. Атрибут — только для примитивов: строковая форма
      // объекта затёрла бы свойство мусором вида "[object Object]".
      el[key] = value;
      if (typeof value === 'object') {{
        continue;
      }}
      if (typeof value === 'boolean') {{
        if (value) {{
          el.setAttribute(key, '');
        }}
        continue;
      }}
      el.setAttribute(key, String(value));
    }}
    mount.appendChild(el);
    // Императивные компоненты (customer-auth и др.) открываются методом — как в host-приложении.
    const invokeMethod = {invoke_json};
    if (invokeMethod && typeof el[invokeMethod] === 'function') {{
      await el[invokeMethod]();
    }}
    // Дополнительные модули варианта (sheets для стеков) — как lazy-import в приложении.
    for (const extraUrl of {imports_json}) {{
      await import(extraUrl);
    }}
    // События варианта диспатчатся через сам элемент — точно как хост-приложение
    // открывает sheets/modals (PlatformElement.dispatch → bus).
    const demoEvents = {dispatch_json};
    for (const demoEvent of demoEvents) {{
      el.dispatch(demoEvent.type, demoEvent.payload || {{}});
    }}
    window.__UI_KIT_PREVIEW__ = {{ component: componentTag, variant: {variant_json}, props }};
  </script>
</body>
</html>
"""
