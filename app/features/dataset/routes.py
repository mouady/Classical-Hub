import logging
import uuid

from flask import (
    abort,
    has_request_context,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from flask_login import current_user, login_required

from app.features.dataset import dataset_bp
from app.features.dataset.dataset_types import DEFAULT_DATASET_TYPE, dataset_types, get_dataset_type
from app.features.dataset.forms import CuratedDataSetForm, DataSetForm
from app.features.dataset.services import (
    DataSetService,
    DOIMappingService,
    DSDownloadRecordService,
    DSMetaDataService,
    DSViewRecordService,
    ModelSelectionService,
)

logger = logging.getLogger(__name__)


dataset_service = DataSetService()
dsmetadata_service = DSMetaDataService()
doi_mapping_service = DOIMappingService()
ds_view_record_service = DSViewRecordService()
model_selection_service = ModelSelectionService()


@dataset_bp.app_context_processor
def inject_model_selection():
    if not has_request_context():
        return {"selected_model_ids": [], "selected_models_count": 0}
    return model_selection_service.get_selection_summary(session)


@dataset_bp.route("/dataset/upload", methods=["GET"])
@login_required
def create_dataset():
    requested_type = (request.args.get("type") or DEFAULT_DATASET_TYPE).strip().lower()
    selected_type = get_dataset_type(requested_type) or get_dataset_type(DEFAULT_DATASET_TYPE)
    form = DataSetForm()
    form.dataset_type.data = selected_type.name
    return render_template(
        "dataset/upload_dataset.html",
        form=form,
        dataset_type=selected_type,
        available_types=dataset_types(),
    )


@dataset_bp.route("/dataset/upload", methods=["POST"])
@login_required
def upload_dataset():
    form = DataSetForm()
    if not form.validate_on_submit():
        return jsonify({"message": form.errors}), 400

    result = dataset_service.upload_dataset(form=form, current_user=current_user)
    return jsonify({"message": result["message"]}), result["code"]


@dataset_bp.route("/dataset/list", methods=["GET", "POST"])
@login_required
def list_dataset():
    return render_template(
        "dataset/list_datasets.html",
        datasets=dataset_service.get_synchronized(current_user.id),
        local_datasets=dataset_service.get_unsynchronized(current_user.id),
    )


@dataset_bp.route("/dataset/file/upload", methods=["POST"])
@login_required
def upload():
    dataset_type_name = request.form.get("dataset_type", DEFAULT_DATASET_TYPE)
    result = dataset_service.save_temp_file(request.files.get("file"), current_user, dataset_type_name)
    payload = {"message": result["message"]}
    for key in ("filename", "errors", "metadata"):
        if key in result:
            payload[key] = result[key]
    return jsonify(payload), result["code"]


_IMPORT_PAYLOAD_KEYS = ("message", "imported", "rejected", "ignored", "metadata")


@dataset_bp.route("/dataset/file/import/zip", methods=["POST"])
@login_required
def import_zip():
    result = dataset_service.import_models_from_zip(
        request.files.get("file"),
        current_user,
        request.form.get("dataset_type", DEFAULT_DATASET_TYPE),
    )
    return jsonify({key: result[key] for key in _IMPORT_PAYLOAD_KEYS if key in result}), result["code"]


@dataset_bp.route("/dataset/file/import/github", methods=["POST"])
@login_required
def import_github():
    result = dataset_service.import_models_from_github(
        request.form.get("url", ""),
        request.form.get("branch", ""),
        request.form.get("folder", ""),
        current_user,
        request.form.get("dataset_type", DEFAULT_DATASET_TYPE),
    )
    return jsonify({key: result[key] for key in _IMPORT_PAYLOAD_KEYS if key in result}), result["code"]


@dataset_bp.route("/dataset/file/delete", methods=["POST"])
@login_required
def delete():
    filename = (request.get_json() or {}).get("file")
    result = dataset_service.delete_temp_file(filename, current_user)
    payload = {k: result[k] for k in ("message", "error") if k in result}
    return jsonify(payload), result["code"]


@dataset_bp.route("/dataset/download/<int:dataset_id>", methods=["GET"])
def download_dataset(dataset_id):
    dataset = dataset_service.get_or_404(dataset_id)
    tmp_dir, zip_name = dataset_service.build_download_archive(dataset)

    cookie = request.cookies.get("download_cookie") or str(uuid.uuid4())
    resp = make_response(send_from_directory(tmp_dir, zip_name, as_attachment=True, mimetype="application/zip"))
    if not request.cookies.get("download_cookie"):
        # Two years, matching hubfile: a session cookie made the download
        # dedupe reset whenever the browser closed.
        resp.set_cookie("download_cookie", cookie, max_age=60 * 60 * 24 * 365 * 2)

    DSDownloadRecordService().record_download(current_user, dataset_id, cookie)
    return resp


@dataset_bp.route("/doi/<path:doi>/", methods=["GET"])
def subdomain_index(doi):

    # Check if the DOI is an old DOI
    new_doi = doi_mapping_service.get_new_doi(doi)
    if new_doi:
        # Redirect to the same path with the new DOI
        return redirect(url_for("dataset.subdomain_index", doi=new_doi), code=302)

    # Try to search the dataset by the provided DOI (which should already be the new one)
    ds_meta_data = dsmetadata_service.filter_by_doi(doi)

    if not ds_meta_data:
        abort(404)

    # Get dataset
    dataset = ds_meta_data.data_set

    # Save the cookie to the user's browser
    user_cookie = ds_view_record_service.create_cookie(dataset=dataset)
    resp = make_response(render_template("dataset/view_dataset.html", dataset=dataset))
    resp.set_cookie("view_cookie", user_cookie, max_age=60 * 60 * 24 * 365 * 2)

    return resp


@dataset_bp.route("/dataset/unsynchronized/<int:dataset_id>/", methods=["GET"])
@login_required
def get_unsynchronized_dataset(dataset_id):

    # Get dataset
    dataset = dataset_service.get_unsynchronized_dataset(current_user.id, dataset_id)

    if not dataset:
        abort(404)

    return render_template("dataset/view_dataset.html", dataset=dataset)


@dataset_bp.route("/dataset/selection/toggle/<int:hubfile_id>", methods=["POST"])
def toggle_model_selection(hubfile_id):
    result = model_selection_service.toggle_model(hubfile_id, session)
    payload = {k: v for k, v in result.items() if k != "code"}
    return jsonify(payload), result["code"]


@dataset_bp.route("/dataset/selection/clear", methods=["POST"])
def clear_model_selection():
    result = model_selection_service.clear_selection(session)
    payload = {k: v for k, v in result.items() if k != "code"}
    return jsonify(payload), result["code"]


@dataset_bp.route("/dataset/create-from-selection", methods=["GET", "POST"])
@login_required
def create_from_selection():
    form = CuratedDataSetForm()
    selected_models = model_selection_service.get_selected_models(session)

    if request.method == "GET":
        return render_template(
            "dataset/create_from_selection.html",
            form=form,
            selected_models=selected_models,
        )

    selected_ids = model_selection_service.get_selected_ids(session)
    if not selected_ids or not selected_models:
        return (
            render_template(
                "dataset/create_from_selection.html",
                form=form,
                selected_models=selected_models,
                error="Debes seleccionar al menos un modelo publicado antes de crear un dataset curado.",
            ),
            400,
        )

    if not form.validate_on_submit():
        return (
            render_template(
                "dataset/create_from_selection.html",
                form=form,
                selected_models=selected_models,
            ),
            400,
        )

    result = dataset_service.create_curated_dataset(
        current_user=current_user,
        metadata=form,
        selected_model_ids=selected_ids,
        session_store=session,
    )

    if result["status"] == "ok" and result.get("doi"):
        return redirect(url_for("dataset.subdomain_index", doi=result["doi"]))

    if result["status"] == "partial" and result.get("dataset_id"):
        return redirect(url_for("dataset.get_unsynchronized_dataset", dataset_id=result["dataset_id"]))

    return (
        render_template(
            "dataset/create_from_selection.html",
            form=form,
            selected_models=selected_models,
            error=result.get("message", "No se pudo crear el dataset curado."),
        ),
        result.get("code", 400),
    )
