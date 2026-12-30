from collections import defaultdict
from calendar import monthrange
from datetime import date, datetime, time, timedelta

from data.official_master import HOMEROOM_TEACHERS, TEACHER_NAMES_BY_IDENTITY
from data.seed_official_data import ACADEMIC_YEAR, OFFICIAL_SCHEDULE_KEYS
from services.kbm_access import is_authorized_teacher_assignment
from services.school_calendar import is_school_day


STATUS_CODES = ("H", "S", "I", "A")
DAY_NAMES = {
    1: "Senin",
    2: "Selasa",
    3: "Rabu",
    4: "Kamis",
    5: "Jumat",
}


def _academic_year_bounds():
    start_year, end_year = (int(value) for value in ACADEMIC_YEAR.split("/"))
    return date(start_year, 7, 1), date(end_year, 6, 30)


def parse_recap_filters(values):
    academic_start, academic_end = _academic_year_bounds()
    start_date = academic_start
    end_date = academic_end

    raw_start = (values.get("date_from") or "").strip()
    raw_end = (values.get("date_to") or "").strip()
    raw_month = (values.get("month") or "").strip()
    if raw_month and not raw_start and not raw_end:
        if (
            len(raw_month) != 7
            or raw_month[4] != "-"
            or not raw_month[:4].isdigit()
            or not raw_month[5:].isdigit()
        ):
            raise ValueError("Bulan laporan harus menggunakan format YYYY-MM.")
        try:
            month_date = datetime.strptime(raw_month, "%Y-%m").date()
        except ValueError as error:
            raise ValueError("Bulan laporan harus menggunakan format YYYY-MM.") from error
        start_date = date(month_date.year, month_date.month, 1)
        end_date = date(
            month_date.year,
            month_date.month,
            monthrange(month_date.year, month_date.month)[1],
        )
    try:
        if raw_start:
            start_date = date.fromisoformat(raw_start)
        if raw_end:
            end_date = date.fromisoformat(raw_end)
    except ValueError as error:
        raise ValueError("Rentang tanggal harus menggunakan format YYYY-MM-DD.") from error

    semester = (values.get("semester") or "").strip().upper()
    if semester and semester not in {"GANJIL", "GENAP"}:
        raise ValueError("Semester laporan tidak valid.")

    if start_date > end_date:
        raise ValueError("Filter laporan tidak menghasilkan rentang tanggal yang valid.")

    subject = (values.get("subject") or "").strip().upper()

    return {
        "date_from": start_date,
        "date_to": end_date,
        "semester": semester,
        "subject": subject,
    }


def _time_ranges(slots):
    ranges = []
    for slot in slots:
        period = slot["period"]
        if (
            ranges
            and period == ranges[-1]["last_period"] + 1
            and slot["start_time"] == ranges[-1]["end_time"]
        ):
            ranges[-1]["end_time"] = slot["end_time"]
            ranges[-1]["last_period"] = period
        else:
            ranges.append(
                {
                    "first_period": period,
                    "last_period": period,
                    "start_time": slot["start_time"],
                    "end_time": slot["end_time"],
                }
            )
    return ranges


def _schedule_groups(slots, teacher_names):
    grouped = defaultdict(list)
    for slot in slots:
        key = (
            str(slot["class_id"]),
            slot["subject"],
            slot["shift"],
            slot["weekday"],
            str(slot.get("teacher_id") or ""),
        )
        grouped[key].append(slot)

    groups = []
    schedule_to_group = {}
    for key, lesson_slots in grouped.items():
        lesson_slots.sort(key=lambda slot: (slot["period"], slot["start_time"]))
        first = lesson_slots[0]
        time_ranges = _time_ranges(lesson_slots)
        period_labels = [
            str(item["first_period"])
            if item["first_period"] == item["last_period"]
            else f'{item["first_period"]}-{item["last_period"]}'
            for item in time_ranges
        ]
        group = {
            "schedule_id": str(first["_id"]),
            "class_id": first["class_id"],
            "class_name": first["class_name"],
            "subject": first["subject"],
            "teacher_id": first["teacher_id"],
            "teacher_name": teacher_names.get(str(first["teacher_id"]), "Guru tidak tersedia"),
            "shift": first["shift"],
            "weekday": first["weekday"],
            "weekday_name": DAY_NAMES.get(first["weekday"], ""),
            "periods": [slot["period"] for slot in lesson_slots],
            "period_label": "Jam ke-" + ", ".join(period_labels),
            "start_time": time_ranges[0]["start_time"],
            "end_time": time_ranges[-1]["end_time"],
            "time_label": ", ".join(
                f'{item["start_time"]}-{item["end_time"]}' for item in time_ranges
            ),
            "lesson_slots": lesson_slots,
        }
        groups.append(group)
        for slot in lesson_slots:
            schedule_to_group[str(slot["_id"])] = group

    groups.sort(
        key=lambda item: (
            item["subject"],
            item["teacher_name"],
            item["weekday"],
            item["start_time"],
        )
    )
    return groups, schedule_to_group


