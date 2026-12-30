import csv
import io
from datetime import date, datetime, time, timedelta

from bson import ObjectId
from flask import (
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from flask_login import current_user, login_required

from blueprints.school import school_bp
from data.official_master import TEACHER_NAMES_BY_IDENTITY
from data.seed_official_data import ACADEMIC_YEAR, OFFICIAL_SCHEDULE_KEYS
from extensions import mongo
from services.audit import log_event
from services.attendance_pdf import (
    create_attendance_report_pdf,
    create_class_recap_pdf,
    create_monthly_attendance_report_pdf,
)
from services.attendance_excel import (
    create_class_recap_workbook,
    create_monthly_attendance_workbook,
)
from services.attendance_export_utils import (
    CLASS_RECAP_SUBJECT_ALIASES,
    CLASS_RECAP_SUBJECTS,
    create_class_recap_csv,
    create_monthly_attendance_csv,
    format_period_time,
)
from services.attendance_report_header import SCHOOL_REPORT_HEADER
from services.class_attendance_recap import (
    build_class_attendance_recap,
    parse_recap_filters,
)
from services.kbm_access import get_authorized_kbm
from services.kbm_access import (
    group_lesson_slots as _group_lesson_slots,
    is_authorized_teacher_assignment,
    lesson_group_key as _lesson_group_key,
    teacher_assignment_slots,
    teacher_teaching_weekdays,
)
from services.monthly_attendance_report import build_monthly_attendance_report
from services.school_calendar import (
    holiday_name,
    is_school_day,
    semester_label,
)
from services.login_security import attempt_keys
from services.school_clock import school_now
from utils.normalization import normalize_name
from utils.decorators import require_role


DAY_NAMES = {
    1: "Senin",
    2: "Selasa",
    3: "Rabu",
    4: "Kamis",
    5: "Jumat",
    6: "Sabtu",
    7: "Minggu",
}
ATTENDANCE_STATUSES = {
    "H": "Hadir",
    "S": "Sakit",
    "I": "Izin",
    "A": "Alpa",
}
SHIFT_ATTENDANCE_WINDOWS = {
    "PAGI": (time(6, 30), time(12, 30)),
    "SIANG": (time(12, 30), time(17, 0)),
}


def _active_role(allowed_roles, require_password_change=True):
    role = session.get("active_role")
    if role not in allowed_roles or role not in current_user.roles:
        abort(403)
    return role


def _teacher():
    user = mongo.db.users.find_one({"_id": ObjectId(current_user.id)})
    if not user:
        abort(401)
    teacher = mongo.db.teachers.find_one({"_id": user["teacher_id"]})
    if not teacher:
        abort(403)
    return teacher


def _teacher_class_ids(teacher):
    if not teacher.get("class_restrictions_enabled"):
        return None
    class_ids = teacher.get("authorized_class_ids")
    if not isinstance(class_ids, list):
        abort(403, description="Penugasan kelas guru tidak valid.")
    active_class_ids = {
        school_class["_id"]
        for school_class in mongo.db.classes.find(
            {"_id": {"$in": class_ids}, "is_active": True},
            {"_id": 1},
        )
    }
    return [class_id for class_id in class_ids if class_id in active_class_ids]


def _require_teacher_class(teacher, class_id):
    allowed_class_ids = _teacher_class_ids(teacher)
    if allowed_class_ids is not None and class_id not in allowed_class_ids:
        abort(403, description="Kelas ini tidak termasuk penugasan Anda.")


def _homeroom_class(teacher_id):
    mapping = mongo.db.homeroom_teachers.find_one(
        {"teacher_id": teacher_id, "academic_year": ACADEMIC_YEAR}
    )
    if not mapping:
        abort(403, description="Penugasan wali kelas tidak ditemukan.")
    school_class = mongo.db.classes.find_one(
        {"_id": mapping["class_id"], "is_active": True}
    )
    if not school_class:
        abort(403, description="Kelas binaan sudah tidak aktif.")
    return school_class


def _roster_filter(class_id=None):
    query = {"academic_year": ACADEMIC_YEAR, "is_active": True}
    if class_id is not None:
        query["class_id"] = class_id
    return query


def _attendance_filter(slot, attendance_date):
    return {
        "date": attendance_date,
        "class_id": slot["class_id"],
        "subject": slot["subject"],
        "teacher_id": slot["teacher_id"],
        "schedule_id": slot["_id"],
        "shift": slot["shift"],
    }


def _lesson_slot_group(slot):
    slots = list(
        mongo.db.kbm_schedule.find(
            {
                "academic_year": ACADEMIC_YEAR,
                "class_id": slot["class_id"],
                "subject": slot["subject"],
                "shift": slot["shift"],
                "weekday": slot["weekday"],
                "teacher_id": slot["teacher_id"],
                "is_active": True,
                "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
            }
        )
    )
    for group in _group_lesson_slots(slots):
        if any(item["_id"] == slot["_id"] for item in group["lesson_slots"]):
            group["access_schedule_id"] = slot["_id"]
            return group
    fallback = {
        **slot,
        "lesson_slots": [slot],
        "last_period": slot["period"],
        "access_schedule_id": slot["_id"],
    }
    fallback.setdefault(
        "time_ranges",
        [
            {
                "start_time": slot["start_time"],
                "end_time": slot["end_time"],
                "last_period": slot["period"],
            }
        ],
    )
    return fallback


def _find_lesson_attendance(slot, attendance_date):
    attendance_filter = _attendance_filter(slot, attendance_date)
    existing = mongo.db.attendance.find_one(attendance_filter)
    if existing:
        return existing
    lesson_slot_ids = [item["_id"] for item in slot["lesson_slots"]]
    if len(lesson_slot_ids) < 2:
        return None
    legacy_filter = {
        key: value
        for key, value in attendance_filter.items()
        if key not in {"schedule_id", "teacher_id"}
    }
    legacy_filter["schedule_id"] = {"$in": lesson_slot_ids}
    return mongo.db.attendance.find_one(
        legacy_filter, sort=[("period", 1)]
    )


def _shift_attendance_window_is_open(shift, now):
    window = SHIFT_ATTENDANCE_WINDOWS.get(shift)
    if not window or not is_school_day(now.date()):
        return False
    start_time, close_time = window
    return start_time <= now.time() <= close_time


def _next_shift_window_change_ms(now, shifts):
    if not is_school_day(now.date()):
        return None

    transitions = []
    for shift in set(shifts):
        window = SHIFT_ATTENDANCE_WINDOWS.get(shift)
        if not window:
            continue
        start_time, close_time = window
        transitions.append(
            now.replace(
                hour=start_time.hour,
                minute=start_time.minute,
                second=0,
                microsecond=0,
            )
        )
        transitions.append(
            now.replace(
                hour=close_time.hour,
                minute=close_time.minute,
                second=0,
                microsecond=0,
            )
            + timedelta(microseconds=1)
        )

    future_transitions = [transition for transition in transitions if transition > now]
    if not future_transitions:
        return None
    milliseconds = (min(future_transitions) - now).total_seconds() * 1000
    return max(1, int(milliseconds) + 1)


def _can_edit_attendance(slot, now, teacher_id=None):
    if not _shift_attendance_window_is_open(slot["shift"], now):
        return False
    if teacher_id is None:
        return True
    return any(
        lesson_slot["teacher_id"] == teacher_id
        for lesson_slot in slot["lesson_slots"]
    )


def _parse_attendance_selection(raw_date, raw_day, now):
    if raw_date:
        try:
            selected_date = date.fromisoformat(raw_date)
        except ValueError:
            abort(400, description="Tanggal presensi harus menggunakan format YYYY-MM-DD.")
    elif raw_day:
        try:
            weekday = int(raw_day)
        except ValueError:
            abort(400, description="Filter hari tidak valid.")
        if weekday not in DAY_NAMES:
            abort(400, description="Filter hari tidak valid.")
        week_start = now.date() - timedelta(days=now.date().isoweekday() - 1)
        selected_date = week_start + timedelta(days=weekday - 1)
    else:
        selected_date = now.date()
    return selected_date


def _can_edit_selected_attendance(slot, selected_date, now, teacher_id):
    if (
        selected_date != now.date()
        or selected_date.isoweekday() != slot["weekday"]
        or not is_school_day(selected_date)
    ):
        return False
    return _can_edit_attendance(slot, now, teacher_id)


def _shift_closed_message(shift):
    if shift == "PAGI":
        return (
            "Presensi Shift Pagi hanya dibuka pukul "
            "06:30–12:30 WIB pada hari yang sedang berjalan."
        )
    return (
        "Presensi Shift Siang hanya dibuka pukul "
        "12:30–17:00 WIB pada hari yang sedang berjalan."
    )





def _parse_report_date(raw_date):
    if not raw_date:
        return school_now().date()
    try:
        return datetime.strptime(raw_date, "%Y-%m-%d").date()
    except ValueError:
        abort(400, description="Tanggal laporan harus menggunakan format YYYY-MM-DD.")


def _report_data(role):
    report_date = _parse_report_date(request.args.get("date"))
    query = {
        "date": datetime.combine(report_date, time.min),
        "academic_year": ACADEMIC_YEAR,
    }
    selected_class = request.args.get("class", "").strip().upper()
    classes = list(mongo.db.classes.find({"is_active": True}).sort("name", 1))

    if role == "WALI_KELAS":
        teacher = _teacher()
        school_class = _homeroom_class(teacher["_id"])
        query["class_id"] = school_class["_id"]
        selected_class = school_class["name"]
        classes = [school_class]
    elif selected_class:
        school_class = mongo.db.classes.find_one(
            {"name": selected_class, "is_active": True}
        )
        if not school_class:
            abort(404)
        query["class_id"] = school_class["_id"]

    sessions = list(
        mongo.db.attendance.find(query).sort(
            [("shift", 1), ("start_time", 1), ("subject", 1)]
        )
    )
    totals = {status: 0 for status in ATTENDANCE_STATUSES}
    for attendance_session in sessions:
        for item in attendance_session.get("students", []):
            if item.get("status") in totals:
                totals[item["status"]] += 1
    return {
        "report_date": report_date,
        "classes": classes,
        "selected_class": selected_class,
        "sessions": sessions,
        "totals": totals,
        "status_names": ATTENDANCE_STATUSES,
    }


def _monthly_attendance_report_data():
    current_date = school_now().date()
    try:
        month = int(request.args.get("month", current_date.month))
        year = int(request.args.get("year", current_date.year))
        date(year, month, 1)
    except (TypeError, ValueError):
        abort(400, description="Bulan atau tahun laporan tidak valid.")
    if year < 2000 or year > 2100:
        abort(400, description="Tahun laporan harus antara 2000 dan 2100.")

    raw_shift = request.args.get("shift", "").strip().upper()
    if raw_shift in {"", "ALL", "SEMUA"}:
        shift = "ALL"
    elif raw_shift in {"PAGI", "SIANG"}:
        shift = raw_shift
    else:
        abort(400, description="Shift laporan tidak valid.")

    raw_subject = request.args.get(
        "subject", request.args.get("mapel", "")
    ).strip().upper()
    if raw_subject in {"", "ALL", "SEMUA"}:
        subject = ""
    else:
        subject = CLASS_RECAP_SUBJECT_ALIASES.get(raw_subject)
        if subject not in CLASS_RECAP_SUBJECTS:
            abort(400, description="Mata pelajaran laporan tidak valid.")

    try:
        return build_monthly_attendance_report(
            mongo.db,
            {
                "month": month,
                "year": year,
                "shift": shift,
                "class": request.args.get("class", "").strip().upper(),
                "subject": subject,
            },
            school_now(),
        )
    except ValueError as error:
        abort(400, description=str(error))


def _class_recap_report(role):
    requested_class = request.args.get("class", "").strip().upper()
    homeroom_name = "-"
    if role == "WALI_KELAS":
        teacher = _teacher()
        school_class = _homeroom_class(teacher["_id"])
        if requested_class and requested_class != school_class["name"]:
            abort(403)
        homeroom_name = teacher.get("name", teacher.get("full_name", "-"))
    else:
        if not requested_class:
            abort(400, description="Pilih kelas untuk melihat rekap.")
        school_class = mongo.db.classes.find_one(
            {"name": requested_class, "is_active": True}
        )
        if not school_class:
            abort(404)
        homeroom = mongo.db.homeroom_teachers.find_one(
            {"class_id": school_class["_id"], "academic_year": ACADEMIC_YEAR}
        )
        if homeroom:
            homeroom_teacher = mongo.db.teachers.find_one(
                {"_id": homeroom["teacher_id"]}
            )
            if homeroom_teacher:
                homeroom_name = homeroom_teacher.get("name", "-")

    try:
        filters = parse_recap_filters(request.args)
    except ValueError as error:
        abort(400, description=str(error))
    report = build_class_attendance_recap(
        mongo.db,
        school_class,
        homeroom_name,
        filters,
        school_now(),
    )
    report["status_names"] = ATTENDANCE_STATUSES
    return report


@school_bp.get("/guru")
@login_required
@require_role("ADMIN")
def teachers():
    search = request.args.get("q", "").strip().casefold()
    documents = list(mongo.db.teachers.find({}).sort("name", 1))
    account_status = {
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
    documents = [
        teacher
        for teacher in documents
        if teacher.get("is_deleted") is not True
        and teacher.get("active", teacher.get("is_active", False)) is True
        and teacher.get("is_active", teacher.get("active", False)) is True
        and account_status.get(teacher["_id"], True)
    ]
    if search:
        documents = [item for item in documents if search in item.get("name", "").casefold()]
    return render_template(
        "data_guru.html",
        active_role="ADMIN",
        teachers=documents,
        search=request.args.get("q", "").strip(),
    )


@school_bp.get("/kelas")
@login_required
@require_role("ADMIN")
def classes():
    documents = list(mongo.db.classes.find({"is_active": True}).sort("name", 1))
    for school_class in documents:
        school_class["student_count"] = mongo.db.students.count_documents(
            {
                "academic_year": ACADEMIC_YEAR,
                "class_id": school_class["_id"],
                "is_active": True,
            }
        )
        homeroom = mongo.db.homeroom_teachers.find_one(
            {"class_id": school_class["_id"], "academic_year": ACADEMIC_YEAR}
        )
        school_class["homeroom_name"] = ""
        if homeroom:
            teacher = mongo.db.teachers.find_one({"_id": homeroom["teacher_id"]})
            school_class["homeroom_name"] = teacher["name"] if teacher else homeroom.get("display_name", "")
    return render_template(
        "data_kelas.html",
        active_role="ADMIN",
        classes=documents,
    )


@school_bp.get("/mata-pelajaran")
@login_required
@require_role("ADMIN")
def subjects():
    documents = list(mongo.db.subjects.find({"active": True}).sort("name", 1))
    schedule_aliases = {
        "BK": "BK", "BAHASA_INDONESIA": "B.INDO", "BAHASA_INGGRIS": "B.INGGRIS",
        "BAHASA_SUNDA": "B.SUNDA", "IPA": "IPA", "IPS": "IPS",
        "INFORMATIKA": "INFOR", "MATEMATIKA": "MTK", "PABP": "PABP",
        "PJOK": "PJOK", "PENDIDIKAN_PANCASILA": "PANCASILA",
        "PRAKARYA": "PRAKARYA", "SENI_BUDAYA": "SENBUD",
    }
    for subject in documents:
        subject["schedule_count"] = mongo.db.kbm_schedule.count_documents(
            {
                "academic_year": ACADEMIC_YEAR,
                "subject": schedule_aliases.get(subject["code"], subject["code"]),
                "is_active": True,
                "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
            }
        )
    return render_template(
        "mata_pelajaran.html",
        active_role="ADMIN",
        subjects=documents,
    )


@school_bp.get("/jadwal")
@login_required
def schedules():
    role = _active_role({"GURU", "WALI_KELAS", "ADMIN"})
    if isinstance(role, Response):
        return role
    query = {
        "academic_year": ACADEMIC_YEAR,
        "is_active": True,
        "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
    }
    if role == "GURU":
        teacher = _teacher()
        query["teacher_id"] = teacher["_id"]
        allowed_class_ids = _teacher_class_ids(teacher)
        if allowed_class_ids is not None:
            query["class_id"] = {"$in": allowed_class_ids}
    elif role == "WALI_KELAS":
        query["class_id"] = _homeroom_class(_teacher()["_id"])["_id"]

    selected_class = request.args.get("class", "").strip().upper()
    if role == "ADMIN" and selected_class:
        if not mongo.db.classes.find_one({"name": selected_class, "is_active": True}):
            abort(404)
        query["class_name"] = selected_class

    shift = request.args.get("shift", "").strip().upper()
    if shift in {"PAGI", "SIANG"}:
        query["shift"] = shift
    selected_day = request.args.get("day", "").strip()
    if selected_day:
        try:
            weekday = int(selected_day)
        except ValueError:
            abort(400, description="Hari pada filter jadwal tidak valid.")
        if weekday not in DAY_NAMES:
            abort(400, description="Hari pada filter jadwal tidak valid.")
        query["weekday"] = weekday

    slots = list(
        mongo.db.kbm_schedule.find(query).sort(
            [("weekday", 1), ("start_time", 1), ("class_name", 1)]
        )
    )
    teachers = {
        teacher["_id"]: TEACHER_NAMES_BY_IDENTITY.get(
            teacher.get("identity_number"), teacher.get("name", "")
        )
        for teacher in mongo.db.teachers.find(
            {}, {"name": 1, "identity_number": 1}
        )
    }
    for slot in slots:
        slot["teacher_name"] = teachers.get(slot["teacher_id"], "Guru tidak ditemukan")
    return render_template(
        "jadwal_pelajaran.html",
        active_role=role,
        slots=slots,
        day_names=DAY_NAMES,
        selected_shift=shift,
        selected_class=selected_class,
        selected_day=selected_day,
        classes=list(mongo.db.classes.find({"is_active": True}).sort("name", 1)),
    )


@school_bp.get("/presensi")
@login_required
def attendance():
    role = _active_role({"GURU"}, require_password_change=False)
    teacher = _teacher()
    now = school_now()
    selected_date = _parse_attendance_selection(
        request.args.get("date", "").strip(),
        request.args.get("day", "").strip(),
        now,
    )
    if selected_date.isoweekday() > 5:
        selected_date -= timedelta(days=selected_date.isoweekday() - 1)
    weekday = selected_date.isoweekday()
    selected_day = str(weekday)

    selected_shift = request.args.get("shift", "").strip().upper()
    if selected_shift not in {"", "PAGI", "SIANG"}:
        abort(400, description="Filter shift tidak valid.")

    query = {
        "academic_year": ACADEMIC_YEAR,
        "weekday": weekday,
        "is_active": True,
        "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
    }
    query["teacher_id"] = teacher["_id"]
    allowed_class_ids = _teacher_class_ids(teacher)
    if allowed_class_ids is not None:
        query["class_id"] = {"$in": allowed_class_ids}
    if selected_shift:
        query["shift"] = selected_shift
    scheduled_slots = list(mongo.db.kbm_schedule.find(query).sort(
        [("shift", 1), ("class_name", 1), ("start_time", 1), ("period", 1)]
    ))
    teaching_weekdays = teacher_teaching_weekdays(teacher)
    if teaching_weekdays is not None and weekday not in teaching_weekdays:
        scheduled_slots = []

    attendance_date = datetime.combine(selected_date, time.min)
    lesson_groups = []
    seen_lessons = set()
    for scheduled_slot in scheduled_slots:
        lesson_group = _lesson_slot_group(scheduled_slot)
        lesson_key = _lesson_group_key(lesson_group)
        if lesson_key in seen_lessons:
            continue
        seen_lessons.add(lesson_key)
        lesson_groups.append(lesson_group)
    for assignment_slot in teacher_assignment_slots(
        mongo.db, teacher, weekday
    ):
        if selected_shift and assignment_slot["shift"] != selected_shift:
            continue
        lesson_key = _lesson_group_key(assignment_slot)
        if lesson_key in seen_lessons:
            continue
        seen_lessons.add(lesson_key)
        lesson_groups.append(_lesson_slot_group(assignment_slot))
    for slot in lesson_groups:
        existing = (
            _find_lesson_attendance(slot, attendance_date)
            if is_school_day(selected_date) and weekday == slot["weekday"]
            else None
        )
        slot["submitted"] = existing is not None
        slot["editable"] = _can_edit_selected_attendance(
            slot, selected_date, now, teacher["_id"]
        )
        slot["saved_count"] = len(existing.get("students", [])) if existing else 0
    refresh_after_ms = (
        _next_shift_window_change_ms(
            now, {slot["shift"] for slot in lesson_groups}
        )
        if selected_date == now.date()
        else None
    )

    # Group timetable cards by class so the teacher chooses a class first.
    grouped = {}
    for slot in lesson_groups:
        grouped.setdefault(slot["class_name"], []).append(slot)
    classes = [{"name": name, "slots": items} for name, items in sorted(grouped.items())]
    day_filter_options = [
        {
            "value": str(day),
            "label": DAY_NAMES[day],
        }
        for day in range(1, 6)
    ]
    return render_template(
        "presensi.html",
        active_role=role,
        slots=lesson_groups,
        class_groups=classes,
        day_names={weekday: DAY_NAMES[weekday]},
        selected_day=selected_day,
        day_filter_options=day_filter_options,
        selected_shift=selected_shift,
        refresh_after_ms=refresh_after_ms,
        day_name=DAY_NAMES[weekday],
        selected_date=selected_date,
        selected_date_is_school_day=is_school_day(selected_date),
        selected_date_holiday_name=holiday_name(selected_date),
        is_today_school_day=is_school_day(now.date()),
        semester_label=semester_label(now.date()),
    )


@school_bp.route("/presensi/<schedule_id>", methods=["GET", "POST"])
@login_required
def take_attendance(schedule_id):
    role = _active_role({"GURU"}, require_password_change=False)
    if not ObjectId.is_valid(schedule_id):
        abort(404)
    teacher = _teacher()
    now = school_now()
    raw_selected_date = (
        request.form.get("attendance_date", "").strip()
        if request.method == "POST"
        else request.args.get("date", "").strip()
    )
    selected_date = _parse_attendance_selection(
        raw_selected_date,
        "",
        now,
    )
    attendance_date = datetime.combine(selected_date, time.min)
    slot_query = {
        "_id": ObjectId(schedule_id),
        "academic_year": ACADEMIC_YEAR,
        "is_active": True,
        "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
    }
    slot_query["teacher_id"] = teacher["_id"]
    allowed_class_ids = _teacher_class_ids(teacher)
    if allowed_class_ids is not None:
        slot_query["class_id"] = {"$in": allowed_class_ids}
    access_slot = mongo.db.kbm_schedule.find_one(slot_query)
    assignment_only = False
    if not access_slot:
        access_slot = next(
            (
                assigned_slot
                for assigned_slot in teacher_assignment_slots(
                    mongo.db, teacher, selected_date.isoweekday()
                )
                if assigned_slot["_id"] == ObjectId(schedule_id)
            ),
            None,
        )
        assignment_only = access_slot is not None
    if not access_slot:
        abort(404)
    slot = _lesson_slot_group(access_slot)
    teaching_weekdays = teacher_teaching_weekdays(teacher)
    is_matching_schedule_day = slot["weekday"] == selected_date.isoweekday()
    if (
        teaching_weekdays is not None
        and selected_date.isoweekday() not in teaching_weekdays
    ):
        abort(403, description="Hari tersebut tidak termasuk penugasan mengajar Anda.")
    if request.method == "GET" and not is_matching_schedule_day:
        abort(403, description="Tanggal bukan hari jadwal ini.")
    authorized_slot = None
    if is_matching_schedule_day and is_school_day(selected_date):
        if assignment_only:
            current_assignment = next(
                (
                    assigned_slot
                    for assigned_slot in teacher_assignment_slots(
                        mongo.db, teacher, selected_date.isoweekday()
                    )
                    if assigned_slot["_id"] == access_slot["_id"]
                ),
                None,
            )
            if is_authorized_teacher_assignment(
                teacher, current_assignment, selected_date.isoweekday()
            ):
                authorized_slot = current_assignment
        else:
            authorized_slot = get_authorized_kbm(
                mongo.db,
                teacher["_id"],
                attendance_date,
                at_time=access_slot["start_time"],
                class_id=access_slot["class_id"],
                class_name=access_slot["class_name"],
                subject=access_slot["subject"],
                shift=access_slot["shift"],
                schedule_id=access_slot["_id"],
            )
        if not authorized_slot:
            abort(403, description="Jadwal resmi tidak aktif atau tidak sesuai penugasan Anda.")
    attendance_filter = (
        _attendance_filter(slot, attendance_date)
        if is_matching_schedule_day and is_school_day(selected_date)
        else None
    )
    existing = (
        _find_lesson_attendance(slot, attendance_date)
        if attendance_filter
        else None
    )
    can_edit = _can_edit_selected_attendance(
        slot, selected_date, now, teacher["_id"]
    )
    read_only_message = (
        f"Mode lihat saja. {_shift_closed_message(slot['shift'])}"
        if selected_date == now.date()
        and not _shift_attendance_window_is_open(slot["shift"], now)
        else (
            "Mode lihat. Presensi hanya dapat diisi atau diedit pada hari berjalan."
        )
    )
    refresh_after_ms = (
        _next_shift_window_change_ms(now, {slot["shift"]})
        if selected_date == now.date()
        else None
    )

    students = list(
        mongo.db.students.find(
            _roster_filter(slot["class_id"])
        ).sort([("roll_number", 1), ("name", 1)])
    )
    if not students:
        abort(409, description="Daftar siswa aktif untuk kelas ini belum tersedia.")

    if request.method == "POST":
        if not is_school_day(selected_date):
            holiday = holiday_name(selected_date)
            description = (
                f"Presensi tidak dapat disimpan pada hari libur: {holiday}."
                if holiday
                else "Presensi tidak dapat disimpan pada akhir pekan."
            )
            abort(403, description=description)
        if selected_date != now.date():
            abort(
                403,
                description=(
                    "Presensi hanya dapat diisi atau diedit pada hari yang sedang berjalan."
                ),
            )
        if not is_matching_schedule_day:
            abort(403, description="Tanggal presensi tidak sesuai dengan hari jadwal.")
        if not authorized_slot:
            abort(403, description="Jadwal resmi tidak aktif atau tidak sesuai penugasan Anda.")
        if not can_edit:
            if not _shift_attendance_window_is_open(slot["shift"], now):
                abort(403, description=_shift_closed_message(slot["shift"]))
            abort(
                403,
                description=(
                    "Presensi hanya dapat diisi atau diedit pada hari yang sedang berjalan."
                ),
            )
        previous_statuses = {}
        for student in students:
            values = request.form.getlist(f"status_{student['_id']}")
            if len(values) == 1 and values[0] in ATTENDANCE_STATUSES:
                previous_statuses[str(student["_id"])] = values[0]
        student_ids = {str(student["_id"]) for student in students}
        submitted_ids = {
            key.removeprefix("status_")
            for key in request.form
            if key.startswith("status_")
        }
        if submitted_ids != student_ids:
            flash("Status wajib diisi untuk setiap siswa pada daftar kelas.", "danger")
            return render_template(
                "isi_presensi.html",
                active_role=role,
                slot=slot,
                students=students,
                previous_statuses=previous_statuses,
                existing=existing,
                attendance_date=selected_date.isoformat(),
                is_past_date=selected_date < now.date(),
                read_only_message=read_only_message,
                can_edit=True,
                status_names=ATTENDANCE_STATUSES,
                refresh_after_ms=refresh_after_ms,
            ), 400

        student_attendance = []
        for student in students:
            submitted_statuses = request.form.getlist(f"status_{student['_id']}")
            if (
                len(submitted_statuses) != 1
                or submitted_statuses[0] not in ATTENDANCE_STATUSES
            ):
                flash("Status presensi tidak valid. Pilih Hadir, Sakit, Izin, atau Alpa.", "danger")
                return render_template(
                    "isi_presensi.html",
                    active_role=role,
                    slot=slot,
                    students=students,
                    previous_statuses=previous_statuses,
                    existing=existing,
                    attendance_date=selected_date.isoformat(),
                    is_past_date=selected_date < now.date(),
                    read_only_message=read_only_message,
                    can_edit=True,
                    status_names=ATTENDANCE_STATUSES,
                    refresh_after_ms=refresh_after_ms,
                ), 400
            status = submitted_statuses[0]
            student_attendance.append(
                {
                    "student_id": student["_id"],
                    "nis": student["nis"],
                    "name": student["name"],
                    "status": status,
                }
            )

        timestamp = now.replace(tzinfo=None)
        status_totals = {status: 0 for status in ATTENDANCE_STATUSES}
        for item in student_attendance:
            status_totals[item["status"]] += 1
        mongo.db.attendance.update_one(
            {"_id": existing["_id"]} if existing else attendance_filter,
            {
                "$set": {
                    **attendance_filter,
                    "academic_year": ACADEMIC_YEAR,
                    "class_name": slot["class_name"],
                    "period": slot["period"],
                    "last_period": slot["last_period"],
                    "period_label": slot["period_label"],
                    "time_label": slot["time_label"],
                    "periods": [item["period"] for item in slot["lesson_slots"]],
                    "time_ranges": slot["time_ranges"],
                    "start_time": slot["start_time"],
                    "end_time": slot["end_time"],
                    "students": student_attendance,
                    "updated_at": timestamp,
                    "updated_by": ObjectId(current_user.id),
                },
                "$setOnInsert": {
                    "created_at": timestamp,
                    "submitted_at": timestamp,
                    "submitted_by": ObjectId(current_user.id),
                },
            },
            upsert=existing is None,
        )
        flash("Presensi berhasil disimpan.", "success")
        ip_key = next(
            key
            for kind, key in attempt_keys("", request.remote_addr)
            if kind == "ip"
        )
        log_event(
            mongo.db,
            "attendance_updated" if existing else "attendance_submitted",
            normalize_name(teacher["name"]),
            ip_key,
            user_id=ObjectId(current_user.id),
            details={
                "academic_year": ACADEMIC_YEAR,
                "date": selected_date.isoformat(),
                "schedule_id": str(slot["access_schedule_id"]),
                "class_name": slot["class_name"],
                "subject": slot["subject"],
                "shift": slot["shift"],
                "student_count": len(student_attendance),
                "status_totals": status_totals,
            },
        )
        return redirect(
            url_for(
                "school.take_attendance",
                schedule_id=str(slot["access_schedule_id"]),
                date=selected_date.isoformat(),
            )
        )

    previous_statuses = {
        str(item["student_id"]): item["status"]
        for item in (existing or {}).get("students", [])
    }
    return render_template(
        "isi_presensi.html",
        active_role=role,
        slot=slot,
        students=students,
        previous_statuses=previous_statuses,
        existing=existing,
        attendance_date=selected_date.isoformat(),
        is_past_date=selected_date < now.date(),
        read_only_message=read_only_message,
        can_edit=can_edit,
        status_names=ATTENDANCE_STATUSES,
        refresh_after_ms=refresh_after_ms,
    )


@school_bp.get("/siswa")
@login_required
def students():
    role = _active_role({"WALI_KELAS", "ADMIN"})
    if isinstance(role, Response):
        return role
    query = _roster_filter()
    school_class = None
    if role == "WALI_KELAS":
        school_class = _homeroom_class(_teacher()["_id"])
        query["class_id"] = school_class["_id"]
    else:
        selected_class = request.args.get("class", "").strip().upper()
        if selected_class:
            school_class = mongo.db.classes.find_one(
                {"name": selected_class, "is_active": True}
            )
            if not school_class:
                abort(404)
            query["class_id"] = school_class["_id"]

    roster = list(
        mongo.db.students.find(query).sort(
            [("class_name", 1), ("roll_number", 1), ("name", 1)]
        )
    )
    search = request.args.get("q", "").strip().casefold()
    if search:
        roster = [
            student for student in roster
            if search in student["name"].casefold() or search in student["nis"].casefold()
        ]
    return render_template(
        "data_siswa.html",
        active_role=role,
        roster=roster,
        classes=list(mongo.db.classes.find({"is_active": True}).sort("name", 1)),
        selected_class=school_class["name"] if school_class else "",
        search=search,
    )


@school_bp.get("/rekap-kehadiran")
@login_required
def attendance_report():
    role = _active_role({"WALI_KELAS", "ADMIN"})
    if isinstance(role, Response):
        return role
    if role == "WALI_KELAS":
        report = _class_recap_report(role)
        return render_template(
            "rekap_wali_kelas.html",
            active_role=role,
            report=report,
        )
    report = _monthly_attendance_report_data()
    return render_template(
        "rekap_presensi.html",
        active_role=role,
        report=report,
        status_names=ATTENDANCE_STATUSES,
    )


@school_bp.get("/rekap-kehadiran/export-bulanan.xlsx")
@login_required
def export_monthly_attendance_workbook():
    role = _active_role({"ADMIN"})
    if isinstance(role, Response):
        return role
    report = _monthly_attendance_report_data()
    if not report["has_attendance"] and not report["class_shift_mismatch"]:
        abort(404, description="Belum ada presensi tersimpan pada bulan ini.")
    workbook = create_monthly_attendance_workbook(report)
    return send_file(
        workbook,
        as_attachment=True,
        download_name=(
            f"rekap-kehadiran-{report['year']}-{report['month']:02d}.xlsx"
        ),
        mimetype=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
    )


@school_bp.get("/rekap-kehadiran/export-bulanan.pdf")
@login_required
def export_monthly_attendance_pdf():
    role = _active_role({"ADMIN"})
    if isinstance(role, Response):
        return role
    report = _monthly_attendance_report_data()
    if not report["has_attendance"] and not report["class_shift_mismatch"]:
        abort(404, description="Belum ada presensi tersimpan pada bulan ini.")
    pdf = create_monthly_attendance_report_pdf(report)
    return send_file(
        pdf,
        as_attachment=True,
        download_name=(
            f"rekap-kehadiran-{report['year']}-{report['month']:02d}.pdf"
        ),
        mimetype="application/pdf",
    )


@school_bp.get("/rekap-kehadiran/export-bulanan.csv")
@login_required
def export_monthly_attendance_csv():
    role = _active_role({"ADMIN"})
    if isinstance(role, Response):
        return role
    report = _monthly_attendance_report_data()
    if not report["has_attendance"] and not report["class_shift_mismatch"]:
        abort(404, description="Belum ada presensi tersimpan pada bulan ini.")
    output = create_monthly_attendance_csv(report)
    return send_file(
        output,
        as_attachment=True,
        download_name=(
            f"rekap-kehadiran-{report['year']}-{report['month']:02d}.csv"
        ),
        mimetype="text/csv; charset=utf-8",
    )


@school_bp.get("/rekap-kehadiran/export.csv")
@login_required
def export_attendance_report():
    role = _active_role({"ADMIN"})
    if isinstance(role, Response):
        return role
    report = _report_data(role)
    output = io.StringIO()
    writer = csv.writer(output)
    for line in SCHOOL_REPORT_HEADER:
        writer.writerow([line])
    writer.writerow([f"REKAP PRESENSI HARIAN — {report['report_date']:%d-%m-%Y}"])
    writer.writerow(
        ["Tanggal", "Shift", "Jam", "Kelas", "Mata Pelajaran", "NIS", "Nama", "Status"]
    )
    for attendance_session in report["sessions"]:
        for student in attendance_session.get("students", []):
            writer.writerow(
                [
                    report["report_date"].isoformat(),
                    attendance_session["shift"],
                    format_period_time(
                        attendance_session.get("period_label"),
                        attendance_session.get("time_label"),
                        attendance_session.get("start_time"),
                        attendance_session.get("end_time"),
                    ),
                    attendance_session["class_name"],
                    attendance_session["subject"],
                    student["nis"],
                    student["name"],
                    ATTENDANCE_STATUSES.get(student["status"], student["status"]),
                ]
            )
    return Response(
        output.getvalue().encode("utf-8-sig"),
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="rekap-presensi-{report["report_date"].isoformat()}.csv"'
            )
        },
    )


