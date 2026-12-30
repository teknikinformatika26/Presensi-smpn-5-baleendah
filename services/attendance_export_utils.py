import re
import csv
from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO, StringIO
from zoneinfo import ZoneInfo

from data.official_master import PRINCIPAL
from data.seed_official_data import ACADEMIC_YEAR
from services.school_calendar import MONTH_NAMES_ID, is_school_day


_TIME_RANGE_PATTERN = re.compile(
    r"^\s*(\d{1,2})[:.](\d{2})\s*[-–—]\s*(\d{1,2})[:.](\d{2})\s*$"
)
CLASS_RECAP_TITLE = "REKAP PRESENSI SISWA - SMPN 5 BALEENDAH"
CLASS_RECAP_SUBJECTS = (
    "PABP",
    "B.INDO",
    "B.INGGRIS",
    "MTK",
    "IPS",
    "IPA",
    "PANCASILA",
    "INFOR",
    "SENBUD",
    "B.SUNDA",
    "PJOK",
    "PRAKARYA",
    "BK",
)
CLASS_RECAP_SUBJECT_ALIASES = {
    "PABP": "PABP",
    "BAHASA_INDONESIA": "B.INDO",
    "BAHASA INDONESIA": "B.INDO",
    "B.INDO": "B.INDO",
    "BAHASA_INGGRIS": "B.INGGRIS",
    "BAHASA INGGRIS": "B.INGGRIS",
    "B.INGGRIS": "B.INGGRIS",
    "MATEMATIKA": "MTK",
    "MTK": "MTK",
    "IPS": "IPS",
    "IPA": "IPA",
    "PENDIDIKAN_PANCASILA": "PANCASILA",
    "PENDIDIKAN PANCASILA": "PANCASILA",
    "PANCASILA": "PANCASILA",
    "INFORMATIKA": "INFOR",
    "INFOR": "INFOR",
    "SENI_BUDAYA": "SENBUD",
    "SENI BUDAYA": "SENBUD",
    "SENBUD": "SENBUD",
    "BAHASA_SUNDA": "B.SUNDA",
    "BAHASA SUNDA": "B.SUNDA",
    "B.SUNDA": "B.SUNDA",
    "PJOK": "PJOK",
    "PRAKARYA": "PRAKARYA",
    "BK": "BK",
}


def rounded_attendance_percentage(counts):
    total_sessions = sum(
        int(counts.get(status, 0) or 0) for status in ("H", "S", "I", "A")
    )
    if total_sessions == 0:
        return None

    present = int(counts.get("H", 0) or 0)
    rounded = (
        Decimal(present * 100) / Decimal(total_sessions)
    ).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if present < total_sessions and rounded >= Decimal("100.0"):
        rounded = Decimal("99.9")
    return float(rounded)


def format_attendance_percentage(counts):
    percentage = rounded_attendance_percentage(counts)
    return "-" if percentage is None else f"{percentage:.1f}%"


def class_recap_subtitle(filters):
    start_date = filters["date_from"]
    end_date = filters["date_to"]
    if _is_full_month_range(start_date, end_date):
        period = f"{MONTH_NAMES_ID[start_date.month - 1]} {start_date.year}"
    else:
        period = (
            f"{start_date.strftime('%d-%m-%Y')} s.d. "
            f"{end_date.strftime('%d-%m-%Y')}"
        )
    return f"Tahun Pelajaran {ACADEMIC_YEAR} | Periode: {period}"


def class_recap_metadata(report):
    school_class = report["school_class"]
    return (
        f"Kelas: {school_class['name']} | "
        f"Wali Kelas: {report.get('homeroom_name') or '-'} | "
        f"Jumlah Siswa: {report.get('student_count', len(report.get('roster', [])))} | "
        "Hari Aktif KBM: Senin - Jumat; Sabtu, Minggu & Libur Nasional = LIBUR | "
        "Keterangan Status: H = Hadir, S = Sakit, I = Izin, A = Alpa, "
        "- = Belum Diisi, L/LIBUR = Libur | "
        f"Tanggal cetak/unduh: {format_export_timestamp(report['generated_at'])}"
    )


