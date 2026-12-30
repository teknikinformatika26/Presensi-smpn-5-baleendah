from collections import defaultdict
from datetime import date, datetime, time, timedelta

from data.seed_official_data import ACADEMIC_YEAR, OFFICIAL_SCHEDULE_KEYS
from services.attendance_export_utils import (
    CLASS_RECAP_SUBJECT_ALIASES,
    CLASS_RECAP_SUBJECTS,
    format_attendance_percentage,
    format_export_timestamp,
    rounded_attendance_percentage,
)
from services.kbm_access import is_authorized_teacher_assignment
from services.school_calendar import MONTH_NAMES_ID, is_school_day


STATUS_CODES = ("H", "S", "I", "A")


def _new_student_row(student_key, entry, class_name):
    return {
        "student_id": student_key,
        "class_name": class_name,
        "nis": entry.get("nis", ""),
        "name": entry.get("name", ""),
        "counts": {code: 0 for code in STATUS_CODES},
        "total": 0,
        "percentage": None,
        "percentage_label": "-",
    }


def _finalize_student_rows(rows):
    students = list(rows.values())
    for student in students:
        student["total"] = sum(student["counts"].values())
        student["percentage"] = rounded_attendance_percentage(student["counts"])
        student["percentage_label"] = format_attendance_percentage(
            student["counts"]
        )
    return sorted(
        students,
        key=lambda item: (
            str(item["name"]).casefold(),
            str(item["nis"] or ""),
        ),
    )


