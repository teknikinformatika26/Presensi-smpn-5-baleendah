import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pymongo import ASCENDING, ReturnDocument
from werkzeug.security import generate_password_hash

from data.official_master import (
    CLASSES,
    HOMEROOM_TEACHERS,
    OFFICIAL_CLASS_SUBJECTS,
    OFFICIAL_PERIOD_TIMES,
    OFFICIAL_SHIFT_CLASSES,
    OFFICIAL_NAME_CORRECTIONS,
    SUBJECTS,
    TEACHERS,
    TEACHER_SCHEDULE_ALIASES,
)
from utils.normalization import normalize_name

ACADEMIC_YEAR = "2026/2027"
OFFICIAL_SCHEDULE_KEYS = frozenset(
    "|".join(
        str(value)
        for value in (ACADEMIC_YEAR, shift, weekday, class_name, period, start_time)
    )
    for shift, class_names in OFFICIAL_SHIFT_CLASSES.items()
    for class_name in class_names
    for weekday, periods in OFFICIAL_PERIOD_TIMES[shift].items()
    for period, (start_time, _end_time) in periods.items()
)
COLLECTIONS = (
    "users",
    "teachers",
    "homeroom_teachers",
    "students",
    "classes",
    "subjects",
    "schedules",
    "kbm_schedule",
    "attendance",
    "academic_years",
    "settings",
    "audit_logs",
    "login_attempts",
)


def ensure_collections(db):
    existing = set(db.list_collection_names())
    for collection_name in COLLECTIONS:
        if collection_name not in existing:
            db.create_collection(collection_name)


def create_indexes(db):
    db.users.create_index([("normalized_username", ASCENDING)], unique=True)
    db.users.create_index([("teacher_id", ASCENDING)], unique=True)
    db.teachers.create_index([("identity_number", ASCENDING)], unique=True)
    db.teachers.create_index([("normalized_name", ASCENDING)], unique=True)
    db.classes.create_index([("name", ASCENDING)], unique=True)
    db.subjects.create_index([("code", ASCENDING)], unique=True)
    db.homeroom_teachers.create_index(
        [("class_id", ASCENDING), ("academic_year", ASCENDING)],
        unique=True,
    )
    db.homeroom_teachers.create_index([("teacher_id", ASCENDING), ("academic_year", ASCENDING)])
    for index in db.students.list_indexes():
        if index.get("key") == {"nis": ASCENDING} and index.get("unique"):
            db.students.drop_index(index["name"])
    db.students.create_index(
        [("academic_year", ASCENDING), ("class_id", ASCENDING), ("nis", ASCENDING)],
        unique=True,
        name="student_roster_unique",
    )
    db.students.create_index([("class_id", ASCENDING), ("name", ASCENDING)])
    db.students.create_index([("nisn", ASCENDING)], unique=True, sparse=True)
    db.kbm_schedule.create_index(
        [("schedule_key", ASCENDING)],
        unique=True,
        name="kbm_schedule_key_unique",
    )
    db.kbm_schedule.create_index(
        [("teacher_id", ASCENDING), ("weekday", ASCENDING), ("start_time", ASCENDING)]
    )
    db.kbm_schedule.create_index(
        [("class_id", ASCENDING), ("weekday", ASCENDING), ("start_time", ASCENDING)]
    )
    db.attendance.create_index(
        [
            ("date", ASCENDING),
            ("class_id", ASCENDING),
            ("subject", ASCENDING),
            ("teacher_id", ASCENDING),
            ("schedule_id", ASCENDING),
            ("shift", ASCENDING),
        ],
        unique=True,
    )
    db.login_attempts.create_index("locked_until", expireAfterSeconds=0)
    db.audit_logs.create_index([("created_at", ASCENDING)])


def _legacy_identity(teacher):
    """Return a legacy teacher identity from the original nip/nuptk schema."""
    nip = str(teacher.get("nip") or "").strip()
    nuptk = str(teacher.get("nuptk") or "").strip()
    if nip:
        return "NIP", nip
    if nuptk:
        return "NUPTK", nuptk
    return None, None