def class_recap_subject_columns(report):
    subjects = set()
    for item in report.get("subject_summaries", []):
        source_subject = str(item.get("subject", "")).strip().upper()
        subject = CLASS_RECAP_SUBJECT_ALIASES.get(source_subject)
        if not subject:
            raise ValueError(
                f"Mata pelajaran jadwal tidak didukung untuk ekspor: {source_subject}."
            )
        subjects.add(subject)
    return tuple(subject for subject in CLASS_RECAP_SUBJECTS if subject in subjects)


def create_class_recap_csv(report):
    output = StringIO(newline="")
    writer = csv.writer(output)
    class_name = report["school_class"]["name"]
    period = class_recap_subtitle(report["filters"])
    subject_columns = class_recap_subject_columns(report)
    writer.writerow([CLASS_RECAP_TITLE])
    writer.writerow([period])
    writer.writerow(
        [
            f"Kelas: {class_name} | Wali Kelas: {report.get('homeroom_name') or '-'} | "
            f"Jumlah Siswa: {report.get('student_count', len(report.get('roster', [])))} | "
            "Hari Aktif KBM: Senin - Jumat; Sabtu/Minggu/Libur Nasional = LIBUR"
        ]
    )
    writer.writerow(
        ["Keterangan: H=Hadir, S=Sakit, I=Izin, A=Alpa, -=Belum Diisi, "
         "LIBUR=Sabtu/Minggu/Libur Nasional"]
    )
    writer.writerow(
        [f"Tanggal Unduh: {format_export_timestamp(report['generated_at'])}"]
    )
    writer.writerow([])
    writer.writerow(
        [
            "Tanggal",
            "Hari",
            "Kelas",
            "Wali Kelas",
            "NIS",
            "Nama Siswa",
            *subject_columns,
        ]
    )

    statuses_by_day_student_subject = {}
    for session in report.get("sessions", []):
        canonical_subject = CLASS_RECAP_SUBJECT_ALIASES.get(
            str(session.get("subject", "")).strip().upper()
        )
        if not canonical_subject:
            continue
        day = session["date_value"]
        for student_id, status in session.get("student_statuses", {}).items():
            if status not in {"H", "S", "I", "A"}:
                continue
            key = (day, str(student_id), canonical_subject)
            statuses_by_day_student_subject.setdefault(key, set()).add(status)

    day_names = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
    current_day = report["filters"]["date_from"]
    end_day = report["filters"]["date_to"]
    while current_day <= end_day:
        school_day = is_school_day(current_day)
        for student in report.get("roster", []):
            student_id = str(student["_id"])
            values = []
            for subject in subject_columns:
                if not school_day:
                    values.append("LIBUR")
                    continue
                statuses = statuses_by_day_student_subject.get(
                    (current_day, student_id, subject), set()
                )
                values.append(
                    "/".join(code for code in ("H", "S", "I", "A") if code in statuses)
                    or "-"
                )
            writer.writerow(
                [
                    current_day.isoformat(),
                    day_names[current_day.weekday()],
                    class_name,
                    report.get("homeroom_name") or "-",
                    student.get("nis", ""),
                    student.get("name", ""),
                    *values,
                ]
            )
        current_day += timedelta(days=1)

    writer.writerow([])
    writer.writerow(
        [
            f"Mengetahui Kepala Sekolah: {PRINCIPAL['name']} "
            f"({PRINCIPAL['rank']} - NIP. {PRINCIPAL['nip']})"
        ]
    )
    writer.writerow(
        [f"Wali Kelas {class_name}: {report.get('homeroom_name') or '-'}"]
    )
    return BytesIO(output.getvalue().encode("utf-8-sig"))


def create_monthly_attendance_csv(report):
    output = StringIO(newline="")
    writer = csv.writer(output, delimiter=";")
    writer.writerow(
        [
            "No",
            "Bulan",
            "Tahun",
            "Shift",
            "Kelas",
            "Mata Pelajaran",
            "Nama Siswa",
            "Hadir",
            "Sakit",
            "Izin",
            "Alpa",
            "Total Sesi",
            "% Kehadiran",
        ]
    )
    row_number = 0
    for class_report in report["class_reports"]:
        for summary in sorted(
            class_report["subject_summaries"],
            key=lambda item: item["subject"].casefold(),
        ):
            if report["subject"] and summary["subject"] != report["subject"]:
                continue
            for student in summary["students"]:
                row_number += 1
                writer.writerow(
                    [
                        row_number,
                        report["month_name"],
                        report["year"],
                        class_report["shift"],
                        class_report["name"],
                        summary["subject"],
                        student["name"],
                        student["counts"]["H"],
                        student["counts"]["S"],
                        student["counts"]["I"],
                        student["counts"]["A"],
                        student["total"],
                        student["percentage_label"],
                    ]
                )
    result = BytesIO(output.getvalue().encode("utf-8-sig"))
    result.seek(0)
    return result


