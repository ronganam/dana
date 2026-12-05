package io.github.ronganam.dana

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import io.github.ronganam.dana.data.camera.CameraShots

/**
 * The power-button sheet's photo "+": the sheet runs in the `:session`
 * process with no activity to take a result, so it hides and opens this
 * invisible activity (main process), which asks the system camera
 * ([CameraShots], no CAMERA permission) or the photo picker, then brings the
 * sheet back with the photo for the next message
 * ([DanaVoiceInteractionService.reopenWithPhoto]); backing out brings it
 * back empty.
 */
class SheetPhotoActivity : ComponentActivity() {
    private var shot: Uri? = null

    private val camera = registerForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
        back(if (ok) shot else null)
    }
    private val gallery = registerForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri -> back(uri) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        shot = savedInstanceState?.getString(KEY_SHOT)?.let(Uri::parse)
        if (savedInstanceState != null) return
        if (intent.getBooleanExtra(EXTRA_CAMERA, true)) {
            val uri = CameraShots.newShot(this) ?: return back(null)
            shot = uri
            try {
                camera.launch(uri)
            } catch (_: ActivityNotFoundException) {
                Toast.makeText(this, R.string.toast_no_camera, Toast.LENGTH_SHORT).show()
                back(null)
            }
        } else {
            gallery.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        shot?.let { outState.putString(KEY_SHOT, it.toString()) }
    }

    private fun back(photo: Uri?) {
        DanaVoiceInteractionService.reopenWithPhoto(photo?.toString(), intent.getStringExtra(EXTRA_SURFACE))
        finish()
        @Suppress("DEPRECATION")
        overridePendingTransition(0, 0)
    }

    companion object {
        private const val KEY_SHOT = "shot"
        private const val EXTRA_CAMERA = "camera"
        private const val EXTRA_SURFACE = "surface"

        fun intent(context: Context, camera: Boolean, surface: String): Intent =
            Intent(context, SheetPhotoActivity::class.java)
                .putExtra(EXTRA_CAMERA, camera)
                .putExtra(EXTRA_SURFACE, surface)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_ANIMATION)
    }
}
