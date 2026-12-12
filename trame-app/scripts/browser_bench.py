"""Latenza end-to-end nel browser (Playwright/Chromium) e prova multi-sessione.

Uso: python browser_bench.py <url> [n_scroll]
Misura: tempo al primo frame, tempo fra una rotella del mouse sulla vista assiale e il
frame successivo ricevuto (cattura il cambio di src dell'<img> RCA), poi apre una SECONDA
sessione sullo stesso server e verifica se le due sessioni condividono lo stato.
"""
import json
import statistics
import sys
import time

from playwright.sync_api import sync_playwright

HOOK = """() => { window.__frames = []; const imgs = [...document.querySelectorAll('img')];
  imgs.forEach((im, i) => new MutationObserver(() => window.__frames.push([i, performance.now()]))
    .observe(im, {attributes: true, attributeFilter: ['src']})); return imgs.length; }"""


def ms(l):
    return {"mediana": round(statistics.median(l), 1), "p95": round(sorted(l)[int(.95 * len(l))], 1), "n": len(l)}


def main(url, n=40):
    out = {}
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader"])
        pg = b.new_page(viewport={"width": 1500, "height": 900})
        t = time.time()
        pg.goto(url)
        pg.wait_for_selector("img", timeout=60000)
        pg.wait_for_function("document.querySelectorAll('img').length >= 3 && [...document.querySelectorAll('img')].every(i => i.src)")
        out["primo_frame_s"] = round(time.time() - t, 2)
        time.sleep(2)
        out["n_img"] = pg.evaluate(HOOK)
        # rotella sulla vista assiale (a sinistra): ogni evento cambia fetta -> nuovo frame
        pg.mouse.move(600, 450)
        lat = []
        for i in range(n):
            pg.evaluate("window.__frames = []")
            t0 = pg.evaluate("performance.now()")
            pg.mouse.wheel(0, 100 if i % 2 == 0 else -100)
            try:
                pg.wait_for_function("window.__frames.length > 0", timeout=5000)
            except Exception:
                continue
            lat.append(pg.evaluate("window.__frames[0][1]") - t0)
            time.sleep(0.15)
        out["rotella_assiale_ms"] = ms(lat) if lat else "nessun frame"
        # drag continuo: frame/s ricevuti
        pg.evaluate("window.__frames = []")
        pg.mouse.move(600, 450)
        pg.mouse.down()
        t0 = time.time()
        for i in range(60):
            pg.mouse.move(600 + (i % 30) * 3, 450 + (i % 20) * 3)  # W/L o pan secondo lo strumento attivo
            time.sleep(0.02)
        pg.mouse.up()
        time.sleep(0.5)
        fr = pg.evaluate("window.__frames.length")
        out["drag_frame_ricevuti"] = fr
        # seconda sessione: stato condiviso?
        pg2 = b.new_page(viewport={"width": 1500, "height": 900})
        t = time.time()
        pg2.goto(url)
        pg2.wait_for_function("document.querySelectorAll('img').length >= 3 && [...document.querySelectorAll('img')].every(i => i.src)", timeout=60000)
        out["seconda_sessione_primo_frame_s"] = round(time.time() - t, 2)
        time.sleep(2)
        pg2.evaluate(HOOK)
        pg2.evaluate("window.__frames = []")
        pg.mouse.move(600, 450)
        pg.mouse.wheel(0, 300)  # scorro nella sessione 1
        time.sleep(2)
        out["sessione2_riceve_frame_da_azione_sessione1"] = pg2.evaluate("window.__frames.length") > 0
        pg.screenshot(path="/out/sessione1.png")
        pg2.screenshot(path="/out/sessione2.png")
        b.close()
    print("RISULTATI " + json.dumps(out, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 40)
