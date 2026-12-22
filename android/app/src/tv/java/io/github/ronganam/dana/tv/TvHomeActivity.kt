package io.github.ronganam.dana.tv

import io.github.ronganam.dana.data.network.NowApi
import io.github.ronganam.dana.data.network.ServerConfig
import io.github.ronganam.dana.data.pairing.DevicePairing
import io.github.ronganam.dana.data.pairing.PairingClient
import io.github.ronganam.dana.data.pairing.PairingFlow
import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.Bundle
import android.util.Log
import android.webkit.CookieManager
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.focus.FocusRequester
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import io.github.ronganam.dana.ui.theme.DanaTheme
import io.github.ronganam.dana.wake.WakeBus
import io.github.ronganam.dana.wake.WakeWordService
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.time.LocalTime

/** Home-screen state: installed apps, the Home Assistant tiles and the day (polled while visible). */
class HomeModel(val context: Context, private val scope: CoroutineScope) {
    var apps by mutableStateOf<List<TvApp>>(emptyList())
        private set
    var entities by mutableStateOf<Map<String, HaEntity>>(emptyMap())
        private set
    /** The owner's day; null until it was read (or on a server that refuses it): the rows then take the whole width. */
    var day by mutableStateOf<TvDay?>(null)
        private set
    var haError by mutableStateOf<String?>(null)
        private set
    var resumed by mutableStateOf(false)
    /** Bumped on every Home press: scroll back and focus the first app. */
    var homeRequests by mutableIntStateOf(0)

    private var poller: Job? = null

    fun refreshApps() = scope.launch {
        runCatching { TvApps.list(context) }.onSuccess { apps = it }.onFailure { Log.w(TAG, "App list failed", it) }
    }

    fun startPolling() {
        poller?.cancel()
        poller = scope.launch {
            var round = 0
            while (isActive) {
                if (round++ % DAY_EVERY == 0) launch { refreshDay() }
                refreshEntities()
                delay(POLL_MS)
            }
        }
    }

    fun stopPolling() { poller?.cancel(); poller = null }

    private suspend fun refreshDay() {
        runCatching { TvDay.of(NowApi.parse(ServerConfig.load(context).api().now.nowText()), LocalTime.now()) }
            .onSuccess { day = it }
            .onFailure {
                if (it is kotlinx.coroutines.CancellationException) throw it
                Log.w(TAG, "The day not read: ${it.message}")
            }
    }

    private suspend fun refreshEntities() {
        val ids = TvConfig.current.entities
        if (ids.isEmpty()) return
        runCatching { HaClient.states(context, ids) }
            .onSuccess { list -> entities = list.associateBy { it.entityId }; haError = null }
            .onFailure {
                // Polling stops when the screen pauses; that cancellation isn't "offline".
                if (it is kotlinx.coroutines.CancellationException) throw it
                haError = "Home Assistant isn’t answering"; Log.w(TAG, "HA states failed: ${it.message}")
            }
    }

    /** OK on a tile: flip it on screen right away, then confirm with HA. */
    fun runPrimary(id: String) {
        val e = entities[id] ?: return
        val (domain, service) = e.primaryService() ?: return
        if (service == "toggle") {
            val flipped = when (e.state) {
                "on" -> "off"; "off" -> "on"; "open" -> "closing"; "closed" -> "opening"; else -> null
            }
            if (flipped != null) entities = entities + (id to e.copy(state = flipped))
        }
        call(id, domain, service)
    }

    fun call(id: String, domain: String, service: String, data: JSONObject = JSONObject()) = scope.launch {
        runCatching { HaClient.call(context, domain, service, id, data) }
            .onFailure { haError = "Couldn’t switch it: Home Assistant refused"; Log.w(TAG, "$domain.$service failed", it) }
        delay(600)
        refreshEntities()
    }

    companion object {
        private const val TAG = "HomeModel"
        private const val POLL_MS = 5_000L
        /** The day is read once a minute. */
        private const val DAY_EVERY = 12
    }
}

private enum class Screen { PAIR, HOME, ALL_APPS, SETTINGS }

/**
 * Dana TV's home screen (HOME + leanback launcher): favourite apps, the
 * TV's device dashboard ([TvDashboardActivity]), Home Assistant controls,
 * cameras, and the entry to settings. Starts the "Hey
 * Dana" wake-word service; the assistant itself opens in [AssistantActivity].
 *
 * Until the TV is paired it shows [TvPairingScreen] (a code from the Devices
 * page; the device gets its room and role from the pairing).
 *
 * adb: `am start -n io.github.ronganam.dana.tv/.tv.TvHomeActivity --es server URL` fills the pairing
 * screen's address (`--ez settings true` opens settings).
 */
class TvHomeActivity : ComponentActivity() {
    private lateinit var model: HomeModel
    private var screen by mutableStateOf(Screen.HOME)
    private var pairingFlow by mutableStateOf<PairingFlow?>(null)
    private val firstApp = FocusRequester()