def build_monthly_attendance_report(db, filters, generated_at):
    month = filters["month"]
    year = filters["year"]
    requested_shift = filters["shift"]
    requested_class = filters["class"]
    requested_subject = filters["subject"]

    active_classes = list(db.classes.find({"is_active": True}).sort("name", 1))
    classes_by_id = {
        school_class["_id"]: school_class for school_class in active_classes
    }
    schedule_query = {
        "academic_year": ACADEMIC_YEAR,
        "is_active": True,
        "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
    }
    official_slots = list(db.kbm_schedule.find(schedule_query))
    official_slots = [
        slot for slot in official_slots if slot.get("class_id") in classes_by_id
    ]

    class_shifts = defaultdict(set)
    class_schedules = defaultdict(list)
    schedule_by_id = {}
    for slot in official_slots:
        class_name = classes_by_id[slot["class_id"]]["name"]
        class_shifts[class_name].add(slot["shift"])
        class_schedules[class_name].append(slot)
        schedule_by_id[str(slot["_id"])] = slot

    if requested_class and requested_class not in {
        item["name"] for item in active_classes
    }:
        raise ValueError("Kelas yang dipilih tidak ditemukan atau tidak aktif.")
    selected_class = requested_class
    class_shift_mismatch = bool(
        selected_class
        and requested_shift != "ALL"
        and requested_shift not in class_shifts.get(selected_class, set())
    )
    class_options = [
        school_class
        for school_class in active_classes
        if school_class["name"] == selected_class
        or (
            school_class["name"] in class_shifts
            and (
                requested_shift == "ALL"
                or requested_shift in class_shifts[school_class["name"]]
            )
        )
    ]
    valid_class_names = {item["name"] for item in class_options}
    relevant_class_names = (
        {selected_class} if selected_class else valid_class_names
    )
    relevant_slots = [
        slot
        for class_name in relevant_class_names
        for slot in class_schedules[class_name]
        if requested_shift == "ALL" or slot["shift"] == requested_shift
    ]

    selected_date = date(year, month, 1)
    start_at = datetime.combine(selected_date, time.min)
    next_month = (
        date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    )
    end_at = datetime.combine(next_month, time.min)
    class_ids = [
        school_class["_id"]
        for school_class in active_classes
        if school_class["name"] in relevant_class_names
    ]
    sessions = list(
        db.attendance.find(
            {
                "academic_year": ACADEMIC_YEAR,
                "date": {"$gte": start_at, "$lt": end_at},
                "class_id": {"$in": class_ids},
            }
        ).sort([("date", 1), ("updated_at", 1), ("created_at", 1)])
    )

    relevant_slot_ids = {str(slot["_id"]) for slot in relevant_slots}
    session_by_key = {}
    assignment_teachers = {}
    for attendance_session in sessions:
        raw_date = attendance_session.get("date")
        if isinstance(raw_date, datetime):
            attendance_day = raw_date.date()
        elif isinstance(raw_date, date):
            attendance_day = raw_date
        else:
            continue
        if not is_school_day(attendance_day):
            continue

        schedule_id = str(attendance_session.get("schedule_id", ""))
        slot = schedule_by_id.get(schedule_id)
        if slot is None:
            teacher_id = attendance_session.get("teacher_id")
            teacher_key = str(teacher_id or "")
            if teacher_key not in assignment_teachers:
                assignment_teachers[teacher_key] = db.teachers.find_one(
                    {"_id": teacher_id},
                    {
                        "authorized_class_ids": 1,
                        "class_restrictions_enabled": 1,
                        "subjects": 1,
                        "shifts": 1,
                    },
                )
            teacher = assignment_teachers[teacher_key]
            assignment_slot = {
                "_id": attendance_session.get("schedule_id"),
                "class_id": attendance_session.get("class_id"),
                "subject": attendance_session.get("subject"),
                "shift": attendance_session.get("shift"),
                "weekday": attendance_day.isoweekday(),
                "teacher_id": teacher_id,
            }
            if not is_authorized_teacher_assignment(
                teacher, assignment_slot, attendance_day.isoweekday()
            ):
                continue
            class_document = classes_by_id.get(assignment_slot["class_id"])
            if (
                not class_document
                or class_document["name"] not in relevant_class_names
                or (
                    requested_shift != "ALL"
                    and requested_shift != assignment_slot["shift"]
                )
            ):
                continue
            shift_window = {
                "PAGI": ("06:30", "12:30"),
                "SIANG": ("12:30", "17:00"),
            }.get(assignment_slot["shift"], ("", ""))
            start_time = attendance_session.get("start_time") or shift_window[0]
            end_time = attendance_session.get("end_time") or shift_window[1]
            slot = {
                **assignment_slot,
                "class_name": class_document["name"],
                "schedule_key": "ADMIN_ASSIGNMENT",
                "start_time": start_time,
                "end_time": end_time,
                "period": attendance_session.get("period", 1),
                "is_active": True,
            }
            schedule_by_id[schedule_id] = slot
            relevant_slots.append(slot)
            relevant_slot_ids.add(schedule_id)
        if schedule_id not in relevant_slot_ids:
            continue
        if (
            str(attendance_session.get("class_id")) != str(slot["class_id"])
            or str(attendance_session.get("teacher_id")) != str(slot["teacher_id"])
            or attendance_session.get("shift") != slot["shift"]
            or CLASS_RECAP_SUBJECT_ALIASES.get(
                str(attendance_session.get("subject", "")).strip().upper()
            )
            != CLASS_RECAP_SUBJECT_ALIASES.get(
                str(slot.get("subject", "")).strip().upper()
            )
        ):
            continue

        if (
            attendance_day.isoweekday() != slot["weekday"]
            or not is_school_day(attendance_day)
        ):
            continue

        canonical_subject = CLASS_RECAP_SUBJECT_ALIASES.get(
            str(slot.get("subject", "")).strip().upper()
        )
        if requested_subject and canonical_subject != requested_subject:
            continue
        session_key = (
            attendance_day,
            str(slot["class_id"]),
            schedule_id,
            str(slot["teacher_id"]),
        )
        session_by_key[session_key] = (attendance_session, canonical_subject)

    scheduled_subjects = {
        CLASS_RECAP_SUBJECT_ALIASES.get(
            str(slot.get("subject", "")).strip().upper()
        )
        for slot in relevant_slots
    }
    scheduled_subjects.discard(None)
    if requested_subject:
        scheduled_subjects.intersection_update({requested_subject})

    totals = {status: 0 for status in STATUS_CODES}
    student_rows = {}
    subject_totals = {
        subject: {
            "subject": subject,
            "sessions": 0,
            "counts": {status: 0 for status in STATUS_CODES},
        }
        for subject in CLASS_RECAP_SUBJECTS
        if subject in scheduled_subjects
    }
    class_students = {
        class_name: {} for class_name in relevant_class_names
    }
    class_subject_totals = {}
    class_shift_map = {}
    for class_name in relevant_class_names:
        class_shifts_for_filter = {
            slot["shift"]
            for slot in relevant_slots
            if classes_by_id[slot["class_id"]]["name"] == class_name
        }
        class_shift_map[class_name] = (
            requested_shift
            if requested_shift != "ALL"
            else next(iter(class_shifts_for_filter), "ALL")
        )
        class_subjects = {
            CLASS_RECAP_SUBJECT_ALIASES.get(
                str(slot.get("subject", "")).strip().upper()
            )
            for slot in relevant_slots
            if classes_by_id[slot["class_id"]]["name"] == class_name
        }
        class_subjects.discard(None)
        class_subject_totals[class_name] = {
            subject: {
                "subject": subject,
                "sessions": 0,
                "counts": {status: 0 for status in STATUS_CODES},
                "students": {},
            }
            for subject in CLASS_RECAP_SUBJECTS
            if subject in class_subjects
        }

    for attendance_session, subject in session_by_key.values():
        slot = schedule_by_id[str(attendance_session["schedule_id"])]
        class_name = classes_by_id[slot["class_id"]]["name"]
        session_students = {}
        for entry in attendance_session.get("students", []):
            status = str(entry.get("status", "")).strip().upper()
            if status not in STATUS_CODES:
                continue
            student_id = entry.get("student_id")
            student_key = (
                str(student_id)
                if student_id is not None
                else f'{attendance_session.get("class_id")}:{entry.get("nis", "")}'
            )
            if student_key.endswith(":"):
                continue
            session_students[student_key] = entry

        if not session_students:
            continue
        subject_totals[subject]["sessions"] += 1
        class_subject = class_subject_totals[class_name][subject]
        class_subject["sessions"] += 1
        for student_key, entry in session_students.items():
            status = str(entry["status"]).strip().upper()
            student = student_rows.setdefault(
                student_key,
                _new_student_row(student_key, entry, class_name),
            )
            class_student = class_students[class_name].setdefault(
                student_key, _new_student_row(student_key, entry, class_name)
            )
            subject_student = class_subject["students"].setdefault(
                student_key, _new_student_row(student_key, entry, class_name)
            )
            student["counts"][status] += 1
            class_student["counts"][status] += 1
            subject_student["counts"][status] += 1
            totals[status] += 1
            subject_totals[subject]["counts"][status] += 1
            class_subject["counts"][status] += 1

    students = _finalize_student_rows(student_rows)
    class_reports = []
    for class_name in sorted(
        relevant_class_names,
        key=lambda name: next(
            (index for index, item in enumerate(class_options) if item["name"] == name),
            len(class_options),
        ),
    ):
        class_subject_summaries = []
        for subject in CLASS_RECAP_SUBJECTS:
            subject_data = class_subject_totals[class_name].get(subject)
            if subject_data is None:
                continue
            class_subject_summaries.append(
                {
                    "subject": subject,
                    "sessions": subject_data["sessions"],
                    "counts": subject_data["counts"],
                    "students": _finalize_student_rows(subject_data["students"]),
                }
            )
        class_totals = {
            status: sum(
                student["counts"][status]
                for student in class_students[class_name].values()
            )
            for status in STATUS_CODES
        }
        class_reports.append(
            {
                "name": class_name,
                "shift": class_shift_map[class_name],
                "students": _finalize_student_rows(class_students[class_name]),
                "totals": class_totals,
                "subject_summaries": class_subject_summaries,
            }
        )

    return {
        "month": month,
        "year": year,
        "month_name": MONTH_NAMES_ID[month - 1],
        "shift": requested_shift,
        "selected_class": selected_class,
        "class_shift_mismatch": class_shift_mismatch,
        "subject": requested_subject,
        "filters": {
            "month": month,
            "year": year,
            "shift": requested_shift,
            "class": selected_class,
            "subject": requested_subject,
        },
        "classes": class_options,
        "subject_options": CLASS_RECAP_SUBJECTS,
        "month_options": tuple(enumerate(MONTH_NAMES_ID, start=1)),
        "students": students,
        "class_reports": class_reports,
        "totals": totals,
        "subject_summaries": list(subject_totals.values()),
        "has_attendance": bool(student_rows),
        "session_count": sum(
            item["sessions"] for item in subject_totals.values()
        ),
        "metadata": (
            f"Bulan: {MONTH_NAMES_ID[month - 1]} {year} | "
            f"Shift: {'Semua Shift' if requested_shift == 'ALL' else requested_shift} | "
            f"Kelas: {selected_class or 'Semua Kelas'} | "
            f"Mata Pelajaran: {requested_subject or 'Semua Mata Pelajaran'} | "
            f"Tanggal cetak: {format_export_timestamp(generated_at)}"
        ),
        "generated_at": generated_at,
    }
