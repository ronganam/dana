package io.github.ronganam.dana

import androidx.activity.ComponentActivity
import androidx.lifecycle.lifecycleScope
import io.github.ronganam.dana.data.pairing.AccountData
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.launch

/** Paired as another user: what this screen and its view models hold is the last one's, so it starts anew ([again]). */
fun ComponentActivity.startOverForAnotherUser(again: () -> Unit = { recreate() }) {
    lifecycleScope.launch {
        AccountData.changed.drop(1).collect {
            viewModelStore.clear()
            again()
        }
    }
}
