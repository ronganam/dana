package io.github.ronganam.dana.wear.data

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.util.Log
import androidx.wear.remote.interactions.RemoteActivityHelper
import kotlinx.coroutines.suspendCancellableCoroutine
import java.net.URLEncoder
import java.util.concurrent.Executors
import kotlin.coroutines.resume

/**
 * "Open on phone": starts the phone app on a conversation through
 * [RemoteActivityHelper] (`dana://thread` for the shared thread,
 * `dana://thread/<session id>` for another one; the phone's `MainActivity`
 * handles the link). The phone shows it as soon as it is unlocked.
 */
object PhoneHandoff {
    private const val TAG = "PhoneHandoff"
    private val executor by lazy { Executors.newSingleThreadExecutor() }

    /** The link the phone opens for [sessionId] (the shared thread when blank or `main`). */
    fun threadLink(sessionId: String?): String =
        "dana://thread" + (sessionId?.takeIf { it.isNotBlank() && it != "main" }?.let { "/" + URLEncoder.encode(it, "UTF-8").replace("+", "%20") } ?: "")

    /** Opens [sessionId] on the paired phone; false when no phone took it. */
    suspend fun openThread(context: Context, sessionId: String? = null): Boolean = open(context, threadLink(sessionId))

    /** Opens what Dana suggests on the paired phone, at [id]. */
    suspend fun openIdea(context: Context, id: String): Boolean = open(context, "dana://ideas/" + Uri.encode(id))

    /** Opens a link the phone app sent with a card: the way somewhere, or a page. */
    suspend fun openLink(context: Context, link: String): Boolean = open(context, link)

    private suspend fun open(context: Context, link: String): Boolean {
        val app = context.applicationContext
        val node = PhoneNode.await(app) ?: return false
        val intent = Intent(Intent.ACTION_VIEW)
            .addCategory(Intent.CATEGORY_BROWSABLE)
            .setData(Uri.parse(link))
        val future = runCatching { RemoteActivityHelper(app, executor).startRemoteActivity(intent, node) }
            .onFailure { Log.w(TAG, "Couldn't open on the phone", it) }
            .getOrNull() ?: return false
        return suspendCancellableCoroutine { cont ->
            future.addListener({
                val ok = runCatching { future.get() }.onFailure { Log.w(TAG, "The phone didn't open it", it) }.isSuccess
                if (cont.isActive) cont.resume(ok)
            }, executor)
        }
    }
}