def migrate_legacy_teacher_documents(db):
    """Add current canonical fields without deleting legacy fields or documents."""
    official_by_identity = {identity: (name, kind) for name, kind, identity in TEACHERS}
    legacy_name_to_identity = {
        "ISNAENI,S.Pd": "199903222025212058",
        "FAAZ HAQQI A , S.Pd": "198705301001",
        "SANIA DILLATUL UMMAH S.Pd": "2145778679230143",
    }
    for teacher in db.teachers.find({}):
        identity_number = str(teacher.get("identity_number") or "").strip()
        identity_type = str(teacher.get("identity_type") or "").strip().upper()
        if not identity_number:
            legacy_type, legacy_number = _legacy_identity(teacher)
            identity_number = legacy_number or ""
            identity_type = legacy_type or identity_type
        if not identity_number:
            identity_number = legacy_name_to_identity.get(str(teacher.get("name") or "").strip(), "")
            if identity_number:
                identity_type = next(
                    kind
                    for _name, kind, number in TEACHERS
                    if number == identity_number
                )
        if identity_number not in official_by_identity:
            continue
        official_name, official_type = official_by_identity[identity_number]
        # The official master is authoritative for identity type; NIP and NUPTK
        # remain separate legacy fields for compatibility with older screens.
        normalized_name = normalize_name(official_name)
        db.teachers.update_one(
            {"_id": teacher["_id"]},
            {"$set": {
                "identity_number": identity_number,
                "identity_type": official_type,
                "name": official_name,
                "normalized_name": normalized_name,
                "account_status": "active" if teacher.get("active", True) else "inactive",
                "active": bool(teacher.get("active", True)),
            }},
        )
        db.users.update_many(
            {"teacher_id": teacher["_id"]},
            {"$set": {
                "username": official_name,
                "normalized_username": normalized_name,
            }},
        )


