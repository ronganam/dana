package io.github.ronganam.dana.ui.components

import android.content.ActivityNotFoundException
import android.net.Uri
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.outlined.PhotoCamera
import androidx.compose.material.icons.outlined.PhotoLibrary
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.core.net.toUri
import io.github.ronganam.dana.R
import io.github.ronganam.dana.data.camera.CameraShots

/**
 * The ask bar's "+": a menu with Take a photo (the system camera) and
 * Choose a photo (the photo picker); what comes back waits above the field
 * and goes with the next message (`message_with_image`).
 */
@Composable
fun PhotoButton(
    onTakePhoto: () -> Unit,
    onChoosePhoto: () -> Unit,
    tint: Color,
    modifier: Modifier = Modifier,
    size: Dp = 48.dp,
    icon: ImageVector = Icons.Filled.Add
) {
    var open by rememberSaveable { mutableStateOf(false) }
    Box(modifier) {
        IconButton(onClick = { open = true }, modifier = Modifier.size(size)) {
            Icon(icon, contentDescription = "Add a photo", tint = tint)
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            DropdownMenuItem(
                text = { Text("Take a photo") },
                leadingIcon = { Icon(Icons.Outlined.PhotoCamera, contentDescription = null) },
                onClick = { open = false; onTakePhoto() }
            )
            DropdownMenuItem(
                text = { Text("Choose a photo") },
                leadingIcon = { Icon(Icons.Outlined.PhotoLibrary, contentDescription = null) },
                onClick = { open = false; onChoosePhoto() }
            )
        }
    }
}

/**
 * Take a photo with the system camera app (`ACTION_IMAGE_CAPTURE` into a
 * [CameraShots] file; no CAMERA permission) through the hosting activity;
 * [onTaken] gets it when the camera says it was taken. Returns the launcher.
 */
@Composable
fun rememberTakePhoto(onTaken: (Uri) -> Unit): () -> Unit {
    val context = LocalContext.current
    // Kept across the camera app's turn (the activity may be recreated meanwhile).
    var pending by rememberSaveable { mutableStateOf<String?>(null) }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
        val uri = pending?.toUri()
        pending = null
        if (ok && uri != null) onTaken(uri)
    }
    return {
        val uri = CameraShots.newShot(context)
        if (uri != null) {
            pending = uri.toString()
            try {
                launcher.launch(uri)
            } catch (_: ActivityNotFoundException) {
                pending = null
                Toast.makeText(context, R.string.toast_no_camera, Toast.LENGTH_SHORT).show()
            }
        }
    }
}