def report_title(filters, class_name):
    start_date = filters["date_from"]
    end_date = filters["date_to"]
    if (
        start_date == date(start_date.year, 7, 1)
        and end_date == date(start_date.year + 1, 6, 30)
    ):
        return (
            f"REKAP PRESENSI TAHUN PELAJARAN "
            f"{_academic_year_for(start_date)} — KELAS {class_name}"
        )
    if _is_full_month_range(start_date, end_date):
        month_name = MONTH_NAMES_ID[start_date.month - 1]
        return (
            f"REKAP PRESENSI BULANAN — {month_name} {start_date.year} "
            f"— KELAS {class_name}"
        )
    return f"REKAP PRESENSI — KELAS {class_name}"


def report_period_label(filters, month=None):
    if month:
        year, month_number = month
        month_date = date(year, month_number, 1)
        semester = "Ganjil" if month_number >= 7 else "Genap"
        return (
            f"{MONTH_NAMES_ID[month_number - 1]} {year} | "
            f"Semester {semester} {_academic_year_for(month_date)}"
        )

    start_date = filters["date_from"]
    end_date = filters["date_to"]
    if _is_full_month_range(start_date, end_date):
        return report_period_label(filters, (start_date.year, start_date.month))

    if filters.get("semester"):
        semester = f"Semester {filters['semester'].title()}"
    else:
        start_semester = "Ganjil" if start_date.month >= 7 else "Genap"
        end_semester = "Ganjil" if end_date.month >= 7 else "Genap"
        semester = (
            f"Semester {start_semester}"
            if start_semester == end_semester
            else "Semester Ganjil dan Genap"
        )
    return (
        f"{start_date.strftime('%d-%m-%Y')} s.d. "
        f"{end_date.strftime('%d-%m-%Y')} | {semester} "
        f"{_academic_year_for(start_date)}"
    )


def month_periods(start_date, end_date):
    year, month = start_date.year, start_date.month
    while (year, month) <= (end_date.year, end_date.month):
        yield year, month, monthrange(year, month)[1]
        if month == 12:
            year, month = year + 1, 1
        else:
            month += 1


def format_export_timestamp(value):
    timezone = ZoneInfo("Asia/Jakarta")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone)
    else:
        value = value.astimezone(timezone)
    return f"{value:%d-%m-%Y %H:%M} WIB"


def format_time_range(value=None, start_time=None, end_time=None):
    raw_value = str(value or "").strip()
    if raw_value:
        segments = re.split(r"\s*(?:,|;|\|)\s*", raw_value)
        ranges = [_normalise_time_range(segment) for segment in segments]
        if ranges and all(ranges):
            return " | ".join(ranges)

    start = _normalise_clock_time(start_time)
    end = _normalise_clock_time(end_time)
    if start and end:
        return f"{start}–{end}"
    return "Waktu tidak tersedia"


def format_period_time(period_label, time_label=None, start_time=None, end_time=None):
    time_range = format_time_range(time_label, start_time, end_time)
    period = str(period_label or "").strip()
    period = re.sub(r"(\d)\s*[-–—]\s*(\d)", r"\1–\2", period)
    if period and not period.casefold().startswith("jam ke"):
        period = f"Jam ke-{period}"
    return f"{period} | {time_range}" if period else time_range


def _normalise_time_range(value):
    match = _TIME_RANGE_PATTERN.fullmatch(value)
    if not match:
        return None
    start = _normalise_clock_time(f"{match.group(1)}:{match.group(2)}")
    end = _normalise_clock_time(f"{match.group(3)}:{match.group(4)}")
    return f"{start}–{end}" if start and end else None


def _normalise_clock_time(value):
    if value is None:
        return None
    match = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", str(value))
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def _academic_year_for(value):
    start_year = value.year if value.month >= 7 else value.year - 1
    return f"{start_year}/{start_year + 1}"


def _is_full_month_range(start_date, end_date):
    return (
        start_date.year == end_date.year
        and start_date.month == end_date.month
        and start_date.day == 1
        and end_date.day == monthrange(end_date.year, end_date.month)[1]
    )


