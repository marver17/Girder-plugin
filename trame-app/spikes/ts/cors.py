"""Spike TS: imposta/ripristina le impostazioni CORS di Girder (admin da env). Uso: cors.py set <origin> | restore"""
import json, os, sys, requests
A = os.environ.get("GIRDER_API", "http://girder-dev:8080/api/v1")
KEYS = ["core.cors.allow_origin", "core.cors.allow_methods", "core.cors.allow_headers", "core.cors.expose_headers"]
SAVE = "/out/cors_old.json"
tok = requests.get(A + "/user/authentication", auth=(os.environ["GIRDER_ADMIN_LOGIN"], os.environ["GIRDER_ADMIN_PASSWORD"])).json()["authToken"]["token"]
H = {"Girder-Token": tok}
get = lambda k: requests.get(A + "/system/setting", params={"key": k}, headers=H).json()
put = lambda k, v: requests.put(A + "/system/setting", data={"list": json.dumps([{"key": k, "value": v}])}, headers=H)
if sys.argv[1] == "set":
    old = {k: get(k) for k in KEYS}; print("attuali:", old)
    if not os.path.exists(SAVE): json.dump(old, open(SAVE, "w"))
    put("core.cors.allow_origin", sys.argv[2]); put("core.cors.allow_headers", old["core.cors.allow_headers"] + ", Girder-Token, Girder-Authorization, Girder-OTP")
    print("impostati:", {k: get(k) for k in KEYS})
else:
    old = json.load(open(SAVE))
    for k, v in old.items(): put(k, v)
    print("ripristinati:", {k: get(k) for k in KEYS}); os.remove(SAVE)