@school_bp.get("/rekap-kehadiran/export-kelas.csv")
@login_required
def export_class_attendance_csv():
    role = _active_role({"WALI_KELAS", "ADMIN"})
    if isinstance(role, Response):
        return role
    report = _class_recap_report(role)
    output = create_class_recap_csv(report)
    filename = (
        f'Rekap_Presensi_{report["school_class"]["name"]}_'
        f'{report["filters"]["date_from"].isoformat()}_'
        f'{report["filters"]["date_to"].isoformat()}.csv'
    )
    return Response(
        output.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@school_bp.get("/rekap-kehadiran/export.pdf")
@login_required
def export_attendance_report_pdf():
    role = _active_role({"ADMIN"})
    if isinstance(role, Response):
        return role
    report = _report_data(role)
    title = "Rekap Kehadiran"
    if report["selected_class"]:
        title += f' Kelas {report["selected_class"]}'
    title += f' — {report["report_date"]:%d-%m-%Y}'
    pdf = create_attendance_report_pdf(
        report["report_date"], report["sessions"], title
    )
    return send_file(
        pdf,
        as_attachment=True,
        download_name=f'rekap-presensi-{report["report_date"].isoformat()}.pdf',
        mimetype="application/pdf",
    )


@school_bp.get("/rekap-kehadiran/export.xlsx")
@login_required
def export_class_attendance_workbook():
    role = _active_role({"WALI_KELAS", "ADMIN"})
    if isinstance(role, Response):
        return role
    report = _class_recap_report(role)
    workbook = create_class_recap_workbook(report)
    filename = (
        f'Rekap_Presensi_{report["school_class"]["name"]}_'
        f'{report["filters"]["date_from"].isoformat()}_'
        f'{report["filters"]["date_to"].isoformat()}.xlsx'
    )
    return send_file(
        workbook,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@school_bp.get("/rekap-kehadiran/export-kelas.pdf")
@login_required
def export_class_attendance_pdf():
    role = _active_role({"WALI_KELAS", "ADMIN"})
    if isinstance(role, Response):
        return role
    report = _class_recap_report(role)
    pdf = create_class_recap_pdf(report)
    return send_file(
        pdf,
        as_attachment=True,
        download_name=(
            f'Rekap_{report["school_class"]["name"]}_presensi_'
            f'{report["filters"]["date_from"].isoformat()}_'
            f'{report["filters"]["date_to"].isoformat()}.pdf'
        ),
        mimetype="application/pdf",
    )


