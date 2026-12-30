"""Helpers for the configured academic year and school-day calendar."""
import json
from calendar import monthrange
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from data.seed_official_data import ACADEMIC_YEAR
from services.school_clock import school_now


CALENDAR_FILE = (
    Path(__file__).resolve().parent.parent
    / "data"
    / f"academic_calendar_{ACADEMIC_YEAR.replace('/', '_')}.json"
)
MONTH_NAMES_ID = (
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)
HOLIDAY_TYPES = {"nasional", "cuti_bersama", "sekolah"}


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raise TypeError("Tanggal harus berupa datetime.date atau datetime.datetime.")


@lru_cache(maxsize=32)
def _load_holidays_cached(path, modified_ns, file_size):
    with Path(path).open(encoding="utf-8") as calendar_stream:
        calendar_data = json.load(calendar_stream)
    if not isinstance(calendar_data, dict):
        raise ValueError("Struktur kalender akademik tidak valid.")
    if calendar_data.get("academic_year") != ACADEMIC_YEAR:
        raise ValueError(
            f"Kalender harus untuk tahun ajaran {ACADEMIC_YEAR}."
        )
    holidays = calendar_data.get("holidays")
    if not isinstance(holidays, list):
        raise ValueError("Daftar hari libur pada kalender harus berupa daftar.")

    start_year, end_year = (
        int(year) for year in ACADEMIC_YEAR.split("/")
    )
    first_day = date(start_year, 7, 1)
    last_day = date(end_year, 6, 30)
    holiday_dates = {}
    for holiday in holidays:
        if not isinstance(holiday, dict):
            raise ValueError("Entri hari libur pada kalender tidak valid.")
        try:
            holiday_date = date.fromisoformat(holiday["date"])
            name = holiday["name"]
            holiday_type = holiday["type"]
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("Entri hari libur pada kalender tidak valid.") from error
        if not first_day <= holiday_date <= last_day:
            raise ValueError("Tanggal hari libur harus berada dalam tahun ajaran.")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Nama hari libur pada kalender tidak boleh kosong.")
        if not isinstance(holiday_type, str) or holiday_type not in HOLIDAY_TYPES:
            raise ValueError("Jenis hari libur pada kalender tidak valid.")
        if holiday_date in holiday_dates:
            raise ValueError("Tanggal hari libur pada kalender tercatat lebih dari sekali.")
        holiday_dates[holiday_date] = name.strip()
    return tuple(holiday_dates.items())


def _load_holidays(calendar_file=None):
    path = Path(calendar_file) if calendar_file else CALENDAR_FILE
    resolved_path = path.resolve()
    file_stat = resolved_path.stat()
    return dict(
        _load_holidays_cached(
            str(resolved_path),
            file_stat.st_mtime_ns,
            file_stat.st_size,
        )
    )


def holiday_name(on_date, calendar_file=None):
    """Return a configured holiday name for a date, or None."""
    school_date = _as_date(on_date)
    return _load_holidays(calendar_file).get(school_date)


def is_school_day(on_date, calendar_file=None):
    """Return whether a date is a weekday not listed as an official holiday."""
    school_date = _as_date(on_date)
    return (
        school_date.weekday() < 5
        and school_date not in _load_holidays(calendar_file)
    )


def next_school_day(on_date, calendar_file=None):
    """Return the next school day strictly after the supplied date."""
    school_date = _as_date(on_date) + timedelta(days=1)
    while not is_school_day(school_date, calendar_file):
        school_date += timedelta(days=1)
    return school_date


def semester_label(on_date=None, academic_year=ACADEMIC_YEAR):
    """Return the semester and configured academic-year label for a date."""
    school_date = _as_date(on_date) if on_date is not None else school_now().date()
    semester = "Ganjil" if school_date.month >= 7 else "Genap"
    return f"Semester {semester} {academic_year}"


def month_calendar(on_date):
    """Return calendar weeks for the date's month, starting on Monday."""
    school_date = _as_date(on_date)
    first_weekday, day_count = monthrange(school_date.year, school_date.month)
    cells = [None] * first_weekday
    for day_number in range(1, day_count + 1):
        day_date = date(school_date.year, school_date.month, day_number)
        name = holiday_name(day_date)
        cells.append(
            {
                "day": day_number,
                "is_weekend": day_date.weekday() >= 5,
                "is_today": day_date == school_date,
                "holiday_name": name,
            }
        )
    cells.extend([None] * ((-len(cells)) % 7))
    return [
        cells[index:index + 7]
        for index in range(0, len(cells), 7)
    ]
