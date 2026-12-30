package io.github.ronganam.dana.push

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import io.github.ronganam.dana.R

/** The way to a place (an address, a name, or "lat,lon"), in the phone's own map app. */
object Directions {
    /** The place on the map, one press from starting. Every map app knows it. */
    fun intent(place: String): Intent =
        Intent(Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=${Uri.encode(place.replace(" ; ", ", "))}")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

    /** Start driving there at once, where a map app can; else the place on the map. */
    fun start(context: Context, place: String) {
        val drive = Intent(Intent.ACTION_VIEW, Uri.parse("google.navigation:q=${Uri.encode(place.replace(" ; ", ", "))}")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        for (i in listOf(drive, intent(place))) {
            try {
                return context.startActivity(i)
            } catch (e: ActivityNotFoundException) {
                continue
            }
        }
        Toast.makeText(context, R.string.no_map_app, Toast.LENGTH_SHORT).show()
    }
}