def _validated_source_data():
    if len(TEACHERS) != 31 or len(HOMEROOM_TEACHERS) != 19 or len(CLASSES) != 19:
        raise ValueError("Sumber data resmi harus berisi 31 guru, 19 wali kelas, dan 19 kelas.")
    if len({identity for _, _, identity in TEACHERS}) != 31:
        raise ValueError("Nomor identitas guru duplikat pada sumber resmi.")
    if len({normalize_name(name) for name, _, _ in TEACHERS}) != 31:
        raise ValueError("Nama guru duplikat pada sumber resmi.")
    if len(set(CLASSES)) != 19:
        raise ValueError("Nama kelas duplikat pada sumber resmi.")
    if len({class_name for _, class_name, _ in HOMEROOM_TEACHERS}) != 19:
        raise ValueError("Kelas wali kelas duplikat pada sumber resmi.")
    if any(identity not in {number for _, _, number in TEACHERS} for identity, _, _ in HOMEROOM_TEACHERS):
        raise ValueError("Wali kelas harus terhubung ke guru pada master resmi.")
    if any(class_name not in set(CLASSES) for _, class_name, _ in HOMEROOM_TEACHERS):
        raise ValueError("Wali kelas menunjuk kelas di luar master resmi.")

    students_path = Path(__file__).with_name("students_2026_2027.json")
    schedule_path = Path(__file__).with_name("kbm_schedule_2026_2027.json")
    student_data = json.loads(students_path.read_text(encoding="utf-8"))
    schedule_data = json.loads(schedule_path.read_text(encoding="utf-8"))
    if not isinstance(student_data, dict) or not isinstance(schedule_data, dict):
        raise ValueError("Struktur sumber roster atau jadwal tidak valid.")
    if student_data.get("academic_year") != ACADEMIC_YEAR:
        raise ValueError("Tahun ajaran daftar siswa tidak sesuai dengan data resmi.")
    if schedule_data.get("academic_year") != ACADEMIC_YEAR:
        raise ValueError("Tahun ajaran jadwal KBM tidak sesuai dengan data resmi.")
    students = student_data.get("students")
    schedules = schedule_data.get("schedules")
    if not isinstance(students, list) or len(students) != student_data.get("student_count"):
        raise ValueError("Jumlah siswa pada sumber roster tidak sesuai.")
    if not isinstance(schedules, list) or len(schedules) != schedule_data.get("schedule_count"):
        raise ValueError("Jumlah slot pada sumber jadwal tidak sesuai.")

    class_names = set(CLASSES)
    identities = {identity for _, _, identity in TEACHERS}
    seen_student_keys = set()
    for student in students:
        if not isinstance(student, dict):
            raise ValueError("Entri siswa pada roster tidak valid.")
        class_name = student.get("class_name")
        nis = str(student.get("nis") or "").strip()
        if not isinstance(class_name, str) or class_name not in class_names:
            raise ValueError(f"Siswa terhubung ke kelas yang tidak resmi: {class_name}.")
        if not nis or not str(student.get("name") or "").strip():
            raise ValueError("Nama dan NIS wajib diisi untuk setiap siswa.")
        key = (class_name, nis)
        if key in seen_student_keys:
            raise ValueError(f"NIS duplikat pada kelas yang sama: {key}.")
        seen_student_keys.add(key)

    seen_schedule_keys = set()
    schedule_slots = {}
    class_subjects = {}
    for slot in schedules:
        if not isinstance(slot, dict):
            raise ValueError("Entri jadwal pada sumber resmi tidak valid.")
        class_name = slot.get("class_name")
        shift = slot.get("shift")
        weekday = slot.get("weekday")
        teacher_identity_number = slot.get("teacher_identity_number")
        if not isinstance(class_name, str) or class_name not in class_names:
            raise ValueError(f"Jadwal terhubung ke kelas yang tidak resmi: {class_name}.")
        if shift not in OFFICIAL_SHIFT_CLASSES or class_name not in OFFICIAL_SHIFT_CLASSES[shift]:
            raise ValueError(
                f"Kelas {class_name} tidak sesuai dengan shift resmi {shift}."
            )
        if (
            not isinstance(teacher_identity_number, str)
            or teacher_identity_number not in identities
        ):
            raise ValueError(
                "Jadwal terhubung ke nomor identitas guru yang tidak resmi: "
                f"{teacher_identity_number}."
            )
        if (
            not isinstance(slot.get("shift"), str)
            or slot.get("shift") not in {"PAGI", "SIANG"}
            or not isinstance(slot.get("weekday"), int)
            or isinstance(slot.get("weekday"), bool)
            or slot.get("weekday") not in range(1, 6)
            or not isinstance(slot.get("start_time"), str)
            or not isinstance(slot.get("end_time"), str)
        ):
            raise ValueError("Hari, shift, atau waktu pada jadwal tidak valid.")
        if (
            not isinstance(slot.get("period"), int)
            or isinstance(slot.get("period"), bool)
        ):
            raise ValueError("Jam ke- pada jadwal harus berupa bilangan bulat.")
        expected_day_name = ("", "SENIN", "SELASA", "RABU", "KAMIS", "JUMAT")[weekday]
        if slot.get("day_name") != expected_day_name:
            raise ValueError(f"Nama hari pada jadwal {class_name} tidak sesuai.")
        alias = str(slot.get("teacher_alias") or "").strip().upper()
        if TEACHER_SCHEDULE_ALIASES.get(alias) != teacher_identity_number:
            raise ValueError(
                f"Alias guru {alias!r} tidak sesuai dengan master guru resmi."
            )
        try:
            start_time = datetime.strptime(slot["start_time"], "%H:%M").time()
            end_time = datetime.strptime(slot["end_time"], "%H:%M").time()
        except ValueError as error:
            raise ValueError("Format waktu pada jadwal tidak valid.") from error
        if end_time <= start_time:
            raise ValueError("Waktu akhir jadwal harus setelah waktu mulai.")
        period = slot.get("period")
        period_times = OFFICIAL_PERIOD_TIMES[shift].get(weekday, {})
        expected_times = period_times.get(period)
        if expected_times != (slot["start_time"], slot["end_time"]):
            raise ValueError(
                f"Waktu jam ke-{period} pada {class_name} tidak sesuai jadwal resmi."
            )
        slot_identity = (shift, weekday, class_name, period)
        if slot_identity in schedule_slots:
            raise ValueError(f"Slot jadwal duplikat: {slot_identity}.")
        schedule_slots[slot_identity] = slot
        class_subjects.setdefault(class_name, set()).add(slot.get("subject"))
        key = "|".join(
            str(value)
            for value in (
                ACADEMIC_YEAR,
                shift,
                weekday,
                class_name,
                period,
                slot["start_time"],
            )
        )
        if key in seen_schedule_keys:
            raise ValueError(f"Slot jadwal duplikat: {key}.")
        seen_schedule_keys.add(key)

    for shift, class_names_for_shift in OFFICIAL_SHIFT_CLASSES.items():
        for class_name in class_names_for_shift:
            if class_subjects.get(class_name) != set(OFFICIAL_CLASS_SUBJECTS[class_name]):
                raise ValueError(
                    f"Daftar mata pelajaran kelas {class_name} tidak sesuai jadwal resmi."
                )
            for weekday, periods in OFFICIAL_PERIOD_TIMES[shift].items():
                for period, times in periods.items():
                    slot = schedule_slots.get((shift, weekday, class_name, period))
                    if not slot or (slot["start_time"], slot["end_time"]) != times:
                        raise ValueError(
                            f"Slot {class_name} hari {weekday} jam ke-{period} "
                            "tidak lengkap atau waktunya berbeda dari PDF resmi."
                        )

    expected_schedule_count = sum(
        len(classes_for_shift)
        * sum(len(periods) for periods in OFFICIAL_PERIOD_TIMES[shift].values())
        for shift, classes_for_shift in OFFICIAL_SHIFT_CLASSES.items()
    )
    if len(schedules) != expected_schedule_count:
        raise ValueError(
            f"Jumlah slot jadwal resmi harus {expected_schedule_count}, "
            f"bukan {len(schedules)}."
        )
    return student_data, schedule_data


