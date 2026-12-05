package io.github.ronganam.dana.data.camera

import android.content.Context
import android.net.Uri
import android.util.Log
import androidx.core.content.FileProvider
import java.io.File
import java.util.UUID

/**
 * Photos taken for a message ("Take a photo" in the ask bar and the
 * power-button sheet). The system camera app writes the picture into a file
 * of ours it gets as a content URI (`FileProvider`, `cache/camera/`), so no
 * CAMERA permission is needed (the app declares none: declaring it would make
 * the capture intent require it). Shots older than a day are cleared.
 */
object CameraShots {
    private const val TAG = "CameraShots"
    private const val DIR = "camera"
    private const val KEEP_MS = 24 * 60 * 60_000L

    /** A new, empty file for the camera to fill, as the URI to hand it; null when it can't be made. */
    fun newShot(context: Context): Uri? = runCatching {
        val dir = File(context.cacheDir, DIR).apply { mkdirs() }
        val cutoff = System.currentTimeMillis() - KEEP_MS
        dir.listFiles()?.filter { it.lastModified() < cutoff }?.forEach { it.delete() }
        val file = File(dir, "${UUID.randomUUID()}.jpg")
        FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file)
    }.onFailure { Log.w(TAG, "Couldn't make a file for the photo", it) }.getOrNull()
}
