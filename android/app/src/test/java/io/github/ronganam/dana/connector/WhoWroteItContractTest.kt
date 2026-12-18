package io.github.ronganam.dana.connector

import io.github.ronganam.dana.data.models.AppAuthorship
import io.github.ronganam.dana.data.models.Person
import io.github.ronganam.dana.data.models.PersonTask
import io.github.ronganam.dana.data.models.Task
import io.github.ronganam.dana.data.network.ApiJson
import io.github.ronganam.dana.data.projects.ProjectsJson
import io.github.ronganam.dana.data.shopping.ShoppingJson
import io.github.ronganam.dana.data.shopping.ShoppingView
import io.github.ronganam.dana.projects.ProjectsFixture
import io.github.ronganam.dana.shopping.ShoppingFixture
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Who wrote a row (server docs/connector.md, "Whose words"): tasks, shopping items, knowledge
 * entries and people a connected app wrote some text of carry `added_by_app` (shopping items and
 * people `app_text` too, a person's tasks `app_id` / `app_columns`); the app reads them and says
 * "Added by ‹app›" in the row's detail. The shared fixtures (`server/tests/fixtures`) carry the
 * fields for the user's own rows (null, `{}`); an app's row is read from the same shapes.
 */
class WhoWroteItContractTest {
    /** Every object under [e] that has [key]. */
    private fun having(e: Any?, key: String): List<JsonObject> = when (e) {
        is JsonObject -> (if (key in e) listOf(e) else emptyList()) + e.values.flatMap { having(it, key) }
        is JsonArray -> e.flatMap { having(it, key) }
        else -> emptyList()
    }

    @Test fun theFixturesCarryTheFieldsAndTheUsersOwnRowsSayNothing() {
        val shopping = ShoppingFixture.keys().flatMap { having(ShoppingFixture.obj(it), "added_by_app") }
        assertTrue("the shopping fixture's items carry added_by_app and app_text", shopping.size > 10 && shopping.all { "app_text" in it })
        val screen = ShoppingFixture.screen("owner_shared")
        assertTrue(screen.items.isNotEmpty())
        assertTrue("the user's own items: no app", screen.items.all { it.addedByApp == null && it.appText.isEmpty() })
        assertTrue(screen.items.all { ShoppingView.draft(it).addedByApp == null })

        val entries = having(ProjectsFixture.json, "added_by_app")
        assertTrue("the knowledge fixture's entries carry added_by_app", entries.isNotEmpty())
        entries.forEach { assertNull(ProjectsJson.entry(it).addedByApp) }
    }

    @Test fun anAppsRowsSayWhoWroteThem() {
        val screen = ShoppingJson.screen(
            ShoppingFixture.obj("owner_alone").let { body ->
                val items = (body.getValue("items") as JsonArray).toMutableList()
                val first = items.first() as JsonObject
                items[0] = JsonObject(first + mapOf(
                    "added_by_app" to ApiJson.parseToJsonElement("\"Claude\""),
                    "app_text" to ApiJson.parseToJsonElement("""{"name": "app_1", "quantity": "", "note": "app_1"}"""),
                ))
                JsonObject(body + ("items" to JsonArray(items)))
            }
        )!!
        val item = screen.items.first { it.addedByApp != null }
        assertEquals("Claude", item.addedByApp)
        assertEquals(mapOf("name" to "app_1", "note" to "app_1"), item.appText)
        assertEquals("Claude", ShoppingView.draft(item).addedByApp)

        val task = ApiJson.decodeFromString(Task.serializer(), """{"id": "t1", "title": "Call Robin", "added_by_app": "Claude"}""")
        assertEquals("Claude", task.addedByApp)
        assertNull(ApiJson.decodeFromString(Task.serializer(), """{"id": "t2", "title": "Water the plants", "added_by_app": null}""").addedByApp)

        val entry = ProjectsJson.entry(ApiJson.parseToJsonElement("""{"id": "e1", "project_id": "p1", "title": "Quote", "added_by_app": "a connected app"}"""))
        assertEquals("a connected app", entry.addedByApp)

        val person = ApiJson.decodeFromString(Person.serializer(),
            """{"id": "p1", "name": "Maya", "added_by_app": "Claude", "app_text": {"name": "", "aliases": "", "relation": "app_1", "notes": "app_1"}}""")
        assertEquals("Claude", person.addedByApp)
        assertEquals(mapOf("relation" to "app_1", "notes" to "app_1"), person.appColumns)
        val own = ApiJson.decodeFromString(Person.serializer(), """{"id": "p2", "name": "Gal", "added_by_app": null, "app_text": {}}""")
        assertNull(own.addedByApp)
        assertEquals(emptyMap<String, String>(), own.appColumns)

        val personTask = ApiJson.decodeFromString(PersonTask.serializer(),
            """{"id": "t1", "title": "Send Maya the photos", "added_by_app": "Claude", "app_id": "app_1", "app_columns": ["title"]}""")
        assertEquals(listOf("title"), personTask.appColumns)
        assertEquals("app_1", personTask.appId)
    }

    @Test fun theLineIsQuiet() {
        assertEquals("Added by Claude", AppAuthorship.line("Claude"))
        assertEquals("Added by a connected app", AppAuthorship.line(" a connected app "))
        assertNull(AppAuthorship.line(null))
        assertNull(AppAuthorship.line("  "))
        assertEquals(emptyMap<String, String>(), AppAuthorship.columns(ApiJson.parseToJsonElement("[1]")))
    }
}