    private val micPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) WakeWordService.start(this) else WakeBus.setStatus("Microphone permission denied")
    }

    private val packagesChanged = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) { model.refreshApps() }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        TvConfig.load(this)
        model = HomeModel(applicationContext, lifecycleScope)
        // The screen survives the activity being recreated (the system can do that behind
        // another app); without this, coming back from Android's settings landed on home.
        savedInstanceState?.getString(STATE_SCREEN)?.let { name ->
            Screen.entries.firstOrNull { it.name == name }?.takeIf { it != Screen.PAIR }?.let { screen = it }
        }
        applyIntent(intent)
        if (!ServerConfig.load(this).isConfigured) showPairing()

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                // The launcher has nowhere to go back to.
                if (screen != Screen.HOME && screen != Screen.PAIR) goHome()
            }
        })

        setContent {
            DanaTheme(darkTheme = true) {
                when (screen) {
                    Screen.PAIR -> pairingFlow?.let { TvPairingScreen(it) }
                    Screen.HOME -> HomeScreen(
                        model, firstApp,
                        onAllApps = { screen = Screen.ALL_APPS },
                        onSettings = { screen = Screen.SETTINGS },
                        onAskDana = ::askDana,
                        onDashboard = ::openDashboard,
                    )
                    Screen.ALL_APPS -> AllAppsScreen(model, onBack = ::goHome)
                    Screen.SETTINGS -> TvSettingsScreen(model, onBack = ::goHome, onAskDana = ::askDana, onUnpair = ::unpair)
                }
            }
        }

        registerReceiver(packagesChanged, IntentFilter().apply {
            addAction(Intent.ACTION_PACKAGE_ADDED)
            addAction(Intent.ACTION_PACKAGE_REMOVED)
            addAction(Intent.ACTION_PACKAGE_CHANGED)
            addDataScheme("package")
        })
        model.refreshApps()
        ensureMic()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString(STATE_SCREEN, screen.name)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        applyIntent(intent)
        // Home pressed while already home: back to the top.
        if (intent.hasCategory(Intent.CATEGORY_HOME) && !intent.getBooleanExtra("settings", false) && screen != Screen.PAIR) goHome()
    }

    private fun applyIntent(intent: Intent?) {
        intent ?: return
        // `--es server URL`: the address the pairing screen starts from (a paired TV keeps its server).
        intent.getStringExtra("server")?.let { server ->
            if (!ServerConfig.load(this).isConfigured) {
                ServerConfig.save(this, server, "")
                pairingFlow?.setServer(server)
                Log.i(TAG, "Pairing address set from intent")
            }
        }
        if (intent.getBooleanExtra("settings", false) && screen != Screen.PAIR) screen = Screen.SETTINGS
        // The remote's Home button (caught by the key service): back to the top of home.
        if (intent.getBooleanExtra(EXTRA_GO_HOME, false) && screen != Screen.PAIR) goHome()
        // adb: `--ez assistant true` opens Dana, as the Ask Dana button does.
        if (intent.getBooleanExtra("assistant", false)) askDana()
    }

    private fun showPairing() {
        pairingFlow = PairingFlow(
            lifecycleScope,
            initialServer = ServerConfig.load(this).url,
            pair = { server, code -> PairingClient().pair(server, code, kind = "tv", name = DevicePairing.deviceName()) },
            onPaired = { server, outcome ->
                DevicePairing.store(this, server, outcome)
                Log.i(TAG, "Paired as ${outcome.device.summary}")
                pairingFlow = null
                goHome()
                model.startPolling()
            }
        )
        screen = Screen.PAIR
    }

    /** Settings → Unpair: remove this TV on the server, forget its token, back to the pairing screen. */
    private fun unpair() {
        lifecycleScope.launch {
            DevicePairing.unpair(this@TvHomeActivity)
            CookieManager.getInstance().removeAllCookies(null)
            showPairing()
        }
    }

    private fun goHome() {
        screen = Screen.HOME
        model.homeRequests++
    }

    private fun askDana() {
        if (screen == Screen.PAIR) return
        io.github.ronganam.dana.wake.OpenTimer.start("button")
        startActivity(Intent(this, AssistantActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    private fun openDashboard() {
        if (screen == Screen.PAIR) return
        startActivity(Intent(this, TvDashboardActivity::class.java))
    }

    override fun onResume() {
        super.onResume()
        // The dashboard found the TV removed on the server: it forgot its pairing.
        if (screen != Screen.PAIR && !ServerConfig.load(this).isConfigured) showPairing()
        model.resumed = true
        model.startPolling()
        KeyServiceGuard.ensureEnabled(this)
        if (model.homeRequests == 0) model.homeRequests++
    }

    override fun onPause() {
        model.resumed = false
        model.stopPolling()
        super.onPause()
    }

    override fun onDestroy() {
        runCatching { unregisterReceiver(packagesChanged) }
        super.onDestroy()
    }

    private fun ensureMic() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            WakeWordService.start(this)
        } else {
            micPermission.launch(Manifest.permission.RECORD_AUDIO)
        }
    }

    companion object {
        private const val TAG = "TvHomeActivity"
        private const val STATE_SCREEN = "screen"
        /** Set by [DanaKeyService] when Home is pressed: show the top of the home screen. */
        const val EXTRA_GO_HOME = "go_home"
    }
}
