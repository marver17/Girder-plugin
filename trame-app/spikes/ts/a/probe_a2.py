import os, subprocess, sys, time, json
from playwright.sync_api import sync_playwright
srv = subprocess.Popen([sys.executable, "app_a.py"], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT); time.sleep(5)
out = "/out"
def login(page, u, p):
    page.goto("http://localhost:8081/", wait_until="networkidle"); page.wait_for_timeout(1500)
    page.fill("input[type=text]", u); page.fill("input[type=password]", p); page.keyboard.press("Enter"); page.wait_for_timeout(2500)
try:
    with sync_playwright() as pw:
        b = pw.chromium.launch(); ctx = b.new_context(); page = ctx.new_page()
        page.on("response", lambda r: print("RESP", r.status, r.request.method, r.url.split("/api/v1")[1][:90]) if "/api/v1" in r.url else None)
        login(page, os.environ["TS_ALICE_LOGIN"], os.environ["TS_ALICE_PASSWORD"])
        print("WHO:", page.inner_text("#who"), "|", page.inner_text("#shared"))
        print("cookie girderToken visibile al JS:", "girderToken" in page.evaluate("document.cookie"), "| HttpOnly?", [c["httpOnly"] for c in ctx.cookies() if c["name"] == "girderToken"])
        page.screenshot(path=f"{out}/a2_logged.png", full_page=True)
        print(page.inner_text("body")[:600])
        b.close()
finally:
    srv.terminate()
