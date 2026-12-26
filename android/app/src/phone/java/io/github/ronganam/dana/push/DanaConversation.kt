package io.github.ronganam.dana.push

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.util.Log
import androidx.car.app.notification.CarAppExtender
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.Person
import androidx.core.app.RemoteInput
import androidx.core.content.pm.ShortcutInfoCompat
import androidx.core.content.pm.ShortcutManagerCompat
import androidx.core.graphics.drawable.IconCompat
import androidx.core.net.toUri
import io.github.ronganam.dana.EXTRA_OPEN_SCREEN
import io.github.ronganam.dana.EXTRA_OPEN_SESSION
import io.github.ronganam.dana.MainActivity
import io.github.ronganam.dana.R
import io.github.ronganam.dana.car.CarLinks
import io.github.ronganam.dana.data.network.FollowupApi
import kotlinx.serialization.json.JsonObject

/**
 * The "Dana" conversation notification: Dana's answers nobody was watching for (the follow-up
 * push `dana_reply`, server docs/live.md), the car brief ([io.github.ronganam.dana.car.CarBrief])
 * and the user's replies, one notification per session with its recent lines
 * ([ConversationModel], kept by [ConversationStore]).
 *
 * Built for the phone and the watch: a MessagingStyle conversation with Dana as a [Person]
 * (the app icon) and the user as self, a long-lived conversation shortcut, a Reply action with
 * a [RemoteInput] (semantic REPLY, no UI: the watch offers voice and keyboard), an invisible Mark as read (semantic MARK_AS_READ),
 * and for an approval Approve (unlock first, no semantic action; only when the whole card fits
 * the notification, [ConversationModel.fitsNotification]) / Deny, else Deny / Open. Not
 * local-only, so it is bridged to the watch, but while an approval is open the watch gets only
 * the actions marked [ConvAction.onWatch] (never Approve: the watch answers approvals on its own
 * Waiting screen). The actions go to [ConversationReceiver].
 */
object DanaConversation {
    private const val TAG = "DanaConversation"
    const val CHANNEL = "dana_conversation"
    private const val NOTIFICATION_TAG = "dana_conv:"
    private const val SHORTCUT_ID = "dana_conversation"

    /** The `dana_reply` push: append Dana's line to the session's conversation and alert. */
    @Suppress("RedundantSuspendModifier")
    suspend fun show(context: Context, data: JsonObject, at: Long) {
        val reply = FollowupApi.parseReply(data) ?: return
        val now = System.currentTimeMillis()
        var changed = false
        val conv = ConversationStore.update(context, reply.sessionId) { old ->
            ConversationModel.onReply(old, reply, now, NeedRef.from(data, at))?.also { changed = true } ?: old
        } ?: return
        if (changed) post(context, conv, alert = ConversationModel.alerts(reply))
    }

    /**
     * A line from Dana made on the phone ([alert]: the car brief alerts, a failed send doesn't);
     * [keepAnswer] keeps an open approval's buttons (a stale button's "already answered" must not close a newer one);
     * [carIntent]: what tapping it in the car opens, when that isn't this conversation.
     */
    fun showLocal(context: Context, sessionId: String, text: String, alert: Boolean, keepAnswer: Boolean = false, carIntent: PendingIntent? = null) {
        val conv = ConversationStore.update(context, sessionId) { ConversationModel.onLocal(it, sessionId, text, System.currentTimeMillis(), keepAnswer) }
        if (conv != null) post(context, conv, alert, carIntent)
    }

    /** Change the session's conversation and repost it silently (a reply, an answer). */
    internal fun update(context: Context, sessionId: String, change: (Conversation?) -> Conversation?): Conversation? {
        val conv = ConversationStore.update(context, sessionId, change) ?: return null
        post(context, conv, alert = false)
        return conv
    }

