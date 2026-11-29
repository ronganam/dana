"""The cameras addon's dashboard widget (docs/dashboard.md): ``cameras``, one
camera of the user's Frigate live (WebRTC through ``/api/frigate/webrtc/{camera}``)
with its latest events at the large size. Drawn by ``web/widget.js``."""

from typing import Any, Dict, List

from core.addons import Field, WidgetContext, store
from core.users import User
from addons.cameras import client
from addons.cameras.addon import addon
from addons.cameras.config import ADDON

# How many recent events the large size shows beside the picture.
WIDGET_EVENTS = 3


async def camera_choices(user: User) -> List[Dict[str, str]]:
    """The user's Frigate cameras, to pick one."""
    found = await client.cameras(store.require(user, ADDON))
    return [{"value": c["name"], "label": c["title"]} for c in found["cameras"]]


@addon.widget("cameras", title="Camera", script="widget.js", icon="cctv", refresh=15,
              sizes=("large", "medium"),
              settings=(Field("camera", "The Frigate camera to show", default="", required=False, label="Camera",
                              help="Empty: the first camera.", placeholder="front_door"),),
              choices={"camera": camera_choices},
              description="A camera live, with its latest events at the large size")
async def camera_widget(user: User, ctx: WidgetContext) -> Dict[str, Any]:
    """``camera`` (its Frigate name), ``title``, ``webrtc`` (the signaling path of
    the stream to play: the main one at the large size, else its sub stream),
    ``events`` (newest first, the large size only; each as
    ``GET /api/frigate/events/{camera}`` gives it), ``server_time`` and ``error``
    (``frigate_unavailable`` / ``bad_camera``: no camera of that name) when there is one.
    The setting matches a camera by name, stream or title in any case; empty: the first camera."""
    conn = store.require(user, ADDON)
    wanted = (ctx.settings.get("camera") or "").strip()
    empty = {"camera": None, "title": None, "webrtc": None, "events": [], "server_time": None}
    try:
        cam = client.find_camera(await client.cameras(conn), wanted)
    except client.FrigateError:
        return {**empty, "error": "frigate_unavailable"}
    if cam is None:
        return {**empty, "error": "bad_camera"} if wanted else empty
    name = cam["name"]
    main = name if name in cam["streams"] else cam["streams"][0]
    stream = main if ctx.size == "large" else cam["pip_stream"]
    out: Dict[str, Any] = {"camera": name, "title": cam["title"], "webrtc": f"/api/frigate/webrtc/{stream}",
                           "events": [], "server_time": None}
    if ctx.size == "large":
        try:
            found = await client.events(conn, name, WIDGET_EVENTS)
        except client.FrigateError:
            out["error"] = "frigate_unavailable"
        else:
            out["events"], out["server_time"] = found["events"], found["server_time"]
    return out
