package io.github.ronganam.dana.tv

import android.content.Context
import io.github.ronganam.dana.data.network.HttpClients
import io.github.ronganam.dana.data.network.ServerConfig
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.Request
import org.json.JSONObject
import java.io.IOException

/** A Frigate camera as the server's `GET /api/cameras` lists it. */
data class FrigateCamera(val name: String, val title: String, val streams: List<String>, val pipStream: String)

/** The server's camera list and where go2rtc's RTSP restream listens (Frigate's host). */
data class CameraCatalog(val rtspHost: String, val rtspPort: Int, val cameras: List<FrigateCamera>)

/**
 * The camera picker's source: the cameras of the Frigate connected on the server
 * (the `cameras` add-on), so a camera is added by choosing it, not by typing its
 * RTSP address. The address is go2rtc's restream, `<rtsp base>/<stream>`.
 */
object TvCameras {
    suspend fun catalog(context: Context): CameraCatalog = withContext(Dispatchers.IO) {
        val server = ServerConfig.load(context)
        val req = Request.Builder().url(server.url + "/api/cameras")
        server.token.takeIf { it.isNotEmpty() }?.let { req.header("Authorization", "Bearer $it") }
        HttpClients.base.newCall(req.build()).execute().use { r ->
            val body = r.body.string()
            if (r.code == 403) throw IOException("Cameras aren't set up on the Dana server (the Cameras add-on, with your Frigate address)")
            if (!r.isSuccessful) throw IOException(runCatching { JSONObject(body).optString("error") }.getOrNull()?.ifBlank { null } ?: "HTTP ${r.code}")
            parse(JSONObject(body))
        }
    }

    fun parse(o: JSONObject): CameraCatalog {
        val arr = o.optJSONArray("cameras")
        val cams = (0 until (arr?.length() ?: 0)).map { i ->
            val c = arr!!.getJSONObject(i)
            val streams = c.optJSONArray("streams")?.let { s -> List(s.length()) { s.getString(it) } } ?: emptyList()
            FrigateCamera(c.getString("name"), c.optString("title").ifBlank { c.getString("name") }, streams,
                c.optString("pip_stream").ifBlank { streams.firstOrNull() ?: c.getString("name") })
        }
        return CameraCatalog(o.optString("rtsp_host"), o.optInt("rtsp_port", 8554), cams)
    }

    /**
     * The RTSP base new cameras use: the one set in Settings, else the host of a
     * camera already added (it is known to play), else Frigate's host from the server.
     */
    fun rtspBase(settings: TvSettings, catalog: CameraCatalog?): String? {
        settings.rtspBase.trim().trimEnd('/').takeIf { it.isNotEmpty() }?.let { return it }
        settings.cameras.firstNotNullOfOrNull { baseOf(it.url) }?.let { return it }
        return catalog?.rtspHost?.takeIf { it.isNotBlank() }?.let { "rtsp://$it:${catalog.rtspPort}" }
    }

    /** `rtsp://host:port` of a camera URL, or null when it isn't RTSP. */
    fun baseOf(url: String): String? {
        val m = Regex("^(rtsps?://[^/]+)/").find(url.trim()) ?: return null
        return m.groupValues[1]
    }

    /** The go2rtc stream a camera URL plays (its last path segment). */
    fun streamOf(url: String): String = url.trim().substringAfterLast('/').substringBefore('?')

    /** A new camera for [cam]: its small-window stream, named like Frigate names it. */
    fun cameraFor(cam: FrigateCamera, base: String, snapshotEntity: String?) = Camera(
        id = cam.name, name = cam.title, url = "$base/${cam.pipStream}", snapshotEntity = snapshotEntity,
    )
}
