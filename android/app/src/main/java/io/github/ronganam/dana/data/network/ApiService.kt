package io.github.ronganam.dana.data.network

/**
 * The Dana server's REST/SSE API, one typed client per area. Built per
 * request site from [ServerConfig.api] (a changed server or token applies to
 * the next call); every area shares one [ApiClient] transport.
 */
class ApiService(serverUrl: String, apiToken: String) {
    val http = ApiClient(serverUrl, apiToken)

    val chat = ChatApi(http)
    val conversations = ConversationsApi(http)
    val tasks = TasksApi(http)
    val calls = CallsApi(http)
    val notifications = NotificationsApi(http)
    val now = NowApi(http)
    /** What Dana suggests (server docs/looks.md). */
    val ideas = IdeasApi(http)
    /** A connected app's held calls (approve / deny). */
    val held = io.github.ronganam.dana.data.connector.HeldApi(http)
    /** The connected apps and the switch that pauses them all (Settings → Connected apps). */
    val connector = io.github.ronganam.dana.data.connector.ConnectorApi(http)
    val people = PeopleApi(http)
    val about = AboutApi(http)
    val devices = DevicesApi(http)
    val live = LiveApi(http)
    val followup = FollowupApi(http)
    val money = io.github.ronganam.dana.data.money.MoneyDeviceApi(http)
    val shopping = io.github.ronganam.dana.data.shopping.ShoppingApi(http)
    val signals = io.github.ronganam.dana.data.signals.SignalsApi(http)
    val watches = io.github.ronganam.dana.data.watches.WatchesApi(http)
    val jobs = io.github.ronganam.dana.data.jobs.JobsApi(http)
    val loops = LoopsApi(http)
    val home = HomeApi(http)
    val car = CarStartApi(http)
    val actions = ActionLogApi(http)
    val screens = io.github.ronganam.dana.data.screens.ScreensApi(http)
    val browser = io.github.ronganam.dana.data.browser.BrowserApi(http)
}
