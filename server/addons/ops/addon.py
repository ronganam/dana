"""The ``ops`` addon (Ops)."""

from core.addons import ADDRESS, Addon, Field, Need, Touches

# Admin only (core/access.py: AccessLevel.ops), and never turned on by itself:
# an admin connects it on purpose (Addons page, bin/dana addons connect).
addon = Addon("ops", modules=("news",), order=160, requires="ops", title="Ops", icon="terminal",
              needs=(Need("hardware", "Dana running in Kubernetes, with a service account allowed to read", "run_kubectl calls the cluster's API with it"),
                     Need("hardware", "a Prometheus and an Alertmanager Dana's server can reach",
                          "query_prometheus and list_alerts read them", optional=True)),
              touches=Touches(hosts=("the Kubernetes API server", "your Prometheus and Alertmanager"), acts_outside=True),
              description="Read-only kubectl, Prometheus and alerts, and Python run on the server (asks first; not a sandbox)",
              features=("Looks at the cluster with read-only kubectl",
                        "Answers what is firing and investigates an alert with Prometheus queries, when asked",
                        "Runs Python on the server (asks first)"),
              examples=("What's firing?", "Investigate the alert KubePodCrashLooping"),
              server_settings=(
                  Field("prometheus_url", "Prometheus base URL: PromQL queries, and the alerts every cluster it holds fires",
                        type=ADDRESS, required=False, env="PROMETHEUS_URL", label="Prometheus address",
                        placeholder="http://prometheus.monitoring:9090"),
                  Field("alertmanager_url", "Alertmanager base URL: active alerts with their summaries and silences",
                        type=ADDRESS, required=False, env="ALERTMANAGER_URL", label="Alertmanager address",
                        placeholder="http://alertmanager.monitoring:9093"),
              ))