def seed_official_data(db):
    student_data, schedule_data = _validated_source_data()
    seed_run_id = uuid4().hex

    ensure_collections(db)
    official_identity_numbers = {identity for _, _, identity in TEACHERS}
    official_class_names = set(CLASSES)
    existing_classes = list(db.classes.find({}, {"name": 1}))
    legacy_class_names = {"VII A", "VII B", "VIII A"}
    unexpected_classes = [
        school_class
        for school_class in existing_classes
        if school_class.get("name") not in official_class_names
        and school_class.get("name") not in legacy_class_names
    ]
    if unexpected_classes:
        raise ValueError(
            "Database berisi kelas di luar daftar resmi; data dipertahankan dan perlu diperiksa "
            "administrator sebelum seeding."
        )

    existing_teacher_ids = {
        teacher["_id"] for teacher in db.teachers.find({}, {"_id": 1})
    }
    unexpected_users = [
        user
        for user in db.users.find({}, {"teacher_id": 1})
        if user.get("teacher_id") not in existing_teacher_ids
    ]
    if unexpected_users:
        raise ValueError(
            "Database berisi akun tanpa data guru; data dipertahankan dan perlu diperiksa "
            "administrator sebelum seeding."
        )

    migrate_legacy_teacher_documents(db)
    create_indexes(db)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    db.kbm_schedule.update_many(
        {
            "academic_year": ACADEMIC_YEAR,
            "teacher_identity_number": {"$in": list(official_identity_numbers)},
            "seed_source": {"$exists": False},
        },
        {"$set": {"seed_source": "official_master"}},
    )
    db.academic_years.update_one(
        {"name": ACADEMIC_YEAR},
        {
            "$setOnInsert": {
                "name": ACADEMIC_YEAR,
                "is_active": True,
                "created_at": now,
            },
            "$set": {"updated_at": now},
        },
        upsert=True,
    )
    for code, name in SUBJECTS:
        db.subjects.update_one(
            {"code": code},
            {
                "$set": {
                    "code": code,
                    "name": name,
                    "active": True,
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
        )
    teacher_ids = {}
    for name, identity_type, identity_number in TEACHERS:
        normalized_name = normalize_name(name)
        existing = db.teachers.find_one({"identity_number": identity_number})
        if existing and existing.get("normalized_name") != normalized_name:
            approved_correction = OFFICIAL_NAME_CORRECTIONS.get(identity_number)
            if (
                not approved_correction
                or existing.get("name") != approved_correction[0]
                or name != approved_correction[1]
            ):
                raise ValueError(f"Nomor identitas {identity_number} terhubung ke nama berbeda.")
        if existing and existing.get("identity_type") != identity_type:
            raise ValueError(f"Jenis identitas berubah untuk {name}; hentikan seeding untuk verifikasi.")
        existing_teacher = db.teachers.find_one({"identity_number": identity_number})
        if existing_teacher:
            teacher_active = (
                bool(existing_teacher.get("active", True))
                and bool(existing_teacher.get("is_active", True))
            )
        else:
            teacher_active = True

        teacher = db.teachers.find_one_and_update(
            {"identity_number": identity_number},
            {
                "$set": {
                    "name": name,
                    "normalized_name": normalized_name,
                    "identity_type": identity_type,
                    "identity_number": identity_number,
                    "nip": identity_number if identity_type == "NIP" else "",
                    "nuptk": identity_number if identity_type == "NUPTK" else "",
                    "account_status": "active" if teacher_active else "inactive",
                    "active": teacher_active,
                    "is_active": teacher_active,
                    "seed_run_id": seed_run_id,
                    "updated_at": now,
                },
                "$setOnInsert": {
                    "created_at": now,
                    "identity_verification_required": identity_type == "NUPTK",
                },
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        teacher_ids[identity_number] = teacher["_id"]

        user_filter = {"teacher_id": teacher["_id"]}
        existing_user = db.users.find_one(user_filter)
        if existing_user:
            user_active = (
                bool(existing_user.get("active", True))
                and bool(existing_user.get("is_active", True))
            )
        else:
            user_active = True
        user_values = {
            "teacher_id": teacher["_id"],
            "username": name,
            "normalized_username": normalized_name,
            "is_active": user_active,
            "active": user_active,
            "account_status": "active" if user_active else "inactive",
            "seed_run_id": seed_run_id,
            "updated_at": now,
        }
        if not existing_user:
            roles = ["GURU"]
            if identity_number == "197202142008011001":
                roles.append("ADMIN")
            if identity_number in {
                homeroom_identity for homeroom_identity, _, _ in HOMEROOM_TEACHERS
            }:
                roles.append("WALI_KELAS")
            user_values.update(
                {
                    "is_active": True,
                    "password_hash": generate_password_hash(identity_number),
                    "must_change_password": True,
                    "roles": roles,
                    "created_at": now,
                    "last_login": None,
                }
            )
        elif not existing_user.get("password_hash"):
            user_values.update(
                {
                    "password_hash": generate_password_hash(identity_number),
                    "must_change_password": True,
                }
            )
        db.users.update_one(
            user_filter,
            {"$set": user_values},
            upsert=True,
        )

    class_ids = {}
    for class_name in CLASSES:
        document = db.classes.find_one_and_update(
            {"name": class_name},
            {
                "$set": {
                    "name": class_name,
                    "grade": int(class_name[0]),
                    "is_active": True,
                    "active": True,
                    "seed_run_id": seed_run_id,
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        class_ids[class_name] = document["_id"]

    for identity_number, class_name, display_name in HOMEROOM_TEACHERS:
        teacher_id = teacher_ids.get(identity_number)
        if teacher_id is None:
            raise ValueError(f"Wali kelas untuk {class_name} tidak ditemukan pada master guru.")
        user = db.users.find_one({"teacher_id": teacher_id})
        if not user:
            raise ValueError(f"Akun guru untuk wali kelas {class_name} tidak ditemukan.")
        db.homeroom_teachers.update_one(
            {"class_id": class_ids[class_name], "academic_year": ACADEMIC_YEAR},
            {
                "$set": {
                    "teacher_id": teacher_id,
                    "class_id": class_ids[class_name],
                    "display_name": display_name,
                    "academic_year": ACADEMIC_YEAR,
                    "seed_run_id": seed_run_id,
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
        )

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for student in student_data["students"]:
        class_name = student["class_name"]
        db.students.update_one(
            {
                "academic_year": ACADEMIC_YEAR,
                "class_id": class_ids[class_name],
                "nis": student["nis"],
            },
            {
                "$set": {
                    "academic_year": ACADEMIC_YEAR,
                    "class_id": class_ids[class_name],
                    "class_name": class_name,
                    "nis": student["nis"],
                    "name": student["name"],
                    "gender": student.get("gender"),
                    "roll_number": student.get("roll_number"),
                    "is_active": True,
                    "seed_source": "official_master",
                    "seed_run_id": seed_run_id,
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
        )

    identities_by_number = {
        identity_number: teacher_id
        for identity_number, teacher_id in teacher_ids.items()
    }
    for slot in schedule_data["schedules"]:
        class_name = slot["class_name"]
        teacher_identity_number = slot["teacher_identity_number"]
        schedule_key = "|".join(
            str(value)
            for value in (
                ACADEMIC_YEAR,
                slot["shift"],
                slot["weekday"],
                class_name,
                slot["period"],
                slot["start_time"],
            )
        )
        db.kbm_schedule.update_one(
            {"schedule_key": schedule_key},
            {
                "$set": {
                    "schedule_key": schedule_key,
                    "academic_year": ACADEMIC_YEAR,
                    "shift": slot["shift"],
                    "weekday": slot["weekday"],
                    "day_name": slot["day_name"],
                    "class_id": class_ids[class_name],
                    "class_name": class_name,
                    "teacher_id": identities_by_number[teacher_identity_number],
                    "teacher_identity_number": teacher_identity_number,
                    "teacher_alias": slot["teacher_alias"],
                    "subject": slot["subject"],
                    "period": slot["period"],
                    "start_time": slot["start_time"],
                    "end_time": slot["end_time"],
                    "source_file": slot["source_file"],
                    "source_page": slot["source_page"],
                    "is_active": True,
                    "seed_source": "official_master",
                    "seed_run_id": seed_run_id,
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
        )

    db.students.update_many(
        {
            "academic_year": ACADEMIC_YEAR,
            "seed_source": "official_master",
            "seed_run_id": {"$ne": seed_run_id},
        },
        {"$set": {"is_active": False, "updated_at": now}},
    )
    official_schedule_keys = [
        "|".join(
            str(value)
            for value in (
                ACADEMIC_YEAR,
                slot["shift"],
                slot["weekday"],
                slot["class_name"],
                slot["period"],
                slot["start_time"],
            )
        )
        for slot in schedule_data["schedules"]
    ]
    deactivated_schedules = db.kbm_schedule.update_many(
        {
            "academic_year": ACADEMIC_YEAR,
            "schedule_key": {"$nin": official_schedule_keys},
            "is_active": {"$ne": False},
        },
        {
            "$set": {
                "is_active": False,
                "seed_source": "retired_unofficial",
                "updated_at": now,
            }
        },
    )

    return {
        "teachers": len(TEACHERS),
        "classes": len(CLASSES),
        "homeroom_teachers": len(HOMEROOM_TEACHERS),
        "students": len(student_data["students"]),
        "schedules": len(schedule_data["schedules"]),
        "deactivated_schedules": deactivated_schedules.modified_count,
    }
