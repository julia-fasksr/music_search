"""SelectionProcessor: получает события и передаёт их задаче подбора."""
from .model import Request, SelectionContext, User
from .selection import MusicSelectionTask


class SelectionProcessor:
    def __init__(self, ai, catalog, messages, configuration):
        self.ai, self.catalog, self.messages = ai, catalog, messages
        self.configuration = configuration
        self.task = MusicSelectionTask(ai, catalog)

    def Iteration(self, event):
        context = SelectionContext(user=User(id=event.userId))
        if event.type == "rating":
            context.request = self.catalog.GetRequest(event.requestId, event.userId)
            if context.request is None:
                return
            context.recommendations = context.request.recommendations
        else:
            count = int(self.configuration.configurations["tracksCount"])
            context.request = Request(text=event.text, tracksCount=count, clarified=event.clarified)
            context.request.userId = event.userId
        event.context = context
        self.task.Iteration(event)
        self.messages.SendMessage(event.userId, self._answer(event, context))

    def _answer(self, event, context):
        if event.type == "rating":
            return "rated"
        if not context.tags:
            return f"clarify:{context.request.id}"
        return f"selection:{context.request.id}"
