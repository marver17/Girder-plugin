import os, subprocess, sys, time, json
from playwright.sync_api import sync_playwright
srv = subprocess.Popen([sys.executable, "app_a.py"], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT); time.sleep(5)
out = "/out"
import nibabel as nib, numpy as np
nib.save(nib.Nifti1Image(np.ones((5, 5, 5), "float32"), np.eye(4)), "/tmp/ts-spike-a-upload.nii.gz")
def login(page, u, p):
    page.goto("http://localhost:8081/", wait_until="networkidle"); page.wait_for_timeout(1500)
    page.fill("input[type=text]", u); page.fill("input[type=password]", p); page.keyboard.press("Enter"); page.wait_for_timeout(2500)
try:
    with sync_playwright() as pw:
        b = pw.chromium.launch(); ctx = b.new_context(); page = ctx.new_page()
        page.on("response", lambda r: print("   RESP", r.status, r.request.method, r.url.split("/api/v1")[1][:100]) if "/api/v1" in r.url and (r.status >= 400 or r.request.method != "GET") else None)
        login(page, os.environ["TS_ALICE_LOGIN"], os.environ["TS_ALICE_PASSWORD"])
        # ricerca
        page.click("input[type=text]"); page.keyboard.type("sub-02", delay=60); page.wait_for_timeout(2500)
        page.screenshot(path=f"{out}/a5_search.png"); print("SEARCH:", page.inner_text("body").replace("\n", " | ")[:400])
        page.keyboard.press("Escape")
        page.reload(wait_until="networkidle"); page.wait_for_timeout(1500)
        for step in ("Collections", "ts-spike-coll", "sub-02", "ses-01", "anat"):
            page.get_by_text(step, exact=True).first.click(); page.wait_for_timeout(900)
        print("dopo reload con cookie:", page.inner_text("#who"))
        ic = page.query_selector_all(".v-breadcrumbs button, .v-toolbar button, button")
        print("BTN:", [(i, (x.inner_html()[:80])) for i, x in enumerate(ic)][:12])
        b.close()
finally:
    srv.terminate()
