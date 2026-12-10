from flask import Response, jsonify, redirect, send_from_directory, url_for
from flask_login import login_required

from app.features.musicxml import musicxml_bp
from app.features.musicxml.services import MusicXMLService

musicxml_service = MusicXMLService()


@musicxml_bp.route("/musicxml/upload", methods=["GET"])
@login_required
def upload_redirect():
    return redirect(url_for("dataset.create_dataset", type="musicxml"))


@musicxml_bp.route("/musicxml/score/<int:score_id>/view", methods=["GET"])
def view_score(score_id: int):
    score = musicxml_service.get_or_404(score_id)
    try:
        content = musicxml_service.read_text(score)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500
    if content is None:
        return jsonify({"success": False, "error": "File not found"}), 404
    return jsonify({"success": True, "content": content, "metadata": score.to_dict()})


@musicxml_bp.route("/musicxml/score/<int:score_id>/raw", methods=["GET"])
def raw_score(score_id: int):
    score = musicxml_service.get_or_404(score_id)
    content = musicxml_service.read_text(score)
    if content is None:
        return jsonify({"success": False, "error": "File not found"}), 404
    return Response(content, mimetype="application/xml")


@musicxml_bp.route("/musicxml/score/<int:score_id>/download", methods=["GET"])
def download_score(score_id: int):
    score = musicxml_service.get_or_404(score_id)
    directory = musicxml_service.directory_for(score)
    return send_from_directory(directory=directory, path=score.filename, as_attachment=True)


@musicxml_bp.route("/musicxml/score/<int:score_id>/check", methods=["GET"])
def check_score(score_id: int):
    score = musicxml_service.get_or_404(score_id)
    errors = musicxml_service.validate_score(score)
    if errors:
        return jsonify({"errors": errors}), 400
    return jsonify({"message": "Valid MusicXML 4.0 score"}), 200
