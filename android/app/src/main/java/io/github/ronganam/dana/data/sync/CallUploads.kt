package io.github.ronganam.dana.data.sync

import io.github.ronganam.dana.data.network.ServerConfig
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.Data
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.ForegroundInfo
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import io.github.ronganam.dana.data.network.ApiException
import io.github.ronganam.dana.ui.viewmodels.Texts
import kotlinx.coroutines.CancellationException
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit
import io.github.ronganam.dana.R

/**
 * Call-recording uploads.
 *
 * - [CallUploadStore] remembers which recordings were already handled, on
 *   disk, so the next scan of the recordings folder doesn't re-notify old calls.
 * - [CallUploadWorker] does the upload through WorkManager: it waits for a
 *   network, retries with backoff when the server is unreachable, and survives
 *   the app being killed.
 * - Failure notifications carry a Retry action ([CallUploadReceiver]).
 */
object CallUploads {
    private const val TAG = "CallUploads"
    const val CHANNEL_ID = "call_observer_channel"
    private const val MAX_AUTOMATIC_ATTEMPTS = 5

    const val KEY_PATH = "path"
    const val KEY_CONTACT = "contact"
    const val KEY_TIMESTAMP = "timestamp"
    const val KEY_DURATION = "duration"
    const val KEY_DIRECTION = "direction"
    const val KEY_NUMBER = "number"

