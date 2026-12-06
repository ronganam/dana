package io.github.ronganam.dana.ui.shell.destinations

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import io.github.ronganam.dana.ui.components.circuit.LocalPageBack
import io.github.ronganam.dana.ui.screens.people.PeopleListPane
import io.github.ronganam.dana.ui.screens.people.PersonPane
import io.github.ronganam.dana.ui.shell.Destination
import io.github.ronganam.dana.ui.shell.LocalShellLayout
import io.github.ronganam.dana.ui.shell.ShellLayout
import io.github.ronganam.dana.ui.viewmodels.MainViewModel
import io.github.ronganam.dana.ui.viewmodels.Place

/**
 * People (More → People) on the shell's panes: unfolded, the people list in
 * the list pane and the open person in the stage (the first person when
 * nothing is open yet); on the cover the list, and a person over it with a
 * back arrow.
 */
@Composable
fun rememberPeopleDestination(viewModel: MainViewModel): Destination {
    val c = viewModel.peopleController
    val selectedId by c.selectedId.collectAsState()
    val people by c.people.collectAsState()
    val stacked = LocalShellLayout.current == ShellLayout.STACKED
    LaunchedEffect(Unit) { c.fetch() }
    // Unfolded, show someone instead of an empty stage.
    LaunchedEffect(stacked, people.isNotEmpty()) {
        if (!stacked && selectedId == null) people.firstOrNull()?.let { c.select(it.id) }
    }
    val picked = stacked && selectedId != null
    return Destination(
        place = Place.MORE,
        picked = picked,
        onBack = { c.select(null) },
        list = { PeopleListPane(viewModel, onBack = LocalPageBack.current, markSelected = !stacked) },
        stage = { PersonPane(viewModel, onBack = if (stacked) ({ c.select(null) }) else null) },
        title = "People"
    )
}
