import asyncio
import re
import sys

from playwright.async_api import async_playwright


def clean(text: str) -> str:
    """Текст так, как его скопировал бы читатель с отрендеренной страницы."""
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)  # картинки целиком
    text = re.sub(r"```\w*\n(.*?)```", r"\1", text, flags=re.DOTALL)  # код без забора
    text = re.sub(r"^#{1,4}\s*", "", text, flags=re.MULTILINE)  # ## заголовки
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = text.replace("`", "")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunks_from_file(path: str, max_words: int = 800) -> list[tuple[str, str]]:
    raw = open(path, encoding="utf-8").read()
    body = re.sub(r"\A---\s*\n.*?\n---\s*\n", "", raw, flags=re.DOTALL)
    sections = re.split(r"(?=^## )", body, flags=re.MULTILINE)
    out: list[tuple[str, str]] = []
    for sec in sections:
        sec = sec.strip()
        if not sec:
            continue
        title = sec.splitlines()[0].lstrip("# ").strip()[:60] if sec.startswith("##") else "intro"
        cleaned = clean(sec)
        words = cleaned.split()
        if len(words) <= max_words:
            out.append((title, cleaned))
        else:
            # режем по абзацам, не превышая max_words
            paras, cur, cur_words = cleaned.split("\n\n"), [], 0
            part = 1
            for para in paras:
                w = len(para.split())
                if cur_words + w > max_words and cur:
                    out.append((f"{title} (ч.{part})", "\n\n".join(cur)))
                    part += 1
                    cur, cur_words = [], 0
                cur.append(para)
                cur_words += w
            if cur:
                out.append((f"{title} (ч.{part})", "\n\n".join(cur)))
    return out


async def main(path: str) -> None:
    chunks = chunks_from_file(path)
    print(f"chunks: {len(chunks)}")
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto("https://developers.sber.ru/portal/products/gigacheck", timeout=60000)
        await page.wait_for_timeout(4000)
        ta = page.locator("textarea").first
        if not await ta.count():
            print("NO_TEXTAREA")
            await browser.close()
            return
        for title, text in chunks:
            words = len(text.split())
            if words < 20:
                print(f"SKIP (<20 слов): {title}")
                continue
            if len(text) > 10000:
                print(f"SKIP (>10000 chars): {title}")
                continue
            await ta.fill("")
            await ta.fill(text)
            await page.wait_for_timeout(300)
            btn = page.get_by_role("button", name=re.compile("Проверить"))
            await btn.click()
            verdict = "?"
            for _ in range(45):
                await page.wait_for_timeout(1000)
                body_text = await page.locator("body").inner_text()
                if "написан человеком" in body_text:
                    verdict = "HUMAN"
                    break
                if "генеративной моделью" in body_text or "генеративной модели" in body_text:
                    verdict = "AI"
                    break
            print(f"{verdict:6} [{words:4} слов] {title}")
        await browser.close()


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "blog/ai-agent-memory.md"))
