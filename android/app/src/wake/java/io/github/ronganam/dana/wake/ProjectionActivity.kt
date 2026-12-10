package io.github.ronganam.dana.wake

import android.app.Activity
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.os.Bundle
import android.util.Log

/**
 * Invisible: asks Android for a media projection (playback capture of what the TV
 * plays, for [EchoReference]) and hands the answer to [EchoCaptureService]. With the
 * app's `PROJECT_MEDIA` app-op allowed the system answers at once, no dialog.
 */
class ProjectionActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        try {
            @Suppress("DEPRECATION")
            startActivityForResult(getSystemService(MediaProjectionManager::class.java).createScreenCaptureIntent(), REQUEST)
        } catch (e: Exception) {
            Log.w("EchoReference", "No media projection", e)
            finish()
        }
    }

    @Deprecated("Activity result API is not used in this one-shot activity")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQUEST && resultCode == RESULT_OK && data != null) {
            EchoCaptureService.start(this, resultCode, data)
        } else {
            Log.i("EchoReference", "Projection refused ($resultCode)")
        }
        finish()
        @Suppress("DEPRECATION")
        overridePendingTransition(0, 0)
    }

    private companion object {
        const val REQUEST = 1
    }
}
