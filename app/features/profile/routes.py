from flask import flash, make_response, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required
from splent_framework.utils.form_helpers import form_error, form_success

from app.features.auth.services import AuthenticationService, TwoFactorService
from app.features.profile import profile_bp
from app.features.profile.forms import TwoFactorDisableForm, TwoFactorSetupForm, UserProfileForm
from app.features.profile.services import UserProfileService

authentication_service = AuthenticationService()
user_profile_service = UserProfileService()
two_factor_service = TwoFactorService()

#: Session key for the TOTP secret shown in the QR code until the user confirms it.
TWO_FACTOR_SETUP_SESSION_KEY = "two_factor_setup_secret"


@profile_bp.route("/profile/edit", methods=["GET", "POST"])
@login_required
def edit_profile():
    profile = authentication_service.get_authenticated_user_profile()
    if not profile:
        return redirect(url_for("public.index"))

    # obj=profile prefills the form on GET; on POST it backfills any field
    # absent from the submitted data, so a partial edit keeps stored values.
    form = UserProfileForm(obj=profile)
    if request.method == "POST":
        result, errors = user_profile_service.update_profile(profile.id, form)
        if errors:
            return form_error("profile/edit.html", form, errors)
        return form_success("profile.edit_profile", "Profile updated successfully")

    return render_template("profile/edit.html", form=form)


@profile_bp.route("/profile/summary")
@login_required
def my_profile():
    page = request.args.get("page", 1, type=int)
    summary = user_profile_service.summary_for_user(current_user.id, page)
    return render_template(
        "profile/summary.html",
        user_profile=current_user.profile,
        user=current_user,
        **summary,
    )


def _no_store(body):
    """Keep pages that show the TOTP secret or the recovery codes out of the browser cache."""
    response = make_response(body)
    response.headers["Cache-Control"] = "no-store"
    return response


@profile_bp.route("/profile/2fa/setup", methods=["GET", "POST"])
@login_required
def two_factor_setup():
    user = current_user._get_current_object()
    if user.two_factor_enabled:
        session.pop(TWO_FACTOR_SETUP_SESSION_KEY, None)
        flash("Two-factor authentication is already enabled.", "info")
        return redirect(url_for("profile.my_profile"))

    form = TwoFactorSetupForm()
    secret = session.get(TWO_FACTOR_SETUP_SESSION_KEY)
    code_error = None

    if request.method == "POST":
        if not secret:
            flash("Your setup expired. Scan the new QR code and try again.", "error")
            return redirect(url_for("profile.two_factor_setup"))
        if form.validate_on_submit():
            recovery_codes = two_factor_service.enable(user, secret, form.code.data)
            if recovery_codes is not None:
                session.pop(TWO_FACTOR_SETUP_SESSION_KEY, None)
                return _no_store(
                    render_template("profile/two_factor_recovery_codes.html", recovery_codes=recovery_codes)
                )
            code_error = "Invalid code. Check that the time on your device is correct and try again."
    elif not secret:
        # Reuse a pending secret on reload so the QR code the user already scanned stays valid.
        secret = two_factor_service.generate_secret()
        session[TWO_FACTOR_SETUP_SESSION_KEY] = secret

    uri = two_factor_service.provisioning_uri(secret, user.email)
    return _no_store(
        render_template(
            "profile/two_factor_setup.html",
            form=form,
            qr_code=two_factor_service.qr_data_uri(uri),
            formatted_secret=two_factor_service.format_secret(secret),
            code_error=code_error,
        )
    )


@profile_bp.route("/profile/2fa/disable", methods=["GET", "POST"])
@login_required
def two_factor_disable():
    user = current_user._get_current_object()
    if not user.two_factor_enabled:
        flash("Two-factor authentication is not enabled.", "info")
        return redirect(url_for("profile.my_profile"))

    form = TwoFactorDisableForm()
    code_error = None
    if request.method == "POST" and form.validate_on_submit():
        if two_factor_service.disable(user, form.code.data):
            session.pop(TWO_FACTOR_SETUP_SESSION_KEY, None)
            return form_success("profile.my_profile", "Two-factor authentication has been disabled.")
        code_error = "Invalid code. Two-factor authentication is still enabled."

    return render_template("profile/two_factor_disable.html", form=form, code_error=code_error)
