import os, subprocess, sys, time, json, psutil, requests
from playwright.sync_api import sync_playwright
API = "http://girder-dev:8080/api/v1"
srv = subprocess.Popen([sys.executable, "app_b.py"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True); time.sleep(6)
P = psutil.Process(srv.pid); mb = lambda: P.memory_info().rss / 2**20
U = lambda n: (os.environ[f"TS_{n}_LOGIN"], os.environ[f"TS_{n}_PASSWORD"])
def login(page, u, p):
    page.goto("http://localhost:8082/", wait_until="networkidle"); page.wait_for_timeout(1500)
    page.fill("input#u", u); page.fill("input#p", p); page.click("#go"); page.wait_for_timeout(2500)
try:
    with sync_playwright() as pw:
        b = pw.chromium.launch(); print(f"MEM server B a freddo: {mb():.0f} MiB")
        ca, cb = b.new_context(), b.new_context(); pa, pb = ca.new_page(), cb.new_page()
        pa.on("console", lambda m: print("CONSOLE A", m.text[:200]) if m.type == "error" else None)
        login(pa, *U("ALICE")); print("A who:", pa.inner_text("#who"), "| err:", pa.inner_text("#err"))
        pb.goto("http://localhost:8082/", wait_until="networkidle"); pb.wait_for_timeout(1500)
        print("bob anonimo vede who:", pb.inner_text("#who"))
        pb.fill("input#u", U("BOB")[0]); pb.fill("input#p", U("BOB")[1]); pb.click("#go"); pb.wait_for_timeout(2500)
        print("A who:", pa.inner_text("#who"), "| B who:", pb.inner_text("#who"))
        for pg in (pa, pb):
            for name in ("ts-spike-coll",): pg.get_by_text(name, exact=True).first.click(); pg.wait_for_timeout(1200)
        print("A righe:", [r.inner_text().split("\t")[0] for r in pa.query_selector_all("tbody tr")], "| B righe:", [r.inner_text().split("\t")[0] for r in pb.query_selector_all("tbody tr")])
        pa.locator("a.rowlink", has_text="sub-02").click(); pa.wait_for_timeout(900); pa.locator("a.rowlink", has_text="ses-01").click(); pa.wait_for_timeout(900); pa.locator("a.rowlink", has_text="anat").click(); pa.wait_for_timeout(1200)
        print("A anat:", pa.inner_text("#crumbs"), "| righe:", len(pa.query_selector_all("tbody tr")), "| paginazione:", pa.inner_text(".v-data-table-footer").replace("\n", " "))
        pa.get_by_label("Next page").click(); pa.wait_for_timeout(1200); print("A p2:", pa.inner_text(".v-data-table-footer").replace("\n", " "), "|", pa.query_selector_all("tbody tr")[0].inner_text().split("\t")[0])
        pa.fill("input#q", "sub-02"); pa.click("#find"); pa.wait_for_timeout(1500); print("ricerca A:", pa.inner_text("#err"))
        pb.fill("input#q", "sub-01"); pb.click("#find"); pb.wait_for_timeout(1500); print("ricerca B (sub-01 negato):", pb.inner_text("#err"))
        # token revocato: ogni azione successiva torna al login
        pa.click("#rv"); pa.wait_for_timeout(800)
        pa.get_by_label("Next page").click(); pa.wait_for_timeout(1500)
        print("REVOCATO -> dopo un click: who:", repr(pa.inner_text("#who")), "| login visibile:", pa.is_visible("#go"))
        # memoria
        base = mb(); keep = []
        for i in range(10):
            c = b.new_context(); p = c.new_page(); login(p, *U("BOB")); keep.append(p)
        print(f"MEM server B con 12 sessioni: {mb():.0f} MiB (da {base:.0f}) -> {(mb()-base)/10:.2f} MiB/sessione")
        b.close()
finally:
    srv.terminate(); print((srv.stdout.read() or "")[-600:])