    fun ensureChannel(context: Context) {
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (nm.getNotificationChannel(CHANNEL_ID) != null) return
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, context.getString(R.string.channel_call_recordings), NotificationManager.IMPORTANCE_DEFAULT)
                .apply { description = context.getString(R.string.channel_call_recordings_description) }
        )
    }

    /** Queue [meta]'s file for upload. [replace] restarts a failed/finished attempt. */
    fun enqueue(context: Context, meta: RecordingMeta, replace: Boolean = false) {
        val app = context.applicationContext
        val file = meta.file
        CallUploadStore.queue(app, meta)
        val network = if (CallUploadSettings.wifiOnly(app)) NetworkType.UNMETERED else NetworkType.CONNECTED
        val request = OneTimeWorkRequestBuilder<CallUploadWorker>()
            .setInputData(workDataOf(*fields(meta)))
            .setConstraints(Constraints.Builder().setRequiredNetworkType(network).build())
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 1, TimeUnit.MINUTES)
            .addTag(TAG)
            .build()
        WorkManager.getInstance(app).enqueueUniqueWork(
            workName(file.name),
            if (replace) ExistingWorkPolicy.REPLACE else ExistingWorkPolicy.KEEP,
            request
        )
        Log.i(TAG, "Queued upload of ${file.name}")
    }

    /** Paired again as the same user: what waited for that is uploaded ([Outcome.Unpaired]). */
    fun resume(context: Context) {
        runCatching { CallUploadStore.queued(context).forEach { enqueue(context, it) } }
            .onFailure { Log.w(TAG, "Couldn't queue the waiting recordings", it) }
    }

    /** [meta] as the upload's input and the buttons' intents carry it. */
    internal fun fields(meta: RecordingMeta): Array<Pair<String, Any?>> = arrayOf(
        KEY_PATH to meta.file.absolutePath, KEY_CONTACT to meta.contact, KEY_TIMESTAMP to meta.timestamp,
        KEY_DURATION to meta.durationSeconds, KEY_DIRECTION to meta.direction, KEY_NUMBER to meta.phoneNumber
    )

    /** The upload's input read back; null without a file. */
    internal fun metaOf(data: Data): RecordingMeta? = RecordingMeta(
        File(data.getString(KEY_PATH) ?: return null), data.getString(KEY_CONTACT) ?: "Unknown", data.getString(KEY_TIMESTAMP) ?: "",
        data.getInt(KEY_DURATION, 0), data.getString(KEY_DIRECTION), data.getString(KEY_NUMBER)
    )

    /** What one upload attempt of a recording came to ([send]). */
    sealed interface Outcome {
        /** The server has it: marked UPLOADED, the local copy released. */
        data class Uploaded(val callId: String, val status: String) : Outcome
        /** A 4xx: sending the same file again won't help. */
        data object Rejected : Outcome
        /** This phone must be paired again first; the recording waits for that ([resume]). */
        data object Unpaired : Outcome
        /** Unreachable or a server error: worth trying again later. */
        data class Unreachable(val reason: String) : Outcome
        /** Anything else (unreadable file, a bug). */
        data class Failed(val reason: String) : Outcome
    }

    /**
     * Upload [meta]'s file once (the code every upload path shares: the
     * per-call [CallUploadWorker] and the backlog [PastRecordingsWorker]).
     * On success the recording is marked UPLOADED and its copy released;
     * the caller decides what any other outcome means.
     */
    suspend fun send(context: Context, meta: RecordingMeta): Outcome {
        val file = meta.file
        val config = ServerConfig.load(context)
        if (!config.isConfigured) return Outcome.Unpaired
        return try {
            val result = config.api().calls.upload(
                file, meta.contact, "Me", meta.timestamp,
                durationSeconds = meta.durationSeconds, direction = meta.direction, phoneNumber = meta.phoneNumber
            ) ?: return Outcome.Rejected
            CallUploadStore.mark(context, file.name, CallUploadStore.State.UPLOADED, file.absolutePath, meta.contact, meta.timestamp)
            RecordingsFolder.release(context, file)
            Outcome.Uploaded(result.id.orEmpty(), result.status.orEmpty())
        } catch (e: CancellationException) {
            throw e
        } catch (e: IOException) {
            Outcome.Unreachable(Texts.of(context).reason(e))
        } catch (e: ApiException) {
            if (e.code == 401) Outcome.Unpaired else Outcome.Unreachable(Texts.of(context).reason(e))
        } catch (e: Exception) {
            Log.e(TAG, "Unexpected upload error", e)
            Outcome.Failed(Texts.of(context).reason(e))
        }
    }

    /**
     * "Upload it?" with Upload / Skip; tapping opens the short-call sheet.
     * [short]: under the auto-upload threshold; otherwise auto-upload is off.
     */
    fun notifyAsk(context: Context, meta: RecordingMeta, short: Boolean) {
        val name = meta.file.name
        val upload = PendingIntent.getBroadcast(
            context, name.hashCode() + 11,
            Intent(context, CallUploadReceiver::class.java).setAction(CallUploadReceiver.ACTION_UPLOAD_SHORT).putMeta(meta),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val skip = PendingIntent.getBroadcast(
            context, name.hashCode() + 12,
            Intent(context, CallUploadReceiver::class.java).setAction(CallUploadReceiver.ACTION_SKIP).putMeta(meta),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val open = PendingIntent.getActivity(
            context, name.hashCode() + 13,
            Intent(context, io.github.ronganam.dana.ShortCallActivity::class.java).putMeta(meta)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        notify(context, name, NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_sys_upload)
            .setContentTitle(if (short) "Short call with ${meta.contact} (${meta.durationSeconds}s)" else "New call recording: ${meta.contact}")
            .setContentText("Upload it to Dana?")
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setContentIntent(open)
            .addAction(android.R.drawable.ic_menu_upload, "Upload", upload)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Skip", skip)
            .setAutoCancel(true))
    }

    internal fun Intent.putMeta(meta: RecordingMeta): Intent = apply {
        fields(meta).forEach { (key, value) -> if (value is Int) putExtra(key, value) else putExtra(key, value as String?) }
    }

    internal fun Intent.readMeta(): RecordingMeta? {
        val path = getStringExtra(KEY_PATH) ?: return null
        return RecordingMeta(
            File(path), getStringExtra(KEY_CONTACT) ?: "Unknown", getStringExtra(KEY_TIMESTAMP) ?: "",
            getIntExtra(KEY_DURATION, 0), getStringExtra(KEY_DIRECTION), getStringExtra(KEY_NUMBER)
        )
    }

    fun cancelNotification(context: Context, fileName: String) {
        (context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).cancel(notificationId(fileName))
    }

    private fun workName(fileName: String) = "call-upload-$fileName"

    internal fun notificationId(fileName: String) = fileName.hashCode()

    internal fun notify(context: Context, fileName: String, builder: NotificationCompat.Builder) {
        ensureChannel(context)
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        try {
            nm.notify(notificationId(fileName), builder.build())
        } catch (e: SecurityException) {
            Log.w(TAG, "Notification permission missing", e)
        }
    }

    internal fun retryIntent(context: Context, meta: RecordingMeta): PendingIntent = PendingIntent.getBroadcast(
        context, meta.file.name.hashCode(),
        Intent(context, CallUploadReceiver::class.java).setAction(CallUploadReceiver.ACTION_RETRY).putMeta(meta),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
    )

    internal val maxAutomaticAttempts get() = MAX_AUTOMATIC_ATTEMPTS
}

class CallUploadWorker(appContext: Context, params: WorkerParameters) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val meta = CallUploads.metaOf(inputData) ?: return Result.failure()
        val file = meta.file
        val contact = meta.contact
        val ctx = applicationContext

        if (!file.exists()) {
            CallUploadStore.mark(ctx, file.name, CallUploadStore.State.FAILED)
            CallUploads.notify(ctx, file.name, baseNotification("Upload Failed", "The recording of the call with $contact no longer exists.", android.R.drawable.stat_notify_error))
            return Result.failure()
        }

        val progress = baseNotification("Uploading call with $contact", "Sending the recording to your assistant…", android.R.drawable.stat_sys_upload)
            .setProgress(100, 0, true)
            .setOngoing(true)
        try {
            // Long calls take minutes to transcribe; run as a foreground job
            // so the 10-minute worker limit and Doze don't cut it off.
            setForeground(foregroundInfo(file.name, progress))
        } catch (e: Exception) {
            Log.w(TAG, "Couldn't run the upload in the foreground; continuing", e)
            CallUploads.notify(ctx, file.name, progress)
        }

        val failure = when (val outcome = CallUploads.send(ctx, meta)) {
            is CallUploads.Outcome.Uploaded -> {
                if (outcome.callId.isNotEmpty()) {
                    // Quiet "analysing" line; CallResultWorker replaces it with the result.
                    CallUploads.notify(ctx, file.name, baseNotification(
                        "Call with $contact uploaded", "Analysing — suggestions will show up here.",
                        android.R.drawable.stat_sys_upload_done
                    ).setPriority(NotificationCompat.PRIORITY_LOW).setSilent(true))
                    CallResultWorker.enqueue(ctx, outcome.callId, file.name, contact,
                        delaySeconds = if (outcome.status == "processing") 20 else 0)
                }
                return Result.success()
            }
            // Stays QUEUED, with nothing to press: pairing again goes on with it.
            CallUploads.Outcome.Unpaired -> {
                CallUploads.cancelNotification(ctx, file.name)
                return Result.success()
            }
            // 4xx: retrying the same file won't help; let the user decide.
            CallUploads.Outcome.Rejected -> return failed(meta, "The server rejected the recording.")
            is CallUploads.Outcome.Failed -> return failed(meta, outcome.reason)
            is CallUploads.Outcome.Unreachable -> outcome.reason
        }

        // Unreachable or a server error: retry with backoff, then give up.
        return if (runAttemptCount + 1 < CallUploads.maxAutomaticAttempts) {
            Log.w(TAG, "Upload of ${file.name} failed ($failure); will retry")
            CallUploads.notify(ctx, file.name, baseNotification("Upload Waiting", "Call with $contact: $failure. Retrying automatically.", android.R.drawable.stat_sys_upload)
                .addAction(android.R.drawable.ic_menu_upload, "Retry now", CallUploads.retryIntent(ctx, meta)))
            Result.retry()
        } else {
            failed(meta, failure)
        }
    }

    private fun failed(meta: RecordingMeta, reason: String): Result {
        CallUploadStore.mark(applicationContext, meta.file.name, CallUploadStore.State.FAILED)
        CallUploads.notify(applicationContext, meta.file.name,
            baseNotification("Upload Failed", "Call with ${meta.contact}: $reason", android.R.drawable.stat_notify_error)
                .addAction(android.R.drawable.ic_menu_upload, "Retry", CallUploads.retryIntent(applicationContext, meta)))
        return Result.failure()
    }

    private fun baseNotification(title: String, text: String, icon: Int) =
        NotificationCompat.Builder(applicationContext, CallUploads.CHANNEL_ID)
            .setSmallIcon(icon)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setAutoCancel(true)

    private fun foregroundInfo(fileName: String, builder: NotificationCompat.Builder): ForegroundInfo {
        CallUploads.ensureChannel(applicationContext)
        // A different id than the per-file notification: WorkManager removes
        // the foreground notification when the job ends, which would
        // otherwise wipe the success/failure message.
        val id = CallUploads.notificationId(fileName) + 1
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ForegroundInfo(id, builder.build(), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } else {
            ForegroundInfo(id, builder.build())
        }
    }

    private companion object {
        const val TAG = "CallUploadWorker"
    }
}

