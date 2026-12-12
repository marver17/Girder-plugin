import os, subprocess, sys, time, json
from playwright.sync_api import sync_playwright
srv = subprocess.Popen([sys.executable, "app_a.py"], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT); time.sleep(5)
out = "/out"
def login(page, u, p):
    page.goto("http://localhost:8081/", wait_until="networkidle"); page.wait_for_timeout(1500)
    page.fill("input[type=text]", u); page.fill("input[type=password]", p); page.keyboard.press("Enter"); page.wait_for_timeout(2500)
def show(page, tag):
    t = page.inner_text("body").replace("\n", " | ")[:500]; print(tag, "->", t)
try:
    with sync_playwright() as pw:
        b = pw.chromium.launch(); ctx = b.new_context(); page = ctx.new_page()
        page.on("response", lambda r: print("   RESP", r.status, r.request.method, r.url.split("/api/v1")[1][:100]) if "/api/v1" in r.url and r.status >= 400 else None)
        login(page, os.environ["TS_ALICE_LOGIN"], os.environ["TS_ALICE_PASSWORD"])
        for step in ("Collections", "ts-spike-coll", "sub-02", "ses-01", "anat"):
            page.get_by_text(step, exact=True).first.click(); page.wait_for_timeout(1200); show(page, step)
        page.screenshot(path=f"{out}/a3_anat.png", full_page=True)
        b.close()
finally:
    srv.terminate()
