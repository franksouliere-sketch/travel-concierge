"""Destination research specialist (Google Search grounding), used as an AgentTool.

Built-in ``google_search`` is isolated in its own agent and exposed to the
coordinator through ``AgentTool``; this is the recommended way to combine a
built-in grounding tool with ordinary function tools.
"""

from google.adk.agents import Agent
from google.adk.tools import google_search
from google.adk.tools.agent_tool import AgentTool

from app.models import fast_model
from app.prompts import with_constitution

destination_researcher = Agent(
    name="destination_researcher",
    model=fast_model(),
    description="Researches destinations, events, seasons, visa and entry basics using Google Search.",
    instruction=with_constitution(
        """
You research travel questions with Google Search: what a destination is like,
seasonal events, neighborhoods, entry/visa basics, local customs.
- Answer in at most 8 bullets, factual and current. Mention the season/month.
- Cite source site names inline (e.g. "(lonelyplanet.com)").
- For visas, add: "Confirm with the official embassy/government site."
- Never quote flight or hotel prices; those come from the specialists' tools.
"""
    ),
    tools=[google_search],
)

destination_research_tool = AgentTool(agent=destination_researcher)