/** Notification actions: Retry a failed upload, Upload / Skip a short call. */
class CallUploadReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        with(CallUploads) {
            when (intent.action) {
                ACTION_RETRY -> enqueue(context, intent.readMeta() ?: return, replace = true)
                ACTION_UPLOAD_SHORT -> {
                    val meta = intent.readMeta() ?: return
                    cancelNotification(context, meta.file.name)
                    enqueue(context, meta, replace = true)
                }
                ACTION_SKIP -> {
                    val meta = intent.readMeta() ?: return
                    cancelNotification(context, meta.file.name)
                    CallUploadStore.mark(context, meta.file.name, CallUploadStore.State.SKIPPED)
                    RecordingsFolder.release(context, meta.file)
                }
            }
        }
    }

    companion object {
        const val ACTION_RETRY = "io.github.ronganam.dana.RETRY_CALL_UPLOAD"
        const val ACTION_UPLOAD_SHORT = "io.github.ronganam.dana.UPLOAD_SHORT_CALL"
        const val ACTION_SKIP = "io.github.ronganam.dana.SKIP_CALL"
    }
}

/**
 * Which call recordings the app has already handled, keyed by file name, in
 * `filesDir/call_uploads.json`. Replaces an in-memory set that was lost on
 * every restart.
 */
