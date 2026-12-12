"""Prova A, passo 1: la pagina carica? login con password (CORS di default)? screenshot + log di rete."""
import os, subprocess, sys, time
from playwright.sync_api import sync_playwright

srv = subprocess.Popen([sys.executable, "app_a.py"], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
time.sleep(5)
out = os.environ.get("OUT", "/out")
try:
    with sync_playwright() as pw:
        b = pw.chromium.launch(); ctx = b.new_context(); page = ctx.new_page()
        page.on("console", lambda m: print("CONSOLE", m.type, m.text[:200]) if m.type in ("error", "warning") else None)
        page.on("requestfailed", lambda r: print("REQFAIL", r.method, r.url, r.failure))
        page.on("response", lambda r: print("RESP", r.status, r.request.method, r.url) if "/api/v1" in r.url else None)
        page.goto("http://localhost:8081/", wait_until="networkidle"); page.wait_for_timeout(2000)
        page.screenshot(path=f"{out}/a1_login.png")
        print("HTML inputs:", [i.get_attribute("type") for i in page.query_selector_all("input")])
        page.fill("input[type=text]", os.environ["TS_ALICE_LOGIN"]); page.fill("input[type=password]", os.environ["TS_ALICE_PASSWORD"])
        page.keyboard.press("Enter"); page.wait_for_timeout(3000)
        print("WHO:", page.inner_text("#who"))
        page.screenshot(path=f"{out}/a1_after.png")
        b.close()
finally:
    srv.terminate()
