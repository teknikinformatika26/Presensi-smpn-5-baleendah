
import click
import os
from datetime import datetime

from dotenv import load_dotenv
load_dotenv()

from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import LoginManager, current_user, logout_user
from flask_wtf.csrf import CSRFError, CSRFProtect
from bson import ObjectId
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from extensions import mongo
from data.seed_official_data import seed_official_data
from services.weekly_attendance import (
    get_dashboard_attendance_scope,
    get_weekly_attendance,
)
from services.profile_photo import stored_photo_url


# =========================================================
# KONFIGURASI LOGIN
# =========================================================

login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = "Silakan masuk untuk melanjutkan."
login_manager.login_message_category = "warning"

csrf = CSRFProtect()


# =========================================================
# APPLICATION FACTORY
# =========================================================

def create_app(test_config=None, mongo_client=None):

    project_root = os.path.abspath(os.path.dirname(__file__))

    app = Flask(
        __name__,
        template_folder=os.path.join(project_root, "templates"),
        static_folder=os.path.join(project_root, "static"),
        static_url_path="/static",
    )

    # Memperbaiki error Jinja2: 'chr' is undefined
    app.jinja_env.globals["chr"] = chr

    # =====================================================
    # KONFIGURASI APLIKASI
    # =====================================================

    app.config.from_object(Config)

    if test_config:
        app.config.update(test_config)

    secret_key = app.config.get("SECRET_KEY")
    if not secret_key or str(secret_key).startswith("REPLACE_WITH_"):
        raise RuntimeError(
            "SECRET_KEY wajib diganti dengan nilai acak unik sebelum aplikasi dijalankan."
        )

    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["REMEMBER_COOKIE_HTTPONLY"] = True
    app.config["MAX_CONTENT_LENGTH"] = int(app.config["MAX_CONTENT_LENGTH"])
    if app.config.get("PROXY_FIX_ENABLED"):
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=app.config["PROXY_FIX_X_FOR"],
            x_proto=app.config["PROXY_FIX_X_PROTO"],
            x_host=app.config["PROXY_FIX_X_HOST"],
            x_port=app.config["PROXY_FIX_X_PORT"],
            x_prefix=app.config["PROXY_FIX_X_PREFIX"],
        )

    # =====================================================
    # INISIALISASI EXTENSIONS
    # =====================================================

    mongo.init_app(app, mongo_client=mongo_client)
    login_manager.init_app(app)
    csrf.init_app(app)

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'self'; "
            "object-src 'none'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "font-src 'self' data:; "
            "connect-src 'self'"
        )
        if request.is_secure or app.config.get("SESSION_COOKIE_SECURE"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    # =====================================================
    # REGISTER BLUEPRINT
    # =====================================================

    from blueprints.auth.routes import auth_bp
    from blueprints.school.routes import school_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(school_bp)

    @app.before_request
    def require_password_change():
        if (
            app.config.get("ENFORCE_PASSWORD_CHANGE", True)
            and current_user.is_authenticated
            and current_user.must_change_password
            and request.endpoint not in {
                "auth.change_password",
                "auth.logout",
                "static",
            }
        ):
            return redirect(url_for("auth.change_password"))

    # =====================================================
    # DASHBOARD UTAMA
    # =====================================================

    @app.get("/api/dashboard/weekly-attendance")
    def weekly_attendance_api():
        if not current_user.is_authenticated:
            return jsonify({"error": "Silakan masuk terlebih dahulu."}), 401

        allowed_roles = set(current_user.roles) & {"GURU", "WALI_KELAS", "ADMIN"}
        active_role = session.get("active_role")
        if active_role not in allowed_roles:
            if len(allowed_roles) == 1:
                active_role = next(iter(allowed_roles))
                session["active_role"] = active_role
            else:
                return jsonify({"error": "Peran aktif tidak valid."}), 403

        account = mongo.db.users.find_one({"_id": ObjectId(current_user.id)})
        teacher = (
            mongo.db.teachers.find_one({"_id": account.get("teacher_id")})
            if account
            else None
        )
        if not teacher:
            return jsonify({"error": "Akun guru tidak tersedia."}), 403

        attendance_scope, _homeroom, _school_class = (
            get_dashboard_attendance_scope(mongo.db, active_role, teacher)
        )
        from services.school_clock import school_now

        return jsonify(
            get_weekly_attendance(
                mongo.db,
                attendance_scope,
                school_now(),
                active_role,
            )
        )

    @app.get("/")
    def index():

        # Pastikan pengguna sudah login
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login"))

        # Ambil peran aktif dari session
        active_role = session.get("active_role")

        allowed_roles = set(current_user.roles) & {"GURU", "WALI_KELAS", "ADMIN"}
        if active_role not in allowed_roles:
            if len(allowed_roles) == 1:
                active_role = next(iter(allowed_roles))
                session["active_role"] = active_role
            else:
                logout_user()
                session.clear()
                session["_remember"] = "clear"
                return redirect(url_for("auth.login"))

        # Pilih dashboard sesuai peran
        role_templates = {
            "GURU": "dashboard_guru.html",
            "WALI_KELAS": "dashboard_wali_kelas.html",
            "ADMIN": "dashboard_admin.html",
        }

        template_name = role_templates.get(active_role)

        if not template_name:
            logout_user()
            session.clear()
            session["_remember"] = "clear"
            return redirect(url_for("auth.login"))

        # =================================================
        # FUNGSI MENGHITUNG DATA DENGAN AMAN
        # =================================================

        # =================================================
        # STATISTIK DASHBOARD
        # =================================================

        from data.seed_official_data import ACADEMIC_YEAR, OFFICIAL_SCHEDULE_KEYS
        from services.school_calendar import (
            MONTH_NAMES_ID,
            holiday_name,
            is_school_day,
            month_calendar,
            next_school_day,
            semester_label,
        )
        from services.school_clock import school_now

        current_time = school_now()
        today_is_school_day = is_school_day(current_time.date())
        today_holiday_name = holiday_name(current_time.date())
        attendance_date = datetime.combine(current_time.date(), datetime.min.time())
        account = mongo.db.users.find_one({"_id": ObjectId(current_user.id)})
        teacher = (
            mongo.db.teachers.find_one({"_id": account["teacher_id"]})
            if account
            else None
        )
        if not teacher:
            abort(403)
        homeroom_class = None
        homeroom_name = None
        homeroom_shift = None
        attendance_scope, homeroom, school_class = (
            get_dashboard_attendance_scope(mongo.db, active_role, teacher)
        )
        if active_role == "WALI_KELAS":
            homeroom_class = school_class["name"]
            homeroom_name = homeroom.get("display_name") or teacher["name"]
            shifts = mongo.db.kbm_schedule.distinct(
                "shift",
                {
                    "academic_year": ACADEMIC_YEAR,
                    "class_id": school_class["_id"],
                    "is_active": True,
                    "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
                },
            )
            homeroom_shift = shifts[0] if len(shifts) == 1 else None

        stats = {
            "total_siswa": mongo.db.students.count_documents(
                {"academic_year": ACADEMIC_YEAR, "is_active": True}
            ),
            "total_guru": 0,
            "total_kelas": mongo.db.classes.count_documents({"is_active": True}),

            "hadir": 0,
            "sakit": 0,
            "izin": 0,
            "alpa": 0,
        }
        teacher_account_status = {
            user["teacher_id"]: (
                user.get("active", user.get("is_active", False)) is True
                and user.get("is_active", user.get("active", False)) is True
                and user.get("is_deleted") is not True
            )
            for user in mongo.db.users.find(
                {"teacher_id": {"$exists": True}},
                {"teacher_id": 1, "active": 1, "is_active": 1, "is_deleted": 1},
            )
        }
        stats["total_guru"] = sum(
            1
            for teacher_record in mongo.db.teachers.find(
                {},
                {"active": 1, "is_active": 1, "is_deleted": 1},
            )
            if teacher_record.get("is_deleted") is not True
            and teacher_record.get(
                "active", teacher_record.get("is_active", False)
            ) is True
            and teacher_record.get(
                "is_active", teacher_record.get("active", False)
            ) is True
            and teacher_account_status.get(teacher_record["_id"], True)
        )
        active_schedule_filter = {
            "academic_year": ACADEMIC_YEAR,
            "is_active": True,
            "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
        }
        morning_classes = len(
            mongo.db.kbm_schedule.distinct(
                "class_id",
                {**active_schedule_filter, "shift": "PAGI"},
            )
        )
        afternoon_classes = len(
            mongo.db.kbm_schedule.distinct(
                "class_id",
                {**active_schedule_filter, "shift": "SIANG"},
            )
        )
        homeroom_gender_totals = None
        if active_role == "WALI_KELAS":
            class_roster_filter = {
                "academic_year": ACADEMIC_YEAR,
                "class_id": attendance_scope["class_id"],
                "is_active": True,
            }
            stats["total_siswa"] = mongo.db.students.count_documents(
                class_roster_filter
            )
            stats["total_kelas"] = 1
            homeroom_gender_totals = {
                "L": mongo.db.students.count_documents(
                    {**class_roster_filter, "gender": "L"}
                ),
                "P": mongo.db.students.count_documents(
                    {**class_roster_filter, "gender": "P"}
                ),
            }

        attendance_filter = {
            "date": attendance_date,
            "academic_year": ACADEMIC_YEAR,
            **attendance_scope,
        }
        today_sessions = list(mongo.db.attendance.find(attendance_filter))
        weekly_chart = get_weekly_attendance(
            mongo.db,
            attendance_scope,
            current_time,
            active_role,
        )
        if active_role in {"WALI_KELAS", "ADMIN"}:
            today_progress = next(
                (
                    day
                    for day in weekly_chart["days"]
                    if day["date"] == current_time.date().isoformat()
                ),
                None,
            )
            if today_progress:
                for stat_key in ("hadir", "sakit", "izin", "alpa"):
                    stats[stat_key] = today_progress[stat_key]
                stats["persentase_hadir"] = (
                    today_progress["percentage"]
                    if active_role == "WALI_KELAS"
                    else today_progress["attendance_rate"]
                ) or 0
            else:
                stats["persentase_hadir"] = 0

        role_scope = {"academic_year": ACADEMIC_YEAR, **attendance_scope}
        recent_activities = []
        activity_records = list(
            mongo.db.attendance.find(role_scope).sort("updated_at", -1).limit(5)
        )
        for record in activity_records:
            updated_at = record.get("updated_at") or record.get("created_at")
            submitted_at = record.get("submitted_at")
            activity = {
                "class_name": record.get("class_name", "Kelas"),
                "subject": record.get("subject", "Mata pelajaran"),
                "shift": record.get("shift", ""),
                "updated_at": updated_at,
                "updated_label": (
                    updated_at.strftime("%d %b %Y, %H:%M")
                    if updated_at
                    else "Waktu tidak tersedia"
                ),
                "action": (
                    "Presensi diperbarui"
                    if submitted_at and updated_at and updated_at > submitted_at
                    else "Presensi dikirim"
                ),
                "student_count": len(record.get("students", [])),
            }
            if active_role != "GURU":
                statuses = {"H": 0, "S": 0, "I": 0, "A": 0}
                for student_attendance in record.get("students", []):
                    status = student_attendance.get("status")
                    if status in statuses:
                        statuses[status] += 1
                activity["statuses"] = statuses
            recent_activities.append(activity)

        schedule_filter = {
            "academic_year": ACADEMIC_YEAR,
            "weekday": current_time.isoweekday(),
            "is_active": True,
            "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
        }
        if active_role == "GURU":
            schedule_filter["teacher_id"] = teacher["_id"]
            if teacher.get("class_restrictions_enabled"):
                schedule_filter["class_id"] = {
                    "$in": attendance_scope["class_id"]["$in"]
                }
        elif active_role == "WALI_KELAS":
            schedule_filter["class_id"] = attendance_scope["class_id"]

        today_schedules = (
            list(
                mongo.db.kbm_schedule.find(schedule_filter).sort(
                    [("start_time", 1), ("class_name", 1), ("subject", 1)]
                )
            )
            if today_is_school_day
            else []
        )
        upcoming_schedule_day = None
        upcoming_schedules = []
        if not today_schedules:
            day_names = {
                1: "Senin",
                2: "Selasa",
                3: "Rabu",
                4: "Kamis",
                5: "Jumat",
            }
            next_date = next_school_day(current_time.date())
            for _ in range(20):
                next_day_filter = {
                    **schedule_filter,
                    "weekday": next_date.isoweekday(),
                }
                next_day_slots = list(
                    mongo.db.kbm_schedule.find(next_day_filter).sort(
                        [("start_time", 1), ("class_name", 1), ("subject", 1)]
                    ).limit(3)
                )
                if next_day_slots:
                    upcoming_schedule_day = {
                        "name": day_names[next_date.isoweekday()],
                        "date": next_date.strftime("%d/%m/%Y"),
                    }
                    upcoming_schedules = [
                        {
                            "class_name": slot.get("class_name", ""),
                            "subject": slot.get("subject", ""),
                            "shift": slot.get("shift", ""),
                            "start_time": slot.get("start_time", ""),
                        }
                        for slot in next_day_slots
                    ]
                    break
                next_date = next_school_day(next_date)

        recorded_schedule_ids = {
            record.get("schedule_id")
            for record in today_sessions
            if record.get("schedule_id")
        }
        current_clock = current_time.strftime("%H:%M")
        pending_attendance = []
        for slot in today_schedules:
            if slot["_id"] in recorded_schedule_ids:
                continue
            if current_clock < slot["start_time"]:
                schedule_state = "Belum dimulai"
            elif current_clock < slot["end_time"]:
                schedule_state = "Sedang berlangsung"
            else:
                schedule_state = "Waktu terlewat"
            pending_attendance.append(
                {
                    "class_name": slot.get("class_name", ""),
                    "subject": slot.get("subject", ""),
                    "shift": slot.get("shift", ""),
                    "start_time": slot.get("start_time", ""),
                    "end_time": slot.get("end_time", ""),
                    "state": schedule_state,
                }
            )

        pending_attendance_count = len(pending_attendance)
        pending_attendance = pending_attendance[:5]
        profile_photo_url = stored_photo_url(account)

        # =================================================
        # TAMPILKAN DASHBOARD
        # =================================================

        return render_template(
            template_name,
            active_role=active_role,
            stats=stats,
            weekly_chart=weekly_chart,
            recent_activities=recent_activities,
            pending_attendance=pending_attendance,
            pending_attendance_count=pending_attendance_count,
            has_today_schedule=bool(today_schedules) and today_is_school_day,
            today_holiday_name=today_holiday_name,
            upcoming_schedule_day=upcoming_schedule_day,
            upcoming_schedules=upcoming_schedules,
            display_name=teacher["name"] if teacher else current_user.username,
            homeroom_class=homeroom_class,
            homeroom_name=homeroom_name,
            homeroom_shift=homeroom_shift,
            homeroom_gender_totals=homeroom_gender_totals,
            morning_classes=morning_classes,
            afternoon_classes=afternoon_classes,
            profile_photo_url=profile_photo_url,
            semester_label=semester_label(current_time.date()),
            calendar_weeks=month_calendar(current_time.date()),
            calendar_month_label=(
                f"{MONTH_NAMES_ID[current_time.month - 1]} {current_time.year}"
            ),
            now=current_time,
        )

    # =====================================================
    # COMMAND SEED DATA RESMI
    # =====================================================

    @app.cli.command("seed-official-data")
    def seed_official_data_command():

        """
        Membuat atau memperbarui data resmi:
        - Guru
        - Kelas
        - Akun pengguna
        - Wali kelas
        """

        summary = seed_official_data(mongo.db)

        click.echo(
            "Seeder selesai: "
            f"{summary['teachers']} guru, "
            f"{summary['homeroom_teachers']} wali kelas, "
            f"{summary['classes']} kelas, "
            f"{summary['students']} siswa, "
            f"{summary['schedules']} slot jadwal KBM."
        )

    # =====================================================
    # ERROR HANDLERS
    # =====================================================

    def render_application_error(code, title, message):
        return (
            render_template(
                "error_generic.html",
                error_code=code,
                error_title=title,
                error_message=message,
            ),
            code,
        )

    @app.errorhandler(CSRFError)
    def csrf_error(_error):
        return render_application_error(
            400,
            "Formulir perlu dimuat ulang",
            "Sesi keamanan formulir telah berakhir atau token tidak valid. Muat ulang halaman, lalu kirim kembali formulir.",
        )

    @app.errorhandler(400)
    def bad_request(error):
        message = getattr(error, "description", "")
        if not message or message.startswith("The browser"):
            message = "Periksa kembali format atau isi data yang dikirim."
        return render_application_error(
            400,
            "Permintaan tidak valid",
            message,
        )

    @app.errorhandler(401)
    def unauthorized(_error):
        return render_application_error(
            401,
            "Sesi tidak valid",
            "Silakan masuk kembali untuk melanjutkan.",
        )

    @app.errorhandler(409)
    def conflict(error):
        message = getattr(error, "description", "")
        if not message or message.startswith("The request could not be completed"):
            message = "Data berubah atau bertentangan dengan kondisi saat ini."
        return render_application_error(
            409,
            "Permintaan tidak dapat diproses",
            message,
        )

    @app.errorhandler(429)
    def too_many_requests(_error):
        return render_application_error(
            429,
            "Terlalu banyak permintaan",
            "Tunggu sebentar sebelum mencoba kembali.",
        )

    @app.errorhandler(403)
    def forbidden(error):

        return render_template(
            "error_403.html",
            error_message=getattr(error, "description", None),
        ), 403

    @app.errorhandler(404)
    def not_found(_error):

        return render_template(
            "error_404.html"
        ), 404

    @app.errorhandler(500)
    def internal_error(_error):

        return render_template(
            "error_500.html"
        ), 500

    # =====================================================
    # SELESAI MEMBUAT APLIKASI
    # =====================================================

    return app


# =========================================================
# FLASK LOGIN USER LOADER
# =========================================================

@login_manager.user_loader
def load_user(user_id):

    from models.user import User

    account_id, separator, session_version = user_id.rpartition(":")
    if not separator:
        account_id, session_version = user_id, "0"

    if not ObjectId.is_valid(account_id):
        return None

    # Cari akun pengguna
    user = mongo.db.users.find_one({
        "_id": ObjectId(account_id)
    })

    if not user or user.get("is_deleted") is True:
        return None

    if str(user.get("session_version", "0")) != session_version:
        return None

    def is_active(document):
        return (
            document.get("active", document.get("is_active")) is True
            and document.get("is_active", document.get("active")) is True
            and document.get("is_deleted") is not True
        )

    if not is_active(user):
        return None

    teacher_id = user.get("teacher_id")
    if teacher_id:
        teacher = mongo.db.teachers.find_one({"_id": teacher_id})
        if not teacher or not is_active(teacher):
            return None

    return User.from_document(user)

# =========================================================
# FLASK APPLICATION INSTANCE
# =========================================================

app = create_app()


# =========================================================
# LOCAL DEVELOPMENT
# =========================================================

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False,
    )