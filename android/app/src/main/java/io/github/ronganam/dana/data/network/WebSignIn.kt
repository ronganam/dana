package io.github.ronganam.dana.data.network

import java.net.URLEncoder

/**
 * How a device's WebView (the kiosk's and the TV's dashboard) reaches a server
 * page signed in: it opens `GET /login/device?next=<page>` once with its device
 * token as an `Authorization: Bearer` header (`WebView.loadUrl` with headers),
 * the server sets the web session cookie and sends it on to the page (server
 * `core/auth.py`), and later loads carry only the cookie.
 *
 * The token travels only in that header: never in a URL (logs, history,
 * `Referer`), a form or a page. No other site's page can make a browser send
 * that header, so the sign-in needs no origin check, and it works the same on
 * plain HTTP on a LAN, where a WebView sends no fetch metadata and a
 * `postUrl` form arrives with `Origin: null`. Against a server older than
 * `/login/device` (it answers 404), the app falls back to the old form,
 * [fallback].
 */
object WebSignIn {
    /** The web session cookie the sign-in sets. */
    const val SESSION_COOKIE = "dana_session"

    /** The server's sign-in route for a device's WebView. */
    const val DEVICE_SIGN_IN_PATH = "/login/device"

    /** What the WebView should load next. */
    sealed interface Load {
        /** A plain navigation to [url] (the session cookie is already there). */
        data class Get(val url: String) : Load

        /** Navigate to [url] with [headers] (the device token as a Bearer header): the cookie, then the page. */
        data class SignIn(val url: String, val headers: Map<String, String>) : Load

        /** `POST` [body] (form-encoded) to [url]: a server older than `/login/device` only. */
        data class Post(val url: String, val body: String) : Load
    }

    /** Where a page that landed on `/login` leaves the device. */
    enum class LoginLanding {
        /** Not the login page. */
        NONE,

        /** The session cookie went stale: forget it and sign in with the token again. */
        SIGN_IN_AGAIN,

        /** The server refused the token: the device was removed or its token revoked. */
        REFUSED,
    }

    /** True when [cookies] (`CookieManager.getCookie`) hold the session cookie. */
    fun hasSession(cookies: String?): Boolean =
        cookies?.split(';')?.any { it.trim().startsWith("$SESSION_COOKIE=") } == true

    /**
     * Load [path] (`/dashboard?zoom=98`) on [server] (normalized, no trailing slash):
     * straight away with a session cookie, else sign in with [token] first. A device
     * without a token just loads the page.
     */
    fun load(server: String, token: String, path: String, cookies: String?): Load =
        if (token.isNotEmpty() && !hasSession(cookies)) {
            Load.SignIn(
                "$server$DEVICE_SIGN_IN_PATH?next=" + URLEncoder.encode(path, "UTF-8"),
                mapOf("Authorization" to "Bearer $token")
            )
        } else {
            Load.Get(server + path)
        }

    /** The sign-in for a server that answered [Load.SignIn] with 404 (older than `/login/device`). */
    fun fallback(server: String, token: String, path: String): Load.Post =
        Load.Post(
            "$server/login",
            "token=" + URLEncoder.encode(token, "UTF-8") + "&next=" + URLEncoder.encode(path, "UTF-8")
        )

    /** True when [url] is [server]'s device sign-in (a 404 there means: use [fallback]). */
    fun isDeviceSignIn(server: String, url: String): Boolean =
        url.startsWith(server) && url.removePrefix(server).substringBefore('?').substringBefore('#') == DEVICE_SIGN_IN_PATH

    /**
     * What it means that the WebView finished loading [url] on [server]: the login
     * page with `error=` is the server refusing the token; without it, the page asked
     * for a sign-in because the cookie is no longer valid.
     */
    fun landing(server: String, url: String): LoginLanding {
        if (!url.startsWith(server)) return LoginLanding.NONE
        val rest = url.removePrefix(server)
        val path = rest.substringBefore('?').substringBefore('#')
        if (path != "/login") return LoginLanding.NONE
        val query = rest.substringAfter('?', "").substringBefore('#')
        val refused = query.split('&').any { it.startsWith("error=") }
        return if (refused) LoginLanding.REFUSED else LoginLanding.SIGN_IN_AGAIN
    }
}
