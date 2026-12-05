"""The ``people`` addon (People)."""

from core.addons import Addon, Field, PromptPart, LlmJob, Page, Nav, Need, Touches
from addons.people.values import ADDON

addon = Addon(ADDON, web=(Page("people", panel="people.js", style="people.css", nav=Nav("People", icon="users", order=40)),), order=60, default_on=True, llm_jobs={"people_brief": LlmJob("fast", "People briefs", background=True)}, title="People", icon="users",
    needs=(Need("addon", "contacts", "Names, numbers and birthdays from your Google Contacts", optional=True),
           Need("addon", "phone", "Your calls and notifications on each person's page", optional=True)),
    touches=Touches(reads=("contacts", "phone", "tasks")),
    settings=(Field("proposals", "Where Dana's proposals to fill people in from your calls show", "now",
                    label="Proposals from calls", help="now (also one a day on the Now screen), page (only on "
                    "each person's page and in the weekly review) or off", placeholder="now"),),
    description="The people you talk to and a brief on each",
                     features=("A page per person: who they are, your calls and open things",
                               "A short brief before you call or meet them",
                               "Relations, names and notes proposed from your calls, for you to accept"),
                     prompt_parts=(PromptPart("undoable", "people", rank=50),))
