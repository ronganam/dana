package io.github.ronganam.dana.car

import android.content.Context
import android.content.res.Configuration
import io.github.ronganam.dana.data.network.Me
import java.util.Locale

/** The car's words (`car.xml`) as pure functions take them: the unit tests read the files. */
fun interface CarText {
    fun get(res: Int, args: Array<out Any>): String
    operator fun invoke(res: Int, vararg args: Any): String = get(res, args)
}

/**
 * What the car says is in the language Dana speaks to the user in (the first of `/api/me`'s), whatever the phone's own is:
 * an English "Reminder:" before a Hebrew one is two voices for one sentence. The tabs, which are only seen, stay in the phone's.
 */
object CarLanguage {
    fun of(context: Context): Context {
        val code = Me.cached(context)?.languages?.firstOrNull()?.takeIf { it.isNotBlank() } ?: return context
        val now = context.resources.configuration
        val locale = Locale.forLanguageTag(code)
        if (now.locales[0].language == locale.language) return context
        return context.createConfigurationContext(Configuration(now).apply { setLocale(locale) })
    }

    fun text(context: Context): CarText = of(context).let { c -> CarText { res, args -> if (args.isEmpty()) c.getString(res) else c.getString(res, *args) } }

    /** In the phone's language, for what is only seen. */
    fun seen(context: Context): CarText = CarText { res, args -> if (args.isEmpty()) context.getString(res) else context.getString(res, *args) }
}
