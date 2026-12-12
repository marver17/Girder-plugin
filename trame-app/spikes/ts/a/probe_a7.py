import os, subprocess, sys, time, json, psutil, requests
from playwright.sync_api import sync_playwright
API = "http://girder-dev:8080/api/v1"
srv = subprocess.Popen([sys.executable, "app_a.py"], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT); time.sleep(5)
P = psutil.Process(srv.pid); mb = lambda: P.memory_info().rss / 2**20
def login(page, u, p):
    page.goto("http://localhost:8081/", wait_until="networkidle"); page.wait_for_timeout(1500)
    page.fill("input[type=text]", u); page.fill("input[type=password]", p); page.keyboard.press("Enter"); page.wait_for_timeout(2500)
def nav(page, *steps):
    for s in steps: page.get_by_text(s, exact=True).first.click(); page.wait_for_timeout(900)
U = lambda n: (os.environ[f"TS_{n}_LOGIN"], os.environ[f"TS_{n}_PASSWORD"])
tok_of = lambda ctx: [c["value"] for c in ctx.cookies() if c["name"] == "girderToken"]
try:
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        print(f"MEM server trame a freddo: {mb():.0f} MiB")
        # --- logout
        ctx = b.new_context(); page = ctx.new_page(); log = []
        page.on("response", lambda r: log.append((r.status, r.request.method, r.url.split("/api/v1")[1][:40])) if "/api/v1" in r.url else None)
        login(page, *U("ALICE")); print("srvtok:", page.inner_text("#srvtok"))
        page.click("#lo"); page.wait_for_timeout(1500)
        print("LOGOUT -> who:", page.inner_text("#who"), "| cookie rimosso:", not tok_of(ctx), "| chiamate:", [l for l in log if l[1] == "DELETE"])
        # --- token revocato a sessione aperta
        login(page, *U("ALICE")); t = tok_of(ctx)[0]; log.clear()
        requests.delete(API + "/token/session", headers={"Girder-Token": t})
        nav(page, "Collections")
        print("REVOCATO, click Collections -> who:", page.inner_text("#who"), "| risposte:", log[-3:], "| testo:", page.inner_text("body").replace("\n", " | ")[:160])
        page.reload(wait_until="networkidle"); page.wait_for_timeout(1500)
        print("REVOCATO, dopo reload -> who:", page.inner_text("#who"))
        ctx.close()
        # --- due utenti, stesso processo
        ca, cb = b.new_context(), b.new_context(); pa, pb = ca.new_page(), cb.new_page()
        login(pa, *U("ALICE"))
        pb.goto("http://localhost:8081/", wait_until="networkidle"); pb.wait_for_timeout(1500)
        print("ISOLAMENTO: bob anonimo vede shared:", pb.inner_text("#shared"), "| srvtok:", pb.inner_text("#srvtok"), "| who bob:", pb.inner_text("#who"))
        pb.fill("input[type=text]", U("BOB")[0]); pb.fill("input[type=password]", U("BOB")[1]); pb.keyboard.press("Enter"); pb.wait_for_timeout(2500)
        print("dopo login bob: who A:", pa.inner_text("#who"), "| who B:", pb.inner_text("#who"), "| shared A:", pa.inner_text("#shared"), "| token diversi:", tok_of(ca) != tok_of(cb))
        nav(pa, "Collections", "ts-spike-coll"); nav(pb, "Collections", "ts-spike-coll")
        ta = pa.inner_text("body"); tb = pb.inner_text("body")
        print("A vede sub-01:", "sub-01" in ta, "| B vede sub-01:", "sub-01" in tb, "| B vede sub-02:", "sub-02" in tb)
        # stesso profilo browser = stessa cookie jar
        pb2 = ca.new_page(); pb2.goto("http://localhost:8081/", wait_until="networkidle"); pb2.wait_for_timeout(1500)
        print("Seconda scheda stesso profilo di A ->", pb2.inner_text("#who"), "(cookie girderToken condiviso tra schede)")
        # --- memoria per sessione
        base = mb(); ctxs = []
        for i in range(10):
            c = b.new_context(); p = c.new_page(); login(p, *U("BOB")); ctxs.append((c, p))
        print(f"MEM server trame con 12 client connessi: {mb():.0f} MiB (da {base:.0f}) -> ~{(mb()-base)/10:.1f} MiB/sessione")
        b.close()
finally:
    srv.terminate()
