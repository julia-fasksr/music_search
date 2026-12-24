"""Проверка соответствия кода проектной диаграмме классов."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from musicselector import abstract, processor, providers, selection  # noqa: E402


class ModelTest(unittest.TestCase):
    def test_realizations(self):
        pairs = [(providers.LlmProvider, abstract.IAiProvider),
                 (providers.CatalogDbProvider, abstract.ICatalogProvider),
                 (providers.MessageSourceProvider, abstract.IMessageController),
                 (selection.MusicSelectionTask, abstract.ISelectionTask),
                 (selection.AnalyzeRequestStage, abstract.ISelectionStage),
                 (selection.SearchTracksStage, abstract.ISelectionStage),
                 (selection.ComposeSelectionStage, abstract.ISelectionStage),
                 (selection.SaveRatingStage, abstract.ISelectionStage)]
        for implementation, interface in pairs:
            self.assertTrue(issubclass(implementation, interface))
        self.assertTrue(callable(processor.SelectionProcessor.Iteration))


if __name__ == "__main__":
    unittest.main()
