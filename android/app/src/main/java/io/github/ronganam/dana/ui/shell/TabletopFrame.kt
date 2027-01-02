package io.github.ronganam.dana.ui.shell

import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.disabled
import io.github.ronganam.dana.ui.screens.chat.LateTap
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import io.github.ronganam.dana.ui.adaptive.TabletopPosture
import io.github.ronganam.dana.ui.adaptive.asidePaneWidth
import io.github.ronganam.dana.ui.components.accentFill
import io.github.ronganam.dana.ui.components.circuit.groupItemShape
import io.github.ronganam.dana.ui.components.pulseRing
import io.github.ronganam.dana.ui.screens.chat.ListeningLevel
import io.github.ronganam.dana.ui.screens.now.GoingOnSection
import io.github.ronganam.dana.ui.screens.now.LiveHandlers
import io.github.ronganam.dana.ui.screens.now.LiveWaitingCard
import io.github.ronganam.dana.ui.screens.now.NowLive
import io.github.ronganam.dana.ui.screens.now.NowLiveRow
import io.github.ronganam.dana.ui.shell.destinations.openLive
import io.github.ronganam.dana.ui.theme.circuitColors
import io.github.ronganam.dana.ui.viewmodels.MainViewModel

/**
 * Tabletop posture on a foldable (inner screen half-open on a desk):
 * - Top half (above the hinge): the shared thread, and "Going on" (running and
 *   waiting live activities) in a side column whenever anything is live.
 * - Hinge band: clear of interactive content (at least 16dp for a seamless fold).
 * - Bottom half (flat on the desk): a large hold/tap talk button centred over
 *   the docked ask bar (typing + camera / gallery photo).
 */
@Composable
internal fun TabletopFrame(
    viewModel: MainViewModel,
    posture: TabletopPosture,
    slots: ShellSlots,
    modifier: Modifier = Modifier
) {
    val nc = viewModel.nowController
    val liveList by nc.live.collectAsState()
    val live = remember(liveList) { NowLive.rows(liveList) }
    val liveHandlers = remember(viewModel) {
        LiveHandlers(
            act = { row, action -> nc.actLive(row.id, action) },
            open = { row -> openLive(viewModel, row) }
        )
    }

    LaunchedEffect(Unit) {
        nc.refresh()
        viewModel.chatController.resyncIfIdle()
    }

    val topWeight = posture.topFraction()
    val density = LocalDensity.current
    val hingeDp = with(density) { posture.hingeHeightPx.toDp() }.coerceAtLeast(16.dp)
    val imeVisible = WindowInsets.ime.getBottom(density) > 0

    CompositionLocalProvider(LocalShellLayout provides ShellLayout.FULL) {
        Column(modifier.fillMaxSize()) {
            // Top half: thread + "Going on" live activities.
            Box(Modifier.weight(topWeight).fillMaxWidth()) {
                if (live.isEmpty()) {
                    slots.thread(null)
                } else {
                    Row(Modifier.fillMaxSize()) {
                        Box(Modifier.weight(1f).fillMaxHeight()) { slots.thread(null) }
                        TabletopGoingOn(
                            rows = live,
                            handlers = liveHandlers,
                            modifier = Modifier
                                .width(asidePaneWidth())
                                .fillMaxHeight()
                                .background(MaterialTheme.colorScheme.surfaceContainerLow)
                                .edgeRule(start = true)
                        )
                    }
                }
            }

            // Crease clearance between viewing half and control deck.
            Spacer(
                Modifier
                    .fillMaxWidth()
                    .height(hingeDp)
                    .background(MaterialTheme.colorScheme.background)
            )

            // Bottom half: large talk button + ask bar on the flat deck.
            Box(
                Modifier
                    .weight(1f - topWeight)
                    .fillMaxWidth()
                    .background(MaterialTheme.colorScheme.surfaceContainerLow)
                    .edgeRule(top = true)
            ) {
                Column(
                    Modifier
                        .fillMaxSize()
                        .padding(horizontal = 24.dp, vertical = 12.dp),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Box(Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                        if (!imeVisible) TabletopTalkButton(viewModel)
                    }
                    Box(Modifier.widthIn(max = 640.dp).fillMaxWidth()) {
                        AskBar(viewModel)
                    }
                }
                io.github.ronganam.dana.ui.components.DanaSnackbarHost(
                    slots.snackbar,
                    Modifier.align(Alignment.BottomCenter).padding(12.dp).widthIn(max = 520.dp)
                )
            }
        }
    }
}

