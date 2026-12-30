from datetime import datetime, time, timedelta

from flask import abort

from data.official_master import CLASSES
from data.seed_official_data import ACADEMIC_YEAR, OFFICIAL_SCHEDULE_KEYS
from services.kbm_access import group_lesson_slots
from services.school_calendar import holiday_name, is_school_day


DAY_LABELS = ("Sen", "Sel", "Rab", "Kam", "Jum")
MONTH_ABBREVIATIONS_ID = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Mei",
    "Jun",
    "Jul",
    "Agu",
    "Sep",
    "Okt",
    "Nov",
    "Des",
)
STATUS_KEYS = ("H", "S", "I", "A")


def get_dashboard_attendance_scope(db, active_role, teacher):
    if active_role == "GURU":
        scope = {"teacher_id": teacher["_id"]}
        if teacher.get("class_restrictions_enabled"):
            allowed_class_ids = teacher.get("authorized_class_ids")
            if not isinstance(allowed_class_ids, list):
                abort(403, description="Penugasan kelas guru tidak valid.")
            active_class_ids = [
                school_class["_id"]
                for school_class in db.classes.find(
                    {
                        "_id": {"$in": allowed_class_ids},
                        "is_active": True,
                    },
                    {"_id": 1},
                )
            ]
            scope["class_id"] = {"$in": active_class_ids}
        return scope, None, None

    if active_role == "WALI_KELAS":
        homeroom = db.homeroom_teachers.find_one(
            {
                "teacher_id": teacher["_id"],
                "academic_year": ACADEMIC_YEAR,
            }
        )
        if not homeroom:
            abort(403)
        school_class = db.classes.find_one(
            {"_id": homeroom["class_id"], "is_active": True}
        )
        if not school_class:
            abort(403)
        return {"class_id": school_class["_id"]}, homeroom, school_class

    if active_role == "ADMIN":
        return {}, None, None

    abort(403)


def _record_timestamp(record):
    value = (
        record.get("updated_at")
        or record.get("submitted_at")
        or record.get("created_at")
        or datetime.min
    )
    if not isinstance(value, datetime):
        return datetime.min
    return value.replace(tzinfo=None) if value.tzinfo else value


def _group_key(group):
    return (
        str(group["class_id"]),
        str(group["subject"]),
        str(group["shift"]),
        group["weekday"],
        str(group["teacher_id"]),
    )


def _record_matches_group(record, group):
    return (
        str(record.get("class_id")) == str(group["class_id"])
        and str(record.get("teacher_id")) == str(group["teacher_id"])
        and record.get("subject") == group["subject"]
        and record.get("shift") == group["shift"]
    )


