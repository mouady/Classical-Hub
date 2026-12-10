from splent_framework.repositories.BaseRepository import BaseRepository

from app.features.musicxml.models import MusicXMLScore


class MusicXMLScoreRepository(BaseRepository):
    def __init__(self):
        super().__init__(MusicXMLScore)

    def get_by_dataset(self, dataset_id: int) -> list[MusicXMLScore]:
        return self.model.query.filter_by(data_set_id=dataset_id).order_by(self.model.id.asc()).all()

    def count_scores(self) -> int:
        return self.model.query.count()