/** Waiting live activities first (warm cards with Approve / Deny), then "Going on" rows. */
@Composable
private fun TabletopGoingOn(
    rows: List<NowLiveRow>,
    handlers: LiveHandlers,
    modifier: Modifier = Modifier
) {
    val waiting = remember(rows) { rows.filter { it.waiting } }
    val running = remember(rows) { rows.filterNot { it.waiting } }
    Column(
        modifier
            .verticalScroll(rememberScrollState())
            .padding(vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        if (waiting.isNotEmpty()) {
            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                waiting.forEachIndexed { i, r ->
                    LiveWaitingCard(r, groupItemShape(i, waiting.size), handlers)
                }
            }
        }
        if (running.isNotEmpty()) {
            GoingOnSection(running, handlers, Modifier.padding(horizontal = 16.dp))
        }
    }
}

/**
 * Large tabletop talk control: hold > 500 ms to speak until release, or tap to
 * listen until silence / tap again. It rests while Dana answers: her Stop is
 * in the ask bar below, so a late tap here never stops her ([LateTap]).
 */
@Composable
private fun TabletopTalkButton(viewModel: MainViewModel) {
    val c = circuitColors
    val isRecording by viewModel.chatController.isRecording.collectAsState()
    val isStreaming by viewModel.chatController.isStreaming.collectAsState()
    val isCallActive by viewModel.callController.isCallActive.collectAsState()
    val serverStatus by viewModel.serverStatus.collectAsState()
    val listening = isRecording || isCallActive
    val offline = serverStatus.isOffline
    val mic = rememberVoiceToggle(viewModel)

    val toggle by rememberUpdatedState(mic)
    val isListening by rememberUpdatedState(listening)
    val answering by rememberUpdatedState(isStreaming)
    val late = remember { LateTap() }
    SideEffect { late.listening(listening) }
    val resting = isStreaming && !listening

    val (icon, label) = when {
        listening -> Icons.Filled.Stop to "Listening…"
        isStreaming -> Icons.Filled.Mic to "Dana is answering"
        else -> Icons.Filled.Mic to "Hold to talk"
    }

    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Row(
            Modifier
                .height(84.dp)
                .widthIn(min = 240.dp)
                .pulseRing(listening, c.accent)
                .clip(RoundedCornerShape(42.dp))
                .background(accentFill())
                .alpha(if (resting || offline && !listening) 0.5f else 1f)
                .semantics { role = Role.Button; contentDescription = label; if (resting) disabled() }
                .pointerInput(Unit) {
                    detectTapGestures(onPress = {
                        when {
                            isListening -> if (tryAwaitRelease() && isListening) { late.ended(); toggle() }
                            late.isLate() || answering -> Unit
                            else -> {
                                val down = System.currentTimeMillis()
                                toggle()
                                tryAwaitRelease()
                                if (System.currentTimeMillis() - down > HOLD_MS && isListening) { late.ended(); toggle() }
                            }
                        }
                    })
                }
                .padding(horizontal = 32.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center
        ) {
            Icon(icon, contentDescription = null, tint = c.onAccentFilled, modifier = Modifier.size(28.dp))
            Spacer(Modifier.width(12.dp))
            Text(label, style = MaterialTheme.typography.titleLarge, color = c.onAccentFilled, maxLines = 1)
        }
        if (listening) {
            ListeningLevel()
        }
    }
}
