
import hashlib
import secrets
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from bson import ObjectId
from flask import (
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import (
    current_user,
    login_required,
    login_user,
    logout_user,
)
from werkzeug.security import check_password_hash, generate_password_hash

from blueprints.auth import auth_bp
from blueprints.auth.forms import (
    AdminResetPasswordForm,
    ChangePasswordForm,
    LoginForm,
)
from extensions import mongo
from services.audit import log_event
from services.login_security import (
    active_lock,
    attempt_keys,
    record_failure,
    record_success,
)
from services.profile_photo import (
    ProfilePhotoTooLargeError,
    UnreadableProfilePhotoError,
    UnsupportedProfilePhotoError,
    save_photo,
    stored_photo_url,
)
from utils.normalization import normalize_name
from utils.decorators import require_role
from data.seed_official_data import ACADEMIC_YEAR, OFFICIAL_SCHEDULE_KEYS


# =========================================================
# HELPER
# =========================================================

def _now():
    """Waktu saat ini dalam format UTC tanpa timezone."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _ip_key(keys):
    """Mengambil key alamat IP dari daftar attempt keys."""
    return next(key for kind, key in keys if kind == "ip")


def _is_active(document):
    """
    Mendukung struktur status aktif lama dan baru.
    Field 'active' menjadi prioritas.
    """
    if not document:
        return False

    active = document.get("active", document.get("is_active", False))
    is_active = document.get("is_active", document.get("active", False))
    return active is True and is_active is True


def _is_deleted(document):
    return bool(document and document.get("is_deleted") is True)


def _matches_teacher_identity(user, teacher, identity_value):
    value = (identity_value or "").strip()
    if not value:
        return False
    identity_values = {
        str(teacher.get(field, "")).strip()
        for field in ("identity_number", "nip", "nuptk")
        if teacher.get(field)
    }
    if value in identity_values:
        return True
    initial_hash = user.get("initial_password_hash")
    if isinstance(initial_hash, str):
        try:
            return check_password_hash(initial_hash, value)
        except (ValueError, TypeError):
            return False
    return False


def _find_teacher_by_name(username):
    """
    Mencari guru berdasarkan nama lengkap.

    Pencarian dilakukan dengan normalisasi agar:
    - ADI IRAWAN
    - Adi Irawan
    - adi irawan
    - ADI    IRAWAN

    dianggap sama.

    Hanya membaca koleksi guru; tidak mengubah data.
    Jumlah guru saat ini relatif kecil sehingga pencarian
    seluruh dokumen guru masih ringan.
    """
    normalized_username = normalize_name(username)

    if not normalized_username:
        return None

    for teacher in mongo.db.teachers.find({}):
        possible_names = [
            teacher.get("name", ""),
            teacher.get("login_alias", ""),
            teacher.get("username", ""),
        ]

        for possible_name in possible_names:
            if (
                possible_name
                and normalize_name(possible_name) == normalized_username
            ):
                return teacher

    return None


def _login_error_context(locked_until=None, failure_count=0):
    seconds_remaining = 0

    if locked_until:
        remaining = (locked_until - _now()).total_seconds()
        seconds_remaining = max(1, int(remaining + 0.999))

    return {
        "locked_until": locked_until,
        "seconds_remaining": seconds_remaining,
        "failure_count": failure_count,
        "max_failures": current_app.config["LOGIN_MAX_FAILURES"],
    }


def _password_not_expired(user):
    """Memeriksa masa berlaku password jika field tersedia."""
    expires_at = user.get("password_expires_at")

    if not expires_at:
        return True

    if not isinstance(expires_at, datetime):
        return False

    # Menyamakan format datetime agar tidak terjadi
    # perbandingan antara datetime aware dan naive.
    if expires_at.tzinfo is not None:
        expires_at = expires_at.astimezone(timezone.utc).replace(
            tzinfo=None
        )

    return expires_at > _now()


def _valid_password(user, password):
    """Memeriksa password terhadap hash yang tersimpan."""
    if not user:
        return False

    password_hash = user.get("password_hash")

    if not password_hash or not isinstance(password_hash, str):
        return False

    try:
        return check_password_hash(password_hash, password)
    except (ValueError, TypeError):
        return False


def _identity_password_values(teacher):
    return {
        str(teacher.get(field, "")).strip()
        for field in ("identity_number", "nip", "nuptk")
        if teacher and teacher.get(field)
    }


def _password_matches_account_identity(password, user, teacher):
    if normalize_name(password) == normalize_name(user.get("username", "")):
        return True
    return (password or "").strip() in _identity_password_values(teacher)


def _password_is_initial_identity(password, teacher):
    return (password or "").strip() in _identity_password_values(teacher)


# =========================================================
# LOGIN
# =========================================================

@auth_bp.route("/login", methods=["GET", "POST"])
def login():

    if current_user.is_authenticated:
        return redirect(url_for("index"))

    form = LoginForm()
    state = _login_error_context()

    if request.method == "GET":
        keys = attempt_keys("", request.remote_addr)
        state = _login_error_context(
            active_lock(mongo.db, keys)
        )

    if form.validate_on_submit():

        normalized_username = normalize_name(form.username.data)

        keys = attempt_keys(
            normalized_username,
            request.remote_addr,
        )

        # -------------------------------------------------
        # PERIKSA LOCKOUT
        # -------------------------------------------------

        locked_until = active_lock(mongo.db, keys)

        if locked_until:
            state = _login_error_context(
                locked_until=locked_until
            )

            log_event(
                mongo.db,
                "login_locked",
                normalized_username,
                _ip_key(keys),
                details={"reason": "active_lockout"},
            )

            flash(
                "Terlalu banyak percobaan login. "
                "Silakan tunggu sebelum mencoba kembali.",
                "danger",
            )

            return (
                render_template(
                    "login.html",
                    form=form,
                    **state,
                ),
                429,
            )

        user = mongo.db.users.find_one(
            {
                "$or": [
                    {"normalized_username": normalized_username},
                    {"username": form.username.data.strip()},
                    {"normalized_email": normalized_username},
                    {"email": form.username.data.strip()},
                ]
            }
        )
        if not user:
            teacher_match = _find_teacher_by_name(form.username.data)
            if teacher_match:
                user = mongo.db.users.find_one(
                    {"teacher_id": teacher_match["_id"]}
                )
        teacher = (
            mongo.db.teachers.find_one({"_id": user.get("teacher_id")})
            if user and user.get("teacher_id")
            else None
        )

        def fail_login(message, reason):
            failure_count, failure_lock = record_failure(mongo.db, keys)
            log_event(
                mongo.db,
                "login_failed",
                normalized_username,
                _ip_key(keys),
                details={"reason": reason},
            )
            state.update(
                _login_error_context(failure_lock, failure_count)
            )
            flash(message, "danger")
            return (
                render_template("login.html", form=form, **state),
                429 if failure_lock else 401,
            )

        if (
            not user
            or _is_deleted(user)
            or not teacher
            or _is_deleted(teacher)
        ):
            return fail_login(
                "Akun Anda belum terdaftar dalam sistem. Silakan periksa kembali data login Anda.",
                "account_not_registered",
            )

        if not _is_active(user) or not _is_active(teacher):
            return fail_login(
                "Akun Anda sedang dinonaktifkan. Hubungi Admin.",
                "account_inactive",
            )

        password_matches = _valid_password(user, form.password.data)
        password_valid = (
            _password_not_expired(user) and password_matches
        )

        if not password_valid:

            failure_count, locked_until = record_failure(
                mongo.db,
                keys,
            )

            log_event(
                mongo.db,
                "login_failed",
                normalized_username,
                _ip_key(keys),
                details={
                    "reason": "invalid_credentials_or_inactive"
                },
            )

            state = _login_error_context(
                locked_until,
                failure_count,
            )

            flash(
                "Username atau kata sandi tidak sesuai.",
                "danger",
            )

            status = 429 if locked_until else 401

            return (
                render_template(
                    "login.html",
                    form=form,
                    **state,
                ),
                status,
            )

        # -------------------------------------------------
        # VALIDASI ROLE
        # -------------------------------------------------

        roles = user.get("roles", [])
        selected_role = form.role.data

        if selected_role not in roles:
            failure_count, locked_until = record_failure(
                mongo.db,
                keys,
            )

            log_event(
                mongo.db,
                "login_failed",
                normalized_username,
                _ip_key(keys),
                details={
                    "reason": "invalid_credentials_or_role",
                },
            )

            flash(
                "Username atau kata sandi tidak sesuai.",
                "danger",
            )

            state = _login_error_context(
                locked_until,
                failure_count,
            )
            return (
                render_template(
                    "login.html",
                    form=form,
                    **state,
                ),
                429 if locked_until else 401,
            )

        must_change_password = user.get("must_change_password") is True or (
            _password_is_initial_identity(form.password.data, teacher)
        )
        if must_change_password and user.get("must_change_password") is not True:
            mongo.db.users.update_one(
                {"_id": user["_id"]},
                {"$set": {"must_change_password": True}},
            )
            user["must_change_password"] = True

        # -------------------------------------------------
        # LOGIN BERHASIL
        # -------------------------------------------------

        now = _now()

        record_success(
            mongo.db,
            keys,
            now,
        )

        mongo.db.users.update_one(
            {"_id": user["_id"]},
            {
                "$set": {
                    "last_login": now,
                    "updated_at": now,
                }
            },
        )

        log_event(
            mongo.db,
            "login_succeeded",
            normalized_username,
            _ip_key(keys),
            user_id=user["_id"],
            details={
                "selected_role": selected_role,
            },
        )

        from models.user import User

        account = User.from_document(user)

        login_user(
            account,
            remember=form.remember.data,
            fresh=True,
        )

        session.permanent = form.remember.data
        session["active_role"] = selected_role

        if (
            current_app.config.get("ENFORCE_PASSWORD_CHANGE", True)
            and must_change_password
        ):
            return redirect(url_for("auth.change_password"))
        return redirect(url_for("index"))

    return render_template(
        "login.html",
        form=form,
        **state,
    )


# =========================================================
# LOGOUT
# =========================================================

@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():

    logout_user()
    session.clear()
    session["_remember"] = "clear"

    flash(
        "Anda telah keluar.",
        "success",
    )

    return redirect(url_for("auth.login"))


# =========================================================
# CHANGE PASSWORD
# =========================================================

@auth_bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():

    form = ChangePasswordForm()

    if request.method == "POST":

        if not form.validate_on_submit():

            flash(
                "Periksa kembali isian. Password baru minimal "
                "12 karakter dan konfirmasi harus sama.",
                "danger",
            )

            return render_template(
                "change_password.html",
                form=form,
            ), 400

        user = mongo.db.users.find_one(
            {
                "_id": ObjectId(current_user.id)
            }
        )

        if not user or not _valid_password(
            user,
            form.current_password.data,
        ):

            log_event(
                mongo.db,
                "password_change_failed",
                normalize_name(current_user.username),
                _ip_key(
                    attempt_keys("", request.remote_addr)
                ),
                user_id=ObjectId(current_user.id),
                details={
                    "reason": "incorrect_current_password"
                },
            )

            flash(
                "Kata sandi saat ini tidak sesuai.",
                "danger",
            )

            return render_template(
                "change_password.html",
                form=form,
            ), 400

        if (
            _valid_password(user, form.new_password.data)
        ):

            flash(
                "Kata sandi baru harus berbeda dari "
                "kata sandi saat ini.",
                "danger",
            )

            return render_template(
                "change_password.html",
                form=form,
            ), 400

        teacher = (
            mongo.db.teachers.find_one({"_id": user.get("teacher_id")})
            if user.get("teacher_id")
            else None
        )
        if _password_matches_account_identity(
            form.new_password.data, user, teacher
        ):
            flash(
                "Kata sandi baru tidak boleh sama dengan NIP/NUPTK atau username.",
                "danger",
            )
            return render_template("change_password.html", form=form), 400

        now = _now()

        mongo.db.users.update_one(
            {
                "_id": ObjectId(current_user.id)
            },
            {
                "$set": {
                    "password_hash": generate_password_hash(
                        form.new_password.data
                    ),
                    "must_change_password": False,
                    "password_changed_at": now,
                    "session_version": secrets.token_urlsafe(18),
                    "updated_at": now,
                },
                "$unset": {
                    "password_expires_at": "",
                },
            },
        )

        log_event(
            mongo.db,
            "password_changed",
            normalize_name(current_user.username),
            _ip_key(
                attempt_keys("", request.remote_addr)
            ),
            user_id=ObjectId(current_user.id),
        )

        updated_user = mongo.db.users.find_one(
            {"_id": ObjectId(current_user.id)}
        )
        from models.user import User

        active_role = session.get("active_role")
        login_user(
            User.from_document(updated_user),
            remember=session.get("_remember") == "set",
            fresh=True,
        )
        if active_role in updated_user.get("roles", []):
            session["active_role"] = active_role

        flash(
            "Kata sandi berhasil diperbarui.",
            "success",
        )

        return redirect(url_for("index"))

    return render_template(
        "change_password.html",
        form=form,
    )


# =========================================================
# FORGOT PASSWORD
# =========================================================

@auth_bp.route("/forgot-password", methods=["GET"])
def forgot_password():

    return render_template("forgot_password.html")


# =========================================================
# ADMIN: DAFTAR AKUN
# =========================================================

@auth_bp.route("/profil", methods=["GET"])
@login_required
def profile():
    user = mongo.db.users.find_one({"_id": ObjectId(current_user.id)})
    if not user:
        abort(404)
    teacher_id = user.get("teacher_id")
    teacher = mongo.db.teachers.find_one({"_id": teacher_id}) if teacher_id else None
    homeroom = mongo.db.homeroom_teachers.find_one(
        {"teacher_id": teacher_id, "academic_year": ACADEMIC_YEAR},
    ) if teacher_id else None
    homeroom_class = (
        mongo.db.classes.find_one({"_id": homeroom["class_id"]})
        if homeroom else None
    )
    role_labels = {
        "GURU": "Guru",
        "WALI_KELAS": "Wali Kelas",
        "ADMIN": "Administrator",
    }
    known_role_order = ("GURU", "WALI_KELAS", "ADMIN")
    raw_roles = user.get("roles", [])
    if isinstance(raw_roles, str):
        raw_roles = [raw_roles]
    normalized_roles = {
        str(role).strip().upper()
        for role in raw_roles
        if str(role).strip()
    }
    ordered_roles = [
        role for role in known_role_order if role in normalized_roles
    ] + sorted(normalized_roles.difference(known_role_order))
    account_roles = [
        {"code": role, "label": role_labels.get(role, role)}
        for role in ordered_roles
    ]

    display_name = (
        teacher.get("name", "") if teacher else user.get("username", "")
    )
    name_parts = display_name.strip().split()
    initials = (
        f"{display_name.strip()[0]}{display_name.strip()[-1]}".upper()
        if display_name.strip()
        else "?"
    )
    avatar_tone = (
        f"pf-avatar-tone-{hashlib.sha256(display_name.casefold().encode('utf-8')).digest()[0] % 6}"
    )

    identity_type = ""
    identity_number = ""
    homeroom_student_count = 0
    teaching_subjects = []
    teaching_classes = []
    teaching_shifts = []
    weekly_period_count = 0
    has_class_restrictions = bool(
        teacher and teacher.get("class_restrictions_enabled")
    )
    profile_photo_url = stored_photo_url(user)
    profile_photo_exists = profile_photo_url is not None
    if teacher:
        identity_type = (
            teacher.get("identity_type")
            or ("NIP" if teacher.get("nip") else "NUPTK" if teacher.get("nuptk") else "")
        ).upper()
        identity_number = (
            teacher.get("identity_number")
            or teacher.get(identity_type.lower(), "")
        )
        if homeroom_class:
            homeroom_student_count = mongo.db.students.count_documents(
                {
                    "academic_year": ACADEMIC_YEAR,
                    "class_id": homeroom_class["_id"],
                    "is_active": True,
                }
            )

        subject_names = {
            "B.INDO": "Bahasa Indonesia",
            "B.INGGRIS": "Bahasa Inggris",
            "B.SUNDA": "Bahasa Sunda",
            "MTK": "Matematika",
            "INFOR": "Informatika",
            "PANCASILA": "Pendidikan Pancasila",
            "SENBUD": "Seni Budaya",
            "PABP": "Pendidikan Agama dan Budi Pekerti",
            "BK": "Bimbingan Konseling",
            "PJOK": "PJOK",
            "IPA": "IPA",
            "IPS": "IPS",
            "PRAKARYA": "Prakarya",
        }
        teaching_slots = list(
            mongo.db.kbm_schedule.find(
                {
                    "teacher_id": teacher["_id"],
                    "academic_year": ACADEMIC_YEAR,
                    "is_active": True,
                    "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
                }
            )
        )
        teaching_subjects = sorted(
            {
                subject_names.get(slot.get("subject"), slot.get("subject", ""))
                for slot in teaching_slots
                if slot.get("subject")
            }
        )
        teaching_classes = sorted(
            {slot["class_name"] for slot in teaching_slots if slot.get("class_name")}
        )
        if has_class_restrictions:
            assigned_class_names = {
                school_class["name"]
                for school_class in mongo.db.classes.find(
                    {
                        "_id": {
                            "$in": teacher.get("authorized_class_ids", [])
                        },
                        "is_active": True,
                    },
                    {"name": 1},
                )
            }
            teaching_classes = sorted(set(teaching_classes) | assigned_class_names)
        teaching_shifts = sorted(
            {slot["shift"] for slot in teaching_slots if slot.get("shift")}
        )
        weekly_period_count = len(teaching_slots)
    status_code = (
        user.get("account_status")
        or ("active" if user.get("active", user.get("is_active", False)) else "inactive")
    ).upper()
    account_status = {
        "ACTIVE": "Aktif",
        "INACTIVE": "Tidak aktif",
    }.get(status_code, status_code)
    last_login = user.get("last_login")
    if isinstance(last_login, datetime):
        if last_login.tzinfo is None:
            last_login = last_login.replace(tzinfo=timezone.utc)
        last_login = last_login.astimezone(
            ZoneInfo("Asia/Jakarta")
        ).strftime("%d/%m/%Y %H:%M WIB")
    else:
        last_login = "Belum pernah login"
    active_role = session.get("active_role")
    active_role_label = role_labels.get(
        str(active_role or "").strip().upper(),
        str(active_role or "").strip().upper() or "Tidak tersedia",
    )

    return render_template(
        "profil.html",
        user=user,
        teacher=teacher,
        homeroom_class=homeroom_class,
        academic_year=ACADEMIC_YEAR,
        active_role=active_role,
        active_role_label=active_role_label,
        account_roles=account_roles,
        display_name=display_name,
        identity_type=identity_type,
        identity_number=identity_number,
        account_status=account_status,
        last_login=last_login,
        homeroom_student_count=homeroom_student_count,
        teaching_subjects=teaching_subjects,
        teaching_classes=teaching_classes,
        teaching_shifts=teaching_shifts,
        weekly_period_count=weekly_period_count,
        has_class_restrictions=has_class_restrictions,
        initials=initials,
        avatar_tone=avatar_tone,
        profile_photo_exists=profile_photo_exists,
        profile_photo_url=profile_photo_url,
        must_change_password=bool(user.get("must_change_password")),
    )


@auth_bp.post("/profil/foto")
@login_required
def upload_profile_photo():
    user = mongo.db.users.find_one({"_id": ObjectId(current_user.id)})
    teacher = (
        mongo.db.teachers.find_one({"_id": user.get("teacher_id")})
        if user and user.get("teacher_id")
        else None
    )
    if not teacher:
        abort(404)

    max_bytes = current_app.config["PROFILE_PHOTO_MAX_BYTES"]
    content_length = request.content_length
    if content_length is not None and content_length > max_bytes + 64 * 1024:
        flash("Ukuran foto maksimal 2 MB.", "danger")
        return profile(), 400

    uploaded_file = request.files.get("photo")
    if not uploaded_file or not uploaded_file.filename:
        flash("Pilih foto terlebih dahulu.", "danger")
        return profile(), 400

    data_bytes = uploaded_file.stream.read(max_bytes + 1)
    try:
        photo_data_url = save_photo(data_bytes)
    except ProfilePhotoTooLargeError:
        flash("Ukuran foto maksimal 2 MB.", "danger")
        return profile(), 400
    except UnsupportedProfilePhotoError:
        flash("Foto harus berupa JPG, PNG, atau WebP.", "danger")
        return profile(), 400
    except UnreadableProfilePhotoError:
        flash("File gambar tidak dapat dibaca.", "danger")
        return profile(), 400
    mongo.db.users.update_one(
        {"_id": user["_id"]},
        {"$set": {"profile_photo_url": photo_data_url}},
    )

    log_event(
        mongo.db,
        "profile_photo_updated",
        normalize_name(user.get("username", current_user.username)),
        _ip_key(attempt_keys("", request.remote_addr)),
        user_id=user["_id"],
        details={"teacher_id": str(teacher["_id"])},
    )
    flash("Foto profil berhasil diperbarui.", "success")
    return redirect(url_for("auth.profile"))


@auth_bp.post("/profil/foto/hapus")
@login_required
def delete_profile_photo():
    user = mongo.db.users.find_one({"_id": ObjectId(current_user.id)})
    teacher = (
        mongo.db.teachers.find_one({"_id": user.get("teacher_id")})
        if user and user.get("teacher_id")
        else None
    )
    if not teacher:
        abort(404)

    mongo.db.users.update_one(
        {"_id": user["_id"]},
        {"$unset": {"profile_photo_url": ""}},
    )
    log_event(
        mongo.db,
        "profile_photo_deleted",
        normalize_name(user.get("username", current_user.username)),
        _ip_key(attempt_keys("", request.remote_addr)),
        user_id=user["_id"],
        details={"teacher_id": str(teacher["_id"])},
    )
    flash("Foto profil dihapus.", "success")
    return redirect(url_for("auth.profile"))


@auth_bp.route("/admin/accounts/teachers/new", methods=["GET", "POST"])
def admin_create_teacher():
    abort(404)


@auth_bp.route("/admin/accounts", methods=["GET"])
@login_required
@require_role("ADMIN")
def admin_accounts():

    accounts = []
    search = request.args.get("q", "").strip().casefold()

    users = mongo.db.users.find({}).sort(
        "username",
        1,
    )

    for user in users:
        if _is_deleted(user):
            continue

        teacher = mongo.db.teachers.find_one(
            {
                "_id": user.get("teacher_id")
            }
        )

        if teacher and not _is_deleted(teacher):
            if search and search not in normalize_name(teacher.get("name", "")).casefold() and search not in str(user.get("username", "")).casefold():
                continue

            class_ids = teacher.get("authorized_class_ids", [])
            class_names = []
            if teacher.get("class_restrictions_enabled"):
                class_names = [
                    school_class["name"]
                    for school_class in mongo.db.classes.find(
                        {
                            "_id": {"$in": class_ids},
                            "is_active": True,
                        }
                    ).sort("name", 1)
                ]
            accounts.append(
                {
                    "id": str(user["_id"]),
                    "username": user.get("username", ""),
                    "name": teacher.get("name", ""),
                    "roles": user.get("roles", []),
                    "is_active": _is_active(user),
                    "admin_created_teacher": bool(teacher.get("admin_created")),
                    "class_restrictions_enabled": bool(
                        teacher.get("class_restrictions_enabled")
                    ),
                    "authorized_class_ids": [str(class_id) for class_id in class_ids],
                    "authorized_class_names": class_names,
                }
            )

    return render_template(
        "akun_pengguna.html",
        accounts=accounts,
        form=AdminResetPasswordForm(),
        classes=list(mongo.db.classes.find({"is_active": True}).sort("name", 1)),
        search=request.args.get("q", "").strip(),
    )


# =========================================================
# ADMIN: UPDATE ACCOUNT
# =========================================================

@auth_bp.route("/admin/accounts/<account_id>", methods=["POST"])
@login_required
@require_role("ADMIN")
def admin_update_account(account_id):
    if not ObjectId.is_valid(account_id):
        abort(404)

    target = mongo.db.users.find_one({"_id": ObjectId(account_id)})
    if not target or _is_deleted(target):
        abort(404)

    teacher = mongo.db.teachers.find_one({"_id": target.get("teacher_id")})
    if not teacher or _is_deleted(teacher):
        abort(404)
    previous_class_ids = [
        str(class_id) for class_id in teacher.get("authorized_class_ids", [])
    ]
    next_class_ids = list(teacher.get("authorized_class_ids", []))
    if (
        teacher.get("class_restrictions_enabled")
        and request.form.get("manage_authorized_classes") == "1"
    ):
        requested_class_ids = request.form.getlist("authorized_class_ids")
        if any(not ObjectId.is_valid(value) for value in requested_class_ids):
            abort(400, description="Pilihan kelas mengajar tidak valid.")
        parsed_class_ids = [ObjectId(value) for value in requested_class_ids]
        valid_class_ids = {
            school_class["_id"]
            for school_class in mongo.db.classes.find(
                {
                    "_id": {"$in": parsed_class_ids},
                    "is_active": True,
                },
                {"_id": 1},
            )
        }
        if len(valid_class_ids) != len(set(parsed_class_ids)):
            abort(400, description="Pilihan kelas mengajar tidak valid.")
        next_class_ids = sorted(valid_class_ids, key=str)

    roles = set(request.form.getlist("roles"))
    allowed_roles = {"GURU", "WALI_KELAS", "ADMIN"}
    roles.intersection_update(allowed_roles)
    if not roles:
        roles = {"GURU"}

    is_active = request.form.get("is_active") == "1"
    previous_roles = set(target.get("roles", []))
    previous_active = _is_active(target)
    if target["_id"] == ObjectId(current_user.id) and not is_active:
        abort(400, description="Administrator tidak dapat menonaktifkan akunnya sendiri.")
    if "ADMIN" in previous_roles and (
        not is_active or "ADMIN" not in roles
    ):
        other_active_admins = [
            user
            for user in mongo.db.users.find(
                {"roles": "ADMIN", "_id": {"$ne": target["_id"]}}
            )
            if _is_active(user)
        ]
        if not other_active_admins:
            abort(
                409,
                description="Role ADMIN terakhir tidak dapat dicabut atau dinonaktifkan.",
            )

    account_changed = previous_roles != roles or previous_active != is_active
    class_changed = (
        teacher.get("class_restrictions_enabled")
        and previous_class_ids != [str(class_id) for class_id in next_class_ids]
    )
    updated_at = _now()
    user_updates = {
        "roles": sorted(roles),
        "is_active": is_active,
        "active": is_active,
        "account_status": "active" if is_active else "inactive",
        "updated_at": updated_at,
    }
    if account_changed or class_changed:
        user_updates["session_version"] = secrets.token_urlsafe(18)
    mongo.db.users.update_one(
        {"_id": target["_id"]},
        {"$set": user_updates},
    )
    mongo.db.teachers.update_one(
        {"_id": teacher["_id"]},
        {
            "$set": {
                "active": is_active,
                "is_active": is_active,
                "account_status": "active" if is_active else "inactive",
                "updated_at": updated_at,
            }
        },
    )
    if account_changed:
        log_event(
            mongo.db,
            "admin_account_access_updated",
            teacher.get("normalized_name", ""),
            _ip_key(attempt_keys("", request.remote_addr)),
            user_id=target["_id"],
            details={
                "before": {
                    "roles": sorted(previous_roles),
                    "active": previous_active,
                },
                "after": {
                    "roles": sorted(roles),
                    "active": is_active,
                },
                "updated_by": str(current_user.id),
            },
        )
    if class_changed:
        previous_class_names = [
            item["name"]
            for item in mongo.db.classes.find(
                {"_id": {"$in": [ObjectId(value) for value in previous_class_ids]}},
                {"name": 1},
            )
        ]
        next_class_names = [
            item["name"]
            for item in mongo.db.classes.find(
                {"_id": {"$in": next_class_ids}}, {"name": 1}
            )
        ]
        mongo.db.teachers.update_one(
            {"_id": teacher["_id"]},
            {
                "$set": {
                    "authorized_class_ids": next_class_ids,
                    "updated_at": updated_at,
                }
            },
        )
        log_event(
            mongo.db,
            "teacher_classes_updated",
            teacher.get("normalized_name", ""),
            _ip_key(attempt_keys("", request.remote_addr)),
            user_id=target["_id"],
            details={
                "before": previous_class_names,
                "after": next_class_names,
                "updated_by": str(current_user.id),
            },
        )
    flash("Informasi akun berhasil diperbarui.", "success")
    return redirect(url_for("auth.admin_accounts"))


# =========================================================
# ADMIN: RESET PASSWORD
# =========================================================

@auth_bp.route(
    "/admin/accounts/reset-password",
    methods=["POST"],
)
@login_required
@require_role("ADMIN")
def admin_reset_password():

    form = AdminResetPasswordForm()

    if not form.validate_on_submit():

        flash(
            "Permintaan reset tidak valid.",
            "danger",
        )

        return redirect(
            url_for("auth.admin_accounts")
        )

    administrator = mongo.db.users.find_one(
        {
            "_id": ObjectId(current_user.id)
        }
    )

    if not administrator or not _valid_password(
        administrator,
        form.current_password.data,
    ):

        flash(
            "Kata sandi administrator tidak sesuai.",
            "danger",
        )

        return redirect(
            url_for("auth.admin_accounts")
        )

    if not ObjectId.is_valid(
        form.target_user_id.data
    ):

        flash(
            "Akun tujuan tidak ditemukan.",
            "danger",
        )

        return redirect(
            url_for("auth.admin_accounts")
        )

    target = mongo.db.users.find_one(
        {
            "_id": ObjectId(form.target_user_id.data)
        }
    )

    target_teacher = (
        mongo.db.teachers.find_one({"_id": target.get("teacher_id")})
        if target and not _is_deleted(target)
        else None
    )
    if not target_teacher or _is_deleted(target_teacher):
        flash("Akun tujuan tidak ditemukan.", "danger")
        return redirect(url_for("auth.admin_accounts"))

    if not _matches_teacher_identity(
        target,
        target_teacher,
        form.identity_verification.data,
    ):
        flash("NIP/NUPTK atau kata sandi awal guru tidak sesuai.", "danger")
        return redirect(url_for("auth.admin_accounts"))

    if _valid_password(target, form.new_password.data):
        flash("Kata sandi baru harus berbeda dari kata sandi sebelumnya.", "danger")
        return redirect(url_for("auth.admin_accounts"))

    if _password_matches_account_identity(
        form.new_password.data, target, target_teacher
    ):
        flash(
            "Kata sandi baru tidak boleh sama dengan NIP/NUPTK atau username.",
            "danger",
        )
        return redirect(url_for("auth.admin_accounts"))

    now = _now()

    mongo.db.users.update_one(
        {
            "_id": target["_id"]
        },
        {
            "$set": {
                "password_hash": generate_password_hash(form.new_password.data),
                "must_change_password": True,
                "password_changed_at": now,
                "session_version": secrets.token_urlsafe(18),
                "updated_at": now,
                "password_reset_by": administrator["_id"],
            },
            "$unset": {"password_expires_at": ""},
        },
    )

    log_event(
        mongo.db,
        "admin_password_reset",
        target.get("username", ""),
        _ip_key(
            attempt_keys("", request.remote_addr)
        ),
        user_id=target["_id"],
        details={
            "reset_by": str(administrator["_id"])
        },
    )

    flash("Password berhasil direset.", "success")
    return redirect(url_for("auth.admin_accounts"))


@auth_bp.post("/admin/accounts/<account_id>/delete")
@login_required
@require_role("ADMIN")
def admin_delete_teacher(account_id):
    if not ObjectId.is_valid(account_id):
        abort(404)
    account = mongo.db.users.find_one({"_id": ObjectId(account_id)})
    if not account or _is_deleted(account):
        abort(404)
    teacher = mongo.db.teachers.find_one({"_id": account.get("teacher_id")})
    if not teacher or _is_deleted(teacher):
        abort(404)
    if _is_active(account) or _is_active(teacher):
        abort(400, description="Guru harus dinonaktifkan sebelum dihapus.")
    if account["_id"] == ObjectId(current_user.id):
        abort(400, description="Administrator tidak dapat menghapus akunnya sendiri.")

    now = _now()
    mongo.db.users.update_one(
        {"_id": account["_id"]},
        {
            "$set": {
                "is_deleted": True,
                "is_active": False,
                "active": False,
                "session_version": secrets.token_urlsafe(18),
                "updated_at": now,
            }
        },
    )
    mongo.db.teachers.update_one(
        {"_id": teacher["_id"]},
        {
            "$set": {
                "is_deleted": True,
                "is_active": False,
                "active": False,
                "updated_at": now,
            }
        },
    )
    log_event(
        mongo.db,
        "admin_teacher_deleted",
        teacher.get("normalized_name", ""),
        _ip_key(attempt_keys("", request.remote_addr)),
        user_id=account["_id"],
        details={"deleted_by": str(current_user.id)},
    )
    flash("Data guru berhasil dihapus dari daftar.", "success")
    return redirect(url_for("auth.admin_accounts"))
