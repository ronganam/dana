"""The ``matters`` addon: bookings, orders, refunds, visits, invoices and the like, found in the messages businesses
send, followed until they are finished, and compared with the calendar and the statements (docs/matters.md)."""

from core.addons import Addon, LlmJob, Need, SayKind, Touches
from addons.matters import extract, store

addon = Addon(
    store.ADDON, order=179, default_on=True, title="Matters", icon="package",
    description="Follows your bookings, orders, refunds and visits, and tells you when something doesn't add up",
    features=("Finds bookings, orders, deliveries, refunds, visits and invoices in messages from businesses",
              "Compares them with your calendar and your statements, and offers to fix what differs",
              "Tells you before free cancellation ends, and when a refund or a delivery is late",
              "Closes each only when there is proof that it is finished"),
    examples=("A visit was moved, and your calendar has the old hour", "A refund that was promised in 14 days didn't come"),
    needs=(Need("addon", "gmail", "Reading mail from businesses", optional=True),
           Need("addon", "whatsapp", "Reading WhatsApp messages from businesses", optional=True),
           Need("addon", "phone", "Reading SMS, app notifications and calls with businesses", optional=True),
           Need("addon", "calendar", "Comparing with your calendar, and fixing it", optional=True),
           Need("addon", "money", "Seeing refunds arrive and charges made twice", optional=True),
           Need("addon", "style", "Drafting messages in your words", optional=True)),
    touches=Touches(reads=("gmail", "whatsapp", "phone", "calendar", "money", "people", "contacts"), acts_outside=True),
    llm_jobs={extract.READ: LlmJob("fast", "Finding bookings and orders in messages", background=True),
              extract.SAME: LlmJob("fast", "Matching messages about one booking", background=True)},
    says=(SayKind("mismatch", "Something doesn't add up", "moment"),
          SayKind("cancel_by", "Free cancellation is about to end", "now", needs=True),
          SayKind("late", "A refund or a delivery is late", "moment"),
          SayKind("expires", "Something runs out or renews soon", "quiet")),
    on_change=store.turned_off,
    modules=("screens", "news"),
)
