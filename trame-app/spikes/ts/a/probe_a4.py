import os, subprocess, sys, time, json
from playwright.sync_api import sync_playwright
import nibabel as nib, numpy as np
srv = subprocess.Popen([sys.executable, "app_a.py"], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT); time.sleep(5)
out = "/out"
nib.save(nib.Nifti1Image(np.ones((5, 5, 5), "float32"), np.eye(4)), "/tmp/ts-spike-a-upload.nii.gz")
def login(page, u, p):
    page.goto("http://localhost:8081/", wait_until="networkidle"); page.wait_for_timeout(1500)
    page.fill("input[type=text]", u); page.fill("input[type=password]", p); page.keyboard.press("Enter"); page.wait_for_timeout(2500)
def foot(page): return page.inner_text(".v-data-table-footer") if page.query_selector(".v-data-table-footer") else "?"
try:
    with sync_playwright() as pw:
        b = pw.chromium.launch(); ctx = b.new_context(); page = ctx.new_page()
        page.on("response", lambda r: print("   RESP", r.status, r.request.method, r.url.split("/api/v1")[1][:100]) if "/api/v1" in r.url and (r.status >= 400 or r.request.method != "GET") else None)
        login(page, os.environ["TS_ALICE_LOGIN"], os.environ["TS_ALICE_PASSWORD"])
        for step in ("Collections", "ts-spike-coll", "sub-02", "ses-01", "anat"):
            page.get_by_text(step, exact=True).first.click(); page.wait_for_timeout(1000)
        print("footer p1:", foot(page).replace("\n", " "))
        page.get_by_label("Next page").click(); page.wait_for_timeout(1200)
        rows = page.query_selector_all("tbody tr"); print("footer p2:", foot(page).replace("\n", " "), "| righe:", len(rows), "| prima:", rows[0].inner_text().split("\t")[0])
        print("BOTTONI:", [x.inner_text().strip() or x.get_attribute("aria-label") for x in page.query_selector_all("button")][:30])
        page.screenshot(path=f"{out}/a4_anat.png", full_page=True)
        # ricerca
        page.reload(wait_until="networkidle"); page.wait_for_timeout(1500)
        inp = [i for i in page.query_selector_all("input") if i.get_attribute("type") in (None, "text")]
        print("input visibili:", [(i.get_attribute("placeholder"), i.get_attribute("aria-label")) for i in inp])
        b.close()
finally:
    srv.terminate()
