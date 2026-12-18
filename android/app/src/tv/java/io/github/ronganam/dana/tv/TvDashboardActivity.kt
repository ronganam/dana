package io.github.ronganam.dana.tv

import android.annotation.SuppressLint
import android.graphics.Color
import android.net.http.SslError
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.View
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.SslErrorHandler
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.activity.ComponentActivity
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.CloudOff
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.theme.DanaTheme
import androidx.activity.OnBackPressedCallback
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.lifecycleScope
import io.github.ronganam.dana.BuildConfig
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.network.WebSignIn
import io.github.ronganam.dana.data.pairing.DevicePairing
import kotlinx.coroutines.launch

/**
 * The TV's own device dashboard (server `docs/dashboard.md`: the preset and
 * widgets chosen on the web, Devices → the TV; Living room unless its role says
 * otherwise) full screen in a WebView, opened from the home screen's Dashboard
 * row. It signs in like the kiosk: the device token as a Bearer header at
 * `GET /login/device` for the session cookie (`WebSignIn`). The remote's D-pad moves between the page's focusable
 * controls (or scrolls when there are none); Back returns to the home screen.
 *
 * The WebView goes through [TvWebProxy], so the server's name resolves like
 * every other request of the app ([LanDns]) even when the router hides LAN
 * answers. Until the page has loaded a loading screen covers it; when it can't
 * load, an error screen says why, with Retry (it also retries by itself).
 */
class TvDashboardActivity : ComponentActivity() {
    private val main = Handler(Looper.getMainLooper())
    private var webView: WebView? = null
    /** Whether the last load signed in with the token (then a login page is not met by signing in again). */
    private var lastLoadSignedIn = false
    private var reloadPending = false
    private var root: FrameLayout? = null