object CallUploadStore {
    private const val TAG = "CallUploadStore"
    private const val FILE_NAME = "call_uploads.json"
    // The folder (tree URI) whose old recordings were recorded as seen.
    private const val KEY_SEEDED = "__seeded__"
    private val lock = Any()

    /** PENDING = spotted, still being inspected (retried by the next rescan if the app dies first). */
    enum class State { SEEN, PENDING, NOTIFIED, QUEUED, UPLOADED, FAILED, SKIPPED }

    fun isKnown(context: Context, fileName: String): Boolean = synchronized(lock) { read(context).has(fileName) }

    /** A recording's state and when it was last set (ms). */
    data class Entry(val state: State, val updatedMs: Long)

    fun state(context: Context, fileName: String): State? = entry(context, fileName)?.state

    fun entry(context: Context, fileName: String): Entry? = synchronized(lock) {
        val json = read(context).optJSONObject(fileName) ?: return@synchronized null
        val state = State.entries.firstOrNull { it.name == json.optString("state") } ?: return@synchronized null
        Entry(state, json.optLong("updated_at"))
    }

    /** The first scan of [folder] already happened (a newly picked folder is seeded again). */
    fun isSeeded(context: Context, folder: String): Boolean = synchronized(lock) { read(context).optString(KEY_SEEDED) == folder }