    /** Mark as read, or swiped away: the conversation starts over with the next push. */
    internal fun clear(context: Context, sessionId: String) {
        ConversationStore.update(context, sessionId) { null }
        NotificationManagerCompat.from(context).cancel(NOTIFICATION_TAG + sessionId, 1)
    }

    /** The question of the conversation shown under [tag] was answered elsewhere: its notification is gone, it starts over. */
    fun settled(context: Context, tag: String?) {
        if (tag != null && tag.startsWith(NOTIFICATION_TAG)) clear(context, tag.removePrefix(NOTIFICATION_TAG))
    }

    private fun post(context: Context, conv: Conversation, alert: Boolean, carIntent: PendingIntent? = null) {
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(NotificationChannel(CHANNEL, context.getString(R.string.channel_conversation), NotificationManager.IMPORTANCE_HIGH)
            .apply { description = context.getString(R.string.channel_conversation_description) })
        val dana = danaPerson(context)
        val me = Person.Builder().setName(context.getString(R.string.conversation_you)).build()
        val style = NotificationCompat.MessagingStyle(me).setGroupConversation(false)
        for (m in conv.messages) style.addMessage(m.text, m.at, if (m.fromUser) null else dana)
        pushShortcut(context, dana)

        val builder = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_dana)
            .setColor(Shade.COLOR)
            .setStyle(style)
            .setCategory(NotificationCompat.CATEGORY_MESSAGE)
            .setShortcutId(SHORTCUT_ID)
            .addPerson(dana)
            .setContentIntent(open(context, conv))
            .setDeleteIntent(ConversationReceiver.intent(context, ConversationReceiver.ACTION_DISMISS, conv.sessionId, mutable = false))
            .setOnlyAlertOnce(!alert)
            .setSilent(!alert)
            .setAutoCancel(false)
            .extend(
                // In the car it is a card that opens the talk with this conversation: said whole, answered by voice
                // (car/CarTalk.kt). Android Auto reads only messaging apps' notifications aloud, and Dana's app is not one there.
                CarAppExtender.Builder()
                    .setContentTitle(context.getString(R.string.conversation_shortcut))
                    .setContentText(conv.messages.lastOrNull { !it.fromUser }?.text.orEmpty())
                    .setContentIntent(carIntent ?: CarLinks.talkIntent(context, conv.sessionId))
                    .setImportance(if (alert) NotificationManagerCompat.IMPORTANCE_HIGH else NotificationManagerCompat.IMPORTANCE_LOW)
                    .build()
            )
        // What it asks is one of the things that need the user, until it is answered (it stays a conversation, outside their group).
        conv.needRef?.let { builder.addExtras(Shade.extras(it)) }
        val actions = ConversationModel.actions(conv)
        val built = actions.map { it to action(context, conv, it) }
        for ((a, action) in built) {
            if (a.visible) builder.addAction(action) else builder.addInvisibleAction(action)
        }
        // Wearable actions replace the phone's on the bridged notification: no bare Approve on the wrist.
        if (conv.approvalOpen) builder.extend(NotificationCompat.WearableExtender()
            .addActions(built.filter { (a, _) -> a.visible && a.onWatch }.map { it.second }))
        try {
            conv.needRef?.let { Shade.claim(context, it, NOTIFICATION_TAG + conv.sessionId, 1) }
            nm.notify(NOTIFICATION_TAG + conv.sessionId, 1, builder.build())
        } catch (e: SecurityException) {
            Log.w(TAG, "No notification permission", e)
        }
    }

    private fun action(context: Context, conv: Conversation, a: ConvAction): NotificationCompat.Action {
        val sessionId = conv.sessionId
        val (label, icon, receiverAction) = when (a.kind) {
            ConvActionKind.REPLY -> Triple(R.string.conversation_reply, android.R.drawable.ic_menu_send, ConversationReceiver.ACTION_REPLY)
            ConvActionKind.MARK_READ -> Triple(R.string.conversation_mark_read, android.R.drawable.ic_menu_close_clear_cancel, ConversationReceiver.ACTION_READ)
            ConvActionKind.APPROVE -> Triple(R.string.conversation_approve, android.R.drawable.ic_menu_save, ConversationReceiver.ACTION_APPROVE)
            ConvActionKind.DENY -> Triple(R.string.conversation_deny, android.R.drawable.ic_menu_close_clear_cancel, ConversationReceiver.ACTION_DENY)
            ConvActionKind.OPEN -> Triple(R.string.conversation_open, android.R.drawable.ic_menu_view, "")
        }
        // An approval's answer names the call it answers, so a stale button never answers a newer one.
        val callId = if (a.kind == ConvActionKind.APPROVE || a.kind == ConvActionKind.DENY) conv.callId else ""
        // A RemoteInput's result is written into the intent: only that one may be mutable. Open is the tap's own intent.
        val pi = if (a.kind == ConvActionKind.OPEN) open(context, conv)
            else ConversationReceiver.intent(context, receiverAction, sessionId, mutable = a.remoteInputKey != null, callId = callId)
        // An approval's buttons say what the server's card says ("Send" / "Don't send"), as on every surface.
        val words = when (a.kind) {
            ConvActionKind.APPROVE -> ConversationModel.buttonWords(conv, true, context.getString(label))
            ConvActionKind.DENY -> ConversationModel.buttonWords(conv, false, context.getString(label))
            else -> context.getString(label)
        }
        val b = NotificationCompat.Action.Builder(icon, words, pi)
            .setSemanticAction(a.semantic)
            .setShowsUserInterface(a.showsUserInterface)
            .setAuthenticationRequired(a.requiresAuth)
        a.remoteInputKey?.let { key ->
            b.addRemoteInput(RemoteInput.Builder(key).setLabel(context.getString(R.string.conversation_reply_hint)).build())
            b.setAllowGeneratedReplies(false)
        }
        return b.build()
    }

    private fun danaPerson(context: Context): Person = Person.Builder()
        .setName(context.getString(R.string.conversation_shortcut))
        .setKey("dana")
        .setBot(true)
        .setImportant(true)
        .setIcon(IconCompat.createWithResource(context, R.mipmap.ic_launcher))
        .build()

    /** The long-lived "Dana" conversation shortcut the notification is tied to (Android 11+ conversations, Auto). */
    private fun pushShortcut(context: Context, dana: Person) {
        try {
            val intent = Intent(context, MainActivity::class.java).setAction(Intent.ACTION_VIEW).putExtra(EXTRA_OPEN_SCREEN, "chat")
            ShortcutManagerCompat.pushDynamicShortcut(context, ShortcutInfoCompat.Builder(context, SHORTCUT_ID)
                .setShortLabel(context.getString(R.string.conversation_shortcut))
                .setIcon(IconCompat.createWithResource(context, R.mipmap.ic_launcher))
                .setIntent(intent)
                .setLongLived(true)
                .setPerson(dana)
                .build())
        } catch (e: Exception) {
            Log.w(TAG, "Couldn't publish the conversation shortcut", e)
        }
    }

    /**
     * Tapping it opens where the push said ([ConversationModel.openPath]: a job's page for
     * `/jobs/12`, Now for a held call's `/`), else the conversation in the app (the shared
     * thread for `main`).
     */
    private fun open(context: Context, conv: Conversation): PendingIntent {
        val sessionId = conv.sessionId
        val path = ConversationModel.openPath(conv)
        val intent = if (path != null) {
            LiveActivities.openIntent(context, path).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        } else {
            Intent(context, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
                .also { if (sessionId == "main") it.putExtra(EXTRA_OPEN_SCREEN, "chat") else it.putExtra(EXTRA_OPEN_SESSION, sessionId) }
        }
        // One PendingIntent per session; the data keeps it apart from other sessions' (extras don't count).
        if (intent.data == null) intent.setData("dana-conv://$sessionId/open".toUri())
        return PendingIntent.getActivity(context, sessionId.hashCode(), intent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    }
}
