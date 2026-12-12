"""The ops tools against a fake Kubernetes API. Run: bin/test test_ops_tools

run_kubectl: verbs, resources and flags become the right API path and query
(namespaces, -A, -l, logs' tail and container), secret values are refused
before any request, lists are compact rows, long output is cut with a note.
run_python: runs off the event loop, its output is bounded, a failure keeps
the printed output and the traceback's end. query_prometheus and list_alerts
against a fake Prometheus and Alertmanager: offered only when one is set,
instant and range queries in compact lines, query errors as text, active
alerts from both (deduplicated, Watchdog left out), recent ones with when they
resolved, an alert's rule with its expression. No network beyond localhost."""

import asyncio
import os
import pathlib
import tempfile
import time
from typing import Any, Dict

import testenv  # first: clean env, temp DB removed at exit, no .env (see testenv.py)
testenv.isolate("ops_tools_test")

from aiohttp import web
from aiohttp.test_utils import TestServer

from addons.ops import tools

failures = 0
requests = []  # (path, query, bearer)


def check(name: str, cond, detail="") -> None:
    global failures
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    failures += 0 if cond else 1


def pod(name: str, ns: str = "apps", waiting: str = "") -> dict:
    state = {"waiting": {"reason": waiting}} if waiting else {"running": {}}
    return {"metadata": {"name": name, "namespace": ns, "managedFields": [{"x": 1}]},
            "spec": {"nodeName": "node-1", "containers": [{"name": "app"}]},
            "status": {"phase": "Running", "startTime": "2026-11-20T10:00:00Z",
                       "containerStatuses": [{"ready": not waiting, "restartCount": 3 if waiting else 0,
                                              "state": state}]}}


async def api(request: web.Request) -> web.Response:
    requests.append((request.path, dict(request.query), request.headers.get("Authorization", "")))
    path = request.path
    if path.endswith("/log"):
        return web.Response(text="".join(f"line {i}\n" for i in range(5000)))
    if path == "/api/v1/namespaces/apps/pods/web-1":
        return web.json_response(pod("web-1"))
    if path in ("/api/v1/namespaces/apps/pods", "/api/v1/pods"):
        return web.json_response({"items": [pod("web-1"), pod("worker-1", "jobs", "CrashLoopBackOff")]})
    if path == "/apis/apps/v1/namespaces/apps/deployments":
        return web.json_response({"items": [{"metadata": {"name": f"d{i}"}, "spec": {"replicas": 1}, "status": {}}
                                            for i in range(400)]})
    return web.json_response({"message": "not found"}, status=404)


