"""Пакет Selection: задача подбора и её этапы."""
from .abstract import ISelectionStage, ISelectionTask


class AnalyzeRequestStage(ISelectionStage):
    def __init__(self, ai):
        self.ai = ai

    def Execute(self, context):
        context.tags = self.ai.ExtractTags(context.request.text)
        context.request.tags = context.tags

    def IsCompleted(self, context):
        return bool(context.tags)


class SearchTracksStage(ISelectionStage):
    def __init__(self, catalog):
        self.catalog = catalog

    def Execute(self, context):
        context.recommendations = self.catalog.FindTracks(context.tags, context.request.tracksCount)

    def IsCompleted(self, context):
        return bool(context.recommendations)


class ComposeSelectionStage(ISelectionStage):
    def __init__(self, catalog):
        self.catalog = catalog

    def Execute(self, context):
        ranked = sorted(context.recommendations, key=lambda r: (-r.score, r.track.title))
        for position, recommendation in enumerate(ranked, 1):
            recommendation.position = position
        context.recommendations = context.request.recommendations = ranked
        context.request = self.catalog.SaveRequest(context.request)

    def IsCompleted(self, context):
        return bool(context.request.id)


class SaveRatingStage(ISelectionStage):
    """Оценка ставится подборке и записывается в каждую её рекомендацию."""

    def __init__(self, catalog):
        self.catalog = catalog
        self.rating = 0
        self.saved = False

    def Execute(self, context):
        results = [self.catalog.SaveRating(r.id, self.rating) for r in context.recommendations]
        self.saved = bool(results) and all(results)

    def IsCompleted(self, context):
        return self.saved


class MusicSelectionTask(ISelectionTask):
    def __init__(self, ai, catalog):
        self.analyze = AnalyzeRequestStage(ai)          # currentStage = 0
        self.search = SearchTracksStage(catalog)        # currentStage = 1
        self.compose = ComposeSelectionStage(catalog)   # currentStage = 2
        self.save_rating = SaveRatingStage(catalog)     # currentStage = 3
        self.catalog = catalog

    def Iteration(self, event):
        context = event.context
        if event.type == "rating":
            context.currentStage = 3
            self.save_rating.rating = event.rating
            self.save_rating.Execute(context)
            return
        context.currentStage = 0
        context.tags, context.recommendations = [], []
        self.analyze.Execute(context)
        if not self.analyze.IsCompleted(context):
            # запрос сохраняется и без подборки: он нужен для истории и уточнения
            context.request = self.catalog.SaveRequest(context.request)
            return
        for stage, step in ((1, self.search), (2, self.compose)):
            context.currentStage = stage
            step.Execute(context)
