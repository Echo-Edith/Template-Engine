import os, sys, io, pathlib, contextlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
for k in ("MONGO_URI", "MONGODB_URI", "MONGO_URL"): os.environ.pop(k, None)
os.environ.setdefault("SESSION_SECRET", "test"); os.environ.setdefault("DISCORD_CLIENT_ID", "1"); os.environ.setdefault("DISCORD_CLIENT_SECRET", "s")
import keep_alive as K

app = K.app
secret = "mongodb+srv://admin:hunter2@cluster0.abc.mongodb.net"

@app.route("/api/_test_boom")
def _boom(): raise RuntimeError(secret)
@app.route("/_test_page_boom")
def _page_boom(): raise RuntimeError(secret)
@app.route("/api/_test_abort")
def _abort(): K.abort(403, description="Staff only.")

c = app.test_client()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    r = c.get("/api/_test_boom"); p = c.get("/_test_page_boom")
log = buf.getvalue()
j = r.get_json()
assert r.status_code == 500 and j["success"] is False and len(j["ref"]) == 6 and j["ref"] in j["error"], j
assert "hunter2" not in r.get_data(as_text=True) and "mongodb" not in r.get_data(as_text=True)      # the visitor never sees the error text
assert p.status_code == 500 and "Reference:" not in p.get_data(as_text=True) and "reference" in p.get_data(as_text=True) and "hunter2" not in p.get_data(as_text=True)
assert f"ref={j['ref']}" in log and "RuntimeError" in log and "/api/_test_boom" in log and "[Website Error]" in log
print("crash ok")

# a normal "not found" or "forbidden" keeps its status, and an API address answers in JSON
r = c.get("/api/does-not-exist"); j = r.get_json()
assert r.status_code == 404 and j["success"] is False and j["error"], (r.status_code, r.get_data(as_text=True)[:80])
r = c.get("/api/_test_abort"); assert r.status_code == 403 and r.get_json() == {"success": False, "error": "Staff only."}
r = c.get("/page-that-does-not-exist"); assert r.status_code == 404 and "<" in r.get_data(as_text=True)        # an ordinary page keeps its normal 404 page
r = c.post("/api/_test_boom"); assert r.status_code == 405 and r.get_json()["success"] is False
print("http errors ok")
print("WEB ERRORS TESTS PASSED")