async def main() -> None:
    app = web.Application()
    app.router.add_get("/{tail:.*}", api)
    server = TestServer(app)
    await server.start_server()
    sa = pathlib.Path(tempfile.mkdtemp())
    (sa / "token").write_text("sa-test-token")
    (sa / "namespace").write_text("apps")
    tools.API_BASE = str(server.make_url("")).rstrip("/")
    tools.SA_TOKEN_PATH, tools.SA_NAMESPACE_PATH = str(sa / "token"), str(sa / "namespace")

    out = await tools.run_kubectl(None, "get pods")
    check("get pods: the pod's own namespace, the service account's token, compact rows",
          requests[-1][:1] == ("/api/v1/namespaces/apps/pods",) and requests[-1][2] == "Bearer sa-test-token"
          and out.splitlines()[0] == "2 pods in namespace 'apps':"
          and "web-1  Running  ready 1/1  restarts 0  node node-1" in out
          and "worker-1  CrashLoopBackOff  ready 0/1  restarts 3" in out, out)
    out = await tools.run_kubectl(None, "kubectl get po -A -l app=web")
    check("get po -A -l: every namespace, the label selector, rows with their namespace",
          requests[-1][:2] == ("/api/v1/pods", {"labelSelector": "app=web"}) and "jobs/worker-1" in out, (requests[-1], out))
    out = await tools.run_kubectl(None, "get pod/web-1")
    check("get pod/NAME: one row", out.startswith("web-1  Running"), out)
    out = await tools.run_kubectl(None, "get pod web-1 -o json")
    check("-o json: the object without managedFields", '"web-1"' in out and "managedFields" not in out, out[:200])
    out = await tools.run_kubectl(None, "logs web-1 -c app")
    check("logs: the last 200 lines by default, the container as a query",
          requests[-1][:2] == ("/api/v1/namespaces/apps/pods/web-1/log", {"tailLines": "200", "container": "app"})
          and out.startswith("Logs of pod 'web-1'"), requests[-1])
    out = await tools.run_kubectl(None, "logs web-1 --tail 5000")
    check("logs: long output keeps its end, with a note", out.rstrip().endswith("line 4999")
          and "[cut:" in out and len(out) < 12_000, out[:200])
    out = await tools.run_kubectl(None, "get deploy")
    check("get deploy: the apps API; a long list is cut with a count of the rest",
          requests[-1][0] == "/apis/apps/v1/namespaces/apps/deployments" and f"…and {400 - tools.MAX_LINES} more" in out
          and len(out) < 12_000, out[-200:])
    n = len(requests)
    out = await tools.run_kubectl(None, "logs deploy/web")
    check("logs: only from a pod, saying how to find it, without a request",
          out.startswith("Error: logs come from a pod") and len(requests) == n, out)
    n = len(requests)
    for command in ("get secret db -o yaml", "describe secret db", "get secrets -o json"):
        out = await tools.run_kubectl(None, command)
        check(f"'{command}': refused before any request", out.startswith("Error: secret values") and len(requests) == n, out)
    for command, error in (("delete pod web-1", "Error: Unsupported verb"), ("get spaceships", "Error: unknown resource"),
                           ("describe pod", "Error: 'describe' needs a name")):
        out = await tools.run_kubectl(None, command)
        check(f"'{command}': {error}", out.startswith(error) and len(requests) == n, out)
    out = await tools.run_kubectl(None, "get pod nope")
    check("a missing object: an error naming it and the namespace",
          out == "Error: pods 'nope' not found in namespace 'apps'.", out)
    await server.close()

    # run_python: off the event loop, bounded.
    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.05)
            ticks += 1

    t = asyncio.create_task(ticker())
    started = time.monotonic()
    out = await tools.run_python(None, "import time; time.sleep(0.6); print('x' * 50000)")
    t.cancel()
    check("run_python: the event loop keeps running meanwhile", ticks >= 5 and time.monotonic() - started >= 0.6, ticks)
    check("run_python: long output is cut with a note", out.startswith("x" * 100) and "[cut: 50,000 characters" in out
          and len(out) < 12_000, out[-100:])
    out = await tools.run_python(None, "print('half way')\nraise ValueError('boom')")
    check("run_python: a failure keeps the output and the traceback",
          out.startswith("Error: exit code 1.") and "half way" in out and "ValueError: boom" in out, out)
    out = await tools.run_python(None, "import os; print(sorted(os.environ))")
    check("run_python: the child sees only its minimal environment", "CREDENTIALS_KEY" not in out
          and "API_TOKEN" not in out and "PATH" in out, out)


NOW = time.time()
CERT = {"alertname": "CertExpiring", "cluster": "home", "severity": "warning"}
OCI = {"alertname": "PodNotReady", "cluster": "oci", "namespace": "apps", "pod": "web-1", "severity": "warning"}
OLD = {"alertname": "BackupFailed", "cluster": "home", "severity": "critical"}


def alerts_series(labels: Dict[str, Any], state: str) -> Dict[str, Any]:
    return {"metric": {"__name__": "ALERTS", "alertstate": state, **labels}, "value": [NOW, "1"]}


async def metrics_api(request: web.Request) -> web.Response:
    requests.append((request.path, dict(request.query), ""))
    q = request.query.get("query", "")
    if request.path == "/api/v2/alerts":
        return web.json_response([
            {"labels": CERT, "annotations": {"summary": "Certificate expires soon.", "description": "Renew it."},
             "startsAt": "2026-12-12T00:00:00Z", "status": {"state": "active", "silencedBy": [], "inhibitedBy": []}},
            {"labels": {"alertname": "Watchdog"}, "annotations": {}, "startsAt": "2026-12-01T00:00:00Z",
             "status": {"state": "active", "silencedBy": [], "inhibitedBy": []}},
            {"labels": {"alertname": "InfoInhibitor"}, "annotations": {}, "startsAt": "2026-12-01T00:00:00Z",
             "status": {"state": "active", "silencedBy": [], "inhibitedBy": []}}])
    if request.path == "/api/v1/rules":
        return web.json_response({"status": "success", "data": {"groups": [{"name": "certs", "rules": [
            {"name": "CertExpiring", "query": "cert_expiry_seconds < 604800", "duration": 300, "state": "firing",
             "labels": {"severity": "warning"}, "annotations": {"summary": "Certificate expires soon."}}]}]}})
    if q.startswith("sum by (("):
        return web.json_response({"status": "error", "error": "parse error: unexpected \"(\""}, status=400)
    if request.path == "/api/v1/query" and q.startswith("ALERTS"):
        series = [alerts_series(CERT, "firing"), alerts_series(OCI, "pending")] + [
            alerts_series({"alertname": "AppOutOfSync", "cluster": "home", "name": f"app{i:02d}", "severity": "warning"},
                          "pending") for i in range(30)]
        return web.json_response({"status": "success", "data": {"resultType": "vector", "result": [
            s for s in series if "alertname=" not in q or f'alertname="{s["metric"]["alertname"]}"' in q]}})
    if request.path == "/api/v1/query_range" and q.startswith("ALERTS"):
        start = float(request.query["start"])
        return web.json_response({"status": "success", "data": {"resultType": "matrix", "result": [
            {"metric": {"__name__": "ALERTS", "alertstate": "firing", **OLD},
             "values": [[start + 3600, "1"], [start + 7200, "1"]]},
            {"metric": {"__name__": "ALERTS", "alertstate": "firing", **CERT}, "values": [[NOW - 600, "1"], [NOW, "1"]]}]}})
    if request.path == "/api/v1/query":
        return web.json_response({"status": "success", "data": {"resultType": "vector", "result": [
            {"metric": {"cluster": "home"}, "value": [NOW, "28"]}, {"metric": {"cluster": "oci"}, "value": [NOW, "0.123456"]}]}})
    if request.path == "/api/v1/query_range":
        return web.json_response({"status": "success", "data": {"resultType": "matrix", "result": [
            {"metric": {"cluster": "home"}, "values": [[NOW - 3600 + 60 * i, str(i)] for i in range(61)]}]}})
    return web.json_response({"status": "error", "error": "not found"}, status=404)


