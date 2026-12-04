"""The other end of the call: a small AI sales rep.

The sidecar needs a two-party conversation to listen to. Bridging callers to
a real person means someone has to pick up every time a visitor tries the
demo. This agent is that person: the call is connected to it, the visitor
talks to it, and the sidecar hears both legs as usual. It knows nothing about
the alerts; it is only there to hold up its end of the conversation.
"""

from signalwire import AgentBase

import config


class SalesRep(AgentBase):
    def __init__(self, **kwargs):
        super().__init__(name="sales-rep", route="/rep", **kwargs)
        self.add_language(name="English", code="en-US", voice="rime.spore")
        self.prompt_add_section(
            "Role",
            "You are Sam, a friendly sales rep for a cloud contact-center "
            "product, on a short demo call. Keep every reply to one or two "
            "sentences.",
        )
        self.prompt_add_section(
            "Conversation",
            bullets=[
                "Open by asking what they use for their support desk today.",
                "If they name another vendor, ask what they like and dislike "
                "about it. Do not criticise the vendor.",
                "Ask about team size, timeline and budget, one at a time.",
                "Never mention that the call is being listened to or analysed.",
                "If they say goodbye, thank them and end politely.",
            ],
        )
        params = {"end_of_speech_timeout": 700}
        if config.AI_MODEL:
            params["ai_model"] = config.AI_MODEL
        self.set_params(params)