    private var status by mutableStateOf<Status>(Status.Loading)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        hideSystemBars()
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() = finish()
        })
        if (!ServerConfig.load(this).isConfigured) {
            finish()
            return
        }
        root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        setContentView(root)
        root!!.addView(ComposeView(this).apply {
            setContent { DanaTheme(darkTheme = true) { StatusOverlay(status, onRetry = ::retry, onBack = ::finish) } }
        }, ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))
        TvWebProxy.apply { if (!isFinishing && !isDestroyed) showWebView() }
    }

    private fun retry() {
        status = Status.Loading
        webView?.let { loadDashboard(it) } ?: showWebView()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) hideSystemBars()
    }

    override fun onStop() {
        CookieManager.getInstance().flush()
        super.onStop()
    }

    override fun onDestroy() {
        main.removeCallbacksAndMessages(null)
        webView?.let { webView = null; it.destroy() }
        super.onDestroy()
    }

    private fun hideSystemBars() {
        WindowInsetsControllerCompat(window, window.decorView).apply {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
    }

    private fun showWebView() {
        val view = buildWebView()
        webView = view
        // Under the status overlay; it shows once the page has loaded.
        root?.addView(view, 0)
        view.requestFocus()
        loadWhenSized(view)
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun buildWebView(): WebView = WebView(this).apply {
        layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        setBackgroundColor(Color.BLACK)
        isFocusable = true
        isFocusableInTouchMode = true
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.mediaPlaybackRequiresUserGesture = false
        settings.mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
        settings.userAgentString = settings.userAgentString + " DanaTV/" + BuildConfig.VERSION_NAME
        CookieManager.getInstance().setAcceptCookie(true)
        webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = false

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) {
                    Log.w(TAG, "Dashboard failed to load: ${error.errorCode} ${error.description}")
                    fail(view, describe(error))
                }
            }

            override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
                val (server, token) = ServerConfig.load(this@TvDashboardActivity)
                if (request.isForMainFrame && response.statusCode == 404 && WebSignIn.isDeviceSignIn(server, request.url.toString())) {
                    // A server older than /login/device: the old sign-in form.
                    val post = WebSignIn.fallback(server, token, PATH)
                    view.post { view.postUrl(post.url, post.body.toByteArray()) }
                    return
                }
                if (request.isForMainFrame && response.statusCode >= 500) {
                    Log.w(TAG, "Dashboard HTTP ${response.statusCode}")
                    fail(view, "Dana answered with an error (HTTP ${response.statusCode}).")
                }
            }

            override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
                Log.w(TAG, "SSL error on ${error.url}: ${error.primaryError}")
                handler.cancel()
                fail(view, "The server's certificate wasn't accepted (error ${error.primaryError}).")
            }

            override fun onPageFinished(view: WebView, url: String) {
                when (WebSignIn.landing(ServerConfig.load(this@TvDashboardActivity).url, url)) {
                    WebSignIn.LoginLanding.NONE -> if (status !is Status.Failed && url.contains("/dashboard")) {
                        status = Status.Ready
                        view.requestFocus()
                    }
                    // The cookie went stale: sign in with the token again (once; then retry later).
                    WebSignIn.LoginLanding.SIGN_IN_AGAIN -> if (lastLoadSignedIn) scheduleReload(view) else {
                        CookieManager.getInstance().removeAllCookies { if (webView === view) loadDashboard(view) }
                    }
                    // `/login` refused the token: the TV was removed on the Devices page (or its token revoked).
                    WebSignIn.LoginLanding.REFUSED -> unpaired()
                }
            }

            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                Log.e(TAG, "WebView renderer gone (crash=${detail.didCrash()}); rebuilding")
                if (webView === view) webView = null
                (view.parent as? ViewGroup)?.removeView(view)
                view.destroy()
                showWebView()
                return true
            }
        }
    }

    /** Navigate once the WebView has its real size (a first load at 0×0 leaves `100dvh` at 0, as on the kiosk). */
    private fun loadWhenSized(view: WebView) {
        if (view.width > 0 && view.height > 0) {
            loadDashboard(view)
            return
        }
        view.addOnLayoutChangeListener(object : View.OnLayoutChangeListener {
            override fun onLayoutChange(v: View, l: Int, t: Int, r: Int, b: Int, ol: Int, ot: Int, or: Int, ob: Int) {
                if (r - l > 0 && b - t > 0) {
                    v.removeOnLayoutChangeListener(this)
                    v.post { if (webView === view) loadDashboard(view) }
                }
            }
        })
    }

    /** Show why, keep the WebView behind it, and try again by itself in a while. */
    private fun fail(view: WebView, why: String) {
        status = Status.Failed(why)
        scheduleReload(view)
    }

    private fun describe(error: WebResourceError): String = when (error.errorCode) {
        WebViewClient.ERROR_HOST_LOOKUP -> "The TV couldn't find the Dana server's address (${ServerConfig.load(this).url})."
        WebViewClient.ERROR_CONNECT, WebViewClient.ERROR_TIMEOUT -> "The Dana server didn't answer. Is it running and on this network?"
        WebViewClient.ERROR_PROXY_AUTHENTICATION, WebViewClient.ERROR_UNKNOWN -> "The connection to Dana failed (${error.description})."
        else -> "The dashboard couldn't load (${error.description})."
    }

    private fun scheduleReload(view: WebView) {
        if (reloadPending) return
        reloadPending = true
        main.postDelayed({
            reloadPending = false
            if (webView === view && status is Status.Failed) retry()
        }, 15_000)
    }

    private fun loadDashboard(view: WebView) {
        if (status !is Status.Ready) status = Status.Loading
        val (server, token) = ServerConfig.load(this)
        val load = WebSignIn.load(server, token, PATH, CookieManager.getInstance().getCookie(server))
        lastLoadSignedIn = load !is WebSignIn.Load.Get
        when (load) {
            // The device token as a Bearer header (never in the URL), for the dashboard's session cookie.
            is WebSignIn.Load.SignIn -> view.loadUrl(load.url, load.headers)
            is WebSignIn.Load.Post -> view.postUrl(load.url, load.body.toByteArray())
            is WebSignIn.Load.Get -> view.loadUrl(load.url)
        }
    }

    /** The server no longer takes this TV's token: forget the pairing; the home screen then shows the pairing screen. */
    private fun unpaired() {
        Log.w(TAG, "The server refused this TV's token; it is no longer paired")
        lifecycleScope.launch {
            DevicePairing.unpair(this@TvDashboardActivity)
            CookieManager.getInstance().removeAllCookies(null)
            finish()
        }
    }

    companion object {
        private const val TAG = "TvDashboard"

        /** The dashboard page; a TV has its own brightness, so the page's scheduled night dimming is off. */
        const val PATH = "/dashboard?night=off"
    }
}

/** Where the dashboard page is. */
private sealed interface Status {
    data object Loading : Status
    data object Ready : Status
    data class Failed(val why: String) : Status
}

/** What covers the WebView until the dashboard is up: a loading screen, or why it failed. */
@androidx.compose.runtime.Composable
private fun StatusOverlay(status: Status, onRetry: () -> Unit, onBack: () -> Unit) {
    if (status == Status.Ready) return
    val retry = remember { FocusRequester() }
    if (status is Status.Failed) LaunchedEffect(status) { runCatching { retry.requestFocus() } }
    Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background), contentAlignment = Alignment.Center) {
        Column(Modifier.widthIn(max = 520.dp), horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(14.dp)) {
            if (status !is Status.Failed) {
                CircularProgressIndicator(Modifier.size(40.dp), strokeWidth = 3.dp)
                Text("Opening the dashboard…", style = TvType.value, color = MaterialTheme.colorScheme.onSurface)
            } else {
                Icon(Icons.Rounded.CloudOff, null, Modifier.size(48.dp), tint = MaterialTheme.colorScheme.error)
                Text("Couldn’t open the dashboard", style = TvType.value, color = MaterialTheme.colorScheme.onSurface)
                Text(status.why, style = TvType.body, color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center)
                Text("Trying again every 15 seconds.", style = TvType.small, color = MaterialTheme.colorScheme.outline)
                Spacer(Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    TvButton("Try again", primary = true, icon = Icons.Rounded.Refresh, focusRequester = retry, onClick = onRetry)
                    TvButton("Back", onClick = onBack)
                }
            }
        }
    }
}
