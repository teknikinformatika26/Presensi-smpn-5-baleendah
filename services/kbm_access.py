"""Helpers for authorizing attendance from official KBM and teacher assignments.

Expected collection: kbm_schedule
Required fields per document:
  teacher_id (BSON ObjectId), class_name, subject, shift,
  weekday (1=Monday ... 5=Friday), start_time ("HH:MM"), end_time ("HH:MM"),
  is_active (True)
Optional: academic_year.
"""
import hashlib
from datetime import datetime, time

from bson import ObjectId

from data.official_master import OFFICIAL_SHIFT_CLASSES
from data.seed_official_data import ACADEMIC_YEAR, OFFICIAL_SCHEDULE_KEYS
from services.school_calendar import is_school_day


ASSIGNMENT_SHIFT_WINDOWS = {
    "PAGI": (time(6, 30), time(12, 30)),
    "SIANG": (time(12, 30), time(17, 0)),
}


def lesson_group_key(slot):
    return (
        slot["class_id"],
        slot["subject"],
        slot["shift"],
        slot["weekday"],
        slot["teacher_id"],
    )


def group_lesson_slots(slots):
    ordered_slots = sorted(
        slots,
        key=lambda item: (
            item["shift"],
            item["class_name"],
            item["start_time"],
            item["period"],
        ),
    )
    groups_by_key = {}
    for slot in ordered_slots:
        key = lesson_group_key(slot)
        if key not in groups_by_key:
            groups_by_key[key] = {**slot, "lesson_slots": []}
        groups_by_key[key]["lesson_slots"].append(slot)

    groups = list(groups_by_key.values())
    for group in groups:
        lesson_slots = sorted(
            group["lesson_slots"],
            key=lambda item: (item["period"], item["start_time"]),
        )
        first_slot = lesson_slots[0]
        time_ranges = []
        period_ranges = []
        for lesson_slot in lesson_slots:
            if (
                time_ranges
                and lesson_slot["period"] == time_ranges[-1]["last_period"] + 1
                and lesson_slot["start_time"] == time_ranges[-1]["end_time"]
            ):
                time_ranges[-1]["end_time"] = lesson_slot["end_time"]
                time_ranges[-1]["last_period"] = lesson_slot["period"]
            else:
                time_ranges.append(
                    {
                        "start_time": lesson_slot["start_time"],
                        "end_time": lesson_slot["end_time"],
                        "last_period": lesson_slot["period"],
                    }
                )

            if (
                period_ranges
                and lesson_slot["period"] == period_ranges[-1]["last_period"] + 1
                and lesson_slot["start_time"] == period_ranges[-1]["end_time"]
            ):
                period_ranges[-1]["last_period"] = lesson_slot["period"]
                period_ranges[-1]["end_time"] = lesson_slot["end_time"]
            else:
                period_ranges.append(
                    {
                        "first_period": lesson_slot["period"],
                        "last_period": lesson_slot["period"],
                        "end_time": lesson_slot["end_time"],
                    }
                )

        group.update(first_slot)
        group["lesson_slots"] = lesson_slots
        group["last_period"] = lesson_slots[-1]["period"]
        group["time_ranges"] = time_ranges
        group["time_label"] = ", ".join(
            f'{item["start_time"]}–{item["end_time"]}' for item in time_ranges
        )
        group["period_label"] = "Jam ke-" + ", ".join(
            (
                str(item["first_period"])
                if item["first_period"] == item["last_period"]
                else f'{item["first_period"]}–{item["last_period"]}'
            )
            for item in period_ranges
        )

    groups.sort(
        key=lambda item: (
            item["shift"],
            item["class_name"],
            item["start_time"],
            item["period"],
        )
    )
    return groups


def assignment_schedule_id(teacher_id, class_id, subject, shift, weekday):
    identity = "|".join(
        (
            str(teacher_id),
            str(class_id),
            str(subject).strip().upper(),
            str(shift).strip().upper(),
            str(weekday),
        )
    )
    return ObjectId(hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24])


def teacher_teaching_weekdays(teacher):
    if not teacher:
        return None
    if "teaching_days" not in teacher:
        return None
    raw_days = teacher.get("teaching_days")
    if not isinstance(raw_days, (list, tuple, set)):
        return set()
    try:
        return {
            int(day)
            for day in raw_days
            if int(day) in range(1, 6)
        }
    except (TypeError, ValueError):
        return set()