    /**
     * First scan of a folder: record the recordings already there as seen, so
     * it doesn't post a notification for every old call. Old calls can still
     * be uploaded from Settings ("Upload past recordings": [PastRecordings],
     * one at a time) or picked one by one on the Calls screen.
     */
    fun seed(context: Context, folder: String, existing: List<String>) = synchronized(lock) {
        val json = read(context)
        existing.forEach { if (!json.has(it)) json.put(it, entry(State.SEEN, null, null, null)) }
        json.put(KEY_SEEDED, folder)
        write(context, json)
    }

    fun mark(
        context: Context,
        fileName: String,
        state: State,
        path: String? = null,
        contact: String? = null,
        timestamp: String? = null
    ) = synchronized(lock) {
        val json = read(context)
        val prev = json.optJSONObject(fileName)
        json.put(fileName, entry(
            state,
            path ?: prev?.optString("path"),
            contact ?: prev?.optString("contact"),
            timestamp ?: prev?.optString("timestamp")
        ))
        write(context, json)
    }

    /** [meta] waits for its upload: with all that is known of it, for when WorkManager no longer has it ([queued]). */
    fun queue(context: Context, meta: RecordingMeta) = synchronized(lock) {
        val json = read(context)
        json.put(meta.file.name, entry(State.QUEUED, meta.file.absolutePath, meta.contact, meta.timestamp)
            .put("duration", meta.durationSeconds).putOpt("direction", meta.direction).putOpt("number", meta.phoneNumber))
        write(context, json)
    }

    /** The recordings waiting for their upload. */
    fun queued(context: Context): List<RecordingMeta> = synchronized(lock) {
        val json = read(context)
        json.keys().asSequence().mapNotNull { json.optJSONObject(it) }
            .filter { it.optString("state") == State.QUEUED.name && it.optString("path").isNotEmpty() }
            .map { e ->
                fun text(key: String) = e.optString(key).ifEmpty { null }
                RecordingMeta(File(e.getString("path")), text("contact") ?: "Unknown", text("timestamp").orEmpty(),
                    e.optInt("duration"), text("direction"), text("number"))
            }.toList()
    }

    /** Forget every recording (another user is paired): the next scan records the folder's as seen. */
    fun clear(context: Context) = synchronized(lock) { write(context, JSONObject()) }

    private fun entry(state: State, path: String?, contact: String?, timestamp: String?) = JSONObject().apply {
        put("state", state.name)
        path?.let { put("path", it) }
        contact?.let { put("contact", it) }
        timestamp?.let { put("timestamp", it) }
        put("updated_at", System.currentTimeMillis())
    }

    private fun file(context: Context) = File(context.filesDir, FILE_NAME)

    /** The file's contents, read once per process (callers hold [lock]). A rescan
     *  asks about every recording on the phone; re-reading the whole file for
     *  each one froze the app for tens of seconds. */
    private var cache: JSONObject? = null

    private fun read(context: Context): JSONObject {
        cache?.let { return it }
        val json = try {
            val f = file(context)
            if (f.exists()) JSONObject(f.readText()) else JSONObject()
        } catch (e: Exception) {
            Log.e(TAG, "Couldn't read $FILE_NAME", e)
            JSONObject()
        }
        cache = json
        return json
    }

    private fun write(context: Context, json: JSONObject) {
        cache = json
        try {
            val f = file(context)
            val tmp = File(f.parentFile, "$FILE_NAME.tmp")
            tmp.writeText(json.toString())
            if (!tmp.renameTo(f)) {
                f.writeText(json.toString())
                tmp.delete()
            }
        } catch (e: Exception) {
            Log.e(TAG, "Couldn't write $FILE_NAME", e)
        }
    }
}
