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
        page.on("console", lambda m: print("   CONSOLE", m.text[:160]) if m.type == "error" else None)
        login(page, os.environ["TS_ALICE_LOGIN"], os.environ["TS_ALICE_PASSWORD"])
        for step in ("Collections", "ts-spike-coll", "sub-02", "ses-01", "anat"):
            page.get_by_text(step, exact=True).first.click(); page.wait_for_timeout(900)
        page.mouse.click(1240, 155); page.wait_for_timeout(1000); page.screenshot(path=f"{out}/a6_dlg.png")
        fi = page.query_selector("input[type=file]"); print("input file:", bool(fi), fi.get_attribute("accept") if fi else "")
        page.set_input_files("input[type=file]", "/tmp/ts-spike-a-upload.nii.gz"); page.wait_for_timeout(500)
        page.screenshot(path=f"{out}/a6_dlg2.png")
        page.get_by_text("Start Upload", exact=False).first.click(); page.wait_for_timeout(2500)
        page.screenshot(path=f"{out}/a6_dlg3.png"); print(page.inner_text("body").replace("\n", " | ")[-200:])
        import requests
        tok = [c["value"] for c in ctx.cookies() if c["name"] == "girderToken"][0]
        r = requests.get("http://girder-dev:8080/api/v1/item", params={"folderId": json.load(open("/out/ids.json"))["anat_sub02"], "name": "ts-spike-a-upload.nii.gz"}, headers={"Girder-Token": tok}).json()
        print("UPLOAD verificato via API:", [(i["name"], i["size"]) for i in r])
        page.mouse.click(1240, 155); page.wait_for_timeout(800)
        page.set_input_files("input[type=file]", "/tmp/ts-spike-a-upload.nii.gz"); page.wait_for_timeout(400)
        page.get_by_text("Start Upload", exact=False).first.click(); page.wait_for_timeout(2500)
        r2 = requests.get("http://girder-dev:8080/api/v1/item", params={"folderId": json.load(open("/out/ids.json"))["anat_sub02"], "name": "ts-spike-a-upload.nii.gz"}, headers={"Girder-Token": tok}).json()
        print("DOPO SECONDO UPLOAD stesso nome: item", len(r2), "file nel primo item:", len(requests.get("http://girder-dev:8080/api/v1/item/%s/files" % r2[0]["_id"], headers={"Girder-Token": tok}).json()))
        b.close()
finally:
    srv.terminate()