def teacher_assignment_slots(db, teacher, weekday):
    if not teacher or not teacher.get("class_restrictions_enabled"):
        return []
    if weekday not in range(1, 6):
        return []
    teaching_weekdays = teacher_teaching_weekdays(teacher)
    if teaching_weekdays is not None and weekday not in teaching_weekdays:
        return []
    class_ids = teacher.get("authorized_class_ids", [])
    assigned_subjects = {
        str(subject).strip().upper()
        for subject in teacher.get("subjects", [])
        if str(subject).strip()
    }
    assigned_shifts = {
        str(shift).strip().upper()
        for shift in teacher.get("shifts", [])
        if str(shift).strip()
    }
    if not class_ids or not assigned_subjects or not assigned_shifts:
        return []

    classes = list(
        db.classes.find(
            {"_id": {"$in": class_ids}, "is_active": True}
        ).sort("name", 1)
    )
    subjects = list(
        db.subjects.find(
            {"code": {"$in": list(assigned_subjects)}, "active": True}
        ).sort("name", 1)
    )
    slots = []
    for school_class in classes:
        for subject in subjects:
            for shift in sorted(assigned_shifts):
                window = ASSIGNMENT_SHIFT_WINDOWS.get(shift)
                if (
                    not window
                    or school_class["name"]
                    not in OFFICIAL_SHIFT_CLASSES.get(shift, ())
                ):
                    continue
                start_time, end_time = window
                slot_id = assignment_schedule_id(
                    teacher["_id"],
                    school_class["_id"],
                    subject["code"],
                    shift,
                    weekday,
                )
                slots.append(
                    {
                        "_id": slot_id,
                        "academic_year": ACADEMIC_YEAR,
                        "class_id": school_class["_id"],
                        "class_name": school_class["name"],
                        "teacher_id": teacher["_id"],
                        "subject": subject["code"],
                        "shift": shift,
                        "weekday": weekday,
                        "period": 1,
                        "start_time": start_time.strftime("%H:%M"),
                        "end_time": end_time.strftime("%H:%M"),
                        "time_label": (
                            f"{start_time.strftime('%H:%M')}–"
                            f"{end_time.strftime('%H:%M')}"
                        ),
                        "period_label": "Penugasan guru",
                        "schedule_key": "ADMIN_ASSIGNMENT",
                        "assignment_only": True,
                        "is_active": True,
                    }
                )
    return slots


def is_authorized_teacher_assignment(teacher, slot, weekday):
    teaching_weekdays = teacher_teaching_weekdays(teacher)
    if (
        not teacher
        or not slot
        or not teacher.get("class_restrictions_enabled")
        or slot.get("weekday") != weekday
        or (
            teaching_weekdays is not None
            and weekday not in teaching_weekdays
        )
        or slot.get("shift") not in teacher.get("shifts", [])
        or slot.get("subject") not in teacher.get("subjects", [])
    ):
        return False
    authorized_class_ids = {
        str(class_id) for class_id in teacher.get("authorized_class_ids", [])
    }
    return (
        str(slot.get("class_id")) in authorized_class_ids
        and slot.get("_id")
        == assignment_schedule_id(
            teacher["_id"],
            slot["class_id"],
            slot["subject"],
            slot["shift"],
            weekday,
        )
    )


def teacher_schedule_alias_identity(alias, alias_map):
    """Resolve a timetable nickname to the official identity number."""
    return alias_map.get((alias or "").strip().upper())


def get_authorized_kbm(db, teacher_id, on_date, at_time=None, class_name=None,
                       subject=None, shift=None, schedule_id=None, class_id=None):
    """Return one matching active KBM slot, or None. Never grants access by role alone."""
    if not teacher_id or not schedule_id or not isinstance(on_date, datetime):
        return None
    weekday = on_date.isoweekday()
    if weekday > 5 or not is_school_day(on_date):
        return None
    query = {
        "_id": schedule_id,
        "academic_year": ACADEMIC_YEAR,
        "teacher_id": teacher_id,
        "weekday": weekday,
        "is_active": True,
        "schedule_key": {"$in": list(OFFICIAL_SCHEDULE_KEYS)},
    }
    if class_id is not None:
        query["class_id"] = class_id
    if class_name:
        query["class_name"] = class_name
    if subject:
        query["subject"] = subject
    if shift:
        query["shift"] = shift
    slots = db.kbm_schedule.find(query)
    clock = (at_time or on_date.strftime("%H:%M"))
    for slot in slots:
        start, end = slot.get("start_time"), slot.get("end_time")
        if not start or not end or not (start <= clock < end):
            continue
        return slot
    return None


def require_kbm_slot(db, teacher_id, on_date, **filters):
    """Raise PermissionError unless a matching teacher-owned KBM slot exists."""
    slot = get_authorized_kbm(db, teacher_id, on_date, **filters)
    if slot is None:
        raise PermissionError("Tidak ada jadwal KBM yang menjadi tugas Anda pada waktu tersebut.")
    return slot