async def metrics() -> None:
    check("prometheus tools: not offered while neither address is set",
          not tools._has_metrics(None) and (await tools.query_prometheus(None, "up")).startswith("Error: no Prometheus"))
    app = web.Application()
    app.router.add_get("/{tail:.*}", metrics_api)
    server = TestServer(app)
    await server.start_server()
    base = str(server.make_url("")).rstrip("/")
    os.environ["PROMETHEUS_URL"], os.environ["ALERTMANAGER_URL"] = base, base + "/"
    check("prometheus tools: offered once an address is set (env)", tools._has_metrics(None))

    out = await tools.query_prometheus(None, "sum by (cluster) (up)")
    check("query_prometheus: an instant query, one line per series", requests[-1][0] == "/api/v1/query"
          and out == '2 series:\n{cluster="home"} 28\n{cluster="oci"} 0.1235', out)
    out = await tools.query_prometheus(None, "sum by (cluster) (up)", minutes=60)
    q = requests[-1][1]
    check("query_prometheus minutes: a range query over that span; min, max, last and a few samples",
          requests[-1][0] == "/api/v1/query_range" and float(q["end"]) - float(q["start"]) == 3600
          and int(q["step"]) == 30 and "min 0 max 60 last 60" in out and " ago 60" in out
          and out.count(" ago ") <= tools.SHOWN_POINTS, (q, out))
    out = await tools.query_prometheus(None, "sum by ((")
    check("query_prometheus: Prometheus's error comes back as text", out.startswith("Error: HTTP 400")
          and "parse error" in out, out)

    out = await tools.list_alerts(None)
    check("list_alerts: Alertmanager's alert with its summary, another cluster's from Prometheus once, no Watchdog / InfoInhibitor",
          out.startswith("Active now (32):") and "CertExpiring [firing] {" in out and " since " in out and "Certificate expires soon." in out
          and out.count("CertExpiring") == 1 and 'PodNotReady [pending] {cluster="oci"' in out and "Watchdog" not in out
          and "InfoInhibitor" not in out and "Fired in the last" not in out, out)
    check("list_alerts: 30 series of one alert are one line (count, shared labels, the names that differ)",
          '- AppOutOfSync [pending] ×30 {cluster="home", severity="warning"}: name = app00, app01' in out
          and "…10 more" in out and out.count("AppOutOfSync") == 1, out)
    out = await tools.list_alerts(None, hours=24)
    check("list_alerts hours: what fired in the window, resolved or still firing, newest first",
          "Fired in the last 24 h (2" in out and out.index("CertExpiring {") < out.index("BackupFailed {")
          and "and is still firing" in out and "BackupFailed" in out and ", resolved 22h ago" in out, out)
    out = await tools.list_alerts(None, alertname="CertExpiring")
    check("list_alerts alertname: only that alert, its description and its rule's expression",
          "PodNotReady" not in out and "Renew it." in out and "expr: cert_expiry_seconds < 604800" in out
          and "for 300s" in out, out)
    out = await tools.list_alerts(None, alertname="Nope")
    check("list_alerts: an unknown rule says where to look", "Nothing is firing" in out and "No rule named Nope" in out, out)
    await server.close()
    out = await tools.list_alerts(None)
    check("list_alerts: an unreachable server is an error line, not an exception",
          "Error: Alertmanager: cannot reach" in out and "Error: Prometheus: cannot reach" in out, out)
    del os.environ["PROMETHEUS_URL"], os.environ["ALERTMANAGER_URL"]


if __name__ == "__main__":
    asyncio.run(main())
    asyncio.run(metrics())
    raise SystemExit(1 if failures else 0)
