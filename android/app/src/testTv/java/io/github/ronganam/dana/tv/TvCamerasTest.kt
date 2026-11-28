package io.github.ronganam.dana.tv

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The camera picker's addresses: what the server lists, and where new cameras play from. */
class TvCamerasTest {
    private val catalog = TvCameras.parse(JSONObject("""
        {"rtsp_host": "frigate.local", "rtsp_port": 8554, "cameras": [
          {"name": "porch", "title": "Porch", "streams": ["porch", "porch_sub"], "pip_stream": "porch_sub"},
          {"name": "yard", "title": "", "streams": ["yard"]}
        ]}
    """))

    private fun settings(rtspBase: String = "", cameras: List<Camera> = emptyList()) = TvSettings(
        favorites = emptyList(), entities = emptyList(), cameras = cameras, bindings = emptyList(),
        pipCorner = Corner.BOTTOM_RIGHT, pipScale = 0.32f, homeOverride = true, rtspBase = rtspBase,
    )

    @Test fun parsesTheServersList() {
        assertEquals(2, catalog.cameras.size)
        assertEquals("porch_sub", catalog.cameras[0].pipStream)
        // No title or small-window stream: the name and the first stream.
        assertEquals("yard", catalog.cameras[1].title)
        assertEquals("yard", catalog.cameras[1].pipStream)
    }

    @Test fun rtspBaseComesFromSettingsThenCamerasThenFrigate() {
        assertEquals("rtsp://frigate.local:8554", TvCameras.rtspBase(settings(), catalog))
        val known = Camera("ptz", "PTZ", "rtsp://cams.example:8554/ptz_sub", null)
        assertEquals("rtsp://cams.example:8554", TvCameras.rtspBase(settings(cameras = listOf(known)), catalog))
        assertEquals("rtsp://10.0.0.5:8554", TvCameras.rtspBase(settings("rtsp://10.0.0.5:8554/", listOf(known)), catalog))
        assertNull(TvCameras.rtspBase(settings(), null))
    }

    @Test fun aPickedCameraPlaysItsSmallStream() {
        val cam = TvCameras.cameraFor(catalog.cameras[0], "rtsp://frigate.local:8554", "camera.porch")
        assertEquals("rtsp://frigate.local:8554/porch_sub", cam.url)
        assertEquals("porch", cam.id)
        assertEquals("porch_sub", TvCameras.streamOf(cam.url))
        assertNull(TvCameras.baseOf("http://x/y"))
    }
}
