from flask import flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_user, logout_user
from splent_framework.utils.form_helpers import form_error

from app.features.auth import auth_bp
from app.features.auth.forms import LoginForm, SignupForm, TwoFactorLoginForm
from app.features.auth.services import AuthenticationService, LoginResult, TwoFactorLoginResult, TwoFactorService
from app.features.profile.services import UserProfileService

authentication_service = AuthenticationService()
user_profile_service = UserProfileService()
two_factor_service = TwoFactorService()


@auth_bp.route("/signup/", methods=["GET", "POST"])
def show_signup_form():
    if current_user.is_authenticated:
        return redirect(url_for("public.index"))

    form = SignupForm()
    if form.validate_on_submit():
        email = form.email.data
        if not authentication_service.is_email_available(email):
            return form_error("auth/signup_form.html", form, {"email": [f"{email} in use"]})

        user = authentication_service.create_with_profile(**form.data)
        login_user(user, remember=True)
        return redirect(url_for("public.index"))

    return render_template("auth/signup_form.html", form=form)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("public.index"))

    form = LoginForm()
    if request.method == "POST" and form.validate_on_submit():
        result = authentication_service.login(
            form.email.data, form.password.data, remember=form.remember_me.data, session_store=session
        )
        if result is LoginResult.SUCCESS:
            return redirect(url_for("public.index"))
        if result is LoginResult.TWO_FACTOR_REQUIRED:
            return redirect(url_for("auth.login_two_factor"))
        return form_error("auth/login_form.html", form, {"credentials": ["Invalid credentials"]})

    return render_template("auth/login_form.html", form=form)


@auth_bp.route("/login/2fa", methods=["GET", "POST"])
def login_two_factor():
    if current_user.is_authenticated:
        return redirect(url_for("public.index"))

    if two_factor_service.get_pending_login(session) is None:
        flash("Your sign-in expired. Enter your email and password again.", "error")
        return redirect(url_for("auth.login"))

    form = TwoFactorLoginForm()
    code_error = None
    if request.method == "POST" and form.validate_on_submit():
        result = two_factor_service.complete_pending_login(form.code.data, session)
        if result is TwoFactorLoginResult.SUCCESS:
            return redirect(url_for("public.index"))
        if result is TwoFactorLoginResult.INVALID_CODE:
            attempts_left = two_factor_service.remaining_attempts(session)
            code_error = f"Invalid code. You have {attempts_left} attempts left."
        elif result is TwoFactorLoginResult.TOO_MANY_ATTEMPTS:
            flash("Too many invalid codes. Enter your email and password again.", "error")
            return redirect(url_for("auth.login"))
        else:
            flash("Your sign-in expired. Enter your email and password again.", "error")
            return redirect(url_for("auth.login"))

    return render_template("auth/login_two_factor.html", form=form, code_error=code_error)


@auth_bp.route("/logout")
def logout():
    logout_user()
    return redirect(url_for("public.index"))
