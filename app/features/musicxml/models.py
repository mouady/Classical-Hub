from flask import has_request_context, request

from app import db


class MusicXMLScore(db.Model):
    __tablename__ = "musicxml_score"

    id = db.Column(db.Integer, primary_key=True)
    data_set_id = db.Column(
        db.Integer,
        db.ForeignKey("data_set.id", name="fk_musicxml_score_data_set_id_data_set", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    filename = db.Column(db.String(255), nullable=False)
    checksum = db.Column(db.String(120), nullable=False)
    size = db.Column(db.Integer, nullable=False)

    work_title = db.Column(db.String(255), nullable=True)
    composer = db.Column(db.String(255), nullable=True)
    key_signature = db.Column(db.String(64), nullable=True)
    time_signature = db.Column(db.String(32), nullable=True)
    part_count = db.Column(db.Integer, nullable=True)
    measure_count = db.Column(db.Integer, nullable=True)

    @property
    def name(self) -> str:
        return self.filename

    def get_formatted_size(self) -> str:
        from app.features.dataset.services import SizeService

        return SizeService().get_human_readable_size(self.size)

    def get_path(self) -> str:
        from app.features.musicxml.services import MusicXMLService

        return MusicXMLService().get_path_by_score(self)

    def to_dict(self) -> dict:
        base_url = request.host_url.rstrip("/") if has_request_context() else ""
        return {
            "id": self.id,
            "filename": self.filename,
            "name": self.filename,
            "checksum": self.checksum,
            "size_in_bytes": self.size,
            "size_in_human_format": self.get_formatted_size(),
            "work_title": self.work_title,
            "composer": self.composer,
            "key_signature": self.key_signature,
            "time_signature": self.time_signature,
            "part_count": self.part_count,
            "measure_count": self.measure_count,
            "url": f"{base_url}/musicxml/score/{self.id}/download",
            "raw_url": f"{base_url}/musicxml/score/{self.id}/raw",
        }

    def __repr__(self) -> str:
        return f"MusicXMLScore<{self.id}:{self.filename}>"