def _dashboard_week_data(db, attendance_scope, active_role, work_dates):
    schedule_filter = {
        "academic_year": ACADEMIC_YEAR,
        "weekday": {"$in": sorted({day.isoweekday() for day in work_dates})},
        "is_active": True,
        "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
    }
    if active_role == "WALI_KELAS":
        schedule_filter["class_id"] = attendance_scope["class_id"]
    else:
        schedule_filter["class_name"] = {"$in": CLASSES}

    slots_by_weekday = {}
    for slot in db.kbm_schedule.find(schedule_filter):
        slots_by_weekday.setdefault(slot["weekday"], []).append(slot)

    groups_by_weekday = {}
    group_by_schedule = {}
    group_by_identity = {}
    for weekday, slots in slots_by_weekday.items():
        groups = group_lesson_slots(slots)
        groups_by_weekday[weekday] = groups
        for group in groups:
            group_identity = _group_key(group)
            group_by_identity[(weekday, group_identity)] = group
            for lesson_slot in group["lesson_slots"]:
                group_by_schedule[(weekday, str(lesson_slot["_id"]))] = group

    record_filter = {
        "date": {
            "$in": [datetime.combine(day, time.min) for day in work_dates]
        },
        "academic_year": ACADEMIC_YEAR,
        **attendance_scope,
    }
    latest_by_group = {}
    for record in db.attendance.find(record_filter):
        record_date = record.get("date")
        if not isinstance(record_date, datetime):
            continue
        day = record_date.date()
        group = group_by_schedule.get(
            (day.isoweekday(), str(record.get("schedule_id") or ""))
        )
        if (
            group is None
            or not is_school_day(day)
            or not _record_matches_group(record, group)
        ):
            continue
        identity = (day, _group_key(group))
        existing = latest_by_group.get(identity)
        if (
            existing is None
            or _record_timestamp(record) >= _record_timestamp(existing)
        ):
            latest_by_group[identity] = record

    roster_filter = {
        "academic_year": ACADEMIC_YEAR,
        "is_active": True,
    }
    if active_role == "WALI_KELAS":
        roster_filter["class_id"] = attendance_scope["class_id"]
    roster = list(
        db.students.find(roster_filter, {"_id": 1, "class_id": 1, "nis": 1})
    )
    active_student_ids = {str(student["_id"]) for student in roster}
    student_ids_by_class_and_nis = {}
    for student in roster:
        nis = str(student.get("nis") or "")
        if nis:
            student_ids_by_class_and_nis.setdefault(
                (str(student.get("class_id")), nis), set()
            ).add(str(student["_id"]))

    progress_by_date = {
        day: {
            "counts": {status: 0 for status in STATUS_KEYS},
            "filled_groups": set(),
            "present_student_ids": set(),
        }
        for day in work_dates
    }
    for (day, group_identity), record in latest_by_group.items():
        progress = progress_by_date[day]
        progress["filled_groups"].add(group_identity)
        group = group_by_identity[(day.isoweekday(), group_identity)]
        for student_attendance in record.get("students", []):
            status = student_attendance.get("status")
            if status in STATUS_KEYS:
                progress["counts"][status] += 1
            if status != "H":
                continue
            student_id = str(student_attendance.get("student_id") or "")
            if student_id not in active_student_ids:
                matching_ids = student_ids_by_class_and_nis.get(
                    (
                        str(group["class_id"]),
                        str(student_attendance.get("nis") or ""),
                    ),
                    set(),
                )
                student_id = next(iter(matching_ids)) if len(matching_ids) == 1 else ""
            if student_id in active_student_ids:
                progress["present_student_ids"].add(student_id)

    return groups_by_weekday, progress_by_date, len(roster)