def _matches_semester(day, semester):
    if not semester:
        return True
    return (day.month >= 7) == (semester == "GANJIL")


def _session_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return None


def _academic_year_label(start_date, end_date):
    start_year = start_date.year if start_date.month >= 7 else start_date.year - 1
    end_year = end_date.year if end_date.month >= 7 else end_date.year - 1
    if start_year == end_year:
        return f"{start_year}/{start_year + 1}"
    return "Lintas Tahun Ajaran"


def _latest_timestamp(document):
    value = (
        document.get("updated_at")
        or document.get("submitted_at")
        or document.get("created_at")
        or datetime.min
    )
    return value.replace(tzinfo=None) if value.tzinfo else value


def build_class_attendance_recap(
    db,
    school_class,
    homeroom_name,
    filters,
    now,
):
    class_id = school_class["_id"]
    roster = list(
        db.students.find(
            {
                "academic_year": ACADEMIC_YEAR,
                "class_id": class_id,
                "is_active": True,
            }
        ).sort([("roll_number", 1), ("name", 1)])
    )
    raw_slots = list(
        db.kbm_schedule.find(
            {
                "academic_year": ACADEMIC_YEAR,
                "class_id": class_id,
                "is_active": True,
                "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
            }
        ).sort([("weekday", 1), ("start_time", 1), ("period", 1)])
    )
    raw_records = list(
        db.attendance.find(
            {
                "academic_year": ACADEMIC_YEAR,
                "class_id": class_id,
                "date": {
                    "$gte": datetime.combine(filters["date_from"], time.min),
                    "$lte": datetime.combine(filters["date_to"], time.max),
                },
            }
        ).sort([("date", 1), ("updated_at", 1)])
    )
    teacher_ids = {slot["teacher_id"] for slot in raw_slots if slot.get("teacher_id")}
    teacher_ids.update(
        record["teacher_id"] for record in raw_records if record.get("teacher_id")
    )
    teacher_documents = list(
        db.teachers.find(
            {"_id": {"$in": list(teacher_ids)}},
            {
                "name": 1,
                "identity_number": 1,
                "authorized_class_ids": 1,
                "class_restrictions_enabled": 1,
                "subjects": 1,
                "shifts": 1,
            },
        )
    )
    teachers_by_id = {str(item["_id"]): item for item in teacher_documents}
    teacher_names = {
        str(teacher["_id"]): TEACHER_NAMES_BY_IDENTITY.get(
            teacher.get("identity_number"), teacher.get("name", "")
        )
        for teacher in teacher_documents
    }
    schedule_groups, schedule_to_group = _schedule_groups(raw_slots, teacher_names)
    schedules = schedule_groups

    selected_records = []
    valid_record_ids = set()
    unmatched_schedule_records = 0
    non_school_day_records = 0
    for record in raw_records:
        day = _session_date(record.get("date"))
        if (
            day is None
            or not filters["date_from"] <= day <= filters["date_to"]
            or not _matches_semester(day, filters["semester"])
        ):
            continue
        if not is_school_day(day):
            non_school_day_records += 1
            continue
        group = schedule_to_group.get(str(record.get("schedule_id") or ""))
        if group is None:
            teacher_document = teachers_by_id.get(
                str(record.get("teacher_id") or "")
            )
            assigned_group = {
                "_id": record.get("schedule_id"),
                "class_id": record.get("class_id"),
                "subject": record.get("subject"),
                "shift": record.get("shift"),
                "weekday": day.isoweekday(),
                "teacher_id": record.get("teacher_id"),
            }
            if is_authorized_teacher_assignment(
                teacher_document, assigned_group, day.isoweekday()
            ):
                shift_window = {
                    "PAGI": ("06:30", "12:30"),
                    "SIANG": ("12:30", "17:00"),
                }.get(record.get("shift"), ("", ""))
                start_time = record.get("start_time") or shift_window[0]
                end_time = record.get("end_time") or shift_window[1]
                group = {
                    "schedule_id": str(record.get("schedule_id")),
                    "class_id": record.get("class_id"),
                    "class_name": school_class["name"],
                    "subject": record.get("subject"),
                    "teacher_id": record.get("teacher_id"),
                    "teacher_name": teacher_names.get(
                        str(record.get("teacher_id")),
                        teacher_document.get("name", "Guru tidak tersedia"),
                    ),
                    "shift": record.get("shift"),
                    "weekday": day.isoweekday(),
                    "weekday_name": DAY_NAMES.get(day.isoweekday(), ""),
                    "periods": [record.get("period", 1)],
                    "period_label": record.get(
                        "period_label", "Penugasan guru"
                    ),
                    "start_time": start_time,
                    "end_time": end_time,
                    "time_label": record.get(
                        "time_label", f"{start_time}–{end_time}"
                    ),
                    "lesson_slots": [assigned_group],
                }
                schedules.append(group)
                schedule_to_group[str(record.get("schedule_id"))] = group
        if (
            group is None
            or str(group["class_id"]) != str(record.get("class_id"))
            or str(group["teacher_id"]) != str(record.get("teacher_id"))
            or group["subject"] != record.get("subject")
            or group["shift"] != record.get("shift")
            or group["weekday"] != day.isoweekday()
        ):
            unmatched_schedule_records += 1
            continue
        valid_record_ids.add(str(record["_id"]))
        item = {
            **record,
            "date_value": day,
            "schedule": group,
            "subject": group["subject"],
            "teacher_id": group["teacher_id"],
            "teacher_name": group["teacher_name"],
            "schedule_id_value": group["schedule_id"],
            "class_name": school_class["name"],
            "shift": group["shift"],
            "start_time": group["start_time"],
            "end_time": group["end_time"],
            "time_label": group["time_label"],
            "period_label": group["period_label"],
            "weekday_name": DAY_NAMES.get(day.isoweekday(), ""),
        }
        selected_records.append(item)

    deduplicated = {}
    for item in selected_records:
        key = (item["date_value"], item["schedule_id_value"])
        current = deduplicated.get(key)
        if current is None or _latest_timestamp(item) >= _latest_timestamp(current):
            deduplicated[key] = item
    duplicate_session_count = len(selected_records) - len(deduplicated)
    sessions = sorted(
        deduplicated.values(),
        key=lambda item: (
            item["date_value"],
            item["start_time"],
            item["subject"],
        ),
    )

    roster_ids = {str(student["_id"]) for student in roster}
    historical_students = {}
    for record in raw_records:
        record_day = _session_date(record.get("date"))
        if (
            str(record.get("_id")) not in valid_record_ids
            or record_day is None
            or not is_school_day(record_day)
            or not _matches_semester(record_day, filters["semester"])
        ):
            continue
        for entry in record.get("students", []):
            student_id = entry.get("student_id")
            student_key = str(student_id or "")
            if (
                not student_key
                or student_key in roster_ids
                or student_key in historical_students
                or not (entry.get("name") or entry.get("nis"))
            ):
                continue
            historical_students[student_key] = {
                "_id": student_id,
                "nis": entry.get("nis", ""),
                "name": entry.get("name", ""),
            }
    roster.extend(
        sorted(
            historical_students.values(),
            key=lambda student: (
                str(student.get("name", "")).casefold(),
                str(student.get("nis", "")),
            ),
        )
    )

    roster_by_id = {str(student["_id"]): student for student in roster}
    roster_by_nis = {str(student.get("nis")): student for student in roster}
    subject_totals = {}
    invalid_student_records = 0
    invalid_status_records = 0
    duplicate_student_entries = 0

    for session in sessions:
        subject_key = (session["subject"], str(session["teacher_id"]))
        summary = subject_totals.setdefault(
            subject_key,
            {
                "subject": session["subject"],
                "teacher_id": session["teacher_id"],
                "teacher_name": session["teacher_name"],
                "counts": {status: 0 for status in STATUS_CODES},
                "sessions": 0,
                "student_counts": {
                    str(student["_id"]): {
                        status: 0 for status in STATUS_CODES
                    }
                    for student in roster
                },
                "student_session_ids": {
                    str(student["_id"]): set() for student in roster
                },
            },
        )
        summary["sessions"] += 1
        items_by_student = {}
        for entry in session.get("students", []):
            student_id = str(entry.get("student_id") or "")
            student = roster_by_id.get(student_id)
            if student is None and entry.get("nis"):
                student = roster_by_nis.get(str(entry["nis"]))
                student_id = str(student["_id"]) if student else ""
            if not student_id or student_id not in roster_by_id:
                invalid_student_records += 1
                continue
            if student_id in items_by_student:
                duplicate_student_entries += 1
            items_by_student[student_id] = entry

        session["student_statuses"] = {}
        for student_id, entry in items_by_student.items():
            status = entry.get("status")
            session["student_statuses"][student_id] = status
            if status not in STATUS_CODES:
                invalid_status_records += 1
                continue
            summary["student_counts"][student_id][status] += 1
            summary["student_session_ids"][student_id].add(
                (session["date_value"], session["schedule_id_value"])
            )
            summary["counts"][status] += 1

    status_by_session = {
        (session["date_value"], session["schedule_id_value"])
        for session in sessions
    }
    academic_start, academic_end = _academic_year_bounds()
    monitoring = []
    today = now.date()
    current_time = now.time().replace(tzinfo=None)
    school_dates_by_weekday = {weekday: [] for weekday in DAY_NAMES}
    occurrence_date = filters["date_from"]
    while occurrence_date <= filters["date_to"]:
        if (
            academic_start <= occurrence_date <= academic_end
            and is_school_day(occurrence_date)
            and _matches_semester(occurrence_date, filters["semester"])
        ):
            school_dates_by_weekday[occurrence_date.isoweekday()].append(
                occurrence_date
            )
        occurrence_date += timedelta(days=1)

    for schedule in schedules:
        counts = {"submitted": 0, "overdue": 0, "upcoming": 0}
        counts["submitted"] = sum(
            session["schedule_id_value"] == schedule["schedule_id"]
            for session in sessions
        )
        for occurrence_date in school_dates_by_weekday[schedule["weekday"]]:
            identity = (occurrence_date, schedule["schedule_id"])
            if identity in status_by_session:
                continue
            if occurrence_date < today or (
                occurrence_date == today
                and current_time >= time.fromisoformat(schedule["start_time"])
            ):
                state = "overdue"
            else:
                state = "upcoming"
            counts[state] += 1
        monitoring.append({**schedule, **counts})

    subject_summary_by_key = {
        key: dict(value) for key, value in subject_totals.items()
    }
    monitoring_totals = defaultdict(
        lambda: {"submitted": 0, "overdue": 0, "upcoming": 0}
    )
    for schedule, monitoring_row in zip(schedules, monitoring):
        key = (schedule["subject"], str(schedule["teacher_id"]))
        summary = subject_summary_by_key.setdefault(
            key,
            {
                "subject": schedule["subject"],
                "teacher_id": schedule["teacher_id"],
                "teacher_name": schedule["teacher_name"],
                "counts": {status: 0 for status in STATUS_CODES},
                "sessions": 0,
                "student_counts": {
                    str(student["_id"]): {
                        status: 0 for status in STATUS_CODES
                    }
                    for student in roster
                },
                "student_session_ids": {
                    str(student["_id"]): set() for student in roster
                },
            },
        )
        counts = monitoring_totals[key]
        for state in counts:
            counts[state] += monitoring_row[state]
        summary.update(counts)

    subject_summaries = []
    for summary in subject_summary_by_key.values():
        counts = summary["counts"]
        filled = sum(counts.values())
        subject_sessions = [
            session
            for session in sessions
            if session["subject"] == summary["subject"]
            and str(session["teacher_id"]) == str(summary["teacher_id"])
        ]
        students = []
        for student in roster:
            student_id = str(student["_id"])
            student_counts = summary["student_counts"][student_id]
            student_filled = sum(student_counts.values())
            students.append(
                {
                    "_id": student["_id"],
                    "nis": student.get("nis", ""),
                    "name": student.get("name", ""),
                    "counts": student_counts,
                    "total": student_filled,
                    "session_count": len(
                        summary["student_session_ids"][student_id]
                    ),
                    "percentage": (
                        round(student_counts["H"] / student_filled * 100, 1)
                        if student_filled
                        else None
                    ),
                }
            )
        subject_summaries.append(
            {
                **summary,
                "sessions_list": subject_sessions,
                "students": students,
                "filled_records": filled,
                "percentage": round(counts["H"] / filled * 100, 1) if filled else None,
                "submitted": summary.get("submitted", 0),
                "overdue": summary.get("overdue", 0),
                "upcoming": summary.get("upcoming", 0),
            }
        )
    subject_summaries.sort(key=lambda item: (item["subject"], item["teacher_name"]))

    selected_subject_summary = None
    if filters["subject"]:
        matching_summaries = [
            item
            for item in subject_summaries
            if item["subject"].upper() == filters["subject"]
        ]
        if matching_summaries:
            selected_counts = {
                status: sum(item["counts"][status] for item in matching_summaries)
                for status in STATUS_CODES
            }
            selected_students = []
            for student_index, student in enumerate(roster):
                student_counts = {
                    status: sum(
                        item["students"][student_index]["counts"][status]
                        for item in matching_summaries
                    )
                    for status in STATUS_CODES
                }
                filled = sum(student_counts.values())
                selected_students.append(
                    {
                        "_id": student["_id"],
                        "nis": student.get("nis", ""),
                        "name": student.get("name", ""),
                        "counts": student_counts,
                        "total": filled,
                        "session_count": sum(
                            item["students"][student_index]["session_count"]
                            for item in matching_summaries
                        ),
                        "percentage": (
                            round(student_counts["H"] / filled * 100, 1)
                            if filled
                            else None
                        ),
                    }
                )
            filled_records = sum(selected_counts.values())
            selected_teacher_names = list(
                dict.fromkeys(item["teacher_name"] for item in matching_summaries)
            )
            selected_subject_summary = {
                "subject": matching_summaries[0]["subject"],
                "teacher_name": ", ".join(selected_teacher_names),
                "teachers": selected_teacher_names,
                "counts": selected_counts,
                "sessions": sum(item["sessions"] for item in matching_summaries),
                "filled_records": filled_records,
                "percentage": (
                    round(selected_counts["H"] / filled_records * 100, 1)
                    if filled_records
                    else None
                ),
                "students": selected_students,
                "sessions_list": [
                    session
                    for session in sessions
                    if session["subject"].upper() == filters["subject"]
                ],
            }

    official_homeroom_name = next(
        (
            display_name
            for _identity, class_name, display_name in HOMEROOM_TEACHERS
            if class_name == school_class.get("name")
        ),
        homeroom_name,
    )

    return {
        "academic_year": _academic_year_label(
            filters["date_from"], filters["date_to"]
        ),
        "school_class": school_class,
        "shift_label": ", ".join(sorted({group["shift"] for group in schedule_groups}))
        or "Jadwal belum tersedia",
        "homeroom_name": official_homeroom_name or "-",
        "roster": roster,
        "sessions": sessions,
        "schedules": schedules,
        "subject_summaries": subject_summaries,
        "selected_subject_summary": selected_subject_summary,
        "monitoring": monitoring,
        "subject_options": sorted(
            {group["subject"] for group in schedule_groups}
        ),
        "student_count": len(roster),
        "duplicate_session_count": duplicate_session_count,
        "unmatched_schedule_records": unmatched_schedule_records,
        "non_school_day_records": non_school_day_records,
        "duplicate_student_entries": duplicate_student_entries,
        "invalid_student_records": invalid_student_records,
        "invalid_status_records": invalid_status_records,
        "filters": filters,
        "generated_at": now,
    }