def get_weekly_attendance(db, attendance_scope, current_time, active_role=None):
    today = current_time.date()
    monday = today - timedelta(days=today.isoweekday() - 1)
    work_dates = [monday + timedelta(days=offset) for offset in range(5)]
    totals_by_date = {
        day: {status: 0 for status in STATUS_KEYS}
        for day in work_dates
    }

    dashboard_role = active_role in {"WALI_KELAS", "ADMIN"}
    if dashboard_role:
        groups_by_weekday, progress_by_date, active_student_count = (
            _dashboard_week_data(
                db,
                attendance_scope,
                active_role,
                work_dates,
            )
        )
        for day, progress in progress_by_date.items():
            totals_by_date[day] = progress["counts"]
    else:
        sessions = db.attendance.find(
            {
                "date": {
                    "$in": [datetime.combine(day, time.min) for day in work_dates]
                },
                "academic_year": ACADEMIC_YEAR,
                **attendance_scope,
            }
        )
        for attendance_session in sessions:
            attendance_date = attendance_session.get("date")
            if not isinstance(attendance_date, datetime):
                continue
            totals = totals_by_date.get(attendance_date.date())
            if totals is None:
                continue
            for student_attendance in attendance_session.get("students", []):
                status = student_attendance.get("status")
                if status in STATUS_KEYS:
                    totals[status] += 1

    week_start = work_dates[0]
    week_end = work_dates[-1]
    if (week_start.year, week_start.month) == (week_end.year, week_end.month):
        period_label = (
            f"Sen, {week_start.day} – Jum, {week_end.day} "
            f"{MONTH_ABBREVIATIONS_ID[week_end.month - 1]} {week_end.year}"
        )
    elif week_start.year == week_end.year:
        period_label = (
            f"Sen, {week_start.day} "
            f"{MONTH_ABBREVIATIONS_ID[week_start.month - 1]} – "
            f"Jum, {week_end.day} "
            f"{MONTH_ABBREVIATIONS_ID[week_end.month - 1]} {week_end.year}"
        )
    else:
        period_label = (
            f"Sen, {week_start.day} "
            f"{MONTH_ABBREVIATIONS_ID[week_start.month - 1]} {week_start.year} – "
            f"Jum, {week_end.day} "
            f"{MONTH_ABBREVIATIONS_ID[week_end.month - 1]} {week_end.year}"
        )

    days = []
    for index, day in enumerate(work_dates):
        totals = totals_by_date[day]
        holiday = holiday_name(day)
        total = sum(totals.values())
        progress = progress_by_date.get(day) if dashboard_role else None
        filled_groups = progress["filled_groups"] if progress else set()
        if dashboard_role:
            day_groups = groups_by_weekday.get(day.isoweekday(), [])
            has_data = bool(
                not holiday and day <= today and filled_groups
            )
            if active_role == "WALI_KELAS":
                total_sessions = len(day_groups)
                filled_sessions = len(filled_groups)
                percentage = (
                    round(filled_sessions / total_sessions * 100, 1)
                    if total_sessions
                    else 0.0
                )
                complete_classes = None
                total_classes = None
            else:
                sessions_by_class = {}
                for group in day_groups:
                    sessions_by_class.setdefault(
                        str(group["class_id"]), set()
                    ).add(_group_key(group))
                complete_classes = sum(
                    bool(session_keys) and session_keys.issubset(filled_groups)
                    for session_keys in sessions_by_class.values()
                )
                total_classes = len(CLASSES)
                percentage = round(complete_classes / total_classes * 100, 1)
                total_sessions = sum(
                    len(session_keys) for session_keys in sessions_by_class.values()
                )
                filled_sessions = len(filled_groups)
            percentage = (
                percentage
                if not holiday and is_school_day(day) and day <= today
                else None
            )
            present_student_count = len(progress["present_student_ids"])
            attendance_rate = (
                round(present_student_count / active_student_count * 100, 1)
                if active_student_count
                else 0.0
            )
        else:
            has_data = bool(
                not holiday and is_school_day(day) and day <= today and total
            )
            percentage = (
                round(totals["H"] / total * 100, 1)
                if has_data
                else None
            )
            total_sessions = None
            filled_sessions = None
            complete_classes = None
            total_classes = None
            present_student_count = None
            attendance_rate = None
        absent_count = totals["S"] + totals["I"] + totals["A"]
        is_perfect = bool(
            has_data and absent_count == 0 and percentage == 100
        )
        if holiday:
            state = "holiday"
        elif has_data:
            state = "data"
        else:
            state = "pending"

        days.append(
            {
                "date": day.isoformat(),
                "label": DAY_LABELS[index],
                "date_label": (
                    f"{day.day} {MONTH_ABBREVIATIONS_ID[day.month - 1]}"
                ),
                "state": state,
                "has_data": has_data,
                "is_holiday": bool(holiday),
                "holiday_name": holiday or "",
                "percentage": percentage,
                "percentage_label": (
                    "0%"
                    if percentage == 0
                    else f"{percentage:.1f}%"
                    if percentage is not None
                    else "–"
                ),
                "is_perfect": is_perfect,
                "hadir": totals["H"],
                "sakit": totals["S"],
                "izin": totals["I"],
                "alpa": totals["A"],
                "absent_count": absent_count,
                "total": total,
                "total_sesi": total_sessions,
                "sesi_terisi": filled_sessions,
                "kelas_lengkap": complete_classes,
                "total_kelas": total_classes,
                "siswa_hadir_unik": present_student_count,
                "total_siswa_aktif": (
                    active_student_count if dashboard_role else None
                ),
                "attendance_rate": attendance_rate,
            }
        )

    selected_day_index = min(max(today.isoweekday() - 1, 0), 4)
    return {
        "period_label": period_label,
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "selected_day_index": selected_day_index,
        "days": days,
    }
